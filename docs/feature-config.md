# Feature configuration

Each pack declares feature sets under `features/`. The stream processor loads
these files, validates them, and computes features for events that match the
declared event type. Feature files are configuration; no core code changes are
needed for a new pack.

## File format

```yaml
api_version: "1"
entity: transaction
event_type: payment
timestamp_field: occurred_at
features:
  - name: amount_paise
    kind: passthrough
    source: amount_paise
  - name: hour_of_day
    kind: time_part
    source: occurred_at
    part: hour
    timezone: Asia/Kolkata
  - name: txn_count_1h
    kind: window_count
    window: 1h
    group_by: payer_account_id
```

| Field | Rules |
| --- | --- |
| `api_version` | Must be `"1"` |
| `entity` | Entity the features describe |
| `event_type` | Must be declared in the pack manifest |
| `timestamp_field` | Payload field used as event time; default `occurred_at` |
| `entity_id_field` | Payload field that identifies the entity; default `<entity>_id` |
| `features` | At least one feature with a unique name |

## Feature kinds

| Kind | Required fields | Output |
| --- | --- | --- |
| `passthrough` | `source` | The source value unchanged |
| `time_part` | `source`, `part`, `timezone` | Hour, minute, or weekday (0 is Monday) in the given timezone |
| `window_count` | `window`, `group_by` | Number of matching events in the window |
| `window_sum` | `window`, `group_by`, `source` | Sum of the source value over matching events |
| `window_distinct` | `window`, `group_by`, `source` | Number of distinct source values over matching events |

Window features accept an optional equality filter:

```yaml
filter:
  field: status
  equals: failed
```

The current event is added before its features are computed, so its own amount
and status are included. Events that do not match the filter are not counted.

## Windows

Windows are trailing event-time windows. Formats are a positive integer and one
unit: `30s`, `15m`, `1h`, `7d`. The maximum window is 30 days. A state key holds
at most 100,000 entries by default; exceeding the limit raises a computation
error rather than silently dropping history.

The engine keeps separate state for each pack, event type, tenant, feature, and
group value. Tenants never share window state.

The upper bound of a window is the current event time, so a late event does not
count events that occurred after it. Events older than the window relative to
the newest processed event for that key may have been pruned; late events beyond
that horizon are not reconstructed.

Window state lives in memory and is lost when the process stops. Persisting it
belongs to the feature service milestone.

## Validation

`load_feature_set` raises `FeatureConfigError` with file and field details for
unknown kinds, missing fields, duplicate names, invalid window formats, unknown
timezones, or extra fields. `FeatureEngine.from_packs` also checks that each
feature set's event type exists in the pack manifest.

## Usage

```python
from core.event_bus import EventEnvelope
from core.pack_loader import PackLoader
from core.stream_processor import FeatureEngine, FeatureProcessor

engine = FeatureEngine.from_packs(PackLoader("packs").load_all())
vectors: list = []
processor = FeatureProcessor(engine, vectors.append)
```

`FeatureProcessor` is a handler with the same signature the event consumer
expects. Each computed vector carries the event id, pack, entity, tenant, event
time, computation time, and a mapping of feature values.

## Limitations

- Out-of-order events older than a pruned window cannot restore missing history.
- State is per process and not shared between consumer replicas.
- Group values are compared as strings when used as state keys.
- The engine is designed for one event loop per instance and is not thread-safe.
