import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from core.pack_loader import Pack


class SchemaRegistryError(Exception):
    pass


def major_version(version: str) -> int:
    return int(version.split(".", 1)[0])


@dataclass(frozen=True)
class EventSchema:
    pack: str
    event_type: str
    schema_version: str
    topic: str
    dlq_topic: str
    validator: Draft202012Validator = field(repr=False, compare=False)


class SchemaRegistry:
    def __init__(self, topic_prefix: str = "sarathi") -> None:
        self._topic_prefix = topic_prefix
        self._by_key: dict[tuple[str, str], EventSchema] = {}
        self._by_topic: dict[str, EventSchema] = {}

    def register(
        self,
        pack: str,
        event_type: str,
        schema_version: str,
        schema: Mapping[str, Any],
    ) -> EventSchema:
        key = (pack, event_type)
        if key in self._by_key:
            raise SchemaRegistryError(f"event type '{pack}.{event_type}' is already registered")

        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise SchemaRegistryError(
                f"invalid schema for '{pack}.{event_type}': {exc.message}"
            ) from exc

        major = major_version(schema_version)
        topic = f"{self._topic_prefix}.{pack}.{event_type}.v{major}"
        if topic in self._by_topic:
            raise SchemaRegistryError(f"topic '{topic}' is already registered")

        spec = EventSchema(
            pack=pack,
            event_type=event_type,
            schema_version=schema_version,
            topic=topic,
            dlq_topic=f"{topic}.dlq",
            validator=Draft202012Validator(schema),
        )
        self._by_key[key] = spec
        self._by_topic[topic] = spec
        return spec

    def add_pack(self, pack: Pack) -> list[EventSchema]:
        specs = []
        for ref in pack.manifest.event_types:
            schema_file = pack.path / ref.schema_path
            try:
                document = json.loads(schema_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise SchemaRegistryError(f"{schema_file}: {exc}") from exc
            specs.append(
                self.register(
                    pack=pack.name,
                    event_type=ref.name,
                    schema_version=ref.schema_version,
                    schema=document,
                )
            )
        return specs

    @classmethod
    def from_packs(cls, packs: Iterable[Pack], topic_prefix: str = "sarathi") -> "SchemaRegistry":
        registry = cls(topic_prefix=topic_prefix)
        for pack in packs:
            registry.add_pack(pack)
        return registry

    def get(self, pack: str, event_type: str) -> EventSchema:
        try:
            return self._by_key[(pack, event_type)]
        except KeyError as exc:
            raise KeyError(f"no event type '{pack}.{event_type}' is registered") from exc

    def for_topic(self, topic: str) -> EventSchema | None:
        return self._by_topic.get(topic)

    def topics(self) -> list[str]:
        return sorted(self._by_topic)

    def event_types(self) -> list[EventSchema]:
        return [self._by_key[key] for key in sorted(self._by_key)]

    def validate(self, spec: EventSchema, payload: Mapping[str, Any]) -> list[str]:
        errors = sorted(
            spec.validator.iter_errors(payload),
            key=lambda error: [str(part) for part in error.path],
        )
        issues = []
        for error in errors:
            location = ".".join(str(part) for part in error.path) or "payload"
            issues.append(f"{location}: {error.message}")
        return issues
