import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from core.event_bus import (
    BrokerMessage,
    EventConsumer,
    EventEnvelope,
    EventPublisher,
    EventValidationError,
    InMemoryProcessedEventStore,
    ProcessResult,
    SchemaRegistry,
    SchemaRegistryError,
    UnknownEventTypeError,
)
from core.pack_loader import PackLoader

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
FIXED_NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
PAYLOAD: dict[str, Any] = {
    "event_id": "evt_" + "a" * 32,
    "transaction_id": "txn_000000000001",
    "event_type": "payment",
    "occurred_at": "2026-09-01T10:00:00+05:30",
    "amount_paise": 12500,
    "currency": "INR",
    "status": "success",
    "channel": "upi",
    "payer_account_id": "acct_0123456789",
    "payer_vpa": "user.demo@upidemo",
    "merchant_id": "mer_00001",
    "device_id": "dev_00001",
    "geo_city": "Bengaluru",
}


class RecordingProducer:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str | None, bytes, dict[str, str]]] = []
        self.flushes = 0

    def publish(self, topic: str, key: str | None, value: bytes, headers: dict[str, str]) -> None:
        self.messages.append((topic, key, value, headers))

    def flush(self, timeout: float = 10.0) -> None:
        self.flushes += 1


@pytest.fixture(scope="module")
def registry() -> SchemaRegistry:
    return SchemaRegistry.from_packs(PackLoader(PACKS_ROOT).load_all())


def make_publisher(
    registry: SchemaRegistry,
) -> tuple[RecordingProducer, EventPublisher]:
    producer = RecordingProducer()
    publisher = EventPublisher(registry, producer, clock=lambda: FIXED_NOW)
    return producer, publisher


def envelope_document(**overrides: Any) -> dict[str, Any]:
    document = {
        "envelope_version": 1,
        "event_id": PAYLOAD["event_id"],
        "pack": "payments",
        "event_type": "payment",
        "schema_version": "1.0.0",
        "tenant_id": "tenant-a",
        "ingested_at": FIXED_NOW.isoformat(),
        "trace_id": "trace-1",
        "payload": dict(PAYLOAD),
    }
    document.update(overrides)
    return document


def message_for(topic: str, document: dict[str, Any]) -> BrokerMessage:
    return BrokerMessage(
        topic=topic,
        key="key-1",
        value=json.dumps(document).encode("utf-8"),
        headers={},
    )


def make_consumer(
    registry: SchemaRegistry,
    handler: Any,
    producer: RecordingProducer | None = None,
    store: InMemoryProcessedEventStore | None = None,
) -> tuple[EventConsumer, RecordingProducer, InMemoryProcessedEventStore]:
    producer = producer or RecordingProducer()
    store = store or InMemoryProcessedEventStore()
    consumer = EventConsumer(registry, producer, handler, store, clock=lambda: FIXED_NOW)
    return consumer, producer, store


def dead_letter_record(producer: RecordingProducer, index: int = 0) -> dict[str, Any]:
    value = producer.messages[index][2]
    return json.loads(value)


def test_topics_are_versioned_by_major_schema_version(registry: SchemaRegistry) -> None:
    spec = registry.get("payments", "payment")

    assert spec.topic == "sarathi.payments.payment.v1"
    assert spec.dlq_topic == "sarathi.payments.payment.v1.dlq"
    assert registry.for_topic(spec.topic) is spec
    assert set(registry.topics()) == {
        "sarathi.card_fraud.transaction.v1",
        "sarathi.payments.payment.v1",
    }


def test_new_major_version_uses_a_new_topic() -> None:
    registry = SchemaRegistry()

    spec = registry.register("demo", "ping", "2.4.1", {"type": "object"})

    assert spec.topic == "sarathi.demo.ping.v2"


def test_duplicate_event_type_registration_is_rejected() -> None:
    registry = SchemaRegistry()
    registry.register("payments", "payment", "1.0.0", {"type": "object"})

    with pytest.raises(SchemaRegistryError):
        registry.register("payments", "payment", "1.0.0", {"type": "object"})


def test_publisher_writes_a_versioned_envelope(registry: SchemaRegistry) -> None:
    producer, publisher = make_publisher(registry)

    envelope = publisher.publish(
        "payments", "payment", PAYLOAD, tenant_id="tenant-a", trace_id="trace-9"
    )

    assert len(producer.messages) == 1
    topic, key, value, headers = producer.messages[0]
    assert topic == "sarathi.payments.payment.v1"
    assert key == PAYLOAD["event_id"]
    assert headers["schema-version"] == "1.0.0"
    assert headers["trace-id"] == "trace-9"

    body = json.loads(value)
    assert body["event_id"] == PAYLOAD["event_id"]
    assert body["schema_version"] == "1.0.0"
    assert body["tenant_id"] == "tenant-a"
    assert body["payload"] == PAYLOAD
    assert envelope.ingested_at == FIXED_NOW


def test_publisher_rejects_invalid_payload(registry: SchemaRegistry) -> None:
    producer, publisher = make_publisher(registry)
    invalid = dict(PAYLOAD, amount_paise=1)

    with pytest.raises(EventValidationError, match="amount_paise"):
        publisher.publish("payments", "payment", invalid, tenant_id="tenant-a")

    assert producer.messages == []


