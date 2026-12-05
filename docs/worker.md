# Ingestion worker

The ingestion worker connects the event bus to decisions. It consumes validated
pack events, computes the pack's tenant-scoped window features, joins reference
data for entity context, scores the event with the pack model, applies the
decision policy, persists any opened case, and publishes a prediction record.

```
topic -> EventConsumer -> DecisionWorker -> features -> context join
                                              |             |
                                              +--> model ---+
                                                     |
                                             decision policy
                                              |             |
                                          case (Postgres)  prediction topic
```

## Running

The worker is part of the Compose stack:

```sh
make up
make seed
make train
make publish
```

`make publish` replays card transactions onto
`sarathi.card_fraud.transaction.v1` for the `demo-tenant` tenant. The worker
consumes them, writes cases to Postgres, and publishes predictions to
`sarathi.card_fraud.predictions`.

Run it on the host against the local stack with:

```sh
make worker
make publish
```

`python -m core.worker --model fraud` starts the worker directly. It reads the
same `SARATHI_*` settings as the API and requires the model artifacts from
`make train`.

## Predictions

Each processed event produces one JSON record:

```json
{
  "prediction_id": "pred_0f6b1d9a2c4e4f7c9b6a5d8e1f2a3b4c",
  "event_id": "evt_8d82ef33dc1e30723011f1835ba9ad33",
  "trace_id": "9c1f4a2b7d3e4f56",
  "tenant_id": "demo-tenant",
  "pack": "card_fraud",
  "model": "fraud",
  "entity_type": "transaction",
  "entity_id": "txn_000000000001",
  "probability": 0.99,
  "threshold": 0.95,
  "band": "high_risk",
  "action": "open_case",
  "priority": "high",
  "case_id": "case_6b9a0c1d2e3f4a5b6c7d8e9f0a1b2c3d",
  "model_version": "3932329a20f344e4b36e27f697f89fa8",
  "decided_at": "2026-12-05T10:15:00+00:00"
}
```

`action` is `clear` or `open_case`; `case_id` is set only when the policy opens a
case. Events that fail validation or handling go to the topic's dead-letter
topic instead of producing a prediction.

## Context joins

Pack events carry identifiers, not reference attributes. A pack can declare
joins from reference tables to named fields in `enrichment.yaml`. The synthetic
payments fixture uses this to attach device and merchant attributes:

```yaml
api_version: "1"
event_type: payment
joins:
  - name: device
    file: devices.jsonl
    key_field: device_id
    event_field: device_id
    fields:
      - source: is_rooted
        target: device_is_rooted
```

Tables are read from `data/packs/<pack>/<file>` on first use and cached. Every
joined field becomes part of the scoring input, so the model feature list in
`packs/<pack>/models/` must include it. A missing table, missing key, or missing
source field fails the event and sends it to the dead-letter topic. The same
fields are joined during training by the pack training adapter, which keeps
training and serving features identical.

## Delivery semantics

Consumers commit after each processed message, so delivery is at least once.
Processed event ids are tracked in memory, which deduplicates within one worker
process. Running multiple replicas requires a shared idempotency store. Handler
errors are dead-lettered; there is no automatic retry.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `SARATHI_BROKER_BOOTSTRAP` | `localhost:9092` | Broker bootstrap servers |
| `SARATHI_BROKER_CLIENT_ID` | `sarathi` | Client id prefix |
| `SARATHI_BROKER_CONSUMER_GROUP` | `sarathi-consumers` | Consumer group |
| `SARATHI_EVENT_TOPIC_PREFIX` | `sarathi` | Topic prefix |
| `SARATHI_PERSISTENCE_BACKEND` | `memory` | `postgres` shares cases with the API |
| `SARATHI_MODEL_DIR` | `data/models` | Model artifacts |
| `SARATHI_DATA_DIR` | `data` | Reference tables for context joins |

Compose sets the worker to Postgres so cases opened from the bus are visible
through the API.
