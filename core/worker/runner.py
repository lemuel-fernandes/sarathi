import logging
from collections.abc import Callable
from datetime import datetime

from core.config import Settings
from core.decisions import DecisionService, InMemoryCaseRepository
from core.event_bus import EventConsumer, InMemoryProcessedEventStore, SchemaRegistry
from core.event_bus.broker import BrokerProducer
from core.event_bus.kafka import KafkaConfig, KafkaConsumer, KafkaProducer
from core.inference.registry import ModelRegistry
from core.pack_loader import PackLoader
from core.persistence import (
    PostgresCaseRepository,
    build_engine,
    create_schema,
)
from core.stream_processor import ContextEnricher, FeatureEngine
from core.worker.pipeline import DecisionWorker, PredictionRecord, PredictionSink

logger = logging.getLogger(__name__)


class PredictionPublisher:
    def __init__(self, producer: BrokerProducer, prefix: str) -> None:
        self._producer = producer
        self._prefix = prefix

    def __call__(self, record: PredictionRecord) -> None:
        self._producer.publish(
            f"{self._prefix}.{record.pack}.predictions",
            record.entity_id,
            record.model_dump_json().encode("utf-8"),
            {"content-type": "application/json", "trace-id": record.trace_id},
        )


def build_worker(
    settings: Settings,
    producer: BrokerProducer,
    sink: PredictionSink | None = None,
    clock: Callable[[], datetime] | None = None,
    model: str = "fraud",
) -> tuple[EventConsumer, DecisionWorker, list[str]]:
    loader = PackLoader(settings.packs_root)
    packs = loader.load_all()
    registry = SchemaRegistry.from_packs(packs, topic_prefix=settings.event_topic_prefix)
    engine = FeatureEngine.from_packs(
        packs, clock=clock, max_entries_per_key=settings.feature_max_entries_per_key
    )
    enricher = ContextEnricher.from_packs(packs, settings.data_dir)
    models = ModelRegistry(loader, settings.model_dir)

    if settings.persistence_backend == "postgres":
        db_engine = build_engine(settings.database_url)
        create_schema(db_engine)
        case_repository = PostgresCaseRepository(db_engine)
    else:
        case_repository = InMemoryCaseRepository()

    decisions = DecisionService(models, case_repository, clock=clock)
    sink = sink or PredictionPublisher(producer, settings.event_topic_prefix)
    worker = DecisionWorker(engine, decisions, sink, model=model, enricher=enricher, clock=clock)
    consumer = EventConsumer(
        registry,
        producer,
        worker,
        InMemoryProcessedEventStore(),
        clock=clock,
    )
    return consumer, worker, registry.topics()


def run(settings: Settings, model: str = "fraud") -> None:
    kafka = KafkaConfig(
        bootstrap_servers=settings.broker_bootstrap,
        client_id=settings.broker_client_id,
        consumer_group=settings.broker_consumer_group,
    )
    producer = KafkaProducer(kafka)
    consumer, _worker, topics = build_worker(settings, producer, model=model)
    broker = KafkaConsumer(kafka, topics)
    logger.info(
        "worker consuming %d topics from %s and writing %s.predictions",
        len(topics),
        settings.broker_bootstrap,
        settings.event_topic_prefix,
    )
    try:
        consumer.run(broker)
    finally:
        producer.flush()
        broker.close()
