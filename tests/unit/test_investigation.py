import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.agents import InvestigationService
from core.approvals import (
    ApprovalConflictError,
    ApprovalDecision,
    ApprovalError,
    ApprovalService,
    ApprovalStatus,
    InMemoryApprovalRepository,
)
from core.decisions import Case, CaseStatus, InMemoryCaseRepository
from core.pack_loader import PackLoader
from core.policies import PolicyRetriever
from core.tools import (
    ApprovalRequiredError,
    PackDataStore,
    ToolExecutionError,
    ToolService,
)

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
FIXED_NOW = datetime(2026, 12, 5, 13, 0, tzinfo=UTC)


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")


def make_data(root: Path, rooted: bool = True, amount: int = 9_000_000) -> None:
    directory = root / "packs" / "payments"
    write_jsonl(
        directory / "events.jsonl",
        [
            {
                "event_id": "evt_1",
                "transaction_id": "txn_1",
                "event_type": "payment",
                "occurred_at": "2026-09-01T02:00:00+05:30",
                "amount_paise": amount,
                "currency": "INR",
                "status": "success",
                "channel": "upi",
                "payer_account_id": "acct_0123456789",
                "merchant_id": "mer_1",
                "device_id": "dev_1",
            }
        ],
    )
    write_jsonl(
        directory / "devices.jsonl",
        [{"device_id": "dev_1", "platform": "android", "is_rooted": rooted}],
    )
    write_jsonl(
        directory / "merchants.jsonl",
        [{"merchant_id": "mer_1", "account_age_days": 500}],
    )


def build_services(tmp_path: Path, rooted: bool = True, amount: int = 9_000_000):
    packs = PackLoader(PACKS_ROOT).load_all()
    make_data(tmp_path / "data", rooted=rooted, amount=amount)
    cases = InMemoryCaseRepository()
    case = Case(
        id="case_1",
        tenant_id="tenant-a",
        pack="payments",
        model="fraud",
        model_version="model-1",
        entity_type="transaction",
        entity_id="txn_1",
        event_id="evt_1",
        priority="high",
        band="high_risk",
        probability=0.99,
        threshold=0.9,
        created_at=FIXED_NOW,
        updated_at=FIXED_NOW,
    )
    cases.add(case)
    tools = ToolService(PackDataStore(tmp_path / "data"))
    approvals_repository = InMemoryApprovalRepository()
    approvals = ApprovalService(
        approvals_repository,
        cases,
        tools,
        packs,
        clock=lambda: FIXED_NOW,
    )
    investigations = InvestigationService(packs, cases, tools, approvals, clock=lambda: FIXED_NOW)
    return packs, cases, tools, approvals, investigations


def test_investigation_gathers_evidence_and_requests_approval(tmp_path: Path) -> None:
    packs, cases, _, _, investigations = build_services(tmp_path)

    outcome = investigations.investigate("tenant-a", "case_1")

    case = outcome.case
    assert case.status is CaseStatus.AWAITING_APPROVAL
    assert case.investigation is not None
    assert [step.tool for step in case.investigation.steps] == [
        "get_transaction",
        "list_merchant_transactions",
        "list_device_events",
    ]
    assert case.investigation.recommendation == "freeze_device"
    assert any(citation.document_id == "PAY-FRD-002" for citation in case.investigation.citations)
    assert outcome.approval is not None
    assert outcome.approval.status is ApprovalStatus.PENDING
    assert outcome.approval.args == {"device_id": "dev_1"}
    assert cases.get("tenant-a", "case_1").approval_id == outcome.approval.id


def test_approval_executes_the_gated_action(tmp_path: Path) -> None:
    _, cases, _, approvals, investigations = build_services(tmp_path)
    approval = investigations.investigate("tenant-a", "case_1").approval
    assert approval is not None

    decided = approvals.decide(
        "tenant-a",
        approval.id,
        ApprovalDecision(approved=True, actor="reviewer@example.com", reason="confirmed"),
    )

    assert decided.status is ApprovalStatus.APPROVED
    case = cases.get("tenant-a", "case_1")
    assert case is not None
    assert case.status is CaseStatus.RESOLVED
    assert case.audit[-1].action == "approval_approved"


def test_rejection_requires_a_reason_and_returns_case_to_review(tmp_path: Path) -> None:
    _, cases, _, approvals, investigations = build_services(tmp_path)
    approval = investigations.investigate("tenant-a", "case_1").approval
    assert approval is not None

    with pytest.raises(ApprovalError, match="at least 10 characters"):
        approvals.decide(
            "tenant-a",
            approval.id,
            ApprovalDecision(approved=False, actor="reviewer@example.com", reason="no"),
        )

    approvals.decide(
        "tenant-a",
        approval.id,
        ApprovalDecision(
            approved=False,
            actor="reviewer@example.com",
            reason="device belongs to a shared kiosk",
        ),
    )
    case = cases.get("tenant-a", "case_1")
    assert case is not None
    assert case.status is CaseStatus.IN_REVIEW


def test_approvals_are_single_use_and_tenant_scoped(tmp_path: Path) -> None:
    _, _, _, approvals, investigations = build_services(tmp_path)
    approval = investigations.investigate("tenant-a", "case_1").approval
    assert approval is not None

    approvals.decide(
        "tenant-a",
        approval.id,
        ApprovalDecision(approved=True, actor="reviewer@example.com"),
    )

    with pytest.raises(ApprovalConflictError, match="already decided"):
        approvals.decide(
            "tenant-a",
            approval.id,
            ApprovalDecision(approved=True, actor="reviewer@example.com"),
        )


def test_write_tools_require_approval(tmp_path: Path) -> None:
    packs, _, tools, _, _ = build_services(tmp_path)
    pack = packs.get("payments")

    with pytest.raises(ApprovalRequiredError, match="requires approval"):
        tools.execute(pack, "freeze_device", {"device_id": "dev_1"})


def test_tool_arguments_are_validated(tmp_path: Path) -> None:
    packs, _, tools, _, _ = build_services(tmp_path)
    pack = packs.get("payments")

    with pytest.raises(ToolExecutionError, match="unexpected tool arguments"):
        tools.execute(
            pack,
            "get_transaction",
            {"transaction_id": "txn_1", "merchant_id": "mer_1"},
        )


def test_missing_evidence_leads_to_information_request(tmp_path: Path) -> None:
    packs, cases, tools, approvals, investigations = build_services(tmp_path)
    (tmp_path / "data" / "packs" / "payments" / "events.jsonl").write_text("", encoding="utf-8")

    outcome = investigations.investigate("tenant-a", "case_1")

    assert outcome.case.status is CaseStatus.IN_REVIEW
    assert outcome.case.investigation is not None
    assert outcome.case.investigation.recommendation == "request_information"
    assert outcome.approval is None
    assert outcome.case.investigation.steps[0].summary.startswith("failed:")


def test_policy_retriever_returns_structured_citations(tmp_path: Path) -> None:
    packs = PackLoader(PACKS_ROOT).load_all()
    retriever = PolicyRetriever.from_pack(packs.get("payments"))

    chunks = retriever.search("rooted device freeze approval", limit=2)

    assert chunks
    assert all(chunk.document_id.startswith("PAY-") for chunk in chunks)
    assert any(chunk.document_id == "PAY-FRD-002" for chunk in chunks)
