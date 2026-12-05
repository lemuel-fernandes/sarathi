# Sarathi

Sarathi is a real-time decision intelligence platform that turns streaming
events into consistent, auditable decisions. It scores events with a trained
model, applies pack-defined policy, opens cases, and runs governed
investigations where every state-changing action waits for a human.

The primary pack uses the public ULB credit-card fraud dataset: 284,807 real,
anonymized transactions with 492 fraud labels. A synthetic payments pack remains
in the repository as an offline fixture for tests and approval workflows.

## Business problem

A card issuer wants to catch fraudulent transactions without overwhelming its
analysts. Fraud is rare, signals arrive continuously, and every block must follow
written policy and be explainable after the fact. The operating question is not
only "how accurate is the model" but "which transactions should an analyst see
today, why, and what is the documented next action".

Sarathi answers three questions per transaction:

1. How risky is the transaction, and which features drove the score?
2. Does policy require a case, and at what priority?
3. What evidence and policy support the recommended action?

The design goal is a decision system where the model, policy, evidence, and
human approval are explicit and reproducible, not a notebook that stops at a
metric.

## Results at a glance

The model is trained on the first 70% of transactions by time and evaluated on
the final 15%. The held-out period contains 42,722 transactions and 52 fraud
cases. The decision threshold of 0.95 is selected on the validation split.

| Metric (held-out test) | Amount rule baseline | LightGBM |
| --- | --- | --- |
| PR-AUC (average precision) | 0.0014 | **0.3111** |
| ROC-AUC | 0.5152 | **0.8304** |
| Precision at threshold 0.95 | 0.0057 | **0.0957** |
| Recall at threshold 0.95 | 0.0385 | **0.8077** |
| F1 at threshold 0.95 | 0.0100 | **0.1711** |
| Precision at the top 1% of transactions | 0.0047 | **0.0984** |

The amount rule flags transactions of EUR 1,000 or more. The model improves
ranking by roughly 220x on PR-AUC and catches 42 of 52 fraud cases at a 1.03%
alert rate: 439 alerts, of which 42 are fraud. That is one confirmed fraud per
ten alerts. It is a realistic operating tradeoff on an extremely rare event, not
a claim of production readiness.

Validation metrics are stronger than the test period (PR-AUC 0.4393, ROC-AUC
0.9419) because the dataset changes character across the two days. Reporting the
held-out result instead of the best split is deliberate.

Reproduce with `make data`, `make train`, and `make eval`. Metrics, feature
importance, dataset hashes, and the portable model are written to the data
directory and MLflow.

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

- The ingestion worker consumes validated pack events, computes features, scores,
  applies policy, writes cases, and publishes prediction records.
- Scoring returns a probability, the stored threshold, the model version, and
  the strongest positive SHAP contributions as reason codes.
- Decision bands are pack-owned YAML. A band either clears the transaction or
  opens a tenant-scoped case with a priority and audit entry.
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

### Card fraud pack (primary)

Source: the Machine Learning Group at Université Libre de Bruxelles, published
through Kaggle and mirrored on Zenodo.

- 284,807 transactions made by European cardholders in September 2013
- 492 fraud labels (0.172%)
- 31 columns: `Time`, `Amount`, `Class`, and 28 PCA components
- Real values, anonymized; no card, customer, merchant, or device identifiers

`make data` downloads `creditcard.csv` from the Zenodo mirror, verifies MD5
`e90efcb83d69faf99fcab8b0255024de`, and converts it to platform events. The
dataset is not committed. Conversion adds only a transaction id, a normalized
timeline (2013-09-01 plus the real `Time` offset), and an event id. No values are
synthesized.

Citation: Andrea Dal Pozzolo, Olivier Caelen, Reid A. Johnson, and Gianluca
Bontempi. Calibrating Probability with Undersampling for Unbalanced
Classification. IEEE CIDM, 2015.

See [packs/card_fraud/README.md](packs/card_fraud/README.md) for source terms and
field details.

### Payments pack (test fixture)

