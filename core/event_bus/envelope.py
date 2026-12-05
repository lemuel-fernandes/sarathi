from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from core.pack_loader.models import VERSION_PATTERN


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope_version: Literal[1] = 1
    event_id: str = Field(min_length=1, max_length=200)
    pack: str = Field(min_length=2, max_length=50)
    event_type: str = Field(min_length=2, max_length=50)
    schema_version: str = Field(pattern=VERSION_PATTERN)
    tenant_id: str = Field(min_length=1, max_length=100)
    ingested_at: datetime
    trace_id: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any]
