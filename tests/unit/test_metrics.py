from pathlib import Path

from fastapi.testclient import TestClient

from core.api.app import create_app
from core.config import Settings
from core.observability import configure_tracing

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"


def test_metrics_endpoint_exposes_request_metrics() -> None:
    app = create_app(Settings(packs_root=PACKS_ROOT))
    client = TestClient(app)

    client.get("/v1/packs", headers={"X-Request-ID": "metrics-test"})
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert "sarathi_http_requests_total" in response.text
    assert 'path="/v1/packs"' in response.text


def test_tracing_stays_disabled_without_an_endpoint() -> None:
    assert configure_tracing("sarathi-api", None) is None
