import shutil
from pathlib import Path

import yaml

from core.pack_loader import PackLoader
from evals.runner import evaluate_pack

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"


def test_payment_eval_cases_pass() -> None:
    pack = PackLoader(PACKS_ROOT).load(PACKS_ROOT / "payments")

    results = evaluate_pack(pack)

    assert len(results) == 3
    assert all(result.passed for result in results)
    refund = next(result for result in results if result.case_id == "refund_window")
    assert "PAY-REF-001" in refund.citations


def test_missing_citation_fails_the_case(tmp_path: Path) -> None:
    pack_dir = tmp_path / "packs" / "payments"
    shutil.copytree(PACKS_ROOT / "payments", pack_dir)
    cases_path = pack_dir / "evals" / "cases.yaml"
    cases = yaml.safe_load(cases_path.read_text(encoding="utf-8"))
    cases["cases"][0]["expected_citations"] = ["PAY-DOES-NOT-EXIST"]
    cases_path.write_text(yaml.safe_dump(cases), encoding="utf-8")

    pack = PackLoader(tmp_path / "packs").load(pack_dir)
    results = evaluate_pack(pack)

    assert results[0].passed is False
    assert "PAY-DOES-NOT-EXIST" in results[0].detail
