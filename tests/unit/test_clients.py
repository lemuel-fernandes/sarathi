import json

import httpx
import pytest

from clients import cli
from clients.sdk import SarathiAPIError, SarathiClient


def test_client_sends_tenant_and_payload() -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["tenant"] = request.headers.get("X-Tenant-ID")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "action": "clear",
                "band": "clear",
                "priority": "low",
                "probability": 0.1,
                "threshold": 0.9,
                "model_version": "m1",
                "case": None,
            },
        )

    with SarathiClient(transport=httpx.MockTransport(handler)) as client:
        result = client.decide(
            "tenant-a",
            "payments",
            "txn_1",
            {"amount_paise": 100},
            event_id="evt_1",
        )

    assert result["action"] == "clear"
    assert captured["tenant"] == "tenant-a"
    assert captured["body"]["entity_id"] == "txn_1"
    assert captured["body"]["event_id"] == "evt_1"
    assert captured["body"]["features"] == {"amount_paise": 100}


def test_client_raises_api_error_with_detail() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(404, json={"detail": "case not found"})
    )

    with SarathiClient(transport=transport) as client:
        with pytest.raises(SarathiAPIError) as error:
            client.case("tenant-a", "case_1")

    assert error.value.status_code == 404
    assert error.value.detail == "case not found"


def test_cli_prints_json(monkeypatch, capsys) -> None:
    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            pass

        def health(self):
            return {"status": "ok"}

    monkeypatch.setattr(cli, "SarathiClient", FakeClient)

    assert cli.main(["health"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok"}
