from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from core.pack_loader import Pack
from core.pack_loader.models import NAME_PATTERN


class AgentConfigError(Exception):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("\n".join(issues))


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(pattern=NAME_PATTERN)
    result: str | None = Field(default=None, pattern=NAME_PATTERN)
    args: dict[str, Any] = Field(default_factory=dict)


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    equals: str | int | float | bool | None = None
    gte: float | None = None

    @model_validator(mode="after")
    def _validate_operator(self) -> "Condition":
        if (self.equals is None) == (self.gte is None):
            raise ValueError("a condition needs exactly one of equals or gte")
        return self


class Escalation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(pattern=NAME_PATTERN)
    args: dict[str, Any] = Field(default_factory=dict)
    when: list[Condition] = Field(min_length=1)
    reason: str = Field(min_length=1)


class AgentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN)
    role: str = Field(min_length=1)
    max_steps: int = Field(ge=1, le=20)
    policy: str | None = None
    tools: list[str] = Field(default_factory=list)
    specialists: list[str] = Field(default_factory=list)
    plan: list[PlanStep] = Field(default_factory=list)
    escalation: Escalation | None = None


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: str = Field(pattern=r"^1$")
    agents: list[AgentSpec] = Field(min_length=1)

    def get(self, name: str) -> AgentSpec | None:
        for agent in self.agents:
            if agent.name == name:
                return agent
        return None

    @model_validator(mode="after")
    def _validate_names(self) -> "AgentConfig":
        names = [agent.name for agent in self.agents]
        duplicates = {name for name in names if names.count(name) > 1}
        if duplicates:
            raise ValueError(f"duplicate agent names: {', '.join(sorted(duplicates))}")
        known = set(names)
        for agent in self.agents:
            unknown = [name for name in agent.specialists if name not in known]
            if unknown:
                raise ValueError(
                    f"agent '{agent.name}' references unknown specialists: " + ", ".join(unknown)
                )
            outside_tools = [step.tool for step in agent.plan if step.tool not in agent.tools]
            if agent.escalation and agent.escalation.tool not in agent.tools:
                outside_tools.append(agent.escalation.tool)
            if outside_tools:
                raise ValueError(
                    f"agent '{agent.name}' uses undeclared tools: "
                    + ", ".join(sorted(set(outside_tools)))
                )
        return self


def load_agent_config(pack: Pack) -> AgentConfig:
    path = pack.path / "agents" / "agents.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise AgentConfigError([f"{path}: {exc}"]) from exc
    if not isinstance(raw, dict):
        raise AgentConfigError([f"{path}: expected a mapping"])
    try:
        return AgentConfig.model_validate(raw)
    except ValidationError as exc:
        issues = [
            f"{path}: {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
        raise AgentConfigError(issues) from exc


__all__ = ["AgentConfig", "AgentConfigError", "AgentSpec", "load_agent_config"]
