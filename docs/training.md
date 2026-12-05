# Fraud model training

The card fraud model is trained from the public ULB dataset. The pipeline replays
real transactions in event-time order through the same feature engine used by the
stream processor, trains a LightGBM classifier, and records the run in MLflow.

## Dataset

```sh
make data
make train
```

`make data` downloads the public CSV, verifies its MD5, and converts 284,807
transactions into `data/packs/card_fraud/events.jsonl` and `labels.jsonl`. The
dataset is real and anonymized: `Time` is seconds since the first transaction,
`Amount` is in euros, `Class` is the fraud label, and V1 to V28 are PCA
components. No feature values are synthesized.

The dataset builder sorts events by `occurred_at`, computes each feature vector
at that point in the stream, and only then attaches the label. Window features
therefore cannot see future events. Event ids, entity ids, timestamps, and the
label are not model inputs.

The current run uses 284,807 transactions with 492 fraud labels. The
chronological split is 199,364 training, 42,721 validation, and 42,722 test rows.
The test period contains 52 fraud cases. The parquet dataset is written to
`data/training/card_fraud.parquet`, a summary to
`data/training/card_fraud_summary.json`, and the portable artifact to
`data/models/card_fraud/fraud/`.

Use `DATA_DIR=<path>` with `make data` and `make train` to write artifacts to
another drive.

## Features

| Feature | Meaning |
| --- | --- |
| `amount_eur` | Real transaction amount |
| `txn_count_1h`, `amount_sum_1h` | Portfolio count and value in the last hour |
| `txn_count_24h`, `amount_sum_24h` | Portfolio count and value in the last day |
| `v1` to `v28` | Published PCA components |

The public dataset has no card identifier, so windows are portfolio-level. This
is a property of the data, not a simplified stand-in.

## Model and evaluation

LightGBM is trained with early stopping on validation average precision, 500
maximum rounds, and four threads. The decision threshold is selected on
validation F1 and then held fixed for the test split. Metrics include average
precision, ROC AUC, precision, recall, F1, and precision within the top 1% of
scores. The baseline flags transactions of EUR 1,000 or more on the same rows.

Measured test results for seed 42:

| Metric | Model | Amount rule |
| --- | --- | --- |
| Average precision | 0.3111 | 0.0014 |
| ROC AUC | 0.8304 | 0.5152 |
| Precision at 0.95 | 0.0957 | 0.0057 |
| Recall at 0.95 | 0.8077 | 0.0385 |
| F1 at 0.95 | 0.1711 | 0.0100 |
| Precision at top 1% | 0.0984 | 0.0047 |

The selected threshold is 0.95. At that threshold the model raises 439 alerts on
42,722 transactions, catches 42 of 52 fraud cases, and produces 397 false
positives. Validation scores are higher (PR-AUC 0.4393, ROC-AUC 0.9419); the
held-out period is the honest estimate.

Precision near 10% is normal for fraud at a 0.17% base rate. The threshold favors
recall because the validation F1 optimum sits there. A production deployment
should choose the threshold from alert capacity and the measured cost of false
positives, then monitor precision and volume by day.

## MLflow

Runs are stored under `mlruns/` by default. Each run records parameters, split
metrics, the parquet dataset, feature importance, a training summary, score
quantiles, and the LightGBM model under the `model` artifact path.

```sh
mlflow ui --backend-store-uri ./mlruns
```

Set `MLFLOW_TRACKING_URI` or pass `--tracking-uri` to use another store. The
latest measured run is `3932329a20f344e4b36e27f697f89fa8`.

## Reproducibility

- The download is checksum-verified and conversion is deterministic.
- Event replay is sorted by event-time and event id.
- LightGBM uses a fixed seed and deterministic settings.
- The summary records SHA-256 hashes of the event and label files.
- The split is chronological, not random.
- The portable artifact includes the exact feature order and threshold.

## Payments fixture

`packs/payments` still ships a seeded synthetic generator for offline tests and
for the approval and device-freeze workflow. Its model is trained with a separate
pipeline:

```sh
make seed
python -m pipelines.training.train
```

Its documented metrics describe a synthetic fixture and are not presented as
real-world performance.

## Limitations

- The card dataset has no entity identifiers, so per-card history and entity
  joins cannot be evaluated.
- PCA features limit business interpretation.
- The test split has 52 positives, so metric confidence intervals are wide.
- The logged model has no input signature yet.
- There is no calibration, drift check, or model registry promotion policy yet.
