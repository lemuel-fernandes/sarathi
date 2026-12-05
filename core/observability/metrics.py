import time

from prometheus_client import Counter, Histogram
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

REQUEST_COUNT = Counter(
    "sarathi_http_requests_total",
    "HTTP requests by method, route, and status.",
    ["method", "path", "status"],
)
REQUEST_LATENCY = Histogram(
    "sarathi_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
DECISION_COUNT = Counter(
    "sarathi_decisions_total",
    "Decisions by action and band.",
    ["action", "band"],
)
CASE_COUNT = Counter(
    "sarathi_cases_opened_total",
    "Cases opened by priority.",
    ["priority"],
)
INVESTIGATION_COUNT = Counter(
    "sarathi_investigations_total",
    "Investigations by recommendation.",
    ["recommendation"],
)
APPROVAL_COUNT = Counter(
    "sarathi_approvals_total",
    "Approval decisions by status.",
    ["status"],
)


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        elapsed = time.perf_counter() - started
        REQUEST_COUNT.labels(
            method=request.method, path=path, status=str(response.status_code)
        ).inc()
        REQUEST_LATENCY.labels(method=request.method, path=path).observe(elapsed)
        return response