`packs/payments` generates synthetic UPI-style data. It exists so the test suite
can run offline and so the approval and device-freeze workflow has a write tool
to govern. It is not the primary dataset and is never presented as real.

## Feature engineering

Features use event time and only past events. Window bounds are exclusive on the
old side, so a late event cannot count future activity. State is isolated per
tenant and pack.

| Feature | Type | Meaning |
| --- | --- | --- |
| `amount_eur` | passthrough | Real transaction amount |
| `txn_count_1h` | window count | Portfolio transactions in the last hour |
| `txn_count_24h` | window count | Portfolio transactions in the last day |
| `amount_sum_1h` | window sum | Portfolio value in the last hour |
| `amount_sum_24h` | window sum | Portfolio value in the last day |
| `v1` to `v28` | passthrough | Published PCA components |

The public data has no card identifier, so velocity features are portfolio-level
rather than per card. That limitation is explicit; no synthetic card ids are
invented. Window aggregation is incremental, so training over 284,807 events is
linear rather than a repeated scan.

The synthetic payments pack demonstrates richer features: per-payer windows,
device distinct counts, and device and merchant context joins. Feature
configuration and window semantics are documented in
[docs/feature-config.md](docs/feature-config.md).

## Modeling and evaluation

- LightGBM binary classifier with fixed hyperparameters and a fixed seed.
- Chronological 70/15/15 split; the model never sees future transactions.
- Point-in-time dataset replay through the same feature engine used at serving.
- Threshold selected on validation F1 and stored with the artifact.
- MLflow records parameters, metrics, feature importance, dataset hashes, and
  run metadata.
- Portable artifact: `model.txt` plus `metadata.json`, so serving does not
  depend on MLflow.
- Every score includes positive SHAP contributions, recorded as case reasons.

The amount-threshold baseline shows what a simple operations rule achieves on
the same untouched test period. The model is clearly better at ranking, but
precision remains low in absolute terms. Calibration, cost-sensitive thresholds,
longer history, and first-party card features are the next steps.

## Governance and safety

- Tenant isolation on feature state, cases, investigations, and approvals.
- Pack-declared decision bands; no hardcoded thresholds in core services.
- Read-only evidence tools run automatically. State-changing tools require
  approval.
- Single-use approvals, recorded actor and timestamp, required rejection reasons.
- Every case mutation appends an audit entry.
- Invalid events are dead-lettered rather than partially processed.
- Secrets come from environment variables or Kubernetes secrets. No keys are
  committed.

## Requirements

- Python 3.11 or newer
- GNU Make (optional; direct Python equivalents are listed below)
- Docker with Compose v2 for the full stack
- About 350 MB of free space for the downloaded dataset and converted events,
  plus space for the parquet dataset and model

Windows: run commands in Git Bash or WSL because the Makefile uses POSIX syntax.

## Getting started

The quickstart needs roughly 400 MB for data and artifacts. If the default drive
is short on space, set `DATA_DIR` and the matching environment variables as shown
in the last step.

### 1. Clone and configure

```sh
git clone https://github.com/lemuel-fernandes/sarathi.git
cd sarathi
cp .env.example .env
```

### 2. Install the package

```sh
python -m venv .venv
source .venv/bin/activate        # Windows: source .venv/Scripts/activate
make install
```

### 3. Download the real dataset and train

```sh
make data
make train
make eval
```

Expected outputs:

- `data/packs/card_fraud/creditcard.csv`, `events.jsonl`, `labels.jsonl`, and a
  manifest recording the source and checksum.
- `data/training/card_fraud.parquet` and `card_fraud_summary.json`.
- `data/models/card_fraud/fraud/model.txt` and `metadata.json`.
- An MLflow run under `mlruns/`.
- `make eval` runs retrieval cases for every pack and exits non-zero on failure.

Training takes about 30 seconds on a laptop CPU with four threads.

### 4. Start the stack

```sh
make up
```

This builds the API and worker images and starts Redpanda, Redis, Postgres,
Qdrant, Jaeger, Prometheus, Grafana, and the API on port 8000. Wait for health:

