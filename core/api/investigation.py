from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request

from core.agents import (
    InvestigationConfigError,
    InvestigationConflictError,
    InvestigationNotFoundError,
    InvestigationOutcome,
    InvestigationService,
)
from core.approvals import (
    Approval,
    ApprovalConflictError,
    ApprovalDecision,
    ApprovalError,
    ApprovalNotFoundError,
    ApprovalRepository,
    ApprovalService,
    ApprovalStatus,
)
from core.observability import APPROVAL_COUNT, INVESTIGATION_COUNT

router = APIRouter(prefix="/v1")

TenantHeader = Annotated[str, Header(alias="X-Tenant-ID", min_length=1)]


class InvestigationResponse(InvestigationOutcome):
    request_id: str


@router.post("/cases/{case_id}/investigate", response_model=InvestigationResponse)
def investigate(case_id: str, request: Request, tenant_id: TenantHeader) -> InvestigationResponse:
    service: InvestigationService = request.app.state.investigation_service
    try:
        outcome = service.investigate(tenant_id, case_id)
    except InvestigationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvestigationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvestigationConfigError as exc:
        raise HTTPException(status_code=500, detail="agent configuration failed") from exc

    if outcome.case.investigation is not None:
        INVESTIGATION_COUNT.labels(recommendation=outcome.case.investigation.recommendation).inc()
    return InvestigationResponse(
        request_id=getattr(request.state, "request_id", ""), **outcome.model_dump()
    )


@router.get("/approvals", response_model=list[Approval])
def list_approvals(
    request: Request,
    tenant_id: TenantHeader,
    status: Annotated[ApprovalStatus | None, Query()] = None,
) -> list[Approval]:
    repository: ApprovalRepository = request.app.state.approval_repository
    return repository.list(tenant_id, status=status)


@router.post("/approvals/{approval_id}/decision", response_model=Approval)
def decide_approval(
    approval_id: str,
    decision: ApprovalDecision,
    request: Request,
    tenant_id: TenantHeader,
) -> Approval:
    service: ApprovalService = request.app.state.approval_service
    try:
        result = service.decide(tenant_id, approval_id, decision)
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ApprovalConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    APPROVAL_COUNT.labels(status=result.status.value).inc()
    return result
