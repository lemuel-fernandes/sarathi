# Payments pack

UPI-style retail payments in INR with synthetic fraud labels. The pack covers
payment ingestion, fraud and anomaly scoring, policy-grounded investigation, and
device actions that require approval.

All data is generated. Account identifiers, VPAs, merchant names, devices, and
amounts do not correspond to real people or businesses.

## Structure

```
pack.yaml          manifest
schemas/           JSON Schemas for payment events, merchants, and devices
features/          windowed feature definitions
models/            fraud and anomaly model contracts
policies/          decision bands and synthetic refund and fraud review policies
tools/             tool declarations for the agent runtime
agents/            supervisor and specialist configuration
evals/             seed evaluation cases
generator.py       seeded synthetic data generator
```

## Generating data

```sh
make seed
python -m core.pack_loader.seed payments --rows 10000 --seed 7
```

Output is written to `data/packs/payments/` and is ignored by git. The default seed
is 42 and the default row count is 5000. Running the same seed and row count twice
produces byte-identical files.

Files:

| File | Contents |
| --- | --- |
| `events.jsonl` | Payment events, one JSON object per line |
| `labels.jsonl` | Synthetic `is_fraud` label per event id |
| `merchants.jsonl` | Merchant entities referenced by events |
| `devices.jsonl` | Device entities referenced by events |
| `manifest.json` | Seed, row counts, time window, and file list |

The event window is 1 September 2026 to 1 October 2026, with timestamps in IST.
Amounts are integer paise between INR 1 and INR 1,00,000. Status distribution is
approximately 93 percent success, 5 percent failed, and 2 percent pending.

## Labels

Fraud labels are produced by fixed rules, not by a model:

- 0.8 percent of events are labelled fraud at random.
- A rooted device with an amount of INR 2,000 or more is labelled fraud.
- A payment between 00:00 and 04:59 IST of INR 5,000 or more is labelled fraud.

These rules are intentionally simple and documented so that training and evaluation
results can be interpreted. They are not a model of real fraud behaviour.
