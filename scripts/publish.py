"""Publish seeded pack events to the broker for the ingestion worker."""

import argparse
import json
import sys
from pathlib import Path

from core.config import get_settings
from core.event_bus import EventPublisher, SchemaRegistry
from core.event_bus.kafka import KafkaConfig, KafkaProducer
from core.logging import configure_logging
from core.pack_loader import PackLoader


def read_events(path: Path, limit: int) -> list[dict]:
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
        if len(events) >= limit:
            break
    return events


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay seeded events onto the event bus.")
    parser.add_argument("--pack", default="card_fraud")
    parser.add_argument("--event-type", default="transaction")
    parser.add_argument("--tenant", default="demo-tenant")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--file", type=Path, default=None)
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    path = args.file or settings.data_dir / "packs" / args.pack / "events.jsonl"
    if not path.is_file():
        print(f"{path} not found. Run 'make seed' first.", file=sys.stderr)
        return 1

    packs = PackLoader(settings.packs_root).load_all()
    registry = SchemaRegistry.from_packs(packs, topic_prefix=settings.event_topic_prefix)
    producer = KafkaProducer(
        KafkaConfig(
            bootstrap_servers=settings.broker_bootstrap,
            client_id=settings.broker_client_id,
        )
    )
    publisher = EventPublisher(registry, producer)
    events = read_events(path, max(args.limit, 1))
    try:
        for event in events:
            publisher.publish(args.pack, args.event_type, event, tenant_id=args.tenant)
    finally:
        publisher.flush()

    topic = registry.get(args.pack, args.event_type).topic
    print(f"Published {len(events)} events to {topic} for tenant {args.tenant}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
