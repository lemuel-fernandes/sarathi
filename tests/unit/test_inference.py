import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from core.inference import (
    FraudModel,
    InferenceError,
    ModelArtifactError,
    ModelMetadata,
)
from pipelines.training.train import train_fraud_model


def build_model_dir(tmp_path: Path) -> Path:
    rng = np.random.default_rng(11)
    rows = 500
    amount = rng.integers(100, 1_000_000, rows)
    hour = rng.integers(0, 24, rows)
    frame = pd.DataFrame(
        {
            "amount_paise": amount,
            "hour_of_day": hour,
            "is_fraud": (amount > 600_000).astype(int),
        }
    )
    trained = train_fraud_model(
        frame.iloc[:350].reset_index(drop=True),
        frame.iloc[350:425].reset_index(drop=True),
        frame.iloc[425:].reset_index(drop=True),
        ["amount_paise", "hour_of_day"],
        seed=11,
    )

    model_dir = tmp_path / "fraud"
    model_dir.mkdir()
    trained.model.save_model(str(model_dir / "model.txt"))
    metadata = ModelMetadata(
        model_version="run-123",
        created_at="2026-12-05T10:00:00+00:00",
        pack="payments",
        event_type="payment",
        feature_names=["amount_paise", "hour_of_day"],
        threshold=trained.threshold,
        mlflow_run_id="run-123",
        test_metrics={"average_precision": 0.9},
    )
    (model_dir / "metadata.json").write_text(metadata.model_dump_json(indent=2), encoding="utf-8")
    return model_dir


@pytest.fixture
def model(tmp_path: Path) -> FraudModel:
    return FraudModel.load(build_model_dir(tmp_path))


def test_model_loads_metadata_and_scores(model: FraudModel) -> None:
    score = model.score({"amount_paise": 900_000, "hour_of_day": 2})

    assert 0.0 <= score.probability <= 1.0
    assert score.model_version == "run-123"
    assert score.threshold == model.metadata.threshold
    assert score.decision == ("review" if score.probability >= score.threshold else "clear")
    assert len(score.contributions) <= 5
    assert all(item.contribution > 0 for item in score.contributions)


def test_scoring_is_deterministic(model: FraudModel) -> None:
    features = {"amount_paise": 120_000, "hour_of_day": 14}

    assert model.score(features).probability == model.score(features).probability


def test_missing_and_extra_features_are_rejected(model: FraudModel) -> None:
    with pytest.raises(InferenceError, match="missing hour_of_day"):
        model.score({"amount_paise": 1000})
    with pytest.raises(InferenceError, match="unexpected merchant_id"):
        model.score({"amount_paise": 1000, "hour_of_day": 10, "merchant_id": "mer_1"})


def test_non_numeric_features_are_rejected(model: FraudModel) -> None:
    with pytest.raises(InferenceError, match="must be numeric"):
        model.score({"amount_paise": "1000", "hour_of_day": 10})


def test_missing_artifacts_are_reported(tmp_path: Path) -> None:
    with pytest.raises(ModelArtifactError, match="metadata file not found"):
        FraudModel.load(tmp_path)


def test_invalid_metadata_is_reported(tmp_path: Path) -> None:
    model_dir = build_model_dir(tmp_path)
    metadata = json.loads((model_dir / "metadata.json").read_text(encoding="utf-8"))
    metadata["threshold"] = 1.5
    (model_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")

    with pytest.raises(ModelArtifactError):
        FraudModel.load(model_dir)


def test_feature_count_mismatch_is_reported(tmp_path: Path) -> None:
    model_dir = build_model_dir(tmp_path)
    metadata = json.loads((model_dir / "metadata.json").read_text(encoding="utf-8"))
    metadata["feature_names"] = ["amount_paise"]
    (model_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")

    with pytest.raises(ModelArtifactError, match="feature count"):
        FraudModel.load(model_dir)
