# Fraud model training

The payments fraud model is trained from pack-generated events and labels. The
pipeline replays events in event-time order through the same feature engine used
by the stream processor, joins device and merchant context, trains a LightGBM
classifier, and records the run in MLflow.

## Dataset

```sh
python -m core.pack_loader.seed payments --rows 50000 --seed 42
make train
```

The dataset builder sorts events by `occurred_at`, computes each feature vector
at that point in the stream, and only then attaches the label. Window features
therefore cannot see future events. Labels, event ids, and timestamps are not
model inputs.

Device rootedness and merchant account age are joined from the pack's entity
files. These attributes are treated as stable context; the synthetic data does
not model their history.

The current run uses 50,000 events with 508 fraud labels. The chronological
split is 35,000 training, 7,500 validation, and 7,500 test rows. The dataset is
written to `data/training/payments_fraud.parquet`, a machine-readable summary is
written to `data/training/payments_fraud_summary.json`, and the portable model
artifact is written to `data/models/payments/fraud/`.

## Model and evaluation

LightGBM is trained with early stopping on validation average precision. The
decision threshold is selected on validation F1 and then held fixed for the test
split. Metrics include average precision, ROC AUC, precision, recall, F1, and
precision within the top 1% of scores. A fixed rule baseline of high amount or
late-night high amount is evaluated on the same test rows.

Measured test results for seed 42 and the 50,000-row dataset:

| Metric | Model | Rule baseline |
| --- | --- | --- |
| Average precision | 0.1089 | 0.0118 |
| ROC AUC | 0.5646 | 0.5394 |
| Precision | 0.7778 | 0.0265 |
| Recall | 0.0959 | 0.1233 |
| F1 | 0.1707 | 0.0437 |
| Precision at top 1% | 0.0933 | 0.0267 |

The selected threshold is 0.90. The model ranks fraud about nine times better
than the baseline by average precision, but most labels are random noise by
construction: 0.8% of events are labeled fraud regardless of features, while the
feature-dependent rules are rarer. ROC AUC near 0.56 reflects that limit. The
high threshold trades recall for precision, which fits a review queue where
analysts have limited capacity. These numbers describe the pipeline and are not
a production performance claim.

## MLflow

Runs are stored under `mlruns/` by default. Each run records parameters, split
metrics, the parquet dataset, feature importance, a training summary, and the
LightGBM model under the `model` artifact path.

```sh
mlflow ui --backend-store-uri ./mlruns
```

Set `MLFLOW_TRACKING_URI` or pass `--tracking-uri` to use another store. The
latest measured run is `4fb0295d84514ccc859a78899bf12bec`.

## Reproducibility

- The generator is seeded and deterministic.
- Event replay is sorted by event-time and event id.
- LightGBM runs single-threaded with deterministic settings.
- The summary records SHA-256 hashes of the event and label files.
- The split is chronological, not random.

## Limitations

- Entity attributes are joined from static snapshots, not historical records.
- The logged model has no input signature yet.
- There is no calibration, drift check, or model registry promotion policy yet.
- The test split is small for the fraud rate, so metrics move between seeds.
