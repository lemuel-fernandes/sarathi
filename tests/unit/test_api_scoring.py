import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pytest
from fastapi.testclient import TestClient

from core.api.app import create_app
from core.config import Settings
from core.inference import ModelMetadata

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
FEATURES = ["amount_paise", "hour_of_day"]


def write_model_artifact(model_dir: Path) -> None:
    samples = np.array(
        [
            [1000, 12],
            [5000, 14],
            [9000, 18],
            [20000, 11],
            [800000, 2],
            [950000, 3],
            [700000, 1],
            [850000, 4],
        ],
        dtype=float,
    )
    labels = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    booster = lgb.train(
        {
            "objective": "binary",
            "verbosity": -1,
            "num_threads": 1,
            "seed": 3,
            "min_data_in_leaf": 1,
        },
        lgb.Dataset(samples, label=labels),
        num_boost_round=10,
    )
    model_dir.mkdir(parents=True)
    booster.save_model(str(model_dir / "model.txt"))
    metadata = ModelMetadata(
        model_version="test-run",
        created_at="2026-12-05T10:00:00+00:00",
        pack="payments",
        event_type="payment",
        feature_names=FEATURES,
        threshold=0.5,
        mlflow_run_id="test-run",
        test_metrics={"average_precision": 1.0},
    )
    (model_dir / "metadata.json").write_text(
        json.dumps(metadata.model_dump(), indent=2), encoding="utf-8"
    )


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    model_dir = tmp_path / "models"
    write_model_artifact(model_dir / "payments" / "fraud")
    app = create_app(Settings(packs_root=PACKS_ROOT, model_dir=model_dir))
    return TestClient(app)


def test_packs_endpoint_lists_payments(client: TestClient) -> None:
    response = client.get("/v1/packs", headers={"X-Request-ID": "req-packs"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-packs"
    packs = response.json()["packs"]
    assert [pack["name"] for pack in packs] == ["card_fraud", "payments"]
    assert packs[0]["event_types"] == ["transaction"]
    assert packs[1]["event_types"] == ["payment"]


def test_score_endpoint_returns_reasons(client: TestClient) -> None:
    response = client.post(
        "/v1/score",
        json={"pack": "payments", "features": {"amount_paise": 900000, "hour_of_day": 2}},
        headers={"X-Request-ID": "req-score"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"] == "req-score"
    assert body["model_version"] == "test-run"
    assert 0.0 <= body["probability"] <= 1.0
    assert body["decision"] == ("review" if body["probability"] >= 0.5 else "clear")
    assert isinstance(body["contributions"], list)


def test_score_rejects_missing_features(client: TestClient) -> None:
    response = client.post(
        "/v1/score",
        json={"pack": "payments", "features": {"amount_paise": 1000}},
    )

    assert response.status_code == 400
    assert "missing hour_of_day" in response.json()["detail"]


def test_score_rejects_unknown_pack_and_model(client: TestClient) -> None:
    unknown_pack = client.post(
        "/v1/score",
        json={"pack": "missing", "features": {"amount_paise": 1, "hour_of_day": 1}},
    )
    assert unknown_pack.status_code == 404

    missing_model = client.post(
        "/v1/score",
        json={
            "pack": "payments",
            "model": "anomaly",
            "features": {"amount_paise": 1, "hour_of_day": 1},
        },
    )
    assert missing_model.status_code == 503


def test_model_endpoint_returns_metadata(client: TestClient) -> None:
    response = client.get("/v1/models/payments/fraud")

    assert response.status_code == 200
    body = response.json()
    assert body["pack"] == "payments"
    assert body["model"]["feature_names"] == FEATURES
    assert body["model"]["threshold"] == 0.5
