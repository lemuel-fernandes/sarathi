# API

The API is a FastAPI service. Interactive OpenAPI documentation is served at
`/docs`, and the raw schema at `/openapi.json`.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/v1/health` | Dependency health and version |
| `GET` | `/v1/packs` | Installed pack summaries |
| `GET` | `/v1/models/{pack}/{model}` | Model metadata and feature contract |
| `POST` | `/v1/score` | Score one feature vector |
| `POST` | `/v1/decisions` | Score and apply the pack decision policy |
| `GET` | `/v1/cases` | List tenant cases |
| `GET` | `/v1/cases/{case_id}` | Read a tenant case |
| `POST` | `/v1/cases/{case_id}/investigate` | Gather evidence, citations, and a recommendation |
| `GET` | `/v1/approvals` | List tenant approvals |
| `POST` | `/v1/approvals/{approval_id}/decision` | Approve or reject a gated action |

All responses include an `X-Request-ID` header. A caller-supplied `X-Request-ID`
is reused; otherwise the service generates one.

## Score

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

The feature names must match the model metadata exactly. Scoring returns a
probability, the stored threshold, a `review` or `clear` decision, the model
version, and up to five positive SHAP contributions.

```json
{
  "probability": 0.91,
  "threshold": 0.9,
  "decision": "review",
  "model_version": "<mlflow run id>",
  "contributions": [
    {"feature": "device_is_rooted", "value": 1.0, "contribution": 0.42}
  ],
  "request_id": "..."
}
```

## Model metadata

`GET /v1/models/payments/fraud` returns the artifact contract: feature order,
threshold, creation time, MLflow run id, and test metrics. Clients can use it to
build a valid score request.

## Errors

| Status | Meaning |
| --- | --- |
| `400` | Feature vector does not match the model contract |
| `404` | Unknown pack or model |
| `503` | Model artifact is missing or invalid |
| `503` (health) | One or more dependencies are unreachable |

The score endpoint needs a trained artifact. Run `make seed` and `make train`
before calling it. In Compose, `./data` is mounted at `/app/data`, and
`SARATHI_MODEL_DIR` points there. Decision and case endpoints also require an
`X-Tenant-ID` header. Decision bands and case fields are documented in
[docs/decisions.md](docs/decisions.md). Investigations, policy retrieval, and approvals
are documented in [docs/agents.md](docs/agents.md).

## OpenAPI

The application factory accepts a `Settings` instance for tests and alternate
deployments. The global `app` reads `SARATHI_*` environment variables. Pack and
model directories are resolved from `SARATHI_PACKS_ROOT` and
`SARATHI_MODEL_DIR`.
