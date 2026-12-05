import re
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from core.pack_loader import Pack
from core.pack_loader.models import NAME_PATTERN

WINDOW_PATTERN = re.compile(r"^([1-9]\d*)([smhd])$")
MAX_WINDOW = timedelta(days=30)
WINDOW_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


class FeatureConfigError(Exception):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("\n".join(issues))


class FeatureKind(str, Enum):
    PASSTHROUGH = "passthrough"
    TIME_PART = "time_part"
    WINDOW_COUNT = "window_count"
    WINDOW_SUM = "window_sum"
    WINDOW_DISTINCT = "window_distinct"


class TimePart(str, Enum):
    HOUR = "hour"
    MINUTE = "minute"
    DAY_OF_WEEK = "day_of_week"


def parse_window(value: str) -> timedelta:
    match = WINDOW_PATTERN.match(value)
    if match is None:
        raise ValueError("window must use a single unit, for example 30m, 1h, or 7d")
    duration = timedelta(**{WINDOW_UNITS[match.group(2)]: int(match.group(1))})
    if duration > MAX_WINDOW:
        raise ValueError("window must be 30 days or less")
    return duration


class FilterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1)
    equals: str | int | float | bool


class FeatureDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN)
    kind: FeatureKind
    source: str | None = None
    window: str | None = None
    group_by: str | None = None
    filter: FilterSpec | None = None
    part: TimePart | None = None
    timezone: str = "UTC"

    @model_validator(mode="after")
    def _validate_kind_fields(self) -> "FeatureDefinition":
        if self.kind is FeatureKind.PASSTHROUGH:
            if not self.source:
                raise ValueError("passthrough requires a source field")
            if self.window or self.group_by or self.filter or self.part:
                raise ValueError("passthrough accepts only name, kind, and source")
        elif self.kind is FeatureKind.TIME_PART:
            if not self.source:
                raise ValueError("time_part requires a source field")
            if self.part is None:
                raise ValueError("time_part requires a part")
            if self.window or self.group_by or self.filter:
                raise ValueError("time_part accepts only source, part, and timezone")
            try:
                ZoneInfo(self.timezone)
            except ZoneInfoNotFoundError as exc:
                raise ValueError(f"unknown timezone '{self.timezone}'") from exc
        else:
            if not self.window or not self.group_by:
                raise ValueError(f"{self.kind.value} requires window and group_by")
            try:
                parse_window(self.window)
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
            if self.kind is FeatureKind.WINDOW_COUNT and self.source:
                raise ValueError("window_count does not take a source field")
            if (
                self.kind in {FeatureKind.WINDOW_SUM, FeatureKind.WINDOW_DISTINCT}
                and not self.source
            ):
                raise ValueError(f"{self.kind.value} requires a source field")
            if self.part:
                raise ValueError("window features do not take a part")
        return self

    def window_duration(self) -> timedelta | None:
        return parse_window(self.window) if self.window else None


class FeatureSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: str = Field(alias="api_version", pattern=r"^1$")
    entity: str = Field(pattern=NAME_PATTERN)
    event_type: str = Field(pattern=NAME_PATTERN)
    timestamp_field: str = Field(default="occurred_at", min_length=1)
    entity_id_field: str | None = Field(default=None, min_length=1)
    features: list[FeatureDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_feature_names(self) -> "FeatureSet":
        names = [feature.name for feature in self.features]
        duplicates = {name for name in names if names.count(name) > 1}
        if duplicates:
            raise ValueError(f"duplicate feature names: {', '.join(sorted(duplicates))}")
        return self


@dataclass(frozen=True)
class PackFeatureSet:
    pack: str
    config: FeatureSet


def load_feature_set(path: Path) -> FeatureSet:
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise FeatureConfigError([f"{path}: {exc}"]) from exc

    if not isinstance(raw, dict):
        raise FeatureConfigError([f"{path}: expected a mapping"])

    try:
        return FeatureSet.model_validate(raw)
    except ValidationError as exc:
        issues = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"])
            issues.append(f"{path}: {location}: {error['msg']}")
        raise FeatureConfigError(issues) from exc


def load_pack_feature_sets(pack: Pack) -> list[PackFeatureSet]:
    features_dir = pack.path / "features"
    files = sorted([*features_dir.glob("*.yaml"), *features_dir.glob("*.yml")])
    if not files:
        raise FeatureConfigError([f"{features_dir}: no feature files found"])
    return [PackFeatureSet(pack=pack.name, config=load_feature_set(path)) for path in files]
