from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CaseStatus(str, Enum):
    OPEN = "open"
    IN_REVIEW = "in_review"
    AWAITING_APPROVAL = "awaiting_approval"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class CaseReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: str
    value: float
    contribution: float


class AuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: datetime
    actor: str
    action: str
    detail: str


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    tenant_id: str
    pack: str
    model: str
    model_version: str
    entity_type: str
    entity_id: str
    event_id: str | None = None
    status: CaseStatus = CaseStatus.OPEN
    priority: Literal["low", "normal", "high"]
    band: str
    probability: float
    threshold: float
    reasons: list[CaseReason] = Field(default_factory=list)
    audit: list[AuditEntry] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["open_case", "clear"]
    band: str
    priority: Literal["low", "normal", "high"]
    probability: float
    threshold: float
    model_version: str
    case: Case | None = None


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(min_length=1)
    pack: str = Field(min_length=1)
    model: str = Field(default="fraud", min_length=1)
    entity_type: str = Field(default="transaction", min_length=1)
    entity_id: str = Field(min_length=1)
    event_id: str | None = None
    features: dict[str, Any] = Field(min_length=1)
