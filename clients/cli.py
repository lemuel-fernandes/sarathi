import argparse
import json
import sys
from typing import Any

import httpx

from clients.sdk import SarathiAPIError, SarathiClient


def _features(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"features must be JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError("features must be a JSON object")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sarathi API client.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--timeout", type=float, default=10.0)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("health", help="Show dependency health")
    commands.add_parser("packs", help="List installed packs")

    score = commands.add_parser("score", help="Score a feature vector")
    score.add_argument("--pack", default="payments")
    score.add_argument("--model", default="fraud")
    score.add_argument("--features", type=_features, required=True)

    decide = commands.add_parser("decide", help="Score and apply the decision policy")
    decide.add_argument("--tenant", required=True)
    decide.add_argument("--pack", default="payments")
    decide.add_argument("--model", default="fraud")
    decide.add_argument("--entity-id", required=True)
    decide.add_argument("--event-id")
    decide.add_argument("--features", type=_features, required=True)

    investigate = commands.add_parser("investigate", help="Investigate a case")
    investigate.add_argument("--tenant", required=True)
    investigate.add_argument("--case-id", required=True)

    case = commands.add_parser("case", help="Read a case")
    case.add_argument("--tenant", required=True)
    case.add_argument("--case-id", required=True)

    cases = commands.add_parser("cases", help="List cases")
    cases.add_argument("--tenant", required=True)
    cases.add_argument("--status")
    cases.add_argument("--pack")

    approvals = commands.add_parser("approvals", help="List approvals")
    approvals.add_argument("--tenant", required=True)
    approvals.add_argument("--status")

    approve = commands.add_parser("approve", help="Decide an approval")
    approve.add_argument("--tenant", required=True)
    approve.add_argument("--approval-id", required=True)
    approve.add_argument("--actor", required=True)
    approve.add_argument("--reject", action="store_true")
    approve.add_argument("--reason")
    return parser


def run(args: argparse.Namespace, client: SarathiClient) -> Any:
    if args.command == "health":
        return client.health()
    if args.command == "packs":
        return client.packs()
    if args.command == "score":
        return client.score(args.pack, args.features, model=args.model)
    if args.command == "decide":
        return client.decide(
            tenant=args.tenant,
            pack=args.pack,
            entity_id=args.entity_id,
            features=args.features,
            model=args.model,
            event_id=args.event_id,
        )
    if args.command == "investigate":
        return client.investigate(args.tenant, args.case_id)
    if args.command == "case":
        return client.case(args.tenant, args.case_id)
    if args.command == "cases":
        return client.cases(args.tenant, status=args.status, pack=args.pack)
    if args.command == "approvals":
        return client.approvals(args.tenant, status=args.status)
    if args.command == "approve":
        return client.decide_approval(
            args.tenant,
            args.approval_id,
            approved=not args.reject,
            actor=args.actor,
            reason=args.reason,
        )
    raise ValueError(f"unknown command '{args.command}'")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        with SarathiClient(args.base_url, timeout=args.timeout) as client:
            result = run(args, client)
    except (SarathiAPIError, httpx.HTTPError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
