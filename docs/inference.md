# Inference

The inference package loads a portable model artifact and scores feature
vectors. It does not compute features; the caller supplies the exact features
the model was trained on. This keeps scoring independent of event transport and
lets the API and batch jobs share one model implementation.

## Artifact layout

Training writes two files:

```
data/models/payments/fraud/
  model.txt        LightGBM booster
  metadata.json    model version, feature order, threshold, metrics
```

```json
{
  "model_version": "<mlflow run id>",
  "created_at": "2026-12-05T08:29:08+00:00",
  "pack": "payments",
  "event_type": "payment",
  "feature_names": ["amount_paise", "hour_of_day", "..."],
  "threshold": 0.9,
  "mlflow_run_id": "<mlflow run id>",
  "test_metrics": {"average_precision": 0.1089}
}
```

The MLflow run keeps the same files under `portable_model/`, plus the native
LightGBM model flavor under `model/`.

## Usage

```python
from pathlib import Path

from core.inference import FraudModel

model = FraudModel.load(Path("data/models/payments/fraud"))
score = model.score({
    "amount_paise": 900000,
    "hour_of_day": 2,
    "txn_count_1h": 3,
    "txn_count_24h": 8,
    "amount_sum_24h": 4500000,
    "failed_txn_count_24h": 1,
    "distinct_devices_24h": 2,
    "device_is_rooted": 1,
    "merchant_account_age_days": 420,
})

print(score.probability, score.decision, score.model_version)
```

`score.decision` is `review` when the probability reaches the stored threshold
and `clear` otherwise. The threshold is selected during training on validation
F1.

## Validation and reasons

- The feature mapping must contain every trained feature and no extras.
- Feature values must be numeric or boolean.
- A metadata or model mismatch raises `ModelArtifactError`.
- Contributions are LightGBM SHAP values in log-odds space, sorted by positive
  impact and capped at five. They explain the model's direction, not a causal
  claim and not a probability difference.

## Limits

- Probabilities are the model's raw output; calibration is not applied yet.
- The feature vector must be assembled by the caller. Online feature lookup and
  point-in-time entity context belong to the scoring API.
- The artifact currently covers the payments fraud model only.
