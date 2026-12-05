from collections.abc import Iterable

from core.approvals.models import Approval, ApprovalStatus


class ApprovalRepository:
    def add(self, approval: Approval) -> None:
        raise NotImplementedError

    def update(self, approval: Approval) -> None:
        raise NotImplementedError

    def get(self, tenant_id: str, approval_id: str) -> Approval | None:
        raise NotImplementedError

    def list(self, tenant_id: str, status: ApprovalStatus | None = None) -> list[Approval]:
        raise NotImplementedError


class InMemoryApprovalRepository(ApprovalRepository):
    def __init__(self, approvals: Iterable[Approval] = ()) -> None:
        self._approvals: dict[tuple[str, str], Approval] = {}
        for approval in approvals:
            self.add(approval)

    def add(self, approval: Approval) -> None:
        key = (approval.tenant_id, approval.id)
        if key in self._approvals:
            raise ValueError(f"approval '{approval.id}' already exists")
        self._approvals[key] = approval

    def update(self, approval: Approval) -> None:
        key = (approval.tenant_id, approval.id)
        if key not in self._approvals:
            raise ValueError(f"approval '{approval.id}' does not exist")
        self._approvals[key] = approval

    def get(self, tenant_id: str, approval_id: str) -> Approval | None:
        return self._approvals.get((tenant_id, approval_id))

    def list(self, tenant_id: str, status: ApprovalStatus | None = None) -> list[Approval]:
        approvals = [
            approval
            for (tenant, _), approval in self._approvals.items()
            if tenant == tenant_id and (status is None or approval.status is status)
        ]
        return sorted(
            approvals, key=lambda approval: (approval.created_at, approval.id), reverse=True
        )
