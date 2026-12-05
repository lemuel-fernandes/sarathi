from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class DeadLetterReason(str, Enum):
    INVALID_JSON = "invalid_json"
    INVALID_ENVELOPE = "invalid_envelope"
    UNKNOWN_TOPIC = "unknown_topic"
    TOPIC_MISMATCH = "topic_mismatch"
    UNSUPPORTED_SCHEMA_VERSION = "unsupported_schema_version"
    SCHEMA_VALIDATION_FAILED = "schema_validation_failed"
    HANDLER_ERROR = "handler_error"


class DeadLetter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    failed_at: datetime
    error_reason: DeadLetterReason
    error_detail: str
    original_topic: str
    original_key: str | None = None
    event_id: str | None = None
    schema_version: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    raw_value: str
