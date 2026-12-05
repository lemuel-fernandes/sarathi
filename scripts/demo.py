"""Run a local walkthrough on a held-out transaction from the real dataset."""

import json
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

from clients import SarathiAPIError, SarathiClient
from core.config import get_settings

PACK = "card_fraud"
TENANT = "demo-tenant"
HEALTH_DEADLINE_SECONDS = 30
META_COLUMNS = {"event_id", "entity_id", "occurred_at", "is_fraud"}


def wait_for_api(client: SarathiClient) -> dict[str, Any]:
    deadline = time.monotonic() + HEALTH_DEADLINE_SECONDS
    while time.monotonic() < deadline:
        try:
            return client.health()
        except (SarathiAPIError, OSError):
            time.sleep(1)
    raise RuntimeError("API did not become healthy")


def dataset_provenance(data_dir: Path) -> dict[str, Any]:
    manifest = data_dir / "packs" / PACK / "manifest.json"
    if not manifest.is_file():
        return {}
    return json.loads(manifest.read_text(encoding="utf-8"))


def choose_flagged_transaction(client: SarathiClient, frame: pd.DataFrame, columns: list[str]):
    test = frame.iloc[int(len(frame) * 0.85) :]
    positives = test[test["is_fraud"] == 1]
    if positives.empty:
        raise RuntimeError("the held-out period has no fraud examples")

    for _, row in positives.head(25).iterrows():
        features = {name: float(row[name]) for name in columns}
        score = client.score(PACK, features)
        if score["decision"] == "review":
            return row, features, score
    raise RuntimeError("no held-out fraud example scored above the model threshold")


def main() -> int:
    settings = get_settings()
    dataset = settings.data_dir / "training" / "card_fraud.parquet"
    if not dataset.is_file():
        print(f"{dataset} not found. Run 'make data' and 'make train' first.", file=sys.stderr)
        return 1

    frame = pd.read_parquet(dataset)
    provenance = dataset_provenance(settings.data_dir)

    with SarathiClient() as client:
        try:
            health = wait_for_api(client)
        except RuntimeError as exc:
            print(f"{exc}. Start the stack with 'make up'.", file=sys.stderr)
            return 1

        print(f"Sarathi API: {health['status']} (version {health['version']})")
        for name, component in health["components"].items():
            print(f"  {name:<9} {component['status']:<4} {component['latency_ms']:.1f} ms")

        try:
            info = client.model(PACK, "fraud")
        except SarathiAPIError as exc:
            print(f"Model unavailable: {exc}. Run 'make train'.", file=sys.stderr)
            return 1

        metadata = info["model"]
        metrics = metadata["test_metrics"]
        print(
            f"Model: {metadata['model_version']} with {len(metadata['feature_names'])} features "
            f"at threshold {metadata['threshold']:.2f}"
        )
        print(
            f"Held-out quality: PR-AUC {metrics['average_precision']:.4f}, "
            f"ROC-AUC {metrics.get('roc_auc', 0):.4f}, "
            f"recall {metrics.get('recall', 0):.3f}"
        )
        if provenance:
            print(f"Source: {provenance['source_page']} ({provenance['rows']} transactions)")

        try:
            row, features, score = choose_flagged_transaction(
                client, frame, metadata["feature_names"]
            )
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 1

        print(
            f"Transaction: {row['entity_id']} at {row['occurred_at']} "
            f"for EUR {row['amount_eur']:.2f}"
        )
        print(
            f"Score: {score['probability']:.6f} ({score['decision']}) "
            f"against threshold {score['threshold']:.2f}"
        )
        for contribution in score["contributions"][:3]:
            print(
                f"  reason {contribution['feature']} "
                f"contribution {contribution['contribution']:.4f}"
            )

        decision = client.decide(
            TENANT,
            PACK,
            entity_id=str(row["entity_id"]),
            event_id=str(row["event_id"]),
            features=features,
        )
        print(
            f"Decision: {decision['action']} "
            f"(band {decision['band']}, probability {decision['probability']:.4f})"
        )

        case = decision["case"]
        if case is None:
            print("No case opened for this transaction.")
            return 0

        print(f"Case: {case['id']} priority {case['priority']} status {case['status']}")
        investigation = client.investigate(TENANT, case["id"])
        result = investigation["case"]["investigation"]
        print(f"Investigation: {result['recommendation']}")
        print(f"  {result['rationale']}")
        for citation in result["citations"]:
            print(f"  citation {citation['document_id']} / {citation['section']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
