import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from core.approvals.models import Approval, ApprovalDecision, ApprovalStatus
from core.approvals.repository import ApprovalRepository
from core.decisions.models import AuditEntry, CaseStatus
from core.decisions.repository import CaseRepository
from core.pack_loader import PackRegistry
from core.tools.service import ToolExecutionError, ToolService


class ApprovalError(Exception):
    pass


class ApprovalNotFoundError(ApprovalError):
    pass


class ApprovalConflictError(ApprovalError):
    pass


class ApprovalService:
    def __init__(
        self,
        repository: ApprovalRepository,
        case_repository: CaseRepository,
        tool_service: ToolService,
        packs: PackRegistry,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._cases = case_repository
        self._tools = tool_service
        self._packs = packs
        self._clock = clock or (lambda: datetime.now(UTC))

    def request(
        self,
        tenant_id: str,
        pack: str,
        case_id: str,
        tool: str,
        args: dict[str, object],
        requested_by: str,
        request_reason: str,
    ) -> Approval:
        now = self._clock()
        approval = Approval(
            id=f"appr_{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            pack=pack,
            case_id=case_id,
            action=tool,
            tool=tool,
            args=args,
            requested_by=requested_by,
            request_reason=request_reason,
            created_at=now,
        )
        self._repository.add(approval)
        return approval

    def decide(self, tenant_id: str, approval_id: str, decision: ApprovalDecision) -> Approval:
        approval = self._repository.get(tenant_id, approval_id)
        if approval is None:
            raise ApprovalNotFoundError("approval not found")
        if approval.status is not ApprovalStatus.PENDING:
            raise ApprovalConflictError("approval is already decided")
        if not decision.approved and (decision.reason is None or len(decision.reason.strip()) < 10):
            raise ApprovalError("rejection requires a reason of at least 10 characters")

        case = self._cases.get(tenant_id, approval.case_id)
        if case is None:
            raise ApprovalNotFoundError("case not found")

        now = self._clock()
        status = ApprovalStatus.REJECTED
        if decision.approved:
            pack = self._packs.get(approval.pack)
            try:
                self._tools.execute_approved(pack, approval.tool, approval.args)
            except ToolExecutionError as exc:
                raise ApprovalConflictError(str(exc)) from exc
            status = ApprovalStatus.APPROVED

        updated = approval.model_copy(
            update={
                "status": status,
                "decided_at": now,
                "decided_by": decision.actor,
                "decision_reason": decision.reason,
            }
        )
        self._repository.update(updated)

        case_status = CaseStatus.RESOLVED if decision.approved else CaseStatus.IN_REVIEW
        detail = f"{status.value} action '{approval.tool}' by {decision.actor}"
        self._cases.update(
            case.model_copy(
                update={
                    "status": case_status,
                    "updated_at": now,
                    "audit": [
                        *case.audit,
                        AuditEntry(
                            timestamp=now,
                            actor=decision.actor,
                            action=f"approval_{status.value}",
                            detail=detail,
                        ),
                    ],
                }
            )
        )
        return updated
