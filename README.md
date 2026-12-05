# Sarathi

Sarathi is a real-time decision intelligence platform for teams that need to turn
streaming domain events into consistent, auditable decisions. It scores events,
applies policy, opens cases, and runs governed investigations where every
state-changing action waits for a human.

The core is domain-agnostic. A domain pack supplies event schemas, feature
definitions, model contracts, decision policies, policy documents, tools, and
agent plans. The repository includes a payments pack built on realistic
synthetic UPI-style transactions.

Payments are the reference implementation. The same pipeline applies to
logistics exceptions, support escalations, and other event-driven decisions.

## Business problem

An analyst team monitors payment fraud across transaction, device, and merchant
data. Signals arrive as events, the most suspicious cases compete for limited
review time, and decisions must follow a written policy. Manual triage makes
alert handling inconsistent and hard to audit.

Sarathi answers three questions for each event:

1. How risky is this event, and why?
2. Does policy require a case, and at what priority?
3. What evidence and policy support the recommended action?

The design goal is not maximum model complexity. It is a decision system where
the model, the policy, the evidence, and the human approval are all explicit and
reproducible.

## Results at a glance

The payments model is trained on 50,000 synthetic events with a chronological
70/15/15 split. The held-out test period contains 7,500 events and 73 fraud
labels.

| Metric | Baseline rules | LightGBM |
| --- | --- | --- |
| PR-AUC (average precision) | 0.0118 | **0.1089** |
| ROC-AUC | 0.5394 | 0.5646 |
| Precision at decision threshold | 0.0265 | **0.7778** |
| Recall at decision threshold | 0.1233 | 0.0959 |
| F1 at decision threshold | 0.0437 | 0.1707 |
| Precision at 1% of events | 0.0267 | 0.0933 |

The baseline flags high-value transactions and late-night activity. The model
improves ranking roughly ninefold by PR-AUC and turns the review queue into a
high-precision one: at the 0.90 threshold, about 78% of flagged events are
fraud, at the cost of low recall. That tradeoff suits a small analyst team with
limited review capacity. Ranking quality, especially ROC-AUC, remains modest on
this synthetic dataset and is the main modeling gap.

Reproduce the numbers with `make seed` and `make train`. Metrics and artifacts
are written to `data/training/` and MLflow.

## What it does

```
event -> schema validation -> tenant-scoped feature windows -> model score
                                                                   |
                                                     decision policy bands
                                                         |            |
                                                      clear        case
                                                                      |
                                                            investigation
                                                         evidence + policy
                                                                      |
                                                          recommendation
                                                                      |
                                                          human approval
                                                                      |
                                                            gated action
                                                                      |
                                                            case audit trail
```

- The ingestion worker consumes validated pack events, computes features, joins
  reference data, scores, applies policy, writes cases, and publishes prediction
  records.
- Scoring returns a probability, the stored threshold, the model version, and
  the strongest positive SHAP contributions.
- Decision bands are pack-owned YAML. A band either clears the event or opens a
  tenant-scoped case with a priority and audit entry.
- Investigations gather evidence with read-only tools, retrieve policy
  citations, and recommend an action.
- Write actions require a named human approval; rejections require a reason.

## Architecture

```
               +-------------------+        +------------------+
 events -----> | schema registry   | -----> | ingestion worker |
               | validation, DLQ   |        | features, score  |
               +-------------------+        +---------+--------+
                                                      |
                          +---------------------------+------------------------+
                          |                                                    |
                  +-------v--------+                                  +--------v-------+
                  | decision policy|                                  | prediction     |
                  | bands, cases   |                                  | topic          |
                  +-------+--------+                                  +----------------+
                          |
                  +-------v--------+      +----------------+      +----------------+
                  | Postgres cases | <--> | investigation  | <--> | policy         |
                  | and approvals  |      | tools, agents  |      | retrieval      |
                  +----------------+      +----------------+      +----------------+
                          |
                  +-------v--------+
                  | REST API, SDK, |
                  | CLI, metrics   |
                  +----------------+
```

