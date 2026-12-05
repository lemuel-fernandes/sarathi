from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from core.pack_loader import Pack
from core.pack_loader.models import NAME_PATTERN


class DecisionConfigError(Exception):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("\n".join(issues))


class DecisionBand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN)
    min_probability: float = Field(ge=0.0, le=1.0)
    action: Literal["open_case", "clear"]
    priority: Literal["low", "normal", "high"]


class DecisionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: str = Field(pattern=r"^1$")
    name: str = Field(pattern=NAME_PATTERN)
    model: str = Field(pattern=NAME_PATTERN)
    bands: list[DecisionBand] = Field(min_length=2)

    @model_validator(mode="after")
    def _validate_bands(self) -> "DecisionPolicy":
        for previous, current in zip(self.bands, self.bands[1:], strict=False):
            if current.min_probability >= previous.min_probability:
                raise ValueError("bands must be ordered from highest to lowest probability")
        if self.bands[-1].min_probability != 0.0:
            raise ValueError("the final band must start at probability 0")
        if not any(band.action == "open_case" for band in self.bands):
            raise ValueError("at least one band must open a case")
        names = [band.name for band in self.bands]
        if len(set(names)) != len(names):
            raise ValueError("band names must be unique")
        return self

    def band_for(self, probability: float) -> DecisionBand:
        for band in self.bands:
            if probability >= band.min_probability:
                return band
        raise ValueError("probability does not match any band")


def load_decision_policy(pack: Pack) -> DecisionPolicy:
    path = pack.path / "policies" / "decision.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise DecisionConfigError([f"{path}: {exc}"]) from exc

    if not isinstance(raw, dict):
        raise DecisionConfigError([f"{path}: expected a mapping"])

    try:
        return DecisionPolicy.model_validate(raw)
    except ValidationError as exc:
        issues = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"])
            issues.append(f"{path}: {location}: {error['msg']}")
        raise DecisionConfigError(issues) from exc


def policy_path(pack: Pack) -> Path:
    return pack.path / "policies" / "decision.yaml"
