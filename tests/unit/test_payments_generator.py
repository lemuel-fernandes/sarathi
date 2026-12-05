import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from core.pack_loader.seed import main as seed_main

PACK = Path(__file__).resolve().parents[2] / "packs" / "payments"
PACKS_ROOT = PACK.parent
SCHEMAS = PACK / "schemas"
IST = timezone(timedelta(hours=5, minutes=30))


def run_generator(out_dir: Path, rows: int = 40, seed: int = 11) -> Path:
    subprocess.run(
        [
            sys.executable,
            str(PACK / "generator.py"),
            "--out",
            str(out_dir),
            "--rows",
            str(rows),
            "--seed",
            str(seed),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return out_dir


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def validator_for(schema_name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMAS / schema_name).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return run_generator(tmp_path_factory.mktemp("payments") / "out")


def test_generator_writes_expected_counts(generated: Path) -> None:
    events = load_jsonl(generated / "events.jsonl")
    merchants = load_jsonl(generated / "merchants.jsonl")
    devices = load_jsonl(generated / "devices.jsonl")
    labels = load_jsonl(generated / "labels.jsonl")
    manifest = json.loads((generated / "manifest.json").read_text(encoding="utf-8"))

    assert len(events) == 40
    assert len(labels) == 40
    assert len(merchants) == 20
    assert len(devices) == 20
    assert manifest["rows"] == 40
    assert manifest["seed"] == 11


def test_generated_records_match_pack_schemas(generated: Path) -> None:
    event_validator = validator_for("payment_event.schema.json")
    merchant_validator = validator_for("merchant.schema.json")
    device_validator = validator_for("device.schema.json")

    for event in load_jsonl(generated / "events.jsonl"):
        assert list(event_validator.iter_errors(event)) == []
    for merchant in load_jsonl(generated / "merchants.jsonl"):
        assert list(merchant_validator.iter_errors(merchant)) == []
    for device in load_jsonl(generated / "devices.jsonl"):
        assert list(device_validator.iter_errors(device)) == []


def test_same_seed_produces_identical_files(tmp_path: Path) -> None:
    first = run_generator(tmp_path / "first", rows=30, seed=5)
    second = run_generator(tmp_path / "second", rows=30, seed=5)

    for name in ["events.jsonl", "labels.jsonl", "merchants.jsonl", "devices.jsonl"]:
        assert (first / name).read_bytes() == (second / name).read_bytes()
    assert (first / "manifest.json").read_bytes() == (second / "manifest.json").read_bytes()


def test_fraud_labels_follow_documented_rules(generated: Path) -> None:
    events = load_jsonl(generated / "events.jsonl")
    labels = {row["event_id"]: row["is_fraud"] for row in load_jsonl(generated / "labels.jsonl")}
    devices = {row["device_id"]: row for row in load_jsonl(generated / "devices.jsonl")}

    for event in events:
        hour = datetime.fromisoformat(event["occurred_at"]).astimezone(IST).hour
        rooted_high_amount = (
            devices[event["device_id"]]["is_rooted"] and event["amount_paise"] >= 200_000
        )
        night_high_amount = hour <= 4 and event["amount_paise"] >= 500_000
        if rooted_high_amount or night_high_amount:
            assert labels[event["event_id"]] is True


def test_seed_command_writes_pack_data(tmp_path: Path) -> None:
    exit_code = seed_main(
        [
            "--packs-root",
            str(PACKS_ROOT),
            "--data-root",
            str(tmp_path),
            "--rows",
            "15",
            "--seed",
            "3",
            "payments",
        ]
    )

    assert exit_code == 0
    assert (tmp_path / "payments" / "events.jsonl").is_file()
    assert (tmp_path / "payments" / "manifest.json").is_file()
