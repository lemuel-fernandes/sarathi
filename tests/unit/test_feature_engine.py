import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from core.event_bus import EventEnvelope
from core.pack_loader import PackLoader
from core.stream_processor import (
    FeatureComputationError,
    FeatureConfigError,
    FeatureEngine,
    FeatureProcessor,
    load_feature_set,
    parse_window,
)
from core.stream_processor.config import load_pack_feature_sets

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
FIXED_NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


def payment_payload(
    suffix: str = "1",
    occurred_at: str = "2026-09-01T10:00:00+05:30",
    amount: int = 10000,
    status: str = "success",
    device: str = "dev_00001",
    payer: str = "acct_0123456789",
) -> dict[str, Any]:
    return {
        "event_id": "evt_" + f"{suffix:0>32}",
        "transaction_id": "txn_000000000001",
        "event_type": "payment",
        "occurred_at": occurred_at,
        "amount_paise": amount,
        "currency": "INR",
        "status": status,
        "channel": "upi",
        "payer_account_id": payer,
        "payer_vpa": "user.demo@upidemo",
        "merchant_id": "mer_00001",
        "device_id": device,
        "geo_city": "Bengaluru",
    }


def envelope(payload: dict[str, Any], tenant_id: str = "tenant-a") -> EventEnvelope:
    return EventEnvelope(
        event_id=payload["event_id"],
        pack="payments",
        event_type="payment",
        schema_version="1.0.0",
        tenant_id=tenant_id,
        ingested_at=FIXED_NOW,
        trace_id="trace-1",
        payload=payload,
    )


@pytest.fixture
def engine() -> FeatureEngine:
    registry = PackLoader(PACKS_ROOT).load_all()
    return FeatureEngine.from_packs(registry, clock=lambda: FIXED_NOW)


def test_payments_feature_set_loads() -> None:
    pack = PackLoader(PACKS_ROOT).load(PACKS_ROOT / "payments")

    feature_sets = load_pack_feature_sets(pack)

    assert len(feature_sets) == 1
    assert feature_sets[0].config.entity == "transaction"
    assert feature_sets[0].config.event_type == "payment"
    assert len(feature_sets[0].config.features) == 7


def test_single_event_computes_all_features(engine: FeatureEngine) -> None:
    vector = engine.compute(envelope(payment_payload()))

    assert vector.entity == "transaction"
    assert vector.tenant_id == "tenant-a"
    assert vector.event_time == datetime.fromisoformat("2026-09-01T10:00:00+05:30")
    assert vector.computed_at == FIXED_NOW
    assert vector.values == {
        "amount_paise": 10000,
        "hour_of_day": 10,
        "txn_count_1h": 1,
        "txn_count_24h": 1,
        "amount_sum_24h": 10000,
        "failed_txn_count_24h": 0,
        "distinct_devices_24h": 1,
    }


def test_windows_include_current_event_and_apply_filters(engine: FeatureEngine) -> None:
    engine.compute(
        envelope(payment_payload("a", occurred_at="2026-09-01T10:00:00+05:30", amount=10000))
    )
    vector = engine.compute(
        envelope(
            payment_payload(
                "b",
                occurred_at="2026-09-01T10:30:00+05:30",
                amount=20000,
                status="failed",
                device="dev_00002",
            )
        )
    )

    assert vector.values["txn_count_1h"] == 2
    assert vector.values["txn_count_24h"] == 2
    assert vector.values["amount_sum_24h"] == 30000
    assert vector.values["failed_txn_count_24h"] == 1
    assert vector.values["distinct_devices_24h"] == 2


def test_events_expire_from_windows(engine: FeatureEngine) -> None:
    engine.compute(
        envelope(payment_payload("a", occurred_at="2026-09-01T10:00:00+05:30", amount=10000))
    )
    engine.compute(
        envelope(payment_payload("b", occurred_at="2026-09-01T10:30:00+05:30", amount=20000))
    )

    vector = engine.compute(
        envelope(
            payment_payload(
                "c", occurred_at="2026-09-02T11:00:00+05:30", amount=5000, device="dev_00003"
            )
        )
    )

    assert vector.values["txn_count_1h"] == 1
    assert vector.values["txn_count_24h"] == 1
    assert vector.values["amount_sum_24h"] == 5000
    assert vector.values["distinct_devices_24h"] == 1


