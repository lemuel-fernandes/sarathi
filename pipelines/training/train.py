import argparse
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from core.pack_loader import PackError, PackLoader
from pipelines.training.dataset import (
    LABEL_COLUMN,
    DatasetError,
    build_dataset,
    chronological_split,
    load_labels,
    read_jsonl,
    write_dataset,
)
from pipelines.training.payments import load_payment_context

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data" / "packs" / "payments"
DEFAULT_PACKS_ROOT = REPO_ROOT / "packs"
DEFAULT_DATASET_PATH = REPO_ROOT / "data" / "training" / "payments_fraud.parquet"
DEFAULT_SUMMARY_PATH = REPO_ROOT / "data" / "training" / "payments_fraud_summary.json"
DEFAULT_MODEL_DIR = REPO_ROOT / "data" / "models" / "payments" / "fraud"
DEFAULT_TRACKING_URI = (REPO_ROOT / "mlruns").as_uri()


@dataclass(frozen=True)
class TrainedModel:
    model: lgb.Booster
    threshold: float
    validation_metrics: dict[str, float]
    test_metrics: dict[str, float]
    baseline_metrics: dict[str, float]
    feature_importance: dict[str, float]


def precision_at_fraction(y_true: np.ndarray, scores: np.ndarray, fraction: float = 0.01) -> float:
    count = max(1, int(len(y_true) * fraction))
    order = np.argsort(-scores, kind="stable")[:count]
    return float(np.mean(y_true[order]))


def classification_metrics(
    y_true: np.ndarray | pd.Series,
    scores: np.ndarray,
    threshold: float = 0.5,
) -> dict[str, float]:
    labels = np.asarray(y_true, dtype=int)
    predicted = (scores >= threshold).astype(int)
    metrics = {
        "rows": float(len(labels)),
        "positive_rate": float(labels.mean()),
        "average_precision": (
            float(average_precision_score(labels, scores)) if labels.any() else 0.0
        ),
        "precision": float(precision_score(labels, predicted, zero_division=0)),
        "recall": float(recall_score(labels, predicted, zero_division=0)),
        "f1": float(f1_score(labels, predicted, zero_division=0)),
        "precision_at_1_percent": precision_at_fraction(labels, scores, 0.01),
    }
    if len(np.unique(labels)) > 1:
        metrics["roc_auc"] = float(roc_auc_score(labels, scores))
    return metrics


def baseline_scores(frame: pd.DataFrame) -> np.ndarray:
    amount = frame["amount_paise"].to_numpy()
    hour = frame["hour_of_day"].to_numpy()
    return ((amount >= 200_000) | ((hour <= 4) & (amount >= 500_000))).astype(float)


def best_f1_threshold(y_true: np.ndarray, scores: np.ndarray) -> float:
    if not np.any(y_true):
        return 0.5
    candidates = np.linspace(0.05, 0.95, 19)
    best = max(
        candidates,
        key=lambda value: f1_score(y_true, (scores >= value).astype(int), zero_division=0),
    )
    return float(best)


def train_fraud_model(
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
        "num_leaves": 15,
        "min_data_in_leaf": 20,
        "feature_fraction": 0.9,
        "bagging_fraction": 0.9,
        "bagging_freq": 1,
        "lambda_l2": 1.0,
        "is_unbalance": True,
        "seed": seed,
        "deterministic": True,
        "force_row_wise": True,
        "num_threads": 1,
        "verbosity": -1,
    }
    train_data = lgb.Dataset(train[feature_columns], label=train[LABEL_COLUMN])
    validation_data = lgb.Dataset(validation[feature_columns], label=validation[LABEL_COLUMN])
    callbacks = []
    if validation[LABEL_COLUMN].sum() > 0:
        callbacks.append(lgb.early_stopping(30, verbose=False))

    model = lgb.train(
        params,
        train_data,
        num_boost_round=300,
        valid_sets=[validation_data],
        callbacks=callbacks,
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


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_training(
    data_dir: Path = DEFAULT_DATA_DIR,
    packs_root: Path = DEFAULT_PACKS_ROOT,
    pack_name: str = "payments",
    event_type: str = "payment",
    dataset_path: Path = DEFAULT_DATASET_PATH,
    summary_path: Path = DEFAULT_SUMMARY_PATH,
    model_dir: Path = DEFAULT_MODEL_DIR,
    tracking_uri: str = DEFAULT_TRACKING_URI,
    experiment: str = "payments-fraud",
    seed: int = 42,
    train_fraction: float = 0.7,
    validation_fraction: float = 0.15,
) -> dict[str, Any]:
    events_path = data_dir / "events.jsonl"
    labels_path = data_dir / "labels.jsonl"
    pack = PackLoader(packs_root).load(packs_root / pack_name)
    events = read_jsonl(events_path)
    labels = load_labels(labels_path)
    context = load_payment_context(data_dir, events)

    dataset = build_dataset(pack, events, labels, event_type=event_type, context=context)
    split = chronological_split(dataset, train_fraction, validation_fraction)
    trained = train_fraud_model(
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
        "events_sha256": file_sha256(events_path),
        "labels_sha256": file_sha256(labels_path),
        "rows": len(dataset),
        "features": dataset.feature_columns,
        "train_rows": len(split.train),
        "validation_rows": len(split.validation),
        "test_rows": len(split.test),
        "seed": seed,
        "decision_threshold": trained.threshold,
        "validation_metrics": trained.validation_metrics,
        "test_metrics": trained.test_metrics,
        "baseline_test_metrics": trained.baseline_metrics,
        "feature_importance": trained.feature_importance,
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
    parser = argparse.ArgumentParser(description="Train the payments fraud model.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--packs-root", type=Path, default=DEFAULT_PACKS_ROOT)
    parser.add_argument("--pack", default="payments")
    parser.add_argument("--event-type", default="payment")
    parser.add_argument("--dataset-out", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--summary-out", type=Path, default=DEFAULT_SUMMARY_PATH)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument(
        "--tracking-uri",
        default=os.environ.get("MLFLOW_TRACKING_URI", DEFAULT_TRACKING_URI),
    )
    parser.add_argument("--experiment", default="payments-fraud")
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
    except (DatasetError, PackError, FileNotFoundError) as exc:
        print(f"training failed: {exc}", file=sys.stderr)
        return 1

    test_metrics = summary["test_metrics"]
    baseline = summary["baseline_test_metrics"]
    print(
        f"rows {summary['rows']} "
        f"(train {summary['train_rows']}, validation {summary['validation_rows']}, "
        f"test {summary['test_rows']})"
    )
    print(
        f"test average_precision {test_metrics['average_precision']:.4f} "
        f"(baseline {baseline['average_precision']:.4f})"
    )
    print(
        f"test precision {test_metrics['precision']:.4f} "
        f"recall {test_metrics['recall']:.4f} "
        f"at threshold {summary['decision_threshold']:.2f}"
    )
    print(f"mlflow run {summary.get('mlflow_run_id', 'not recorded')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
