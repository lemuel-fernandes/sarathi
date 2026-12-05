import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ToolDataError(Exception):
    pass


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ToolDataError(f"{path}: {exc}") from exc
    records = []
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ToolDataError(f"{path}:{line_number}: {exc}") from exc
        if not isinstance(record, dict):
            raise ToolDataError(f"{path}:{line_number}: expected an object")
        records.append(record)
    return records


@dataclass(frozen=True)
class PackData:
    events: dict[str, dict[str, Any]]
    by_merchant: dict[str, list[dict[str, Any]]]
    by_device: dict[str, list[dict[str, Any]]]
    merchants: dict[str, dict[str, Any]]
    devices: dict[str, dict[str, Any]]


class PackDataStore:
    def __init__(self, data_root: Path) -> None:
        self._root = data_root / "packs"
        self._packs: dict[str, PackData] = {}
        self._frozen: set[tuple[str, str]] = set()

    def _load(self, pack: str) -> PackData:
        if pack in self._packs:
            return self._packs[pack]
        directory = self._root / pack
        events = {record["event_id"]: record for record in read_jsonl(directory / "events.jsonl")}
        by_transaction = {
            record["transaction_id"]: record
            for record in events.values()
            if "transaction_id" in record
        }
        by_merchant: dict[str, list[dict[str, Any]]] = {}
        by_device: dict[str, list[dict[str, Any]]] = {}
        for record in events.values():
            by_merchant.setdefault(record.get("merchant_id", ""), []).append(record)
            by_device.setdefault(record.get("device_id", ""), []).append(record)
        merchants = {
            record["merchant_id"]: record for record in read_jsonl(directory / "merchants.jsonl")
        }
        devices = {
            record["device_id"]: record for record in read_jsonl(directory / "devices.jsonl")
        }
        data = PackData(
            events=by_transaction,
            by_merchant=by_merchant,
            by_device=by_device,
            merchants=merchants,
            devices=devices,
        )
        self._packs[pack] = data
        return data

    def get_transaction(self, pack: str, transaction_id: str) -> dict[str, Any]:
        data = self._load(pack)
        transaction = data.events.get(transaction_id)
        if transaction is None:
            raise ToolDataError(f"transaction '{transaction_id}' not found")
        return transaction

    def list_merchant_transactions(
        self, pack: str, merchant_id: str, limit: int = 10
    ) -> dict[str, Any]:
        data = self._load(pack)
        merchant = data.merchants.get(merchant_id)
        if merchant is None:
            raise ToolDataError(f"merchant '{merchant_id}' not found")
        events = sorted(
            data.by_merchant.get(merchant_id, []),
            key=lambda record: record.get("occurred_at", ""),
            reverse=True,
        )[:limit]
        return {"merchant": merchant, "transactions": events}

    def list_device_events(self, pack: str, device_id: str, limit: int = 10) -> dict[str, Any]:
        data = self._load(pack)
        device = data.devices.get(device_id)
        if device is None:
            raise ToolDataError(f"device '{device_id}' not found")
        events = sorted(
            data.by_device.get(device_id, []),
            key=lambda record: record.get("occurred_at", ""),
            reverse=True,
        )[:limit]
        return {"device": device, "transactions": events}

    def freeze_device(self, pack: str, device_id: str) -> dict[str, Any]:
        data = self._load(pack)
        if device_id not in data.devices:
            raise ToolDataError(f"device '{device_id}' not found")
        self._frozen.add((pack, device_id))
        return {"device_id": device_id, "frozen": True}
