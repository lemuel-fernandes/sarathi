import socket
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from core.api.app import create_app
from core.api.health import check_component
from core.config import Settings


@pytest.fixture
def open_port() -> Iterator[int]:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    try:
        yield server.getsockname()[1]
    finally:
        server.close()


def closed_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_check_component_reports_reachable_port(open_port: int) -> None:
    result = check_component(f"127.0.0.1:{open_port}", timeout=0.5)

    assert result.status == "up"
    assert result.detail is None


def test_check_component_reports_closed_port() -> None:
    result = check_component(f"127.0.0.1:{closed_port()}", timeout=0.5)

    assert result.status == "down"
    assert result.detail


def test_health_returns_ok_when_dependencies_are_reachable(open_port: int) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"postgresql://user:pass@127.0.0.1:{open_port}/sarathi",
        redis_url=f"redis://127.0.0.1:{open_port}/0",
        broker_bootstrap=f"PLAINTEXT://127.0.0.1:{open_port}",
    )
    client = TestClient(create_app(settings))

    response = client.get("/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert set(body["components"]) == {"postgres", "redis", "broker"}
    assert body["request_id"]
    assert response.headers["X-Request-ID"] == body["request_id"]


def test_health_returns_degraded_when_a_dependency_is_down(open_port: int) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"postgresql://user:pass@127.0.0.1:{closed_port()}/sarathi",
        redis_url=f"redis://127.0.0.1:{open_port}/0",
        broker_bootstrap=f"PLAINTEXT://127.0.0.1:{open_port}",
    )
    client = TestClient(create_app(settings))

    response = client.get("/v1/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["components"]["postgres"]["status"] == "down"
    assert body["components"]["redis"]["status"] == "up"
