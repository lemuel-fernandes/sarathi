import json
from collections.abc import Callable
from datetime import UTC, datetime
from enum import Enum

from pydantic import ValidationError

from core.event_bus.broker import BrokerConsumer, BrokerMessage, BrokerProducer
from core.event_bus.dead_letter import DeadLetter, DeadLetterReason
from core.event_bus.envelope import EventEnvelope
from core.event_bus.idempotency import ProcessedEventStore
from core.event_bus.schema_registry import SchemaRegistry, major_version


class ProcessResult(str, Enum):
    PROCESSED = "processed"
    DUPLICATE = "duplicate"
    DEAD_LETTERED = "dead_lettered"


class EventConsumer:
    def __init__(
        self,
        registry: SchemaRegistry,
        producer: BrokerProducer,
        handler: Callable[[EventEnvelope], None],
        processed: ProcessedEventStore,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._registry = registry
        self._producer = producer
        self._handler = handler
        self._processed = processed
        self._clock = clock or (lambda: datetime.now(UTC))

    def process(self, message: BrokerMessage) -> ProcessResult:
        raw_value = message.value.decode("utf-8", errors="replace")

        try:
            document = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            return self._dead_letter(message, raw_value, DeadLetterReason.INVALID_JSON, str(exc))

        try:
            envelope = EventEnvelope.model_validate(document)
        except ValidationError as exc:
            detail = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors()
            )
            return self._dead_letter(message, raw_value, DeadLetterReason.INVALID_ENVELOPE, detail)

        spec = self._registry.for_topic(message.topic)
        if spec is None:
            return self._dead_letter(
                message,
                raw_value,
                DeadLetterReason.UNKNOWN_TOPIC,
                f"no schema registered for topic '{message.topic}'",
                envelope=envelope,
            )

        if spec.pack != envelope.pack or spec.event_type != envelope.event_type:
            return self._dead_letter(
                message,
                raw_value,
                DeadLetterReason.TOPIC_MISMATCH,
                f"envelope is {envelope.pack}.{envelope.event_type} "
                f"but topic is registered for {spec.pack}.{spec.event_type}",
                envelope=envelope,
            )

        if major_version(envelope.schema_version) != major_version(spec.schema_version):
            return self._dead_letter(
                message,
                raw_value,
                DeadLetterReason.UNSUPPORTED_SCHEMA_VERSION,
                f"schema version {envelope.schema_version} does not match "
                f"topic version {spec.schema_version}",
                envelope=envelope,
            )

        if self._processed.is_processed(envelope.event_id):
            return ProcessResult.DUPLICATE

        errors = self._registry.validate(spec, envelope.payload)
        if errors:
            return self._dead_letter(
                message,
                raw_value,
                DeadLetterReason.SCHEMA_VALIDATION_FAILED,
                "; ".join(errors),
                envelope=envelope,
            )

        try:
            self._handler(envelope)
        except Exception as exc:
            return self._dead_letter(
                message,
                raw_value,
                DeadLetterReason.HANDLER_ERROR,
                f"{type(exc).__name__}: {exc}",
                envelope=envelope,
            )

        self._processed.mark_processed(envelope.event_id)
        return ProcessResult.PROCESSED

    def run(self, consumer: BrokerConsumer, poll_timeout: float = 1.0) -> None:
        while True:
            message = consumer.poll(poll_timeout)
            if message is None:
                continue
            self.process(message)
            consumer.commit()

    def _dead_letter(
        self,
        message: BrokerMessage,
        raw_value: str,
        reason: DeadLetterReason,
        detail: str,
        envelope: EventEnvelope | None = None,
    ) -> ProcessResult:
        record = DeadLetter(
            failed_at=self._clock(),
            error_reason=reason,
            error_detail=detail[:2000],
            original_topic=message.topic,
            original_key=message.key,
            event_id=envelope.event_id if envelope else None,
            schema_version=envelope.schema_version if envelope else None,
            headers=dict(message.headers),
            raw_value=raw_value,
        )
        self._producer.publish(
            f"{message.topic}.dlq",
            message.key,
            record.model_dump_json().encode("utf-8"),
            {"dlq-reason": reason.value, "original-topic": message.topic},
        )
        return ProcessResult.DEAD_LETTERED
