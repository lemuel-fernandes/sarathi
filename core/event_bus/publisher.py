import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from core.event_bus.broker import BrokerProducer
from core.event_bus.envelope import EventEnvelope
from core.event_bus.schema_registry import EventSchema, SchemaRegistry


class PublishError(Exception):
    pass


class UnknownEventTypeError(PublishError):
    pass


class EventValidationError(PublishError):
    def __init__(self, spec: EventSchema, errors: list[str]) -> None:
        self.spec = spec
        self.errors = errors
        super().__init__(
            f"payload does not match {spec.pack}.{spec.event_type} "
            f"schema {spec.schema_version}: " + "; ".join(errors)
        )


class EventPublisher:
    def __init__(
        self,
        registry: SchemaRegistry,
        producer: BrokerProducer,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._registry = registry
        self._producer = producer
        self._clock = clock or (lambda: datetime.now(UTC))

    def publish(
        self,
        pack: str,
        event_type: str,
        payload: Mapping[str, Any],
        *,
        tenant_id: str,
        key: str | None = None,
        trace_id: str | None = None,
    ) -> EventEnvelope:
        try:
            spec = self._registry.get(pack, event_type)
        except KeyError as exc:
            raise UnknownEventTypeError(str(exc)) from exc

        errors = self._registry.validate(spec, payload)
        if errors:
            raise EventValidationError(spec, errors)

        event_id = payload.get("event_id")
        if not isinstance(event_id, str) or not event_id:
            event_id = uuid.uuid4().hex

        envelope = EventEnvelope(
            event_id=event_id,
            pack=pack,
            event_type=event_type,
            schema_version=spec.schema_version,
            tenant_id=tenant_id,
            ingested_at=self._clock(),
            trace_id=trace_id or uuid.uuid4().hex,
            payload=dict(payload),
        )
        headers = {
            "content-type": "application/json",
            "schema-version": spec.schema_version,
            "trace-id": envelope.trace_id,
        }
        self._producer.publish(
            spec.topic,
            key or event_id,
            envelope.model_dump_json().encode("utf-8"),
            headers,
        )
        return envelope

    def flush(self, timeout: float = 10.0) -> None:
        self._producer.flush(timeout)
