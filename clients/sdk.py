from typing import Any

import httpx


class SarathiAPIError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"{status_code}: {detail}")


class SarathiClient:
    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout, transport=transport
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "SarathiClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        tenant: str | None = None,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        headers = {"X-Tenant-ID": tenant} if tenant else {}
        response = self._client.request(method, path, headers=headers, json=payload, params=params)
        if response.is_error:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise SarathiAPIError(response.status_code, str(detail))
        return response.json()

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/v1/health")

    def packs(self) -> dict[str, Any]:
        return self._request("GET", "/v1/packs")

    def model(self, pack: str, model: str = "fraud") -> dict[str, Any]:
        return self._request("GET", f"/v1/models/{pack}/{model}")

    def score(
        self,
        pack: str,
        features: dict[str, Any],
        model: str = "fraud",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/v1/score",
            payload={"pack": pack, "model": model, "features": features},
        )

    def decide(
        self,
        tenant: str,
        pack: str,
        entity_id: str,
        features: dict[str, Any],
        model: str = "fraud",
        entity_type: str = "transaction",
        event_id: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            "pack": pack,
            "model": model,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "event_id": event_id,
            "features": features,
        }
        return self._request("POST", "/v1/decisions", tenant=tenant, payload=payload)

    def cases(
        self,
        tenant: str,
        status: str | None = None,
        pack: str | None = None,
    ) -> dict[str, Any]:
        params = {name: value for name, value in {"status": status, "pack": pack}.items() if value}
        return self._request("GET", "/v1/cases", tenant=tenant, params=params)

    def case(self, tenant: str, case_id: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/cases/{case_id}", tenant=tenant)

    def investigate(self, tenant: str, case_id: str) -> dict[str, Any]:
        return self._request("POST", f"/v1/cases/{case_id}/investigate", tenant=tenant)

    def approvals(self, tenant: str, status: str | None = None) -> Any:
        params = {"status": status} if status else None
        return self._request("GET", "/v1/approvals", tenant=tenant, params=params)

    def decide_approval(
        self,
        tenant: str,
        approval_id: str,
        approved: bool,
        actor: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/approvals/{approval_id}/decision",
            tenant=tenant,
            payload={"approved": approved, "actor": actor, "reason": reason},
        )