def test_publisher_rejects_unknown_event_type(registry: SchemaRegistry) -> None:
    _, publisher = make_publisher(registry)

    with pytest.raises(UnknownEventTypeError):
        publisher.publish("payments", "refund", PAYLOAD, tenant_id="tenant-a")


def test_consumer_processes_published_event_once(registry: SchemaRegistry) -> None:
    producer, publisher = make_publisher(registry)
    publisher.publish("payments", "payment", PAYLOAD, tenant_id="tenant-a")
    topic, key, value, headers = producer.messages[0]

    handled: list[EventEnvelope] = []
    consumer, dlq_producer, store = make_consumer(
        registry, lambda envelope: handled.append(envelope)
    )
    message = BrokerMessage(topic=topic, key=key, value=value, headers=headers)

    assert consumer.process(message) is ProcessResult.PROCESSED
    assert consumer.process(message) is ProcessResult.DUPLICATE
    assert len(handled) == 1
    assert handled[0].event_id == PAYLOAD["event_id"]
    assert store.is_processed(PAYLOAD["event_id"])
    assert dlq_producer.messages == []


def test_invalid_json_is_dead_lettered(registry: SchemaRegistry) -> None:
    spec = registry.get("payments", "payment")
    consumer, producer, _ = make_consumer(registry, lambda envelope: None)
    message = BrokerMessage(
        topic=spec.topic, key="key-1", value=b"{not-json", headers={"trace-id": "t1"}
    )

    result = consumer.process(message)

    assert result is ProcessResult.DEAD_LETTERED
    topic, _, _, headers = producer.messages[0]
    assert topic == spec.dlq_topic
    assert headers["dlq-reason"] == "invalid_json"
    record = dead_letter_record(producer)
    assert record["error_reason"] == "invalid_json"
    assert record["raw_value"] == "{not-json"


def test_invalid_envelope_is_dead_lettered(registry: SchemaRegistry) -> None:
    spec = registry.get("payments", "payment")
    consumer, producer, _ = make_consumer(registry, lambda envelope: None)
    document = envelope_document(tenant_id=None)

    result = consumer.process(message_for(spec.topic, document))

    assert result is ProcessResult.DEAD_LETTERED
    record = dead_letter_record(producer)
    assert record["error_reason"] == "invalid_envelope"
    assert "tenant_id" in record["error_detail"]


def test_schema_violation_is_dead_lettered(registry: SchemaRegistry) -> None:
    spec = registry.get("payments", "payment")
    consumer, producer, _ = make_consumer(registry, lambda envelope: None)
    document = envelope_document(payload=dict(PAYLOAD, amount_paise=1))

    result = consumer.process(message_for(spec.topic, document))

    assert result is ProcessResult.DEAD_LETTERED
    record = dead_letter_record(producer)
    assert record["error_reason"] == "schema_validation_failed"
    assert "amount_paise" in record["error_detail"]
    assert record["event_id"] == PAYLOAD["event_id"]


def test_unsupported_major_version_is_dead_lettered(registry: SchemaRegistry) -> None:
    spec = registry.get("payments", "payment")
    consumer, producer, _ = make_consumer(registry, lambda envelope: None)
    document = envelope_document(schema_version="2.0.0")

    result = consumer.process(message_for(spec.topic, document))

    assert result is ProcessResult.DEAD_LETTERED
    assert dead_letter_record(producer)["error_reason"] == "unsupported_schema_version"


def test_topic_mismatch_is_dead_lettered(registry: SchemaRegistry) -> None:
    spec = registry.get("payments", "payment")
    consumer, producer, _ = make_consumer(registry, lambda envelope: None)
    document = envelope_document(pack="logistics")

    result = consumer.process(message_for(spec.topic, document))

    assert result is ProcessResult.DEAD_LETTERED
    assert dead_letter_record(producer)["error_reason"] == "topic_mismatch"


def test_unknown_topic_is_dead_lettered(registry: SchemaRegistry) -> None:
    consumer, producer, _ = make_consumer(registry, lambda envelope: None)

    result = consumer.process(message_for("sarathi.unknown.event.v1", envelope_document()))

    assert result is ProcessResult.DEAD_LETTERED
    assert producer.messages[0][0] == "sarathi.unknown.event.v1.dlq"
    assert dead_letter_record(producer)["error_reason"] == "unknown_topic"


def test_handler_error_is_dead_lettered_and_not_marked(registry: SchemaRegistry) -> None:
    spec = registry.get("payments", "payment")

    def fail(_envelope: EventEnvelope) -> None:
        raise ValueError("processing failed")

    consumer, producer, store = make_consumer(registry, fail)

    result = consumer.process(message_for(spec.topic, envelope_document()))

    assert result is ProcessResult.DEAD_LETTERED
    record = dead_letter_record(producer)
    assert record["error_reason"] == "handler_error"
    assert "ValueError: processing failed" in record["error_detail"]
    assert not store.is_processed(PAYLOAD["event_id"])
