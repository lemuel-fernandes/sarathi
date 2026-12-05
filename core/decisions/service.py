import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from core.decisions.models import AuditEntry, Case, CaseReason, Decision, DecisionInput
from core.decisions.policy import DecisionPolicy, load_decision_policy
from core.decisions.repository import CaseRepository
from core.inference import FraudScore
from core.inference.registry import ModelRegistry


class DecisionService:
    def __init__(
        self,
        registry: ModelRegistry,
        repository: CaseRepository,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._registry = registry
        self._repository = repository
        self._clock = clock or (lambda: datetime.now(UTC))
        self._policies: dict[str, DecisionPolicy] = {}

    def decide(self, item: DecisionInput) -> Decision:
        model = self._registry.get(item.pack, item.model)
        score = model.score(item.features)
        policy = self._policy(item.pack)
        if policy.model != item.model:
            raise ValueError(f"decision policy for '{item.pack}' covers model '{policy.model}'")

        band = policy.band_for(score.probability)
        if band.action == "clear":
            return self._decision(score, band.name, band.priority, band.action, None)

        now = self._clock()
        case = self._build_case(item, score, band.name, band.priority, now)
        self._repository.add(case)
        return self._decision(score, band.name, band.priority, band.action, case)

    def _policy(self, pack: str) -> DecisionPolicy:
        if pack not in self._policies:
            loaded = self._registry.packs().get(pack)
            self._policies[pack] = load_decision_policy(loaded)
        return self._policies[pack]

    def _build_case(
        self,
        item: DecisionInput,
        score: FraudScore,
        band: str,
        priority: Literal["low", "normal", "high"],
        now: datetime,
    ) -> Case:
        case_id = f"case_{uuid.uuid4().hex}"
        reasons = [
            CaseReason(
                feature=contribution.feature,
                value=contribution.value,
                contribution=contribution.contribution,
            )
            for contribution in score.contributions
        ]
        audit = AuditEntry(
            timestamp=now,
            actor="decision_policy",
            action="case_opened",
            detail=(
                f"band '{band}' at probability {score.probability:.4f} "
                f"against threshold {score.threshold:.4f}"
            ),
        )
        return Case(
            id=case_id,
            tenant_id=item.tenant_id,
            pack=item.pack,
            model=item.model,
            model_version=score.model_version,
            entity_type=item.entity_type,
            entity_id=item.entity_id,
            event_id=item.event_id,
            priority=priority,
            band=band,
            probability=score.probability,
            threshold=score.threshold,
            reasons=reasons,
            audit=[audit],
            created_at=now,
            updated_at=now,
        )

    @staticmethod
    def _decision(
        score: FraudScore,
        band: str,
        priority: Literal["low", "normal", "high"],
        action: Literal["open_case", "clear"],
        case: Case | None,
    ) -> Decision:
        return Decision(
            action=action,
            band=band,
            priority=priority,
            probability=score.probability,
            threshold=score.threshold,
            model_version=score.model_version,
            case=case,
        )
