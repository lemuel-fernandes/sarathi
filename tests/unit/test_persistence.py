from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.approvals import Approval, ApprovalStatus
from core.decisions import Case, CaseStatus
from core.persistence import (
    PostgresApprovalRepository,
    PostgresCaseRepository,
    build_engine,
    create_schema,
)

NOW = datetime(2026, 12, 5, 14, 0, tzinfo=UTC)


def make_case(case_id: str = "case_1", tenant: str = "tenant-a") -> Case:
    return Case(
        id=case_id,
        tenant_id=tenant,
        pack="payments",
        model="fraud",
        model_version="m1",
        entity_type="transaction",
        entity_id="txn_1",
        priority="high",
        band="high_risk",
        probability=0.99,
        threshold=0.9,
        created_at=NOW,
        updated_at=NOW,
    )


def make_approval(approval_id: str = "appr_1", tenant: str = "tenant-a") -> Approval:
    return Approval(
        id=approval_id,
        tenant_id=tenant,
        pack="payments",
        case_id="case_1",
        action="freeze_device",
        tool="freeze_device",
        args={"device_id": "dev_1"},
        requested_by="investigator",
        request_reason="test",
        created_at=NOW,
    )


@pytest.fixture
def engine(tmp_path: Path):
    engine = build_engine(f"sqlite:///{tmp_path / 'sarathi.db'}")
    create_schema(engine)
    return engine


def test_case_round_trip_and_update(engine) -> None:
    repository = PostgresCaseRepository(engine)
    case = make_case()

    repository.add(case)
    stored = repository.get("tenant-a", "case_1")
    assert stored == case

    updated = case.model_copy(update={"status": CaseStatus.AWAITING_APPROVAL, "updated_at": NOW})
    repository.update(updated)
    assert repository.get("tenant-a", "case_1").status is CaseStatus.AWAITING_APPROVAL


def test_case_list_filters_and_tenant_isolation(engine) -> None:
    repository = PostgresCaseRepository(engine)
    repository.add(make_case("case_1", "tenant-a"))
    repository.add(
        make_case("case_2", "tenant-a").model_copy(update={"status": CaseStatus.RESOLVED})
    )
    repository.add(make_case("case_3", "tenant-b"))

    assert len(repository.list("tenant-a")) == 2
    assert len(repository.list("tenant-a", status=CaseStatus.RESOLVED)) == 1
    assert repository.get("tenant-b", "case_1") is None
    assert len(repository.list("tenant-b")) == 1


def test_duplicate_case_is_rejected(engine) -> None:
    repository = PostgresCaseRepository(engine)
    repository.add(make_case())

    with pytest.raises(ValueError, match="already exists"):
        repository.add(make_case())


def test_approval_round_trip_and_status_filter(engine) -> None:
    repository = PostgresApprovalRepository(engine)
    approval = make_approval()
    repository.add(approval)

    assert repository.get("tenant-a", "appr_1") == approval
    assert repository.list("tenant-a", ApprovalStatus.PENDING) == [approval]

    approved = approval.model_copy(update={"status": ApprovalStatus.APPROVED})
    repository.update(approved)
    assert repository.list("tenant-a", ApprovalStatus.PENDING) == []
    assert repository.get("tenant-a", "appr_1").status is ApprovalStatus.APPROVED