| Area | Location | Responsibility |
| --- | --- | --- |
| Pack loader | `core/pack_loader` | Manifest, schema, feature, and generator validation |
| Event bus | `core/event_bus` | Envelopes, versioned topics, idempotency, dead letters |
| Stream processor | `core/stream_processor` | Event-time, tenant-scoped features and context joins |
| Ingestion | `core/worker` | Bus events to features, decisions, and predictions |
| Training | `pipelines/training` | Point-in-time dataset, chronological split, LightGBM, MLflow |
| Inference | `core/inference` | Portable artifacts, scoring, reason codes |
| Decisions | `core/decisions` | Policy bands, cases, audit entries |
| Agents and tools | `core/agents`, `core/tools` | Evidence plans, read-only tools, escalation |
| Approvals | `core/approvals` | Human gate for write actions |
| API | `core/api` | Health, packs, models, scoring, decisions, cases, approvals |
| Clients | `clients` | Python SDK and command line interface |
| Evaluation | `evals` | Pack retrieval and policy cases |
| Operations | `infra`, `core/observability` | Metrics, traces, containers, Kubernetes, Terraform |

The component map, data flow, and failure behavior are documented in
[docs/architecture.md](docs/architecture.md).

## Data

All data is synthetic and generated by the pack. Nothing is scraped or
redistributed.

| Dataset | Rows | Purpose |
| --- | --- | --- |
| `events.jsonl` | 50,000 | Payment events over one month |
| `labels.jsonl` | 50,000 | Fraud labels, 508 positive |
| `devices.jsonl` | 5,000 | Device rootedness and platform attributes |
| `merchants.jsonl` | 1,000 | Merchant age, category, and location |

The generator is deterministic for a fixed seed. `make seed` writes to
`data/packs/payments/` and also builds fraud labels, including device and
merchant context. Generated data is ignored by git and rebuilt in one command.

## Feature engineering

Features use event time, not arrival time. The upper window bound is exclusive,
so a late event never counts later events. State is isolated per tenant, pack,
event type, and feature group.

| Feature | Type | Meaning |
| --- | --- | --- |
| `amount_paise` | passthrough | Transaction value |
| `hour_of_day` | time part | Local hour in Asia/Kolkata |
| `txn_count_1h` | window count | Payer events in the last hour |
| `txn_count_24h` | window count | Payer events in the last day |
| `amount_sum_24h` | window sum | Payer value in the last day |
| `failed_txn_count_24h` | filtered count | Failed payer events in the last day |
| `distinct_devices_24h` | distinct count | Payer devices in the last day |
| `device_is_rooted` | context join | Device risk attribute |
| `merchant_account_age_days` | context join | Merchant tenure |

Training replays events through the same feature engine used at serving time,
then joins the same reference attributes, which prevents train/serve skew.
Feature configuration and window semantics are documented in
[docs/feature-config.md](docs/feature-config.md).

## Modeling and evaluation

- LightGBM binary classifier with fixed hyperparameters and a fixed seed.
- Chronological split: the model never sees future events during training.
- The decision threshold is selected on validation F1 and stored with the
  artifact; test metrics are reported on the untouched final period.
- MLflow records parameters, metrics, feature importance, dataset hashes, and
  run metadata to a local file store.
- The portable artifact is `model.txt` plus `metadata.json`, so serving has no
  MLflow dependency.
- Every score includes the strongest positive SHAP contributions, which become
  case reason codes.

Known modeling limits are stated in the results section: the dataset is
synthetic, positive examples are rare, and the ranking signal is weak. More
history, behavioral features, and calibration are the next steps.

## Governance and safety

- Tenant isolation on feature state, cases, investigations, and approvals.
- Pack-declared decision bands; no hardcoded thresholds in core services.
- Read-only evidence tools run automatically. State-changing tools require
  approval.
- Single-use approvals, recorded actor and timestamp, and required rejection
  reasons.
- Every case mutation appends an audit entry.
- Invalid events are dead-lettered rather than partially processed.
- Secrets come from environment variables or Kubernetes secrets. No keys are
  committed.

## Requirements

- Python 3.11 or newer
- GNU Make
- Docker with Compose v2 for the full stack (Kafka/Redpanda, Postgres, Redis,
  Qdrant, Prometheus, Grafana, Jaeger)
- Training is CPU-only

Windows: run the commands in Git Bash or WSL. The Makefile uses POSIX commands.

## Getting started

### 1. Clone and configure

```sh
git clone https://github.com/lemuel-fernandes/sarathi.git
cd sarathi
cp .env.example .env
```

The `.env` file is optional for local work because the stack has working
defaults. Replace the database password before deploying anywhere shared.

