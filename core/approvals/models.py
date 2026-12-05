from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    tenant_id: str
    pack: str
    case_id: str
    action: str
    tool: str
    args: dict[str, Any]
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_by: str
    request_reason: str
    created_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_reason: str | None = None


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool
    actor: str = Field(min_length=1)
    reason: str | None = None
