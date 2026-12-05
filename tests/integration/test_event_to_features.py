from pathlib import Path
from typing import Any

from core.event_bus import (
    BrokerMessage,
    EventConsumer,
    EventPublisher,
    InMemoryProcessedEventStore,
    ProcessResult,
    SchemaRegistry,
)
from core.pack_loader import PackLoader
from core.stream_processor import FeatureEngine, FeatureProcessor

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"

PAYLOAD: dict[str, Any] = {
    "event_id": "evt_" + "b" * 32,
    "transaction_id": "txn_000000000002",
    "event_type": "payment",
    "occurred_at": "2026-09-01T10:00:00+05:30",
    "amount_paise": 45000,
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

    def publish(self, topic: str, key: str | None, value: bytes, headers: dict[str, str]) -> None:
        self.messages.append((topic, key, value, headers))

    def flush(self, timeout: float = 10.0) -> None:
        pass


def test_event_is_consumed_and_scored_with_pack_features() -> None:
    packs = PackLoader(PACKS_ROOT).load_all()
    registry = SchemaRegistry.from_packs(packs)
    producer = RecordingProducer()
    publisher = EventPublisher(registry, producer)

    vectors = []
    engine = FeatureEngine.from_packs(packs)
    consumer = EventConsumer(
        registry,
        producer,
        FeatureProcessor(engine, vectors.append),
        InMemoryProcessedEventStore(),
    )

    publisher.publish("payments", "payment", PAYLOAD, tenant_id="tenant-a")
    topic, key, value, headers = producer.messages[0]
    message = BrokerMessage(topic=topic, key=key, value=value, headers=headers)

    assert consumer.process(message) is ProcessResult.PROCESSED
    assert consumer.process(message) is ProcessResult.DUPLICATE

    assert len(vectors) == 1
    values = vectors[0].values
    assert values["amount_paise"] == 45000
    assert values["txn_count_1h"] == 1
    assert values["amount_sum_24h"] == 45000
    assert values["failed_txn_count_24h"] == 0
