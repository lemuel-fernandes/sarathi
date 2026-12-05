# Event bus

The event bus carries validated pack events from producers to consumers over
Kafka or Redpanda. Each event has an envelope, a registered schema version, and a
topic derived from the pack and major schema version.

## Topics

Topics follow this pattern:

```
{prefix}.{pack}.{event_type}.v{major_version}
```

The default prefix is `sarathi`. The payments pack publishes `payment` events to
`sarathi.payments.payment.v1`. Every topic has a matching dead-letter topic with a
`.dlq` suffix.

The local Redpanda container creates topics on first use. Production clusters
should create topics explicitly with the required replication factor before
deployment.

## Envelope

Every message value is a JSON document with this shape:

```json
{
  "envelope_version": 1,
  "event_id": "evt_7144b75d2edb9d1e563ab98a4e5b877e",
  "pack": "payments",
  "event_type": "payment",
  "schema_version": "1.0.0",
  "tenant_id": "tenant-a",
  "ingested_at": "2026-12-05T10:15:00+00:00",
  "trace_id": "3f1d4a7c9e2b4c8d",
  "payload": {}
}
```

`event_id` is taken from the payload when present; otherwise a random id is
generated. `tenant_id` is required. `trace_id` can be supplied by the caller or is
generated per event.

Headers carry `content-type`, `schema-version`, and `trace-id`.

## Schema versioning

Schemas are declared in each pack's `pack.yaml` with a `schema_version`. The
event bus supports these rules:

- A change to the major version creates a new topic. Version `2.0.0` of the
  payments `payment` event publishes to `sarathi.payments.payment.v2`.
- Changes within a major version must be backward compatible. Add optional
  fields only. Existing valid events must remain valid under the new schema.
- The envelope's major version must match the topic's registered version. A
  mismatch is dead-lettered.
- The envelope's minor and patch versions are recorded but validation uses the
  schema currently registered for the topic.

The pack loader validates that every schema is a valid JSON Schema draft 2020-12
document. The schema registry maps each event type to a versioned topic and a
validator.

## Delivery and idempotency

Producers use idempotent writes, `acks=all`, bounded retries, and a 10 second
delivery timeout. Consumers disable automatic commits and commit after each
processed message, which gives at-least-once delivery.

`EventConsumer` records processed event ids and skips duplicates. The included
`InMemoryProcessedEventStore` is per process and bounded to 100,000 ids. Before
running multiple consumer replicas, replace it with a shared store such as Redis.

The consumer does not retry handler exceptions. A failing handler is dead-lettered
so a poison message cannot block the partition. A separate retry policy can be
added for known transient errors.

## Dead letters

A message is written to `{topic}.dlq` when any of the following occurs:

| Reason | Condition |
| --- | --- |
| `invalid_json` | Message value is not valid JSON |
| `invalid_envelope` | Envelope fields are missing or invalid |
| `unknown_topic` | No schema is registered for the consumed topic |
| `topic_mismatch` | Envelope pack or event type does not match the topic |
| `unsupported_schema_version` | Major version does not match the topic |
| `schema_validation_failed` | Payload does not match the registered schema |
| `handler_error` | The handler raised an exception |

Each dead-letter record repeats the original topic, key, and raw value, plus the
reason, a bounded error detail, and envelope metadata when it could be parsed.
Dead-letter topics are consumed like any other topic. The raw value may contain
sensitive data, so access to them should be restricted.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `SARATHI_BROKER_BOOTSTRAP` | `localhost:9092` | Kafka or Redpanda bootstrap servers |
| `SARATHI_BROKER_CLIENT_ID` | `sarathi` | Producer and consumer client id prefix |
| `SARATHI_BROKER_CONSUMER_GROUP` | `sarathi-consumers` | Consumer group id |
| `SARATHI_EVENT_TOPIC_PREFIX` | `sarathi` | Topic name prefix |

## Usage

```python
from core.event_bus import EventConsumer, EventPublisher, InMemoryProcessedEventStore
from core.event_bus.kafka import KafkaConfig, KafkaConsumer, KafkaProducer

config = KafkaConfig(bootstrap_servers="localhost:9092")
producer = KafkaProducer(config)
publisher = EventPublisher(registry, producer)

publisher.publish(
    "payments",
    "payment",
    payload,
    tenant_id="tenant-a",
)
publisher.flush()
```

A consumer is built from the same registry, a producer for dead letters, a
handler, and a processed-event store:

```python
consumer = EventConsumer(registry, producer, handle_event, InMemoryProcessedEventStore())
consumer.run(KafkaConsumer(config, registry.topics()))
```

Tests use a recording producer that implements `BrokerProducer`, so the event
bus can be exercised without a broker.

## Not implemented yet

- Shared idempotency storage for multiple consumer replicas.
- Automatic retry with backoff for handler errors.
- Topic provisioning in infrastructure code.
- A broker integration test; the current tests use an in-process producer.
