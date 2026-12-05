from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from core.agents.config import (
    AgentConfigError,
    AgentSpec,
    Condition,
    load_agent_config,
)
from core.approvals.models import Approval
from core.approvals.service import ApprovalService
from core.decisions.models import (
    AuditEntry,
    Case,
    CaseCitation,
    CaseEvidence,
    CaseStatus,
    Investigation,
)
from core.decisions.repository import CaseRepository
from core.pack_loader import Pack, PackRegistry
from core.policies import PolicyRetriever, PolicySearch
from core.tools.service import ToolExecutionError, ToolService


class InvestigationError(Exception):
    pass


class InvestigationNotFoundError(InvestigationError):
    pass


class InvestigationConflictError(InvestigationError):
    pass


class InvestigationConfigError(InvestigationError):
    pass


class InvestigationOutcome(BaseModel):
    case: Case
    approval: Approval | None = None


class InvestigationService:
    def __init__(
        self,
        packs: PackRegistry,
        cases: CaseRepository,
        tools: ToolService,
        approvals: ApprovalService,
        clock: Callable[[], datetime] | None = None,
        retriever_factory: Callable[[Pack], PolicySearch] | None = None,
    ) -> None:
        self._packs = packs
        self._cases = cases
        self._tools = tools
        self._approvals = approvals
        self._clock = clock or (lambda: datetime.now(UTC))
        self._retriever_factory = retriever_factory or PolicyRetriever.from_pack
        self._retrievers: dict[str, PolicySearch] = {}

    def investigate(self, tenant_id: str, case_id: str) -> InvestigationOutcome:
        case = self._cases.get(tenant_id, case_id)
        if case is None:
            raise InvestigationNotFoundError("case not found")
        if case.status not in {CaseStatus.OPEN, CaseStatus.IN_REVIEW}:
            raise InvestigationConflictError(
                f"case cannot be investigated from status '{case.status.value}'"
            )

        pack = self._packs.get(case.pack)
        try:
            config = load_agent_config(pack)
        except AgentConfigError as exc:
            raise InvestigationConfigError(str(exc)) from exc
        agent = next(
            (item for item in config.agents if item.role == "specialist" and item.plan),
            None,
        )
        if agent is None:
            raise InvestigationConfigError(
                f"pack '{pack.name}' has no specialist agent with an investigation plan"
            )

        context: dict[str, Any] = {"entity_id": case.entity_id}
        steps: list[CaseEvidence] = []
        failed = False
        for plan_step in agent.plan[: agent.max_steps]:
            try:
                args = {
                    name: self._resolve(value, context, case)
                    for name, value in plan_step.args.items()
                }
                data = self._tools.execute(pack, plan_step.tool, args)
            except (ToolExecutionError, InvestigationConfigError) as exc:
                steps.append(
                    CaseEvidence(
                        tool=plan_step.tool,
                        summary=f"failed: {exc}",
                        data={},
                    )
                )
                failed = True
                break
            steps.append(
                CaseEvidence(
                    tool=plan_step.tool,
                    summary=f"{plan_step.tool} completed",
                    data=data,
                )
            )
            if plan_step.result:
                context[plan_step.result] = data

        citations = self._citations(pack, case, agent)
        recommendation, rationale, escalation_args = self._recommend(agent, context, failed)
        approval = None
        if recommendation == "freeze_device" and agent.escalation is not None:
            approval = self._approvals.request(
                tenant_id=tenant_id,
                pack=case.pack,
                case_id=case.id,
                tool=agent.escalation.tool,
                args=escalation_args,
                requested_by=agent.name,
                request_reason=agent.escalation.reason,
            )

        now = self._clock()
        status = CaseStatus.AWAITING_APPROVAL if approval else CaseStatus.IN_REVIEW
        investigation = Investigation(
            agent=agent.name,
            steps=steps,
            citations=citations,
            recommendation=recommendation,
            rationale=rationale,
        )
        updated = case.model_copy(
            update={
                "status": status,
                "investigation": investigation,
                "approval_id": approval.id if approval else None,
                "updated_at": now,
                "audit": [
                    *case.audit,
                    AuditEntry(
                        timestamp=now,
                        actor=agent.name,
                        action="investigated",
                        detail=(
                            f"recommendation {recommendation}; "
                            f"{len(steps)} tool steps; {len(citations)} citations"
                        ),
                    ),
                ],
            }
        )
        self._cases.update(updated)
        return InvestigationOutcome(case=updated, approval=approval)

    def _recommend(
        self,
        agent: AgentSpec,
        context: dict[str, Any],
        failed: bool,
    ) -> tuple[str, str, dict[str, Any]]:
        if failed:
            return (
                "request_information",
                "Required evidence could not be loaded from the pack data.",
                {},
            )
        if agent.escalation is not None and all(
            self._matches(condition, context) for condition in agent.escalation.when
        ):
            args = {
                name: self._resolve(value, context, None)
                for name, value in agent.escalation.args.items()
            }
            return (
                "freeze_device",
                agent.escalation.reason,
                args,
            )
        return (
            "manual_review",
            "No configured escalation matched; route the case to manual review.",
            {},
        )

    @staticmethod
    def _matches(condition: Condition, context: dict[str, Any]) -> bool:
        try:
            value = InvestigationService._lookup(condition.path, context)
        except InvestigationConfigError:
            return False
        if condition.equals is not None:
            return value == condition.equals
        return (
            isinstance(value, int | float)
            and not isinstance(value, bool)
            and value >= (condition.gte or 0)
        )

    @staticmethod
    def _lookup(path: str, context: dict[str, Any]) -> Any:
        current: Any = context
        for part in path.split("."):
            if not isinstance(current, dict) or part not in current:
                raise InvestigationConfigError(f"cannot resolve path '{path}'")
            current = current[part]
        return current

    @staticmethod
    def _resolve(value: Any, context: dict[str, Any], case: Case | None) -> Any:
        if not isinstance(value, str) or not value.startswith("$"):
            return value
        path = value[1:]
        if path == "entity_id" and case is not None:
            return case.entity_id
        return InvestigationService._lookup(path, context)

    def _citations(self, pack: Pack, case: Case, agent: AgentSpec) -> list[CaseCitation]:
        if pack.name not in self._retrievers:
            self._retrievers[pack.name] = self._retriever_factory(pack)
        query = " ".join(
            [
                (agent.policy or "").replace("/", " ").replace("_", " "),
                case.band,
                *(reason.feature for reason in case.reasons),
                "review approval",
            ]
        )
        citations = []
        for chunk in self._retrievers[pack.name].search(query, limit=2):
            excerpt = " ".join(chunk.text.split())
            if len(excerpt) > 280:
                excerpt = excerpt[:277] + "..."
            citations.append(
                CaseCitation(
                    document_id=chunk.document_id,
                    section=chunk.section,
                    excerpt=excerpt,
                )
            )
        return citations
