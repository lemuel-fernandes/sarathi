# SDK and CLI

The Python client wraps the HTTP API. It sends the tenant header on case and
approval calls, raises a typed error for non-2xx responses, and returns parsed
JSON.

## SDK

```python
from clients import SarathiClient

with SarathiClient("http://localhost:8000") as client:
    score = client.score(
        "payments",
        {"amount_paise": 900000, "hour_of_day": 2},
    )
    decision = client.decide(
        tenant="tenant-a",
        pack="payments",
        entity_id="txn_012345678901",
        features={"amount_paise": 900000, "hour_of_day": 2},
    )
    if decision["case"]:
        investigation = client.investigate("tenant-a", decision["case"]["id"])
        approvals = client.approvals("tenant-a")
```

Methods:

| Method | Endpoint |
| --- | --- |
| `health()` | `GET /v1/health` |
| `packs()` | `GET /v1/packs` |
| `model(pack, model)` | `GET /v1/models/{pack}/{model}` |
| `score(pack, features)` | `POST /v1/score` |
| `decide(...)` | `POST /v1/decisions` |
| `cases(tenant, ...)` | `GET /v1/cases` |
| `case(tenant, case_id)` | `GET /v1/cases/{case_id}` |
| `investigate(tenant, case_id)` | `POST /v1/cases/{case_id}/investigate` |
| `approvals(tenant, ...)` | `GET /v1/approvals` |
| `decide_approval(...)` | `POST /v1/approvals/{id}/decision` |

Errors raise `SarathiAPIError` with `status_code` and `detail`.

## CLI

The package installs a `sarathi` command:

```sh
sarathi health
sarathi packs
sarathi score --pack payments --features '{"amount_paise": 900000, "hour_of_day": 2}'
sarathi decide --tenant tenant-a --entity-id txn_012345678901 \
  --features '{"amount_paise": 900000, "hour_of_day": 2}'
sarathi investigate --tenant tenant-a --case-id case_...
sarathi approvals --tenant tenant-a
sarathi approve --tenant tenant-a --approval-id appr_... --actor reviewer@example.com
```

Pass `--base-url` or `--timeout` before the command. Responses print as JSON.
The CLI exits non-zero and writes the error to stderr on request failures.
