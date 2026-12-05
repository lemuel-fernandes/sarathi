import json
from pathlib import Path
from typing import Any

import packs.card_fraud.generator as generator
from core.event_bus import EventEnvelope, EventPublisher, SchemaRegistry
from core.pack_loader import PackLoader
from core.stream_processor import FeatureEngine

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"


class RecordingProducer:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str | None, bytes, dict[str, str]]] = []

    def publish(self, topic: str, key: str | None, value: bytes, headers: dict[str, str]) -> None:
        self.messages.append((topic, key, value, headers))

    def flush(self, timeout: float = 10.0) -> None:
        pass


def transaction(
    event_id: str,
    occurred_at: str,
    amount: float,
    transaction_id: str = "txn_000000000001",
) -> dict[str, Any]:
    event = {
        "event_id": event_id,
        "transaction_id": transaction_id,
        "event_type": "transaction",
        "occurred_at": occurred_at,
        "amount_eur": amount,
        "currency": "EUR",
    }
    for index in range(1, 29):
        event[f"v{index}"] = float(index) / 100
    return event


def write_csv(path: Path) -> None:
    header = "Time," + ",".join(f"V{i}" for i in range(1, 29)) + ",Amount,Class"
    first = "0," + ",".join("0.1" for _ in range(28)) + ",10.5,0"
    second = "3600," + ",".join("-0.2" for _ in range(28)) + ",999.9,1"
    path.write_text("\n".join([header, first, second]) + "\n", encoding="utf-8")


def test_generator_converts_public_dataset_rows(tmp_path: Path) -> None:
    csv_path = tmp_path / "creditcard.csv"
    write_csv(csv_path)

    summary = generator.convert(csv_path, tmp_path)

    assert summary["rows"] == 2
    assert summary["fraud_rows"] == 1
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    labels = [json.loads(line) for line in (tmp_path / "labels.jsonl").read_text().splitlines()]
    assert events[0]["transaction_id"] == "txn_000000000001"
    assert events[0]["amount_eur"] == 10.5
    assert events[1]["occurred_at"] == "2013-09-01T01:00:00+00:00"
    assert events[1]["v1"] == -0.2
    assert labels == [
        {"event_id": events[0]["event_id"], "is_fraud": False},
        {"event_id": events[1]["event_id"], "is_fraud": True},
    ]
    assert (tmp_path / "merchants.jsonl").read_text() == ""


def test_card_fraud_events_are_published_and_windowed() -> None:
    packs = PackLoader(PACKS_ROOT).load_all()
    registry = SchemaRegistry.from_packs(packs)
    producer = RecordingProducer()
    publisher = EventPublisher(registry, producer)
    engine = FeatureEngine.from_packs(packs)

    publisher.publish(
        "card_fraud",
        "transaction",
        transaction("evt_" + "1" * 32, "2013-09-01T10:00:00+00:00", 100.0),
        tenant_id="tenant-a",
    )
    publisher.publish(
        "card_fraud",
        "transaction",
        transaction("evt_" + "2" * 32, "2013-09-01T10:30:00+00:00", 50.0, "txn_000000000002"),
        tenant_id="tenant-a",
    )

    topic, _, value, _ = producer.messages[0]
    assert registry.for_topic(topic) is not None
    envelope = EventEnvelope.model_validate(json.loads(value))
    vector = engine.compute(envelope)

    assert topic == "sarathi.card_fraud.transaction.v1"
    assert vector.values["amount_eur"] == 100.0
    assert vector.values["txn_count_1h"] == 1
    assert vector.values["txn_count_24h"] == 1
    assert vector.values["v28"] == 0.28
    assert engine.entity_identity(envelope) == ("transaction", "txn_000000000001")
