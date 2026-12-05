import logging
import threading
from dataclasses import dataclass
from typing import Any

from confluent_kafka import Consumer, KafkaException, Producer

from core.event_bus.broker import BrokerMessage

logger = logging.getLogger(__name__)


class KafkaEventError(Exception):
    pass


@dataclass(frozen=True)
class KafkaConfig:
    bootstrap_servers: str
    client_id: str = "sarathi"
    consumer_group: str = "sarathi-consumers"
    auto_offset_reset: str = "earliest"

    def producer_settings(self) -> dict[str, object]:
        return {
            "bootstrap.servers": self.bootstrap_servers,
            "client.id": self.client_id,
            "enable.idempotence": True,
            "acks": "all",
            "retries": 10,
            "retry.backoff.ms": 200,
            "message.timeout.ms": 10000,
            "compression.type": "gzip",
        }

    def consumer_settings(self) -> dict[str, object]:
        return {
            "bootstrap.servers": self.bootstrap_servers,
            "client.id": f"{self.client_id}-consumer",
            "group.id": self.consumer_group,
            "enable.auto.commit": False,
            "auto.offset.reset": self.auto_offset_reset,
            "enable.partition.eof": False,
        }


class KafkaProducer:
    def __init__(self, config: KafkaConfig) -> None:
        self._producer = Producer(config.producer_settings())
        self._errors: list[str] = []
        self._lock = threading.Lock()

    def publish(self, topic: str, key: str | None, value: bytes, headers: dict[str, str]) -> None:
        def on_delivery(error: Any, _message: Any) -> None:
            if error is not None:
                with self._lock:
                    self._errors.append(str(error))

        try:
            self._producer.produce(
                topic=topic,
                key=key.encode("utf-8") if key is not None else None,
                value=value,
                headers=[(name, item.encode("utf-8")) for name, item in headers.items()],
                on_delivery=on_delivery,
            )
        except BufferError as exc:
            raise KafkaEventError("producer queue is full") from exc
        self._producer.poll(0)

    def flush(self, timeout: float = 10.0) -> None:
        remaining = self._producer.flush(timeout)
        with self._lock:
            errors = list(self._errors)
            self._errors.clear()

        if remaining:
            raise KafkaEventError(f"{remaining} messages were not delivered in {timeout}s")
        if errors:
            raise KafkaEventError("delivery failed: " + "; ".join(errors[:5]))


class KafkaConsumer:
    def __init__(self, config: KafkaConfig, topics: list[str]) -> None:
        self._consumer = Consumer(config.consumer_settings())
        self._consumer.subscribe(topics)

    def poll(self, timeout: float) -> BrokerMessage | None:
        message = self._consumer.poll(timeout)
        if message is None:
            return None

        error = message.error()
        if error is not None:
            if error.fatal():
                raise KafkaEventError(str(error))
            logger.warning("kafka poll error: %s", error)
            return None

        raw_key = message.key()
        raw_value = message.value()
        headers = {}
        for name, value in message.headers() or []:
            if value is not None:
                headers[name] = value.decode("utf-8", errors="replace")

        return BrokerMessage(
            topic=message.topic(),
            key=raw_key.decode("utf-8", errors="replace") if raw_key is not None else None,
            value=raw_value or b"",
            headers=headers,
        )

    def commit(self) -> None:
        try:
            self._consumer.commit(asynchronous=False)
        except KafkaException as exc:
            raise KafkaEventError(str(exc)) from exc

    def close(self) -> None:
        self._consumer.close()