def test_window_state_is_isolated_by_tenant(engine: FeatureEngine) -> None:
    engine.compute(
        envelope(payment_payload("a", occurred_at="2026-09-01T10:00:00+05:30", amount=10000))
    )

    vector = engine.compute(
        envelope(
            payment_payload("b", occurred_at="2026-09-01T10:05:00+05:30", amount=7000),
            tenant_id="tenant-b",
        )
    )

    assert vector.values["txn_count_1h"] == 1
    assert vector.values["amount_sum_24h"] == 7000


def test_late_event_does_not_count_future_events(engine: FeatureEngine) -> None:
    engine.compute(
        envelope(payment_payload("a", occurred_at="2026-09-01T10:00:00+05:30", amount=1000))
    )
    engine.compute(
        envelope(payment_payload("b", occurred_at="2026-09-01T12:00:00+05:30", amount=2000))
    )
    vector = engine.compute(
        envelope(payment_payload("c", occurred_at="2026-09-01T11:00:00+05:30", amount=3000))
    )

    assert vector.values["txn_count_24h"] == 2
    assert vector.values["amount_sum_24h"] == 4000


def test_processor_emits_feature_vectors(engine: FeatureEngine) -> None:
    received = []
    processor = FeatureProcessor(engine, received.append)

    processor(envelope(payment_payload()))

    assert len(received) == 1
    assert received[0].values["amount_paise"] == 10000


def test_missing_group_field_is_reported(engine: FeatureEngine) -> None:
    payload = payment_payload()
    del payload["payer_account_id"]

    with pytest.raises(FeatureComputationError, match="payer_account_id"):
        engine.compute(envelope(payload))


def test_unknown_event_type_is_reported(engine: FeatureEngine) -> None:
    payload = payment_payload()
    item = envelope(payload)
    unknown = item.model_copy(update={"event_type": "refund"})

    with pytest.raises(FeatureComputationError, match="no feature set"):
        engine.compute(unknown)


def test_state_limit_is_enforced() -> None:
    registry = PackLoader(PACKS_ROOT).load_all()
    engine = FeatureEngine.from_packs(registry, max_entries_per_key=1)
    engine.compute(envelope(payment_payload("a")))

    with pytest.raises(FeatureComputationError, match="exceeded 1 entries"):
        engine.compute(envelope(payment_payload("b", occurred_at="2026-09-01T10:05:00+05:30")))


def test_parse_window_accepts_supported_units() -> None:
    assert parse_window("30s") == timedelta(seconds=30)
    assert parse_window("15m") == timedelta(minutes=15)
    assert parse_window("1h") == timedelta(hours=1)
    assert parse_window("7d") == timedelta(days=7)

    for invalid in ["0h", "1w", "-1h", "1h30m"]:
        with pytest.raises(ValueError):
            parse_window(invalid)


def test_invalid_feature_config_is_reported(tmp_path: Path) -> None:
    config = {
        "api_version": "1",
        "entity": "transaction",
        "event_type": "payment",
        "features": [
            {
                "name": "bad_window",
                "kind": "window_count",
                "window": "1w",
                "group_by": "payer_account_id",
            }
        ],
    }
    path = tmp_path / "features.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")

    with pytest.raises(FeatureConfigError, match="window must use"):
        load_feature_set(path)


def test_duplicate_feature_names_are_rejected(tmp_path: Path) -> None:
    config = {
        "api_version": "1",
        "entity": "transaction",
        "event_type": "payment",
        "features": [
            {"name": "amount", "kind": "passthrough", "source": "amount_paise"},
            {"name": "amount", "kind": "passthrough", "source": "amount_paise"},
        ],
    }
    path = tmp_path / "features.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")

    with pytest.raises(FeatureConfigError, match="duplicate feature names"):
        load_feature_set(path)


def test_undeclared_event_type_is_rejected(tmp_path: Path) -> None:
    pack_dir = tmp_path / "payments"
    shutil.copytree(PACKS_ROOT / "payments", pack_dir)
    feature_file = pack_dir / "features" / "transaction_features.yaml"
    config = yaml.safe_load(feature_file.read_text(encoding="utf-8"))
    config["event_type"] = "refund"
    feature_file.write_text(yaml.safe_dump(config), encoding="utf-8")
    pack = PackLoader(tmp_path).load(pack_dir)

    with pytest.raises(FeatureConfigError, match="not declared"):
        FeatureEngine.from_packs([pack])