```sh
curl -s http://localhost:8000/v1/health
```

### 5. Run the end-to-end demo

```sh
make demo
```

The demo reads a held-out fraudulent transaction from the real dataset, waits
for the API, prints dependency health and model metrics, scores the transaction,
requests a decision, and investigates the resulting case.

### 6. Exercise the streaming path

```sh
make publish
```

This replays seeded card transactions onto `sarathi.card_fraud.transaction.v1`.
The worker consumes them, writes cases to Postgres, and publishes predictions to
`sarathi.card_fraud.predictions`. Query the cases:

```sh
curl -s http://localhost:8000/v1/cases -H 'X-Tenant-ID: demo-tenant'
```

### 7. Run the API on the host

```sh
docker compose up -d redpanda redis postgres qdrant jaeger
make run
```

The host process uses memory persistence by default. Set
`SARATHI_PERSISTENCE_BACKEND=postgres` in `.env` to share cases with the
containerized worker.

### 8. Stop the stack

```sh
make down
```

Volumes are kept. Use `docker compose down -v` to delete them.

### Using another data directory

Generated data is large. To keep it off the system drive:

```sh
make data DATA_DIR=D:/sarathi-data
make train DATA_DIR=D:/sarathi-data
SARATHI_DATA_DIR=D:/sarathi-data SARATHI_MODEL_DIR=D:/sarathi-data/models make run
SARATHI_DATA_DIR=D:/sarathi-data make demo
```

The Docker stack mounts `./data`; update the compose volume if you relocate data
for the containerized services.

## API examples

Score a transaction with the real model feature contract:

```sh
curl -s http://localhost:8000/v1/score \
  -H 'Content-Type: application/json' \
  -d '{
    "pack": "card_fraud",
    "model": "fraud",
    "features": {
      "amount_eur": 529.0,
      "txn_count_1h": 3417,
      "txn_count_24h": 62140,
      "amount_sum_1h": 180211.44,
      "amount_sum_24h": 3109221.7,
      "v1": -1.359807,
      "v2": -0.072781,
      "v3": 2.536347,
      "v4": 1.378155,
      "v5": -0.338321,
      "v6": 0.462388,
      "v7": 0.239599,
      "v8": 0.098698,
      "v9": 0.363787,
      "v10": 0.090794,
      "v11": -0.5516,
      "v12": -0.617801,
      "v13": -0.99139,
      "v14": -0.311169,
      "v15": 1.468177,
      "v16": -0.470401,
      "v17": 0.207971,
      "v18": 0.025791,
      "v19": 0.403993,
      "v20": 0.251412,
      "v21": -0.018307,
      "v22": 0.277838,
      "v23": -0.110474,
      "v24": 0.066928,
      "v25": 0.128539,
      "v26": -0.189115,
      "v27": 0.133558,
      "v28": -0.021053
    }
  }'
```

Apply the decision policy and open a case:

```sh
curl -s http://localhost:8000/v1/decisions \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-ID: demo-tenant' \
  -d '{
    "tenant_id": "demo-tenant",
    "pack": "card_fraud",
    "model": "fraud",
    "entity_type": "transaction",
    "entity_id": "txn_000000000001",
    "features": { "...": "same feature object as above" }
  }'
```

The OpenAPI schema is at `http://localhost:8000/docs`; endpoint details are in
[docs/api.md](docs/api.md).

## Commands

| Command | Purpose |
| --- | --- |
| `make install` | Install the package and development tools |
| `make data` | Download and convert the real ULB dataset |
| `make train` | Build the point-in-time dataset and train the card fraud model |
| `make eval` | Run pack retrieval cases |
| `make demo` | Score and investigate a held-out real transaction |
| `make up` | Build and start the full local stack |
| `make down` | Stop the stack and keep volumes |
| `make publish` | Replay card transactions onto the broker |
| `make worker` | Run the ingestion worker on the host |
| `make run` | Run the API on the host with reload |
| `make seed` | Generate the synthetic payments test fixture |
| `make test` | Run the test suite |
| `make lint` | Run Ruff checks and formatting verification |
| `make image` | Build the container image |

