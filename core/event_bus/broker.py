from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class BrokerMessage:
    topic: str
    key: str | None
    value: bytes
    headers: dict[str, str]


class BrokerProducer(Protocol):
    def publish(
        self, topic: str, key: str | None, value: bytes, headers: dict[str, str]
    ) -> None: ...

    def flush(self, timeout: float = 10.0) -> None: ...


class BrokerConsumer(Protocol):
    def poll(self, timeout: float) -> BrokerMessage | None: ...

    def commit(self) -> None: ...

    def close(self) -> None: ...