### 2. Install the package

```sh
python -m venv .venv
source .venv/bin/activate        # Windows: source .venv/Scripts/activate
make install
```

`make install` runs `pip install -e ".[dev]"` and installs pinned runtime and
development dependencies. The test suite and training pipeline do not need
Docker.

### 3. Generate data and train the model

```sh
make seed
make train
make eval
```

Expected outputs:

- `data/packs/payments/` contains events, labels, devices, and merchants.
- `data/training/payments_fraud.parquet` and a summary JSON are written.
- `data/models/payments/fraud/` contains the portable model artifact.
- `mlruns/` contains the MLflow run.
- `make eval` prints the pack retrieval cases and exits non-zero on failure.

`make train` is deterministic for the same seed and input files. Delete
`data/training/` and `mlruns/` to rebuild from scratch.

### 4. Start the full stack

```sh
make up
```

This builds the API and worker images and starts the local services, including
the API on port 8000. Wait for the health check:

```sh
curl -s http://localhost:8000/v1/health
```

### 5. Run the end-to-end demo

```sh
make demo
```

The demo selects a seeded high-risk event, waits for the API, prints dependency
health and model metadata, requests a decision, and runs a policy-grounded
investigation. If the decision opens a case with a write recommendation, it
prints the pending approval and the CLI command to decide it.

### 6. Exercise the streaming path

```sh
make publish
```

`make publish` replays seeded events onto the broker. The worker consumes them,
writes cases to Postgres, and publishes prediction records to
`sarathi.payments.predictions`. Query the cases through the API:

```sh
curl -s http://localhost:8000/v1/cases \
  -H 'X-Tenant-ID: demo-tenant'
```

Inspect anything that failed validation in the topic's `.dlq` topic.

### 7. Run the API on the host instead

For a faster edit loop, start the dependencies but not the API container:

```sh
docker compose up -d redpanda redis postgres qdrant jaeger
make run
```

`make run` starts Uvicorn with reload on port 8000. The API uses memory
persistence by default, so cases created through the host process are not shared
with the containerized worker unless `SARATHI_PERSISTENCE_BACKEND=postgres` is
set in `.env`.

### 8. Stop the stack

```sh
make down
```

This keeps named volumes. Use `docker compose down -v` to delete them.

## API examples

Score a feature vector:

```sh
curl -s http://localhost:8000/v1/score \
  -H 'Content-Type: application/json' \
  -d '{
    "pack": "payments",
    "model": "fraud",
    "features": {
      "amount_paise": 900000,
      "hour_of_day": 2,
      "txn_count_1h": 3,
      "txn_count_24h": 8,
      "amount_sum_24h": 4500000,
      "failed_txn_count_24h": 1,
      "distinct_devices_24h": 2,
      "device_is_rooted": 1,
      "merchant_account_age_days": 420
    }
  }'
```

Apply the decision policy and open a case when the band requires it:

```sh
curl -s http://localhost:8000/v1/decisions \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-ID: demo-tenant' \
  -d '{
    "tenant_id": "demo-tenant",
    "pack": "payments",
    "model": "fraud",
    "entity_type": "transaction",
    "entity_id": "txn_002227151598",
    "features": {
      "amount_paise": 900000,
      "hour_of_day": 2,
      "txn_count_1h": 3,
      "txn_count_24h": 8,
      "amount_sum_24h": 4500000,
      "failed_txn_count_24h": 1,
      "distinct_devices_24h": 2,
      "device_is_rooted": 1,
      "merchant_account_age_days": 420
    }
  }'
```

The OpenAPI schema is served at `http://localhost:8000/docs`. Endpoint details
are in [docs/api.md](docs/api.md).

## Commands

| Command | Purpose |
| --- | --- |
| `make install` | Install the package and development tools |
| `make up` | Build and start the full local stack |
| `make down` | Stop the stack and keep volumes |
| `make seed` | Generate synthetic data for installed packs |
| `make train` | Build the point-in-time dataset and train the fraud model |
| `make eval` | Run pack retrieval cases |
| `make demo` | Run the seeded end-to-end decision walkthrough |
| `make publish` | Replay seeded events onto the broker |
| `make worker` | Run the ingestion worker on the host |
| `make run` | Run the API on the host with reload |
| `make test` | Run the test suite |
| `make lint` | Run Ruff checks and formatting verification |
| `make image` | Build the container image |

