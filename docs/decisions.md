# Decisions and cases

Scores become decisions through a pack-owned policy. A decision either clears
the event or opens a case with a priority, model version, probability, and the
top model reasons.

## Policy

Each pack declares bands in `policies/decision.yaml`:

```yaml
api_version: "1"
name: fraud_review
model: fraud
bands:
  - name: high_risk
    min_probability: 0.98
    action: open_case
    priority: high
  - name: elevated_risk
    min_probability: 0.9
    action: open_case
    priority: normal
  - name: clear
    min_probability: 0.0
    action: clear
    priority: low
```

Bands must be ordered from highest to lowest probability, the final band must
start at zero, names must be unique, and at least one band must open a case.
The policy must cover the same model name the caller requests.

## Cases

A case records the tenant, pack, model and model version, entity, optional event
id, band, priority, score, threshold, reasons, and an audit trail. Creating a
case adds a `case_opened` audit entry attributed to `decision_policy`.

Statuses are `open`, `in_review`, `awaiting_approval`, `resolved`, and
`dismissed`. Case data is tenant-scoped: a request for another tenant's case
returns `404`.

The default repository is in memory and cases are lost when the API restarts. Set
`SARATHI_PERSISTENCE_BACKEND=postgres` to store cases in Postgres; see
[docs/persistence.md](docs/persistence.md).

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/decisions` | Score features and apply the pack policy |
| `GET` | `/v1/cases` | List the tenant's cases |
| `GET` | `/v1/cases/{case_id}` | Read one case |

Decision and case endpoints require an `X-Tenant-ID` header. Case list filters
accept `status` and `pack`.

```sh
curl -s http://localhost:8000/v1/decisions \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-ID: tenant-a' \
  -d '{
    "pack": "payments",
    "entity_id": "txn_012345678901",
    "event_id": "evt_...",
    "features": {"amount_paise": 900000, "hour_of_day": 2}
  }'
```

When the band action is `open_case`, the response includes the full case. When
it is `clear`, `case` is null.
