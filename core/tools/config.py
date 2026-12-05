import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from core.pack_loader import Pack
from core.pack_loader.models import NAME_PATTERN


class ToolConfigError(Exception):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("\n".join(issues))


class ToolSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN)
    description: str = Field(min_length=1)
    read_only: bool
    requires_approval: bool = False

    @model_validator(mode="after")
    def _validate_safety(self) -> "ToolSpec":
        if not self.read_only and not self.requires_approval:
            raise ValueError("write tools must require approval")
        return self


class ToolConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: str = Field(pattern=r"^1$")
    tools: list[ToolSpec] = Field(min_length=1)

    def get(self, name: str) -> ToolSpec | None:
        for tool in self.tools:
            if tool.name == name:
                return tool
        return None

    @model_validator(mode="after")
    def _validate_names(self) -> "ToolConfig":
        names = [tool.name for tool in self.tools]
        duplicates = {name for name in names if names.count(name) > 1}
        if duplicates:
            raise ValueError(f"duplicate tool names: {', '.join(sorted(duplicates))}")
        return self


def load_tool_config(pack: Pack) -> ToolConfig:
    path = pack.path / "tools" / "tools.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ToolConfigError([f"{path}: {exc}"]) from exc
    if not isinstance(raw, dict):
        raise ToolConfigError([f"{path}: expected a mapping"])
    try:
        return ToolConfig.model_validate(raw)
    except ValidationError as exc:
        issues = [
            f"{path}: {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
        raise ToolConfigError(issues) from exc
