import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from core.pack_loader import PackLoader
from pipelines.training.dataset import (
    DatasetError,
    build_dataset,
    chronological_split,
)
from pipelines.training.payments import load_payment_context
from pipelines.training.train import (
    baseline_scores,
    best_f1_threshold,
    classification_metrics,
    precision_at_fraction,
    train_fraud_model,
)

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"


def payment(
    suffix: str,
    occurred_at: str,
    amount: int,
    status: str = "success",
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
        "payer_account_id": "acct_0123456789",
        "payer_vpa": "user.demo@upidemo",
        "merchant_id": "mer_00001",
        "device_id": "dev_00001",
        "geo_city": "Bengaluru",
    }


@pytest.fixture(scope="module")
def pack():
    return PackLoader(PACKS_ROOT).load(PACKS_ROOT / "payments")


def test_dataset_replays_events_in_time_order(pack) -> None:
    events = [
        payment("c", "2026-09-01T11:00:00+05:30", 300),
        payment("a", "2026-09-01T10:00:00+05:30", 100),
        payment("b", "2026-09-01T10:30:00+05:30", 200),
    ]
    labels = {event["event_id"]: event["amount_paise"] > 200 for event in events}

    dataset = build_dataset(pack, events, labels)

    frame = dataset.frame
    assert frame["event_id"].tolist() == ["evt_" + f"{suffix:0>32}" for suffix in ["a", "b", "c"]]
    assert frame["amount_sum_24h"].tolist() == [100, 300, 600]
    assert frame["txn_count_1h"].tolist() == [1, 2, 3]
    assert frame["is_fraud"].tolist() == [0, 0, 1]
    assert dataset.feature_columns[0] == "amount_paise"


def test_dataset_includes_entity_context(pack) -> None:
    events = [
        payment("a", "2026-09-01T10:00:00+05:30", 100),
        payment("b", "2026-09-01T10:05:00+05:30", 200),
    ]
    labels = {event["event_id"]: False for event in events}
    context = {
        event["event_id"]: {"device_is_rooted": True, "merchant_account_age_days": 90}
        for event in events
    }

    dataset = build_dataset(pack, events, labels, context=context)

    assert dataset.feature_columns[-2:] == ["device_is_rooted", "merchant_account_age_days"]
    assert dataset.frame["device_is_rooted"].tolist() == [True, True]
    assert dataset.frame["merchant_account_age_days"].tolist() == [90, 90]


def test_dataset_requires_context_for_every_event(pack) -> None:
    events = [
        payment("a", "2026-09-01T10:00:00+05:30", 100),
        payment("b", "2026-09-01T10:05:00+05:30", 200),
    ]
    labels = {event["event_id"]: False for event in events}
    context = {events[0]["event_id"]: {"device_is_rooted": False}}

    with pytest.raises(DatasetError, match="has no entity context"):
        build_dataset(pack, events, labels, context=context)


def test_payment_context_joins_entities(tmp_path: Path) -> None:
    (tmp_path / "devices.jsonl").write_text(
        json.dumps({"device_id": "dev_1", "is_rooted": True}) + "\n", encoding="utf-8"
    )
    (tmp_path / "merchants.jsonl").write_text(
        json.dumps({"merchant_id": "mer_1", "account_age_days": 400}) + "\n",
        encoding="utf-8",
    )
    events = [
        {
            "event_id": "evt_1",
            "device_id": "dev_1",
            "merchant_id": "mer_1",
        }
    ]

    context = load_payment_context(tmp_path, events)

    assert context == {"evt_1": {"device_is_rooted": True, "merchant_account_age_days": 400}}


def test_dataset_is_deterministic(pack) -> None:
    events = [
        payment("a", "2026-09-01T10:00:00+05:30", 100),
        payment("b", "2026-09-01T10:05:00+05:30", 200),
    ]
    labels = {event["event_id"]: False for event in events}

    first = build_dataset(pack, events, labels)
    second = build_dataset(pack, events, labels)

    assert first.frame.equals(second.frame)


def test_dataset_requires_labels(pack) -> None:
    event = payment("a", "2026-09-01T10:00:00+05:30", 100)

    with pytest.raises(DatasetError, match="has no label"):
        build_dataset(pack, [event], {})


def test_chronological_split_keeps_order(pack) -> None:
    events = [
        payment(str(index), f"2026-09-01T{10 + index // 60:02d}:{index % 60:02d}:00+05:30", 100)
        for index in range(10)
    ]
    labels = {event["event_id"]: False for event in events}
    dataset = build_dataset(pack, events, labels)

    split = chronological_split(dataset, 0.7, 0.15)

    assert len(split.train) == 7
    assert len(split.validation) == 1
    assert len(split.test) == 2
    assert split.train["occurred_at"].tolist() == dataset.frame["occurred_at"].iloc[:7].tolist()
    assert split.test["occurred_at"].tolist() == dataset.frame["occurred_at"].iloc[8:].tolist()


def test_classification_metrics_handles_perfect_scores() -> None:
    metrics = classification_metrics(np.array([0, 1, 1]), np.array([0.1, 0.9, 0.8]))

    assert metrics["average_precision"] == 1.0
    assert metrics["precision"] == 1.0
    assert metrics["recall"] == 1.0
    assert metrics["f1"] == 1.0
    assert metrics["roc_auc"] == 1.0
    assert metrics["precision_at_1_percent"] == 1.0


def test_precision_at_fraction_uses_top_scores() -> None:
    labels = np.array([0, 1, 0, 1])
    scores = np.array([0.1, 0.9, 0.2, 0.8])

    assert precision_at_fraction(labels, scores, 0.5) == 1.0


def test_threshold_and_baseline_helpers() -> None:
    labels = np.array([0, 1, 1, 0])
    assert 0.05 <= best_f1_threshold(labels, np.array([0.1, 0.7, 0.8, 0.2])) <= 0.95

    frame = pd.DataFrame(
        {
            "amount_paise": [100, 300_000, 600_000],
            "hour_of_day": [12, 12, 2],
        }
    )
    assert baseline_scores(frame).tolist() == [0.0, 1.0, 1.0]


def test_fraud_model_beats_noise_on_learnable_signal() -> None:
    rng = np.random.default_rng(7)
    rows = 600
    amount = rng.integers(100, 1_000_000, rows)
    hour = rng.integers(0, 24, rows)
    labels = (amount > 500_000).astype(int)
    frame = pd.DataFrame({"amount_paise": amount, "hour_of_day": hour, "is_fraud": labels})
    train = frame.iloc[:420].reset_index(drop=True)
    validation = frame.iloc[420:510].reset_index(drop=True)
    test = frame.iloc[510:].reset_index(drop=True)

    trained = train_fraud_model(train, validation, test, ["amount_paise", "hour_of_day"], seed=7)

    assert trained.test_metrics["average_precision"] > 0.7
    assert 0.0 < trained.threshold < 1.0
    assert set(trained.feature_importance) == {"amount_paise", "hour_of_day"}
    assert trained.test_metrics["average_precision"] > trained.baseline_metrics["average_precision"]
