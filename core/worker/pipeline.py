import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from core.decisions import Decision, DecisionInput, DecisionService
from core.event_bus import EventEnvelope
from core.stream_processor import ContextEnricher, FeatureEngine


class PredictionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prediction_id: str
    event_id: str
    trace_id: str
    tenant_id: str
    pack: str
    model: str
    entity_type: str
    entity_id: str
    probability: float
    threshold: float
    band: str
    action: Literal["open_case", "clear"]
    priority: Literal["low", "normal", "high"]
    case_id: str | None = None
    model_version: str
    decided_at: datetime


class PredictionSink(Protocol):
    def __call__(self, record: PredictionRecord) -> None: ...


class DecisionWorker:
    def __init__(
        self,
        engine: FeatureEngine,
        decisions: DecisionService,
        sink: PredictionSink,
        model: str = "fraud",
        enricher: ContextEnricher | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._engine = engine
        self._decisions = decisions
        self._sink = sink
        self._model = model
        self._enricher = enricher
        self._clock = clock or (lambda: datetime.now(UTC))

    def __call__(self, envelope: EventEnvelope) -> PredictionRecord:
        vector = self._engine.compute(envelope)
        features = dict(vector.values)
        if self._enricher is not None:
            features.update(self._enricher.context(envelope))
        entity_type, entity_id = self._engine.entity_identity(envelope)
        decision = self._decisions.decide(
            DecisionInput(
                tenant_id=envelope.tenant_id,
                pack=envelope.pack,
                model=self._model,
                entity_type=entity_type,
                entity_id=entity_id,
                event_id=envelope.event_id,
                features=features,
            )
        )
        record = self._record(envelope, entity_type, entity_id, decision)
        self._sink(record)
        return record

    def _record(
        self,
        envelope: EventEnvelope,
        entity_type: str,
        entity_id: str,
        decision: Decision,
    ) -> PredictionRecord:
        return PredictionRecord(
            prediction_id=f"pred_{uuid.uuid4().hex}",
            event_id=envelope.event_id,
            trace_id=envelope.trace_id,
            tenant_id=envelope.tenant_id,
            pack=envelope.pack,
            model=self._model,
            entity_type=entity_type,
            entity_id=entity_id,
            probability=decision.probability,
            threshold=decision.threshold,
            band=decision.band,
            action=decision.action,
            priority=decision.priority,
            case_id=decision.case.id if decision.case else None,
            model_version=decision.model_version,
            decided_at=self._clock(),
        )
