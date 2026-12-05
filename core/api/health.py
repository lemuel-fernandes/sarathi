import socket
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from core import __version__
from core.config import Settings

DEFAULT_PORTS = {
    "postgresql": 5432,
    "postgres": 5432,
    "redis": 6379,
    "kafka": 9092,
    "redpanda": 9092,
}


class ComponentStatus(BaseModel):
    status: Literal["up", "down"]
    latency_ms: float
    detail: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    request_id: str
    components: dict[str, ComponentStatus]


def split_target(target: str) -> tuple[str | None, int | None]:
    address = target.split(",")[0].strip()
    if "://" in address:
        parsed = urlsplit(address)
        scheme = parsed.scheme.lower().split("+")[0]
        port = parsed.port or DEFAULT_PORTS.get(scheme)
        return parsed.hostname, port

    host, separator, port_text = address.rpartition(":")
    if not separator or not host:
        return address or None, None
    try:
        return host, int(port_text)
    except ValueError:
        return host or None, None


def check_component(target: str, timeout: float) -> ComponentStatus:
    host, port = split_target(target)
    if not host or not port:
        return ComponentStatus(status="down", latency_ms=0.0, detail="invalid address")

    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as exc:
        elapsed = (time.perf_counter() - started) * 1000
        return ComponentStatus(status="down", latency_ms=round(elapsed, 1), detail=str(exc))

    elapsed = (time.perf_counter() - started) * 1000
    return ComponentStatus(status="up", latency_ms=round(elapsed, 1))


router = APIRouter()


@router.get("/v1/health", response_model=HealthResponse)
def health(request: Request, response: Response) -> HealthResponse:
    settings: Settings = request.app.state.settings
    components = {
        "postgres": check_component(settings.database_url, settings.health_check_timeout_seconds),
        "redis": check_component(settings.redis_url, settings.health_check_timeout_seconds),
        "broker": check_component(settings.broker_bootstrap, settings.health_check_timeout_seconds),
    }
    healthy = all(component.status == "up" for component in components.values())
    if not healthy:
        response.status_code = 503

    return HealthResponse(
        status="ok" if healthy else "degraded",
        version=__version__,
        request_id=getattr(request.state, "request_id", ""),
        components=components,
    )
