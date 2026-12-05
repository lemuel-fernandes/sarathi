"""Generate synthetic payments data. No real accounts or personal data are used."""

import argparse
import json
import random
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
WINDOW_START = datetime(2026, 9, 1, tzinfo=IST)
WINDOW_DAYS = 30

HOUR_WEIGHTS = [
    1,
    1,
    1,
    1,
    1,
    2,
    4,
    8,
    14,
    20,
    26,
    30,
    34,
    32,
    28,
    26,
    28,
    32,
    36,
    38,
    32,
    24,
    12,
    4,
]

MERCHANT_PREFIXES = [
    "Sampige",
    "Nandi",
    "Kaveri",
    "Mallige",
    "Hoysala",
    "Ragi",
    "Cauvery",
    "Brigade",
    "Jayanagar",
    "Indiranagar",
    "Whitefield",
    "Basavanagudi",
    "Koramangala",
    "Mysuru",
    "Coorg",
    "Tungabhadra",
]

MERCHANT_SUFFIXES = [
    "Traders",
    "Enterprises",
    "Mart",
    "Foods",
    "Pharmacy",
    "Electronics",
    "Fuel Station",
    "Travel Desk",
    "Book House",
    "Retail Store",
]

MERCHANT_CATEGORIES = [
    "grocery",
    "food_delivery",
    "electronics",
    "pharmacy",
    "fuel",
    "travel",
    "education",
    "retail",
]

CITIES = ["Bengaluru", "Mysuru", "Mangaluru", "Hubballi", "Belagavi", "Shivamogga"]


def generate_merchants(rng: random.Random, count: int) -> list[dict[str, Any]]:
    merchants = []
    for index in range(1, count + 1):
        onboarded = WINDOW_START - timedelta(days=rng.randint(30, 3000), hours=rng.randint(0, 23))
        merchants.append(
            {
                "merchant_id": f"mer_{index:05d}",
                "display_name": f"{rng.choice(MERCHANT_PREFIXES)} {rng.choice(MERCHANT_SUFFIXES)}",
                "category": rng.choice(MERCHANT_CATEGORIES),
                "city": rng.choice(CITIES),
                "onboarded_at": onboarded.isoformat(),
                "account_age_days": (WINDOW_START - onboarded).days,
            }
        )
    return merchants


def generate_devices(rng: random.Random, count: int) -> list[dict[str, Any]]:
    devices = []
    for index in range(1, count + 1):
        platform = rng.choices(["android", "ios"], weights=[82, 18], k=1)[0]
        if platform == "android":
            os_version = str(rng.randint(12, 15))
        else:
            os_version = str(rng.randint(16, 18))

        first_seen = WINDOW_START - timedelta(days=rng.randint(1, 730), hours=rng.randint(0, 23))
        devices.append(
            {
                "device_id": f"dev_{index:05d}",
                "platform": platform,
                "os_version": os_version,
                "is_rooted": rng.random() < 0.03,
                "first_seen_at": first_seen.isoformat(),
            }
        )
    return devices


def generate_accounts(rng: random.Random, count: int) -> list[dict[str, str]]:
    accounts = []
    seen: set[str] = set()
    while len(accounts) < count:
        suffix = f"{rng.getrandbits(40):010x}"
        account_id = f"acct_{suffix}"
        if account_id in seen:
            continue
        seen.add(account_id)
        accounts.append(
            {
                "account_id": account_id,
                "vpa": f"user.{suffix}@upidemo",
            }
        )
    return accounts


def generate_events(
    rng: random.Random,
    rows: int,
    merchants: Sequence[dict[str, Any]],
    devices: Sequence[dict[str, Any]],
    accounts: Sequence[dict[str, str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []

    for _ in range(rows):
        merchant = rng.choice(merchants)
        device = rng.choice(devices)
        account = rng.choice(accounts)

        day = rng.randrange(WINDOW_DAYS)
        hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
        occurred_at = WINDOW_START + timedelta(
            days=day,
            hours=hour,
            minutes=rng.randrange(60),
            seconds=rng.randrange(60),
        )

        rupees = min(99999.99, max(1.0, rng.lognormvariate(5.7, 1.1)))
        amount_paise = int(round(rupees * 100))
        status = rng.choices(["success", "failed", "pending"], weights=[93, 5, 2], k=1)[0]

        # Labels follow fixed rules so datasets stay reproducible and explainable.
        is_fraud = rng.random() < 0.008
        if device["is_rooted"] and amount_paise >= 200_000:
            is_fraud = True
        if hour <= 4 and amount_paise >= 500_000:
            is_fraud = True

        event_id = f"evt_{rng.getrandbits(128):032x}"
        events.append(
            {
                "event_id": event_id,
                "transaction_id": f"txn_{rng.randrange(10**12):012d}",
                "event_type": "payment",
                "occurred_at": occurred_at.isoformat(),
                "amount_paise": amount_paise,
                "currency": "INR",
                "status": status,
                "channel": "upi",
                "payer_account_id": account["account_id"],
                "payer_vpa": account["vpa"],
                "merchant_id": merchant["merchant_id"],
                "device_id": device["device_id"],
                "geo_city": merchant["city"],
            }
        )
        labels.append({"event_id": event_id, "is_fraud": is_fraud})

    ordered = sorted(zip(events, labels, strict=True), key=lambda item: item[0]["occurred_at"])
    return [event for event, _ in ordered], [label for _, label in ordered]


def write_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, separators=(",", ":"), sort_keys=True) + "\n")


def generate(out_dir: Path, rows: int, seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    merchants = generate_merchants(rng, max(20, rows // 50))
    devices = generate_devices(rng, max(20, rows // 10))
    accounts = generate_accounts(rng, max(25, rows // 5))
    events, labels = generate_events(rng, rows, merchants, devices, accounts)

    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "merchants.jsonl", merchants)
    write_jsonl(out_dir / "devices.jsonl", devices)
    write_jsonl(out_dir / "events.jsonl", events)
    write_jsonl(out_dir / "labels.jsonl", labels)

    manifest = {
        "pack": "payments",
        "generator_version": 1,
        "seed": seed,
        "rows": len(events),
        "merchants": len(merchants),
        "devices": len(devices),
        "fraud_labels": sum(1 for label in labels if label["is_fraud"]),
        "window_start": WINDOW_START.isoformat(),
        "window_end": (WINDOW_START + timedelta(days=WINDOW_DAYS)).isoformat(),
        "files": ["events.jsonl", "labels.jsonl", "merchants.jsonl", "devices.jsonl"],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate synthetic payments data.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if args.rows < 1:
        parser.error("--rows must be positive")

    manifest = generate(args.out, args.rows, args.seed)
    print(
        f"payments: {manifest['rows']} events, "
        f"{manifest['fraud_labels']} fraud labels, seed {args.seed} -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
