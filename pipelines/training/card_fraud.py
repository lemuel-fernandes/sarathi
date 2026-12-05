import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

from core.pack_loader import PackError, PackLoader
from core.stream_processor import FeatureEngine
from pipelines.training.dataset import (
    LABEL_COLUMN,
    DatasetError,
    build_dataset,
    chronological_split,
    load_labels,
    read_jsonl,
    write_dataset,
)
from pipelines.training.train import (
    TrainedModel,
    best_f1_threshold,
    classification_metrics,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data" / "packs" / "card_fraud"
DEFAULT_PACKS_ROOT = REPO_ROOT / "packs"
DEFAULT_DATASET_PATH = REPO_ROOT / "data" / "training" / "card_fraud.parquet"
DEFAULT_SUMMARY_PATH = REPO_ROOT / "data" / "training" / "card_fraud_summary.json"
DEFAULT_MODEL_DIR = REPO_ROOT / "data" / "models" / "card_fraud" / "fraud"
DEFAULT_TRACKING_URI = (REPO_ROOT / "mlruns").as_uri()
BASELINE_AMOUNT_EUR = 1000.0


def baseline_scores(frame: pd.DataFrame) -> np.ndarray:
    return (frame["amount_eur"].to_numpy() >= BASELINE_AMOUNT_EUR).astype(float)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def score_quantiles(scores: np.ndarray) -> dict[str, float]:
    quantiles = np.quantile(scores, [0.5, 0.9, 0.95, 0.99, 0.999])
    return {
        "p50": float(quantiles[0]),
        "p90": float(quantiles[1]),
        "p95": float(quantiles[2]),
        "p99": float(quantiles[3]),
        "p999": float(quantiles[4]),
    }


def train_card_fraud_model(
    train: pd.DataFrame,
    validation: pd.DataFrame,
    test: pd.DataFrame,
    feature_columns: list[str],
    seed: int = 42,
) -> TrainedModel:
    if train[LABEL_COLUMN].sum() == 0:
        raise DatasetError("training split contains no positive labels")

    params: dict[str, Any] = {
        "objective": "binary",
        "metric": "average_precision",
        "learning_rate": 0.05,
        "num_leaves": 31,
        "min_data_in_leaf": 40,
        "feature_fraction": 0.9,
        "bagging_fraction": 0.9,
        "bagging_freq": 1,
        "lambda_l2": 1.0,
        "is_unbalance": True,
        "seed": seed,
        "deterministic": True,
        "force_row_wise": True,
        "num_threads": 4,
        "verbosity": -1,
    }
    train_data = lgb.Dataset(train[feature_columns], label=train[LABEL_COLUMN])
    validation_data = lgb.Dataset(validation[feature_columns], label=validation[LABEL_COLUMN])
    model = lgb.train(
        params,
        train_data,
        num_boost_round=500,
        valid_sets=[validation_data],
        callbacks=[lgb.early_stopping(40, verbose=False)],
    )
    iteration = model.best_iteration or model.current_iteration()
    validation_scores = model.predict(validation[feature_columns], num_iteration=iteration)
    threshold = best_f1_threshold(validation[LABEL_COLUMN].to_numpy(), validation_scores)
    test_scores = model.predict(test[feature_columns], num_iteration=iteration)
    importance = model.feature_importance(importance_type="gain")

    return TrainedModel(
        model=model,
        threshold=threshold,
        validation_metrics=classification_metrics(
            validation[LABEL_COLUMN].to_numpy(), validation_scores, threshold
        ),
        test_metrics=classification_metrics(test[LABEL_COLUMN].to_numpy(), test_scores, threshold),
        baseline_metrics=classification_metrics(
            test[LABEL_COLUMN].to_numpy(), baseline_scores(test), threshold
        ),
        feature_importance={
            name: float(value) for name, value in zip(feature_columns, importance, strict=True)
        },
    )


def run_training(
    data_dir: Path = DEFAULT_DATA_DIR,
    packs_root: Path = DEFAULT_PACKS_ROOT,
    pack_name: str = "card_fraud",
    event_type: str = "transaction",
    dataset_path: Path = DEFAULT_DATASET_PATH,
    summary_path: Path = DEFAULT_SUMMARY_PATH,
    model_dir: Path = DEFAULT_MODEL_DIR,
    tracking_uri: str = DEFAULT_TRACKING_URI,
    experiment: str = "card-fraud",
    seed: int = 42,
    train_fraction: float = 0.7,
    validation_fraction: float = 0.15,
) -> dict[str, Any]:
    events_path = data_dir / "events.jsonl"
    labels_path = data_dir / "labels.jsonl"
    pack = PackLoader(packs_root).load(packs_root / pack_name)
    events = read_jsonl(events_path)
    labels = load_labels(labels_path)

    engine = FeatureEngine.from_packs([pack], max_entries_per_key=500_000)
    dataset = build_dataset(pack, events, labels, event_type=event_type, engine=engine)
    split = chronological_split(dataset, train_fraction, validation_fraction)
    trained = train_card_fraud_model(
        split.train, split.validation, split.test, dataset.feature_columns, seed
    )
    write_dataset(dataset, dataset_path)
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / "model.txt"
    trained.model.save_model(str(model_path))

    summary: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(),
        "pack": pack_name,
        "event_type": event_type,
        "dataset_path": str(dataset_path),
        "dataset_sha256": file_sha256(dataset_path),
        "model_path": str(model_path),
        "events_path": str(events_path),
        "events_sha256": file_sha256(events_path),
        "labels_path": str(labels_path),
        "labels_sha256": file_sha256(labels_path),
        "rows": len(dataset),
        "fraud_rows": int(dataset.frame[LABEL_COLUMN].sum()),
        "features": dataset.feature_columns,
        "train_rows": len(split.train),
        "validation_rows": len(split.validation),
        "test_rows": len(split.test),
        "seed": seed,
        "decision_threshold": trained.threshold,
        "baseline_amount_eur": BASELINE_AMOUNT_EUR,
        "validation_metrics": trained.validation_metrics,
        "test_metrics": trained.test_metrics,
        "baseline_test_metrics": trained.baseline_metrics,
        "feature_importance": trained.feature_importance,
        "test_score_quantiles": score_quantiles(
            trained.model.predict(split.test[dataset.feature_columns])
        ),
    }

    import mlflow
    import mlflow.lightgbm

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=f"{pack_name}-fraud-seed{seed}") as run:
        mlflow.log_params(
            {
                "pack": pack_name,
                "event_type": event_type,
                "seed": seed,
                "rows": len(dataset),
                "fraud_rows": summary["fraud_rows"],
                "train_rows": len(split.train),
                "validation_rows": len(split.validation),
                "test_rows": len(split.test),
                "features": ",".join(dataset.feature_columns),
                "events_sha256": summary["events_sha256"],
                "labels_sha256": summary["labels_sha256"],
                "decision_threshold": trained.threshold,
            }
        )
        mlflow.log_metrics(
            {
                **{
                    f"validation_{name}": value
                    for name, value in trained.validation_metrics.items()
                },
                **{f"test_{name}": value for name, value in trained.test_metrics.items()},
                **{
                    f"baseline_test_{name}": value
                    for name, value in trained.baseline_metrics.items()
                },
            }
        )
        mlflow.log_artifact(str(dataset_path), artifact_path="dataset")
        mlflow.log_dict(
            {
                "feature_importance": trained.feature_importance,
                "threshold": trained.threshold,
                "features": dataset.feature_columns,
                "test_score_quantiles": summary["test_score_quantiles"],
            },
            "model_metadata.json",
        )
        mlflow.lightgbm.log_model(trained.model, artifact_path="model")
        summary["mlflow_run_id"] = run.info.run_id
        summary["model_version"] = run.info.run_id
        metadata = {
            "model_version": run.info.run_id,
            "created_at": summary["created_at"],
            "pack": pack_name,
            "event_type": event_type,
            "feature_names": dataset.feature_columns,
            "threshold": trained.threshold,
            "mlflow_run_id": run.info.run_id,
            "test_metrics": trained.test_metrics,
        }
        metadata_path = model_dir / "metadata.json"
        metadata_path.write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        mlflow.log_artifact(str(model_path), artifact_path="portable_model")
        mlflow.log_artifact(str(metadata_path), artifact_path="portable_model")
        mlflow.log_dict(summary, "training_summary.json")

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train the card fraud model on real data.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--packs-root", type=Path, default=DEFAULT_PACKS_ROOT)
    parser.add_argument("--pack", default="card_fraud")
    parser.add_argument("--event-type", default="transaction")
    parser.add_argument("--dataset-out", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--summary-out", type=Path, default=DEFAULT_SUMMARY_PATH)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument(
        "--tracking-uri",
        default=os.environ.get("MLFLOW_TRACKING_URI", DEFAULT_TRACKING_URI),
    )
    parser.add_argument("--experiment", default="card-fraud")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train-fraction", type=float, default=0.7)
    parser.add_argument("--validation-fraction", type=float, default=0.15)
    args = parser.parse_args(argv)

    try:
        summary = run_training(
            data_dir=args.data_dir,
            packs_root=args.packs_root,
            pack_name=args.pack,
            event_type=args.event_type,
            dataset_path=args.dataset_out,
            summary_path=args.summary_out,
            model_dir=args.model_dir,
            tracking_uri=args.tracking_uri,
            experiment=args.experiment,
            seed=args.seed,
            train_fraction=args.train_fraction,
            validation_fraction=args.validation_fraction,
        )
    except (PackError, DatasetError, OSError) as exc:
        print(f"Training failed: {exc}", file=sys.stderr)
        return 1

    test = summary["test_metrics"]
    baseline = summary["baseline_test_metrics"]
    print(
        f"Rows {summary['rows']} ({summary['fraud_rows']} fraud), "
        f"threshold {summary['decision_threshold']:.2f}."
    )
    print(
        f"Test PR-AUC {test['average_precision']:.4f} vs baseline "
        f"{baseline['average_precision']:.4f}; ROC-AUC {test.get('roc_auc', 0.0):.4f}; "
        f"precision {test['precision']:.4f}, recall {test['recall']:.4f}."
    )
    print(f"Run {summary['mlflow_run_id']} recorded in {args.tracking_uri}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