Python SDK and CLI examples are in [docs/clients.md](docs/clients.md).

## Configuration

Settings use the `SARATHI_` prefix and are read from the environment or a local
`.env` file. The Compose stack sets working defaults.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SARATHI_BROKER_BOOTSTRAP` | `localhost:9092` | Kafka or Redpanda bootstrap servers |
| `SARATHI_DATABASE_URL` | local Postgres URL | Case and approval database |
| `SARATHI_PERSISTENCE_BACKEND` | `memory` | `memory` or `postgres` |
| `SARATHI_POLICY_BACKEND` | `lexical` | `lexical` or `qdrant` retrieval |
| `SARATHI_MODEL_DIR` | `data/models` | Portable model artifacts |
| `SARATHI_DATA_DIR` | `data` | Generated data and reference tables |
| `SARATHI_OTEL_ENDPOINT` | empty | OTLP HTTP traces; disabled when empty |

The full list, including ports, model paths, and Qdrant settings, is in
[docs/architecture.md](docs/architecture.md) and `.env.example`. Never commit
`.env` or credentials.

## Testing and quality

```sh
make test
make lint
```

The suite covers the pack loader, generator, event bus, feature windows,
training dataset, inference contract, decision policy, cases, investigations,
approvals, persistence, API, SDK and CLI, retrieval, metrics, and the ingestion
worker. External services are replaced by fakes in unit tests, so tests need no
broker or database.

Ruff enforces import order, formatting, and common bug patterns. The continuous
integration workflow runs lint, tests, evaluations, and a container build on
every push and pull request.

## Deployment

The same image runs the API, worker, seed job, and training job. Kubernetes
manifests, Terraform for the AWS footprint, and the GitHub Actions workflow live
under `infra/` and `.github/`. Compose is the local target; Kubernetes expects a
`ReadWriteMany` storage class because the API reads models while jobs write them.

Deployment steps, probes, and scaling notes are in
[docs/deployment.md](docs/deployment.md). Kubernetes and Terraform assets are
provided but have not been applied to a live cluster in this repository.

## Repository layout

```
core/        shared services, ingestion worker, and REST API
packs/       domain packs: schemas, features, models, policies, tools, agents
clients/     Python SDK and CLI
pipelines/   training pipelines
evals/       pack evaluation harness
infra/       Compose, Kubernetes, Terraform, Prometheus, Grafana
tests/       unit and integration tests
docs/        architecture, API, operations, and domain guides
scripts/     demo and event replay utilities
```

## Documentation

| Topic | Document |
| --- | --- |
| Component map and known gaps | [docs/architecture.md](docs/architecture.md) |
| Pack format and validation | [docs/pack-format.md](docs/pack-format.md) |
| Event bus, topics, and dead letters | [docs/event-bus.md](docs/event-bus.md) |
| Features and window semantics | [docs/feature-config.md](docs/feature-config.md) |
| Dataset construction and metrics | [docs/training.md](docs/training.md) |
| Model artifacts and scoring | [docs/inference.md](docs/inference.md) |
| API endpoints | [docs/api.md](docs/api.md) |
| Decision bands and cases | [docs/decisions.md](docs/decisions.md) |
| Investigations and approvals | [docs/agents.md](docs/agents.md) |
| Ingestion worker and predictions | [docs/worker.md](docs/worker.md) |
| Evaluation cases | [docs/evals.md](docs/evals.md) |
| SDK and CLI | [docs/clients.md](docs/clients.md) |
| Metrics, dashboards, traces | [docs/observability.md](docs/observability.md) |
| Storage backends | [docs/persistence.md](docs/persistence.md) |
| Containers and deployment | [docs/deployment.md](docs/deployment.md) |

## Known limitations

- The dataset is synthetic. Metrics show the pipeline works end to end; they are
  not evidence of production fraud performance.
- Ranking quality is modest, and the current threshold favors precision over
  recall. A production system needs more history, calibration, and drift checks.
- Processed event ids are stored per worker process, so multiple worker replicas
  need a shared idempotency store.
- Policy embeddings use deterministic hashing, not a trained language model.
- Kubernetes and Terraform assets are not verified against a live cluster.
- There is no automated schema migration, alert rule set, or load test suite.

## License

No license file is included. The repository is public for review; contact the
author before reuse.
