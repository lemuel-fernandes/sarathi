# Sarathi

Sarathi is a real-time decision intelligence platform. It ingests domain events, computes
windowed features, scores entities, and runs specialist agents that investigate, retrieve
policy, and draft actions. Any action that changes state waits for human approval.

The core is domain-agnostic. Each industry is added as a domain pack that supplies event
schemas, feature definitions, models, policy documents, tool servers, and agent
configuration. Packs are configuration and data; adding one does not require changes to
core services. The initial packs cover payments, logistics, and support, built on synthetic
data only.

## Problem and use case

A Bengaluru-based operator runs payment, logistics, and customer support operations. Fraud,
delivery delays, and churn appear as events spread across separate systems, and analysts
currently connect those signals by hand. Sarathi scores each event against pack-defined
models, opens a case when risk crosses a threshold, retrieves the relevant policy, and
drafts a recommended action. Any action that changes external state is held for a human
decision, and the case timeline records the evidence, the agent steps, the decision, and the
audit entry together.

## Current state

The repository contains the service scaffold, settings, structured logging, request IDs, a
health endpoint, the local stack, the pack loader, the first domain pack, and the event bus.
The payments pack includes event and entity schemas, feature and model declarations,
synthetic policies, tool and agent configuration, and a seeded data generator. The event bus
provides versioned topics, schema validation, idempotent consumption, and dead-letter
handling. The stream processor computes pack-defined features over tenant-scoped event-time
windows. A chronological training pipeline builds point-in-time datasets and records
LightGBM fraud models in MLflow, and the inference package loads portable artifacts for
scoring with reason codes. Pack-owned decision bands turn scores into tenant-scoped cases
with an audit trail. A pack-configured investigation runtime gathers evidence with read-only
tools, retrieves policy citations, and routes state-changing actions through human
approvals. The REST API exposes health, pack, model, scoring, decision, case, investigation,
and approval endpoints. A Python SDK and CLI cover health, scoring, decisions, cases,
investigations, and approvals. Deployment, observability, and load validation arrive in later
milestones.

## Requirements

- Docker with Compose v2
- Python 3.11 or newer
- GNU Make

## Quickstart

```sh
cp .env.example .env
make install
make up
make seed
make train
make demo
```

`make up` builds the API image and starts Redpanda, Redis, Postgres, Qdrant, Jaeger,
Prometheus, Grafana, and the API. `make seed` generates synthetic data for every installed
pack and writes it to `data/packs/<pack>/`. `make train` builds the point-in-time dataset and
the fraud model. `make demo` waits up to 30 seconds for the API, then runs a seeded event
through scoring, a case decision, and a policy-grounded investigation. `make down` stops the
stack and keeps its data volumes; run `docker compose down -v` to delete them.

Run `make run` instead of the API container when working on the service. It starts Uvicorn
with reload on port 8000 against the local stack.

## Commands

| Command | Purpose |
| --- | --- |
| `make install` | Install the package and development tools into the active environment |
| `make up` | Build and start the full local stack |
| `make down` | Stop the stack |
| `make demo` | Wait for the API and print component health |
| `make run` | Run the API on the host with reload |
| `make test` | Run the test suite |
| `make lint` | Run Ruff and mypy |
| `make seed` | Generate seeded synthetic data for installed packs |
| `make train` | Build the point-in-time dataset and train the payments fraud model |
| `make eval` | Run pack policy retrieval cases |

## Health

`GET /v1/health` reports each dependency and returns `200` when all are reachable or `503`
with `status: degraded` otherwise. Responses include `request_id`; a caller-supplied
`X-Request-ID` header is reused and echoed back. OpenAPI documentation is served at `/docs`.

## Configuration

Settings are read from environment variables with the `SARATHI_` prefix and, when present, a
local `.env` file. The compose stack has defaults for all of them.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SARATHI_ENVIRONMENT` | `local` | Deployment environment label |
| `SARATHI_LOG_LEVEL` | `INFO` | Root log level |
| `SARATHI_API_HOST` | `0.0.0.0` | API bind address |
| `SARATHI_API_PORT` | `8000` | API port |
| `SARATHI_DATABASE_URL` | local Postgres URL | Postgres connection string |
| `SARATHI_REDIS_URL` | local Redis URL | Redis connection string |
| `SARATHI_BROKER_BOOTSTRAP` | `localhost:9092` | Kafka/Redpanda bootstrap addresses |
| `SARATHI_BROKER_CLIENT_ID` | `sarathi` | Broker client id prefix |
| `SARATHI_BROKER_CONSUMER_GROUP` | `sarathi-consumers` | Consumer group id |
| `SARATHI_EVENT_TOPIC_PREFIX` | `sarathi` | Event topic name prefix |
| `SARATHI_HEALTH_CHECK_TIMEOUT_SECONDS` | `0.5` | Timeout for each dependency check |
| `SARATHI_MODEL_DIR` | `data/models` | Portable model artifacts |
| `SARATHI_PACKS_ROOT` | `packs` | Pack directory |
| `SARATHI_DATA_DIR` | `data` | Generated pack data and MLflow runs |
| `SARATHI_PERSISTENCE_BACKEND` | `memory` | Case and approval storage: `memory` or `postgres` |
| `SARATHI_POLICY_BACKEND` | `lexical` | Policy retrieval: `lexical` or `qdrant` |
| `SARATHI_QDRANT_URL` | `http://localhost:6333` | Qdrant HTTP endpoint |
| `SARATHI_OTEL_ENDPOINT` | empty | OTLP HTTP trace endpoint; tracing is off when empty |

Secrets belong in `.env`, which is ignored by git, or in the process environment.

## Layout

```
core/        shared services and the public API
packs/       domain packs
clients/     CLI, Python SDK, web console
pipelines/   training, evaluation, drift, and indexing jobs
evals/       shared evaluation harness and red-team suite
infra/       Docker, Kubernetes, Terraform, and monitoring configuration
tests/       unit, integration, load, and chaos tests
docs/        quickstart, architecture, guides, ADRs, and runbook
```

`packs/payments/` is the current domain pack. The pack manifest format, validation rules,
and generator contract are documented in [docs/pack-format.md](docs/pack-format.md). Topic
naming, envelopes, schema versioning, delivery behavior, and dead letters are documented in
[docs/event-bus.md](docs/event-bus.md). Feature definitions and window semantics are
documented in [docs/feature-config.md](docs/feature-config.md). Dataset construction,
training metrics, and MLflow usage are documented in [docs/training.md](docs/training.md).
Model artifacts and scoring are documented in [docs/inference.md](docs/inference.md). API
endpoints and request shapes are documented in [docs/api.md](docs/api.md). Decision bands
and case lifecycle are documented in [docs/decisions.md](docs/decisions.md). Investigation,
tools, and approvals are documented in [docs/agents.md](docs/agents.md). Pack retrieval cases
and the evaluation runner are documented in [docs/evals.md](docs/evals.md). SDK and CLI
usage are documented in [docs/clients.md](docs/clients.md). Metrics, dashboards, and local
monitoring are documented in [docs/observability.md](docs/observability.md). Container,
Kubernetes, Terraform, and CI setup are documented in [docs/deployment.md](docs/deployment.md).
Case and approval storage modes are documented in [docs/persistence.md](docs/persistence.md).
The component map, data flow, governance controls, and known gaps are in
[docs/architecture.md](docs/architecture.md).

## Development

```sh
make install
make test
make lint
```
