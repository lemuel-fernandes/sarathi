from bisect import insort
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict

from core.event_bus import EventEnvelope
from core.pack_loader import Pack, PackRegistry
from core.stream_processor.config import (
    FeatureConfigError,
    FeatureDefinition,
    FeatureKind,
    FeatureSet,
    FilterSpec,
    PackFeatureSet,
    TimePart,
    load_pack_feature_sets,
)


class FeatureComputationError(Exception):
    pass


class FeatureVector(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    pack: str
    event_type: str
    entity: str
    tenant_id: str
    event_time: datetime
    computed_at: datetime
    values: dict[str, Any]


@dataclass(frozen=True)
class _CompiledFeature:
    definition: FeatureDefinition
    window: timedelta | None
    timezone: ZoneInfo


@dataclass
class _WindowState:
    entries: deque[tuple[datetime, Any]] = field(default_factory=deque)
    total: int | float = 0
    counts: dict[Any, int] = field(default_factory=dict)
    last_time: datetime | None = None


class FeatureEngine:
    def __init__(
        self,
        feature_sets: Iterable[PackFeatureSet],
        clock: Callable[[], datetime] | None = None,
        max_entries_per_key: int = 100_000,
    ) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._max_entries_per_key = max_entries_per_key
        self._sets: dict[tuple[str, str], PackFeatureSet] = {}
        self._compiled: dict[tuple[str, str], tuple[_CompiledFeature, ...]] = {}
        for item in feature_sets:
            key = (item.pack, item.config.event_type)
            if key in self._sets:
                raise FeatureConfigError(
                    [f"{item.pack}.{item.config.event_type}: duplicate feature set"]
                )
            self._sets[key] = item
            self._compiled[key] = self._compile(item.config)
        self._state: dict[tuple[str, str, str, str, str], _WindowState] = {}

    @classmethod
    def from_packs(
        cls,
        packs: PackRegistry | Iterable[Pack],
        clock: Callable[[], datetime] | None = None,
        max_entries_per_key: int = 100_000,
    ) -> "FeatureEngine":
        bound: list[PackFeatureSet] = []
        issues: list[str] = []
        for pack in packs:
            declared = {ref.name for ref in pack.manifest.event_types}
            for item in load_pack_feature_sets(pack):
                if item.config.event_type not in declared:
                    issues.append(
                        f"{pack.name}: feature event type '{item.config.event_type}' "
                        "is not declared in pack.yaml"
                    )
                bound.append(item)
        if issues:
            raise FeatureConfigError(issues)
        return cls(bound, clock=clock, max_entries_per_key=max_entries_per_key)

    def entity_identity(self, envelope: EventEnvelope) -> tuple[str, str]:
        bound = self._sets.get((envelope.pack, envelope.event_type))
        if bound is None:
            raise FeatureComputationError(
                f"no feature set for {envelope.pack}.{envelope.event_type}"
            )
        config = bound.config
        field = config.entity_id_field or f"{config.entity}_id"
        value = envelope.payload.get(field)
        if not isinstance(value, str) or not value:
            raise FeatureComputationError(
                f"{envelope.pack}.{envelope.event_type} has no string '{field}' for entity id"
            )
        return config.entity, value

    def compute(self, envelope: EventEnvelope) -> FeatureVector:
        key = (envelope.pack, envelope.event_type)
        bound = self._sets.get(key)
        if bound is None:
            raise FeatureComputationError(
                f"no feature set for {envelope.pack}.{envelope.event_type}"
            )

        event_time = self._event_time(bound.config.timestamp_field, envelope)
        payload = envelope.payload
        compiled = self._compiled[key]
        self._precheck_fields(compiled, payload, envelope.event_id)

        values: dict[str, Any] = {}
        for feature in compiled:
            definition = feature.definition
            if definition.kind is FeatureKind.PASSTHROUGH:
                values[definition.name] = self._scalar(
                    self._field(payload, definition.source or ""), envelope.event_id
                )
            elif definition.kind is FeatureKind.TIME_PART:
                source_time = self._parse_datetime(
                    self._field(payload, definition.source or ""), envelope.event_id
                )
                values[definition.name] = self._time_part(
                    source_time, definition.part, feature.timezone
                )
            else:
                values[definition.name] = self._window_value(
                    envelope.pack,
                    envelope.event_type,
                    envelope.tenant_id,
                    feature,
                    payload,
                    event_time,
                )

        return FeatureVector(
            event_id=envelope.event_id,
            pack=envelope.pack,
            event_type=envelope.event_type,
            entity=bound.config.entity,
            tenant_id=envelope.tenant_id,
            event_time=event_time,
            computed_at=self._clock(),
            values=values,
        )

    def _window_value(
        self,
        pack: str,
        event_type: str,
        tenant_id: str,
        feature: _CompiledFeature,
        payload: dict[str, Any],
        event_time: datetime,
    ) -> Any:
        definition = feature.definition
        group_value = self._scalar(self._field(payload, definition.group_by or ""), definition.name)
        state_key = (
            pack,
            event_type,
            tenant_id,
            definition.name,
            str(group_value),
        )
        state = self._state.get(state_key)
        if state is None:
            state = _WindowState()
            self._state[state_key] = state

        threshold = event_time - (feature.window or timedelta(0))
        matched = self._matches(payload, definition.filter)
        late = state.last_time is not None and event_time < state.last_time

        if late:
            self._prune(state, definition, threshold)
            if matched:
                # Out-of-order events are rare, so a sorted insert is cheaper
                # than maintaining a separate structure.
                value = self._entry_value(definition, payload)
                entries = list(state.entries)
                insort(entries, (event_time, value))
                state.entries = deque(entries)
                self._add(state, definition, value)
            active = [entry for entry in state.entries if entry[0] <= event_time]
            return self._aggregate(definition, active)
        else:
            self._prune(state, definition, threshold)
            if matched:
                value = self._entry_value(definition, payload)
                state.entries.append((event_time, value))
                self._add(state, definition, value)
            state.last_time = event_time

        if len(state.entries) > self._max_entries_per_key:
            raise FeatureComputationError(
                f"feature '{definition.name}' exceeded {self._max_entries_per_key} "
                "entries for one group"
            )

        if definition.kind is FeatureKind.WINDOW_COUNT:
            return len(state.entries)
        if definition.kind is FeatureKind.WINDOW_SUM:
            return state.total
        return len(state.counts)

    def _entry_value(self, definition: FeatureDefinition, payload: dict[str, Any]) -> Any:
        if definition.kind is FeatureKind.WINDOW_COUNT:
            return None
        return self._scalar(self._field(payload, definition.source or ""), definition.name)

    @staticmethod
    def _add(
        state: _WindowState,
        definition: FeatureDefinition,
        value: Any,
    ) -> None:
        if definition.kind is FeatureKind.WINDOW_COUNT:
            return
        if definition.kind is FeatureKind.WINDOW_SUM:
            state.total += value
        else:
            state.counts[value] = state.counts.get(value, 0) + 1

    @staticmethod
    def _prune(state: _WindowState, definition: FeatureDefinition, threshold: datetime) -> None:
        while state.entries and state.entries[0][0] < threshold:
            _, expired = state.entries.popleft()
            if definition.kind is FeatureKind.WINDOW_SUM:
                state.total -= expired
            elif definition.kind is FeatureKind.WINDOW_DISTINCT:
                state.counts[expired] = state.counts.get(expired, 0) - 1
                if state.counts[expired] <= 0:
                    del state.counts[expired]

    @staticmethod
    def _aggregate(definition: FeatureDefinition, entries: list[tuple[datetime, Any]]) -> Any:
        if definition.kind is FeatureKind.WINDOW_COUNT:
            return len(entries)
        if definition.kind is FeatureKind.WINDOW_SUM:
            return sum(entry[1] for entry in entries)
        return len({entry[1] for entry in entries})

    def _precheck_fields(
        self, compiled: tuple[_CompiledFeature, ...], payload: dict[str, Any], event_id: str
    ) -> None:
        for feature in compiled:
            definition = feature.definition
            if definition.kind in {
                FeatureKind.PASSTHROUGH,
                FeatureKind.TIME_PART,
                FeatureKind.WINDOW_SUM,
                FeatureKind.WINDOW_DISTINCT,
            }:
                self._scalar(self._field(payload, definition.source or ""), event_id)
            if definition.kind not in {FeatureKind.PASSTHROUGH, FeatureKind.TIME_PART}:
                self._scalar(self._field(payload, definition.group_by or ""), event_id)
            if definition.filter is not None:
                self._field(payload, definition.filter.field)

    def _event_time(self, field: str, envelope: EventEnvelope) -> datetime:
        raw = envelope.payload.get(field)
        if raw is None:
            return envelope.ingested_at
        return self._parse_datetime(raw, envelope.event_id)

    def _parse_datetime(self, raw: Any, event_id: str) -> datetime:
        if isinstance(raw, datetime):
            parsed = raw
        elif isinstance(raw, str):
            text = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError as exc:
                raise FeatureComputationError(
                    f"event {event_id}: invalid timestamp '{raw}'"
                ) from exc
        else:
            raise FeatureComputationError(
                f"event {event_id}: timestamp must be a string or datetime"
            )
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed

    @staticmethod
    def _time_part(value: datetime, part: TimePart | None, timezone: ZoneInfo) -> int:
        local = value.astimezone(timezone)
        if part is TimePart.HOUR:
            return local.hour
        if part is TimePart.MINUTE:
            return local.minute
        return local.weekday()

    def _matches(self, payload: dict[str, Any], spec: FilterSpec | None) -> bool:
        if spec is None:
            return True
        return payload.get(spec.field) == spec.equals

    @staticmethod
    def _field(payload: dict[str, Any], field: str) -> Any:
        if field not in payload:
            raise FeatureComputationError(f"missing field '{field}'")
        return payload[field]

    @staticmethod
    def _scalar(value: Any, context: str) -> Any:
        if isinstance(value, bool | int | float | str):
            return value
        raise FeatureComputationError(f"{context}: field value must be a scalar")

    @staticmethod
    def _compile(feature_set: FeatureSet) -> tuple[_CompiledFeature, ...]:
        return tuple(
            _CompiledFeature(
                definition=definition,
                window=definition.window_duration(),
                timezone=ZoneInfo(definition.timezone),
            )
            for definition in feature_set.features
        )
