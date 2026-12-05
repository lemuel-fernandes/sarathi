import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from core.event_bus import EventEnvelope
from core.pack_loader import Pack
from core.stream_processor import FeatureEngine

LABEL_COLUMN = "is_fraud"
EVENT_ID_COLUMN = "event_id"
ENTITY_ID_COLUMN = "entity_id"
TIME_COLUMN = "occurred_at"


class DatasetError(Exception):
    pass


@dataclass(frozen=True)
class Dataset:
    frame: pd.DataFrame
    feature_columns: list[str]

    def __len__(self) -> int:
        return len(self.frame)


@dataclass(frozen=True)
class Split:
    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DatasetError(f"{path}: {exc}") from exc
    records = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DatasetError(f"{path}:{line_number}: {exc}") from exc
        if not isinstance(record, dict):
            raise DatasetError(f"{path}:{line_number}: expected an object")
        records.append(record)
    return records


def load_labels(path: Path) -> dict[str, bool]:
    labels: dict[str, bool] = {}
    for record in read_jsonl(path):
        event_id = record.get(EVENT_ID_COLUMN)
        label = record.get(LABEL_COLUMN)
        if not isinstance(event_id, str) or not isinstance(label, bool):
            raise DatasetError(f"{path}: labels need a string event_id and boolean is_fraud")
        if event_id in labels:
            raise DatasetError(f"{path}: duplicate label for event_id '{event_id}'")
        labels[event_id] = label
    return labels


def schema_version_for(pack: Pack, event_type: str) -> str:
    for ref in pack.manifest.event_types:
        if ref.name == event_type:
            return ref.schema_version
    raise DatasetError(f"{pack.name}: event type '{event_type}' is not declared")


def build_dataset(
    pack: Pack,
    events: list[dict[str, Any]],
    labels: Mapping[str, bool],
    event_type: str = "payment",
    tenant_id: str = "training",
    engine: FeatureEngine | None = None,
    context: Mapping[str, Mapping[str, Any]] | None = None,
) -> Dataset:
    if not events:
        raise DatasetError("no events to build a dataset from")

    engine = engine or FeatureEngine.from_packs([pack])
    schema_version = schema_version_for(pack, event_type)
    context = context or {}

    prepared = []
    seen: set[str] = set()
    for event in events:
        event_id = event.get("event_id")
        if not isinstance(event_id, str):
            raise DatasetError("event is missing a string event_id")
        if event_id in seen:
            raise DatasetError(f"duplicate event_id '{event_id}'")
        seen.add(event_id)
        if event.get("event_type") != event_type:
            raise DatasetError(f"event '{event_id}' is not of type '{event_type}'")
        if event_id not in labels:
            raise DatasetError(f"event '{event_id}' has no label")

        raw_time = event.get("occurred_at")
        if not isinstance(raw_time, str):
            raise DatasetError(f"event '{event_id}' is missing occurred_at")
        try:
            occurred_at = datetime.fromisoformat(raw_time)
        except ValueError as exc:
            raise DatasetError(f"event '{event_id}' has an invalid occurred_at") from exc

        prepared.append((occurred_at, event_id, event))

    prepared.sort(key=lambda item: (item[0], item[1]))

    rows = []
    feature_columns: list[str] | None = None
    context_columns: list[str] | None = None
    for occurred_at, event_id, event in prepared:
        if context and event_id not in context:
            raise DatasetError(f"event '{event_id}' has no entity context")
        row_context = dict(context.get(event_id, {}))
        if context_columns is None:
            context_columns = list(row_context)
        elif set(row_context) != set(context_columns):
            raise DatasetError("entity context shape changed between events")

        envelope = EventEnvelope(
            event_id=event_id,
            pack=pack.name,
            event_type=event_type,
            schema_version=schema_version,
            tenant_id=tenant_id,
            ingested_at=occurred_at,
            trace_id="training",
            payload=event,
        )
        vector = engine.compute(envelope)
        _, entity_id = engine.entity_identity(envelope)
        if feature_columns is None:
            feature_columns = list(vector.values)
            overlap = set(context_columns or []) & set(feature_columns)
            if overlap:
                raise DatasetError(
                    "entity context duplicates feature fields: " + ", ".join(sorted(overlap))
                )
        elif list(vector.values) != feature_columns:
            raise DatasetError("feature vector shape changed between events")

        row = {**vector.values, **row_context}
        row[EVENT_ID_COLUMN] = event_id
        row[ENTITY_ID_COLUMN] = entity_id
        row[TIME_COLUMN] = event["occurred_at"]
        row[LABEL_COLUMN] = int(labels[event_id])
        rows.append(row)

    assert feature_columns is not None
    all_features = [*feature_columns, *(context_columns or [])]
    frame = pd.DataFrame(rows)
    ordered = [EVENT_ID_COLUMN, ENTITY_ID_COLUMN, TIME_COLUMN, *all_features, LABEL_COLUMN]
    return Dataset(frame=frame[ordered], feature_columns=all_features)


def chronological_split(
    dataset: Dataset,
    train_fraction: float = 0.7,
    validation_fraction: float = 0.15,
) -> Split:
    if train_fraction <= 0 or validation_fraction <= 0:
        raise DatasetError("split fractions must be positive")
    if train_fraction + validation_fraction >= 1:
        raise DatasetError("train and validation fractions must sum to less than 1")

    frame = dataset.frame
    total = len(frame)
    train_end = int(total * train_fraction)
    validation_end = train_end + int(total * validation_fraction)
    if train_end < 1 or validation_end <= train_end or validation_end >= total:
        raise DatasetError("dataset is too small for the requested split")

    return Split(
        train=frame.iloc[:train_end].reset_index(drop=True),
        validation=frame.iloc[train_end:validation_end].reset_index(drop=True),
        test=frame.iloc[validation_end:].reset_index(drop=True),
    )


def write_dataset(dataset: Dataset, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    dataset.frame.to_parquet(path, index=False)
    return path
