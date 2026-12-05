from collections import OrderedDict
from typing import Protocol


class ProcessedEventStore(Protocol):
    def is_processed(self, event_id: str) -> bool: ...

    def mark_processed(self, event_id: str) -> None: ...


class InMemoryProcessedEventStore:
    def __init__(self, max_entries: int = 100_000) -> None:
        self._max_entries = max_entries
        self._entries: OrderedDict[str, None] = OrderedDict()

    def is_processed(self, event_id: str) -> bool:
        return event_id in self._entries

    def mark_processed(self, event_id: str) -> None:
        self._entries[event_id] = None
        self._entries.move_to_end(event_id)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
