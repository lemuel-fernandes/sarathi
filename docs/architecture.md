# Architecture

Sarathi turns domain events into governed decisions. A decision either clears the
event or opens a case that can be investigated, grounded in policy, and acted on
after human approval.

## Flow

```
pack config -> schemas / features / models / policies / tools / agents
     |
events -> validation -> feature windows -> model score -> decision band
                                                          |
                                              clear <----+----> case
                                                                 |
                                                     investigation
                                                       |         |
                                              evidence tools   policy citations
                                                       |         |
                                                  recommendation
                                                       |
                                             approval (human)
                                                       |
                                                gated tool action
                                                       |
                                              audit trail on case
```

## Components

| Area | Location | Responsibility |
| --- | --- | --- |
| Pack loader | `core/pack_loader` | Validate manifests, schemas, features, generators |
| Event bus | `core/event_bus` | Envelope, schema validation, topics, DLQ, idempotency |
| Stream processor | `core/stream_processor` | Pack-defined, tenant-scoped event-time windows |
| Ingestion | `core/worker` | Bus events to features, context joins, decisions, predictions |
| Training | `pipelines/training` | Point-in-time dataset, chronological split, LightGBM, MLflow |
| Inference | `core/inference` | Portable artifacts, scoring, SHAP reason codes |
| Decisions | `core/decisions` | Policy bands, tenant cases, audit entries |
| Tools and agents | `core/tools`, `core/agents` | Read-only evidence, configured plans, escalation |
| Policies | `core/policies` | Lexical or Qdrant retrieval with citations |
| Approvals | `core/approvals` | Human gate for write actions |
| API | `core/api` | Health, packs, models, score, decisions, cases, investigations, approvals |
| Clients | `clients` | Python SDK and CLI |
| Evaluation | `evals` | Pack retrieval cases |
| Operations | `infra`, `core/observability` | Metrics, traces, containers, Kubernetes, Terraform |

## Pack boundary

A pack is configuration and data. It declares event and entity schemas, feature
sets, model contracts, decision bands, policy text, tool safety metadata, and
agent plans. Adding a pack does not require edits to core services. External
services (Kafka, Qdrant, Postgres) sit behind adapters, and tests use fakes or
local implementations.

## Data and state

- Downloaded real data and generated fixture data live under `data/packs/<pack>/`
  and are ignored by git.
- Model artifacts live under `data/models/<pack>/<model>/` and are ignored.
- Training datasets and MLflow runs live under `data/training/` and `mlruns/`.
- Cases and approvals use the memory backend by default and Postgres when
  `SARATHI_PERSISTENCE_BACKEND=postgres`.
- Window state and frozen devices are process-local; the API is stateless for
  scoring, and case state is durable when Postgres is enabled.

## Safety and governance

- Feature state is isolated by tenant as well as pack, event type, and feature.
- Case reads and approval decisions are filtered by tenant.
- Tool configs cannot declare a write tool without requiring approval.
- Investigations execute only read-only tools until a human approves a specific
  write action.
- Rejections require a written reason; approvals are single-use.
- Every case mutation appends an audit entry with actor and timestamp.
- Secrets come from environment variables or Kubernetes secrets; no keys are
  committed.

## Failure behavior

- Event validation failures are dead-lettered without partial processing.
- Consumer handlers commit only after successful processing; duplicates are
  dropped by the processed-event store.
- Missing model artifacts return `503`; feature mismatches return `400`.
- Investigation with missing evidence returns `request_information` instead of
  guessing.
- Health returns `503` when Postgres, Redis, or the broker is unreachable.

## Known gaps

- State-changing device actions are recorded in memory, not Postgres.
- The agent planner follows pack plans; it is not a free-form model.
- Policy embeddings use deterministic hashing, not a trained language model.
- There is no anomaly model artifact trained with the declared isolation forest
  or a PyTorch component.
- The card fraud pack has no entity identifiers, so investigations are limited
  to the transaction record.
- Schema migrations, alert rules, and load/chaos tests are not included.
