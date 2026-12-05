from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core.decisions import (
    Case,
    CaseRepository,
    CaseStatus,
    Decision,
    DecisionConfigError,
    DecisionInput,
    DecisionService,
)
from core.inference import InferenceError, ModelArtifactError
from core.inference.registry import ModelRegistryError
from core.observability import CASE_COUNT, DECISION_COUNT

router = APIRouter(prefix="/v1")

TenantHeader = Annotated[str, Header(alias="X-Tenant-ID", min_length=1)]


class DecisionRequest(BaseModel):
    pack: str = Field(min_length=1)
    model: str = Field(default="fraud", min_length=1)
    entity_type: str = Field(default="transaction", min_length=1)
    entity_id: str = Field(min_length=1)
    event_id: str | None = None
    features: dict[str, object] = Field(min_length=1)


class DecisionResponse(Decision):
    request_id: str


class CaseList(BaseModel):
    cases: list[Case]


@router.post("/decisions", response_model=DecisionResponse)
def decide(payload: DecisionRequest, request: Request, tenant_id: TenantHeader) -> DecisionResponse:
    service: DecisionService = request.app.state.decision_service
    item = DecisionInput(tenant_id=tenant_id, **payload.model_dump())
    try:
        decision = service.decide(item)
    except ModelRegistryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModelArtifactError as exc:
        raise HTTPException(
            status_code=503, detail=f"model '{payload.pack}/{payload.model}' unavailable"
        ) from exc
    except InferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DecisionConfigError as exc:
        raise HTTPException(status_code=500, detail="decision policy unavailable") from exc

    DECISION_COUNT.labels(action=decision.action, band=decision.band).inc()
    if decision.case is not None:
        CASE_COUNT.labels(priority=decision.case.priority).inc()

    return DecisionResponse(
        request_id=getattr(request.state, "request_id", ""), **decision.model_dump()
    )


@router.get("/cases", response_model=CaseList)
def list_cases(
    request: Request,
    tenant_id: TenantHeader,
    status: Annotated[CaseStatus | None, Query()] = None,
    pack: Annotated[str | None, Query()] = None,
) -> CaseList:
    repository: CaseRepository = request.app.state.case_repository
    return CaseList(cases=repository.list(tenant_id, status=status, pack=pack))


@router.get("/cases/{case_id}", response_model=Case)
def get_case(case_id: str, request: Request, tenant_id: TenantHeader) -> Case:
    repository: CaseRepository = request.app.state.case_repository
    case = repository.get(tenant_id, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    return case
