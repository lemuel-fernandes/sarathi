import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from core.decisions import DecisionService, InMemoryCaseRepository
from core.event_bus import EventPublisher, SchemaRegistry
from core.inference import FeatureContribution, FraudScore
from core.pack_loader import PackLoader
from core.stream_processor import ContextEnricher, EnrichmentError, FeatureEngine
from core.worker import DecisionWorker

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
FIXED_NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)

PAYLOAD: dict[str, Any] = {
    "event_id": "evt_" + "a" * 32,
    "transaction_id": "txn_000000000001",
    "event_type": "payment",
    "occurred_at": "2026-09-01T10:00:00+05:30",
    "amount_paise": 600000,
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


class FakeModel:
    def __init__(self, probability: float) -> None:
        self.probability = probability
        self.features: dict[str, object] = {}

    def score(self, features: dict[str, object]) -> FraudScore:
        self.features = features
        return FraudScore(
            probability=self.probability,
            threshold=0.9,
            decision="review" if self.probability >= 0.9 else "clear",
            model_version="fake-model-1",
            contributions=[
                FeatureContribution(feature="amount_paise", value=600000.0, contribution=0.4)
            ],
        )


def write_reference_data(data_dir: Path) -> None:
    pack_dir = data_dir / "packs" / "payments"
    pack_dir.mkdir(parents=True)
    (pack_dir / "devices.jsonl").write_text(
        json.dumps({"device_id": "dev_00001", "is_rooted": True}) + "\n",
        encoding="utf-8",
    )
    (pack_dir / "merchants.jsonl").write_text(
        json.dumps({"merchant_id": "mer_00001", "account_age_days": 1200}) + "\n",
        encoding="utf-8",
    )


class FakeRegistry:
    def __init__(self, probability: float) -> None:
        self.registry = PackLoader(PACKS_ROOT).load_all()
        self.model = FakeModel(probability)

    def get(self, pack: str, model: str) -> FakeModel:
        return self.model

    def packs(self):
        return self.registry


def worker_for(packs, probability: float, data_dir: Path, repository, records):
    registry = FakeRegistry(probability)
    decisions = DecisionService(registry, repository, clock=lambda: FIXED_NOW)
    worker = DecisionWorker(
        FeatureEngine.from_packs(packs, clock=lambda: FIXED_NOW),
        decisions,
        records.append,
        enricher=ContextEnricher.from_packs(packs, data_dir),
        clock=lambda: FIXED_NOW,
    )
    return worker, registry.model


def test_worker_turns_event_into_decision_and_prediction(tmp_path: Path) -> None:
    packs = PackLoader(PACKS_ROOT).load_all()
    registry = SchemaRegistry.from_packs(packs)
    producer = RecordingProducer()
    publisher = EventPublisher(registry, producer)
    envelope = publisher.publish(
        "payments", "payment", PAYLOAD, tenant_id="tenant-a", trace_id="trace-1"
    )
    write_reference_data(tmp_path)

    repository = InMemoryCaseRepository()
    records: list = []
    worker, model = worker_for(packs, 0.99, tmp_path, repository, records)

    record = worker(envelope)

    assert record.event_id == envelope.event_id
    assert record.entity_type == "transaction"
    assert record.entity_id == "txn_000000000001"
    assert record.action == "open_case"
    assert record.band == "high_risk"
    assert record.case_id is not None
    assert model.features["device_is_rooted"] is True
    assert model.features["merchant_account_age_days"] == 1200
    assert repository.get(record.tenant_id, record.case_id) is not None
    assert records == [record]


def test_worker_starts_without_reference_data_and_fails_events_until_seeded(
    tmp_path: Path,
) -> None:
    packs = PackLoader(PACKS_ROOT).load_all()
    registry = SchemaRegistry.from_packs(packs)
    envelope = EventPublisher(registry, RecordingProducer()).publish(
        "payments", "payment", PAYLOAD, tenant_id="tenant-a"
    )
    enricher = ContextEnricher.from_packs(packs, tmp_path)

    with pytest.raises(EnrichmentError, match="run the seed job"):
        enricher.context(envelope)


def test_worker_leaves_low_risk_events_without_a_case(tmp_path: Path) -> None:
    packs = PackLoader(PACKS_ROOT).load_all()
    registry = SchemaRegistry.from_packs(packs)
    producer = RecordingProducer()
    envelope = EventPublisher(registry, producer).publish(
        "payments", "payment", PAYLOAD, tenant_id="tenant-a"
    )
    write_reference_data(tmp_path)
    repository = InMemoryCaseRepository()
    records: list = []
    worker, _model = worker_for(packs, 0.1, tmp_path, repository, records)

    record = worker(envelope)

    assert record.action == "clear"
    assert record.case_id is None
    assert repository.list("tenant-a") == []