`make data` and `make train` accept `DATA_DIR=<path>`.

### Without Make

Make is optional. If it is not installed, run the same steps directly:

```sh
python packs/card_fraud/generator.py --out data/packs/card_fraud
python -m pipelines.training.card_fraud
python -m evals.runner
python -m uvicorn core.api.app:app --host 0.0.0.0 --port 8000
docker compose up -d --build
python scripts/demo.py
python scripts/publish.py
python -m core.worker
python -m pytest
ruff check .
```

Training accepts `--data-dir`, `--dataset-out`, `--summary-out`, `--model-dir`,
and `--tracking-uri` for non-default locations.

## Configuration

Settings use the `SARATHI_` prefix and are read from the environment or a local
`.env` file. Compose sets working defaults.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SARATHI_BROKER_BOOTSTRAP` | `localhost:9092` | Kafka or Redpanda bootstrap servers |
| `SARATHI_DATABASE_URL` | local Postgres URL | Case and approval database |
| `SARATHI_PERSISTENCE_BACKEND` | `memory` | `memory` or `postgres` |
| `SARATHI_POLICY_BACKEND` | `lexical` | `lexical` or `qdrant` retrieval |
| `SARATHI_DATA_DIR` | `data` | Dataset, reference tables, and demo input |
| `SARATHI_MODEL_DIR` | `data/models` | Portable model artifacts |
| `SARATHI_FEATURE_MAX_ENTRIES_PER_KEY` | `500000` | Window state cap per feature group |
| `SARATHI_OTEL_ENDPOINT` | empty | OTLP HTTP traces; disabled when empty |

The full list is in `.env.example` and [docs/architecture.md](docs/architecture.md).
Never commit `.env` or credentials.

## Testing and quality

```sh
make test
make lint
```

The suite covers pack loading, conversion of the real dataset, event bus
validation, window semantics, dataset construction, inference, decisions,
investigations, approvals, persistence, API, SDK and CLI, retrieval, metrics, and
the ingestion worker. External services are replaced by fakes, so tests need no
broker, database, or network. The synthetic payments pack provides approval and
device-tool coverage that the anonymized card dataset cannot.

Continuous integration runs lint, tests, evaluations, and a container build on
every push and pull request.

## Deployment

The same image runs the API, worker, seed job, and training job. Kubernetes
manifests, Terraform for the AWS footprint, and the GitHub Actions workflow live
under `infra/` and `.github/`. Compose is the local target. Kubernetes expects a
`ReadWriteMany` storage class because the API reads models while jobs write them.

Steps, probes, and scaling notes are in [docs/deployment.md](docs/deployment.md).
The Kubernetes and Terraform assets are provided but have not been applied to a
live cluster in this repository.

## Repository layout

```
core/        shared services, ingestion worker, and REST API
packs/       card_fraud (real data) and payments (synthetic test fixture)
clients/     Python SDK and CLI
pipelines/   dataset and training pipelines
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
| Card fraud pack and data source | [packs/card_fraud/README.md](packs/card_fraud/README.md) |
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

- The dataset is real but anonymized and old (September 2013). It has no card,
  customer, merchant, or device identifiers, so features are portfolio-level and
  reason codes name PCA components rather than business attributes.
- Precision is about 10% at the current threshold. The held-out period is small
  (52 fraud cases), so confidence intervals are wide.
- Thresholds are initial values selected from validation F1, not from an
  explicit cost model or analyst capacity plan.
- The synthetic payments pack does not represent live data; it exists for
  offline tests and approval coverage.
- Processed event ids are stored per worker process, so multiple worker replicas
  need a shared idempotency store.
- Policy embeddings use deterministic hashing, not a trained language model.
- Kubernetes and Terraform assets are not verified against a live cluster.
- There is no automated schema migration, alert rule set, or load test suite.

## License and data terms

No license file is included. The repository is public for review. The ULB
dataset is distributed for research use and is not redistributed here; review the
source terms before commercial use.
