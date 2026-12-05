from collections.abc import Callable

from core.event_bus import EventEnvelope
from core.stream_processor.engine import FeatureEngine, FeatureVector


class FeatureProcessor:
    def __init__(
        self,
        engine: FeatureEngine,
        sink: Callable[[FeatureVector], None],
    ) -> None:
        self._engine = engine
        self._sink = sink

    def __call__(self, envelope: EventEnvelope) -> None:
        self._sink(self._engine.compute(envelope))
