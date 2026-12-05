import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from core.pack_loader import Pack, PackLoader, PackRegistry
from core.policies import PolicyRetriever

DEFAULT_PACKS_ROOT = Path("packs")


@dataclass(frozen=True)
class EvalCaseResult:
    pack: str
    case_id: str
    passed: bool
    detail: str
    citations: list[str]


def evaluate_pack(pack: Pack) -> list[EvalCaseResult]:
    path = pack.path / "evals" / "cases.yaml"
    if not path.is_file():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = raw.get("cases", []) if isinstance(raw, dict) else []
    retriever = PolicyRetriever.from_pack(pack)
    results = []
    for case in cases:
        query = str(case.get("input", ""))
        chunks = retriever.search(query, limit=3)
        citations = sorted({chunk.document_id for chunk in chunks})
        if case.get("expect_refusal"):
            passed = not chunks
            detail = "refused out-of-scope query" if passed else "returned in-scope citations"
        else:
            expected = set(case.get("expected_citations", []))
            passed = expected.issubset(citations)
            missing = sorted(expected - set(citations))
            detail = "matched citations" if passed else f"missing: {', '.join(missing)}"
        results.append(
            EvalCaseResult(
                pack=pack.name,
                case_id=str(case.get("id", "unnamed")),
                passed=passed,
                detail=detail,
                citations=citations,
            )
        )
    return results


def evaluate_all(packs: PackRegistry) -> list[EvalCaseResult]:
    results = []
    for pack in packs:
        results.extend(evaluate_pack(pack))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run pack policy evaluation cases.")
    parser.add_argument("--packs-root", type=Path, default=DEFAULT_PACKS_ROOT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    packs = PackLoader(args.packs_root).load_all()
    results = evaluate_all(packs)
    if args.json:
        print(json.dumps([asdict(result) for result in results], indent=2))
    else:
        for result in results:
            state = "pass" if result.passed else "fail"
            print(f"{state} {result.pack}/{result.case_id}: {result.detail}")

    failed = [result for result in results if not result.passed]
    if not args.json:
        print(f"{len(results) - len(failed)}/{len(results)} cases passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
