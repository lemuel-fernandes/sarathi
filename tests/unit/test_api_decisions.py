import json
import shutil
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pytest
from fastapi.testclient import TestClient

from core.api.app import create_app
from core.config import Settings
from core.inference import ModelMetadata

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
FEATURES = ["amount_paise", "hour_of_day"]


def write_model_artifact(model_dir: Path) -> None:
    samples = np.array(
        [
            [1000, 12],
            [5000, 14],
            [9000, 18],
            [20000, 11],
            [800000, 2],
            [950000, 3],
            [700000, 1],
            [850000, 4],
        ],
        dtype=float,
    )
    labels = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    booster = lgb.train(
        {
            "objective": "binary",
            "verbosity": -1,
            "num_threads": 1,
            "seed": 3,
            "min_data_in_leaf": 1,
        },
        lgb.Dataset(samples, label=labels),
        num_boost_round=10,
    )
    model_dir.mkdir(parents=True)
    booster.save_model(str(model_dir / "model.txt"))
    metadata = ModelMetadata(
        model_version="test-run",
        created_at="2026-12-05T10:00:00+00:00",
        pack="payments",
        event_type="payment",
        feature_names=FEATURES,
        threshold=0.5,
        mlflow_run_id="test-run",
        test_metrics={},
    )
    (model_dir / "metadata.json").write_text(
        json.dumps(metadata.model_dump(), indent=2), encoding="utf-8"
    )


def write_pack_data(root: Path) -> None:
    directory = root / "packs" / "payments"
    directory.mkdir(parents=True)
    event = {
        "event_id": "evt_1",
        "transaction_id": "txn_1",
        "event_type": "payment",
        "occurred_at": "2026-09-01T02:00:00+05:30",
        "amount_paise": 9_000_000,
        "currency": "INR",
        "status": "success",
        "channel": "upi",
        "payer_account_id": "acct_0123456789",
        "merchant_id": "mer_1",
        "device_id": "dev_1",
    }
    (directory / "events.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
    (directory / "devices.jsonl").write_text(
        json.dumps({"device_id": "dev_1", "platform": "android", "is_rooted": True}) + "\n",
        encoding="utf-8",
    )
    (directory / "merchants.jsonl").write_text(
        json.dumps({"merchant_id": "mer_1", "account_age_days": 500}) + "\n",
        encoding="utf-8",
    )


def write_test_packs(root: Path) -> Path:
    packs_root = root / "packs"
    pack_dir = packs_root / "payments"
    shutil.copytree(PACKS_ROOT / "payments", pack_dir)
    (pack_dir / "policies" / "decision.yaml").write_text(
        (
            'api_version: "1"\n'
            "name: fraud_review\n"
            "model: fraud\n"
            "bands:\n"
            "  - name: high_risk\n"
            "    min_probability: 0.8\n"
            "    action: open_case\n"
            "    priority: high\n"
            "  - name: elevated_risk\n"
            "    min_probability: 0.5\n"
            "    action: open_case\n"
            "    priority: normal\n"
            "  - name: clear\n"
            "    min_probability: 0.0\n"
            "    action: clear\n"
            "    priority: low\n"
        ),
        encoding="utf-8",
    )
    return packs_root


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    packs_root = write_test_packs(tmp_path)
    model_dir = tmp_path / "models"
    write_model_artifact(model_dir / "payments" / "fraud")
    write_pack_data(tmp_path / "data")
    app = create_app(
        Settings(
            packs_root=packs_root,
            model_dir=model_dir,
            data_dir=tmp_path / "data",
        )
    )
    return TestClient(app)


def test_decision_opens_and_reads_case(client: TestClient) -> None:
    response = client.post(
        "/v1/decisions",
        headers={"X-Tenant-ID": "tenant-a"},
        json={
            "pack": "payments",
            "entity_id": "txn_1",
            "event_id": "evt_1",
            "features": {"amount_paise": 900000, "hour_of_day": 2},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "open_case"
    assert body["case"]["tenant_id"] == "tenant-a"
    case_id = body["case"]["id"]

    fetched = client.get(f"/v1/cases/{case_id}", headers={"X-Tenant-ID": "tenant-a"})
    assert fetched.status_code == 200
    assert fetched.json()["id"] == case_id

    listed = client.get("/v1/cases", headers={"X-Tenant-ID": "tenant-a"})
    assert listed.status_code == 200
    assert [case["id"] for case in listed.json()["cases"]] == [case_id]

    other_tenant = client.get(f"/v1/cases/{case_id}", headers={"X-Tenant-ID": "tenant-b"})
    assert other_tenant.status_code == 404


def test_low_score_returns_clear(client: TestClient) -> None:
    response = client.post(
        "/v1/decisions",
        headers={"X-Tenant-ID": "tenant-a"},
        json={
            "pack": "payments",
            "entity_id": "txn_2",
            "features": {"amount_paise": 100, "hour_of_day": 12},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "clear"
    assert body["case"] is None


def test_investigation_and_approval_flow(client: TestClient) -> None:
    decision = client.post(
        "/v1/decisions",
        headers={"X-Tenant-ID": "tenant-a"},
        json={
            "pack": "payments",
            "entity_id": "txn_1",
            "event_id": "evt_1",
            "features": {"amount_paise": 9_000_000, "hour_of_day": 2},
        },
    )
    assert decision.status_code == 200
    case = decision.json()["case"]
    assert case is not None

    investigated = client.post(
        f"/v1/cases/{case['id']}/investigate",
        headers={"X-Tenant-ID": "tenant-a"},
    )
    assert investigated.status_code == 200
    body = investigated.json()
    assert body["case"]["status"] == "awaiting_approval"
    assert body["approval"]["status"] == "pending"
    citations = body["case"]["investigation"]["citations"]
    assert any(citation["document_id"] == "PAY-FRD-002" for citation in citations)

    approval_id = body["approval"]["id"]
    decided = client.post(
        f"/v1/approvals/{approval_id}/decision",
        headers={"X-Tenant-ID": "tenant-a"},
        json={"approved": True, "actor": "reviewer@example.com"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "approved"

    resolved = client.get(f"/v1/cases/{case['id']}", headers={"X-Tenant-ID": "tenant-a"})
    assert resolved.json()["status"] == "resolved"


def test_decision_requires_tenant_header(client: TestClient) -> None:
    response = client.post(
        "/v1/decisions",
        json={
            "pack": "payments",
            "entity_id": "txn_1",
            "features": {"amount_paise": 100, "hour_of_day": 12},
        },
    )

    assert response.status_code == 422
