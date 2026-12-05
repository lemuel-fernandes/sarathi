import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import lightgbm as lgb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

EXPLAIN_LIMIT = 5


class ModelArtifactError(Exception):
    pass


class InferenceError(Exception):
    pass


class ModelMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_version: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    pack: str = Field(min_length=1)
    event_type: str = Field(min_length=1)
    feature_names: list[str] = Field(min_length=1)
    threshold: float = Field(ge=0.0, le=1.0)
    mlflow_run_id: str = Field(min_length=1)
    test_metrics: dict[str, float] = Field(default_factory=dict)


class FeatureContribution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: str
    value: float
    contribution: float


class FraudScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    probability: float
    threshold: float
    decision: Literal["review", "clear"]
    model_version: str
    contributions: list[FeatureContribution]


class FraudModel:
    def __init__(
        self,
        booster: lgb.Booster,
        metadata: ModelMetadata,
        explain_limit: int = EXPLAIN_LIMIT,
    ) -> None:
        if booster.num_feature() != len(metadata.feature_names):
            raise ModelArtifactError("model feature count does not match metadata feature_names")
        self._booster = booster
        self.metadata = metadata
        self._explain_limit = explain_limit

    @classmethod
    def load(cls, model_dir: Path) -> "FraudModel":
        metadata_path = model_dir / "metadata.json"
        model_path = model_dir / "model.txt"
        if not metadata_path.is_file():
            raise ModelArtifactError(f"{metadata_path}: metadata file not found")
        if not model_path.is_file():
            raise ModelArtifactError(f"{model_path}: model file not found")

        try:
            metadata = ModelMetadata.model_validate_json(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            raise ModelArtifactError(f"{metadata_path}: {exc}") from exc

        try:
            booster = lgb.Booster(model_file=str(model_path))
        except (OSError, lgb.basic.LightGBMError) as exc:
            raise ModelArtifactError(f"{model_path}: {exc}") from exc
        return cls(booster, metadata)

    def score(self, features: Mapping[str, Any]) -> FraudScore:
        missing = [name for name in self.metadata.feature_names if name not in features]
        extra = [name for name in features if name not in self.metadata.feature_names]
        if missing or extra:
            parts = []
            if missing:
                parts.append("missing " + ", ".join(sorted(missing)))
            if extra:
                parts.append("unexpected " + ", ".join(sorted(extra)))
            raise InferenceError("; ".join(parts))

        row = []
        for name in self.metadata.feature_names:
            value = features[name]
            if isinstance(value, bool):
                row.append(float(value))
            elif isinstance(value, int | float):
                row.append(float(value))
            else:
                raise InferenceError(f"feature '{name}' must be numeric")

        probability = float(self._booster.predict([row])[0])
        raw_contributions = self._booster.predict([row], pred_contrib=True)[0]
        contributions = [
            FeatureContribution(
                feature=name,
                value=row[index],
                contribution=float(raw_contributions[index]),
            )
            for index, name in enumerate(self.metadata.feature_names)
        ]
        positive = sorted(
            (item for item in contributions if item.contribution > 0),
            key=lambda item: item.contribution,
            reverse=True,
        )[: self._explain_limit]

        return FraudScore(
            probability=probability,
            threshold=self.metadata.threshold,
            decision="review" if probability >= self.metadata.threshold else "clear",
            model_version=self.metadata.model_version,
            contributions=positive,
        )
