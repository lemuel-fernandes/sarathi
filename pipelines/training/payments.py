from pathlib import Path
from typing import Any

from pipelines.training.dataset import DatasetError, read_jsonl


def load_payment_context(data_dir: Path, events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    devices = {record["device_id"]: record for record in read_jsonl(data_dir / "devices.jsonl")}
    merchants = {
        record["merchant_id"]: record for record in read_jsonl(data_dir / "merchants.jsonl")
    }

    context: dict[str, dict[str, Any]] = {}
    for event in events:
        event_id = event["event_id"]
        device = devices.get(event.get("device_id"))
        merchant = merchants.get(event.get("merchant_id"))
        if device is None:
            raise DatasetError(f"event '{event_id}' has an unknown device_id")
        if merchant is None:
            raise DatasetError(f"event '{event_id}' has an unknown merchant_id")
        context[event_id] = {
            "device_is_rooted": bool(device["is_rooted"]),
            "merchant_account_age_days": int(merchant["account_age_days"]),
        }
    return context
