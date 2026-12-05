"""Run a local end-to-end decision walkthrough against a seeded dataset."""

import json
import sys
import time
from pathlib import Path

from clients import SarathiAPIError, SarathiClient

DATA_DIR = Path("data/packs/payments")
HEALTH_DEADLINE_SECONDS = 30
TENANT = "demo-tenant"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def wait_for_api(client: SarathiClient) -> dict:
    deadline = time.monotonic() + HEALTH_DEADLINE_SECONDS
    while time.monotonic() < deadline:
        try:
            return client.health()
        except (SarathiAPIError, OSError):
            time.sleep(1)
    raise RuntimeError("API did not become healthy")


def seeded_case() -> tuple[dict, dict, dict]:
    events = read_jsonl(DATA_DIR / "events.jsonl")
    devices = {item["device_id"]: item for item in read_jsonl(DATA_DIR / "devices.jsonl")}
    merchants = {item["merchant_id"]: item for item in read_jsonl(DATA_DIR / "merchants.jsonl")}
    chosen = next(
        (
            event
            for event in events
            if devices.get(event["device_id"], {}).get("is_rooted")
            and event["amount_paise"] >= 5_000_000
        ),
        events[0],
    )
    return chosen, devices[chosen["device_id"]], merchants[chosen["merchant_id"]]


def features_for(event: dict, device: dict, merchant: dict) -> dict:
    return {
        "amount_paise": event["amount_paise"],
        "hour_of_day": int(event["occurred_at"][11:13]),
        "txn_count_1h": 1,
        "txn_count_24h": 1,
        "amount_sum_24h": event["amount_paise"],
        "failed_txn_count_24h": 0,
        "distinct_devices_24h": 1,
        "device_is_rooted": int(bool(device["is_rooted"])),
        "merchant_account_age_days": merchant["account_age_days"],
    }


def main() -> int:
    if not (DATA_DIR / "events.jsonl").is_file():
        print("No seeded data found. Run 'make seed' first.", file=sys.stderr)
        return 1

    event, device, merchant = seeded_case()
    features = features_for(event, device, merchant)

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
            model = client.model("payments", "fraud")
        except SarathiAPIError as exc:
            print(f"Model unavailable: {exc}. Run 'make train'.", file=sys.stderr)
            return 1

        print(
            f"Model: {model['model']['model_version']} "
            f"with {len(model['model']['feature_names'])} features "
            f"at threshold {model['model']['threshold']:.2f}"
        )

        decision = client.decide(
            tenant=TENANT,
            pack="payments",
            entity_id=event["transaction_id"],
            event_id=event["event_id"],
            features=features,
        )
        print(
            f"Decision: {decision['action']} "
            f"(band {decision['band']}, probability {decision['probability']:.4f})"
        )

        case = decision["case"]
        if case is None:
            print("No case opened for this event.")
            return 0

        print(f"Case: {case['id']} priority {case['priority']} status {case['status']}")
        for reason in case["reasons"]:
            print(f"  reason {reason['feature']} contribution {reason['contribution']:.3f}")

        investigation = client.investigate(TENANT, case["id"])
        result = investigation["case"]["investigation"]
        print(f"Investigation: {result['recommendation']}")
        print(f"  {result['rationale']}")
        for citation in result["citations"]:
            print(f"  citation {citation['document_id']} / {citation['section']}")

        if investigation["approval"]:
            approval = investigation["approval"]
            print(f"Approval pending: {approval['id']} for {approval['action']}")
            print(
                "  A reviewer must decide it with "
                f"'sarathi approve --tenant {TENANT} --approval-id {approval['id']} "
                "--actor reviewer@example.com'."
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
