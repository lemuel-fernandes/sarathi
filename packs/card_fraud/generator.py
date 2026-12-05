"""Fetch and convert the public ULB credit-card fraud dataset.

The dataset contains real, anonymized transactions made by European cardholders
in September 2013. It is published by the Machine Learning Group at ULB and
distributed for research. See the pack README for the citation.
"""

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SOURCE_URL = "https://zenodo.org/records/7395559/files/creditcard.csv?download=1"
SOURCE_MD5 = "e90efcb83d69faf99fcab8b0255024de"
SOURCE_PAGE = "https://doi.org/10.5281/zenodo.7395559"
CITATION = (
    "Andrea Dal Pozzolo, Olivier Caelen, Reid A. Johnson, Gianluca Bontempi. "
    "Calibrating Probability with Undersampling for Unbalanced Classification. "
    "IEEE CIDM, 2015."
)
TIME_ORIGIN = datetime(2013, 9, 1, tzinfo=UTC)
PCA_COLUMNS = [f"V{index}" for index in range(1, 29)]


class FetchError(Exception):
    pass


def md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(destination: Path) -> None:
    if destination.is_file() and md5(destination) == SOURCE_MD5:
        print(f"Using existing {destination} (checksum verified).")
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(".csv.part")
    print(f"Downloading {SOURCE_URL} to {destination}.")
    with urllib.request.urlopen(SOURCE_URL, timeout=120) as response:
        with partial.open("wb") as handle:
            while chunk := response.read(1024 * 1024):
                handle.write(chunk)

    actual = md5(partial)
    if actual != SOURCE_MD5:
        partial.unlink(missing_ok=True)
        raise FetchError(f"checksum mismatch: expected {SOURCE_MD5}, got {actual}")
    partial.replace(destination)


def convert(csv_path: Path, out_dir: Path) -> dict[str, Any]:
    import pandas as pd

    frame = pd.read_csv(csv_path)
    required = {"Time", "Amount", "Class", *PCA_COLUMNS}
    missing = required - set(frame.columns)
    if missing:
        raise FetchError(f"{csv_path}: missing columns: {', '.join(sorted(missing))}")

    events = []
    labels = []
    for index, row in enumerate(frame.itertuples(index=False), start=1):
        event_id = f"evt_{index:032x}"
        occurred_at = TIME_ORIGIN + timedelta(seconds=int(row.Time))
        event: dict[str, Any] = {
            "event_id": event_id,
            "transaction_id": f"txn_{index:012d}",
            "event_type": "transaction",
            "occurred_at": occurred_at.isoformat(),
            "amount_eur": round(float(row.Amount), 2),
            "currency": "EUR",
        }
        for column in PCA_COLUMNS:
            event[column.lower()] = round(float(getattr(row, column)), 6)
        events.append(event)
        labels.append({"event_id": event_id, "is_fraud": bool(row.Class)})

    (out_dir / "events.jsonl").write_text(
        "".join(json.dumps(event, separators=(",", ":")) + "\n" for event in events),
        encoding="utf-8",
    )
    (out_dir / "labels.jsonl").write_text(
        "".join(json.dumps(label, separators=(",", ":")) + "\n" for label in labels),
        encoding="utf-8",
    )
    # The public dataset has no merchant or device entities. Empty reference
    # tables let the read-only transaction tool resolve events without inventing
    # identifiers.
    for name in ("merchants.jsonl", "devices.jsonl"):
        (out_dir / name).write_text("", encoding="utf-8")

    summary = {
        "source": SOURCE_URL,
        "source_page": SOURCE_PAGE,
        "citation": CITATION,
        "rows": len(events),
        "fraud_rows": sum(1 for label in labels if label["is_fraud"]),
        "first_occurred_at": events[0]["occurred_at"],
        "last_occurred_at": events[-1]["occurred_at"],
        "generated_at": datetime.now(UTC).isoformat(),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and convert the ULB fraud dataset.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rows", type=int, default=0)
    args = parser.parse_args(argv)

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "creditcard.csv"
    try:
        download(csv_path)
        summary = convert(csv_path, out_dir)
    except (FetchError, OSError, urllib.error.URLError) as exc:
        print(f"Could not prepare the ULB dataset: {exc}", file=sys.stderr)
        return 1
    print(
        f"Wrote {summary['rows']} transactions "
        f"({summary['fraud_rows']} labelled fraud) to {out_dir}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
