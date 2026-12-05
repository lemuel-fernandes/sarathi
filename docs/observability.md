# Observability

The API exposes Prometheus metrics at `/metrics` and emits JSON logs with request
ids. Docker Compose includes Prometheus and Grafana with a provisioned dashboard.

## Metrics

| Metric | Labels | Meaning |
| --- | --- | --- |
| `sarathi_http_requests_total` | method, path, status | Request count |
| `sarathi_http_request_duration_seconds` | method, path | Request latency histogram |
| `sarathi_decisions_total` | action, band | Decisions by outcome |
| `sarathi_cases_opened_total` | priority | Cases opened |
| `sarathi_investigations_total` | recommendation | Investigation outcomes |
| `sarathi_approvals_total` | status | Approval decisions |

Paths use the matched route template, so `/v1/cases/{case_id}` does not create a
series per case. `/metrics` is excluded from the OpenAPI schema.

## Local stack

```sh
cp .env.example .env
make up
```

- Prometheus: http://localhost:9090
- Grafana: http://localhost:3000
- Jaeger: http://localhost:16686
- API metrics: http://localhost:8000/metrics

Grafana requires `GRAFANA_ADMIN_PASSWORD`; the example file sets a development
placeholder. The provisioned datasource points at Prometheus, and the `Sarathi`
dashboard shows request rate, p95 latency, decisions, and investigations. The
dashboard is read-only.

Scrape configuration is in `infra/prometheus/prometheus.yml`. Panels use the
`prometheus` datasource uid and provisioned `Sarathi` folder.

## Logs

The API writes one JSON object per line with level, logger, message, timestamp,
and request context. Client `X-Request-ID` headers are preserved in responses;
the request id is available to handlers through `request.state`.

## Tracing

Set `SARATHI_OTEL_ENDPOINT` to an OTLP HTTP trace endpoint to enable FastAPI
instrumentation. Compose points it at Jaeger (`http://jaeger:4318/v1/traces`).
The service name comes from `SARATHI_OTEL_SERVICE_NAME`; when the endpoint is
empty, tracing is not initialised.

## Limits

- No alert rules, SLO burn-rate dashboards, or on-call runbooks are included.
- Metrics are per process; a multi-replica deployment needs Prometheus to scrape
  every pod and aggregate across instances.
