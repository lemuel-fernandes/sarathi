from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.decisions import (
    DecisionConfigError,
    DecisionInput,
    DecisionPolicy,
    DecisionService,
    InMemoryCaseRepository,
    load_decision_policy,
)
from core.inference import FeatureContribution, FraudScore
from core.pack_loader import PackLoader

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
FIXED_NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


class FakeModel:
    def __init__(self, probability: float) -> None:
        self.probability = probability

    def score(self, features: dict[str, object]) -> FraudScore:
        return FraudScore(
            probability=self.probability,
            threshold=0.9,
            decision="review" if self.probability >= 0.9 else "clear",
            model_version="fake-model-1",
            contributions=[
                FeatureContribution(feature="amount_paise", value=900000.0, contribution=0.6)
            ],
        )


class FakeRegistry:
    def __init__(self, probability: float) -> None:
        self.registry = PackLoader(PACKS_ROOT).load_all()
        self.model = FakeModel(probability)

    def get(self, pack: str, model: str) -> FakeModel:
        return self.model

    def packs(self):
        return self.registry


def input_for(tenant_id: str = "tenant-a") -> DecisionInput:
    return DecisionInput(
        tenant_id=tenant_id,
        pack="payments",
        entity_id="txn_1",
        event_id="evt_1",
        features={"amount_paise": 900000},
    )


def test_policy_bands_are_ordered() -> None:
    pack = PackLoader(PACKS_ROOT).load(PACKS_ROOT / "payments")

    policy = load_decision_policy(pack)

    assert policy.band_for(0.99).name == "high_risk"
    assert policy.band_for(0.95).name == "elevated_risk"
    assert policy.band_for(0.1).name == "clear"


def test_invalid_policy_order_is_rejected() -> None:
    with pytest.raises(ValidationError, match="ordered"):
        DecisionPolicy.model_validate(
            {
                "api_version": "1",
                "name": "bad",
                "model": "fraud",
                "bands": [
                    {
                        "name": "low",
                        "min_probability": 0.1,
                        "action": "open_case",
                        "priority": "low",
                    },
                    {
                        "name": "high",
                        "min_probability": 0.9,
                        "action": "open_case",
                        "priority": "high",
                    },
                ],
            }
        )


def test_missing_policy_is_reported(tmp_path: Path) -> None:
    from core.pack_loader import Pack

    pack = Pack(
        path=tmp_path, manifest=PackLoader(PACKS_ROOT).load(PACKS_ROOT / "payments").manifest
    )

    with pytest.raises(DecisionConfigError, match="decision.yaml"):
        load_decision_policy(pack)


def test_high_score_opens_case() -> None:
    repository = InMemoryCaseRepository()
    service = DecisionService(FakeRegistry(0.99), repository, clock=lambda: FIXED_NOW)

    decision = service.decide(input_for())

    assert decision.action == "open_case"
    assert decision.band == "high_risk"
    assert decision.case is not None
    case = decision.case
    assert case.tenant_id == "tenant-a"
    assert case.entity_id == "txn_1"
    assert case.priority == "high"
    assert case.reasons[0].feature == "amount_paise"
    assert case.audit[0].action == "case_opened"
    assert repository.get("tenant-a", case.id) == case


def test_low_score_clears_without_case() -> None:
    repository = InMemoryCaseRepository()
    service = DecisionService(FakeRegistry(0.2), repository, clock=lambda: FIXED_NOW)

    decision = service.decide(input_for())

    assert decision.action == "clear"
    assert decision.case is None
    assert repository.list("tenant-a") == []


def test_cases_are_isolated_by_tenant() -> None:
    repository = InMemoryCaseRepository()
    first = DecisionService(FakeRegistry(0.97), repository, clock=lambda: FIXED_NOW)
    second = DecisionService(FakeRegistry(0.97), repository, clock=lambda: FIXED_NOW)
    first.decide(input_for("tenant-a"))
    second.decide(input_for("tenant-b"))

    assert len(repository.list("tenant-a")) == 1
    assert len(repository.list("tenant-b")) == 1
    assert repository.get("tenant-a", repository.list("tenant-b")[0].id) is None
