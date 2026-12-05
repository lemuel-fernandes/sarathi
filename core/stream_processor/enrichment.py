import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.event_bus import EventEnvelope
from core.pack_loader import Pack


class EnrichmentError(Exception):
    pass


class JoinField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1)
    target: str = Field(min_length=1)


class JoinSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    file: str = Field(min_length=1)
    key_field: str = Field(min_length=1)
    event_field: str = Field(min_length=1)
    fields: list[JoinField] = Field(min_length=1)


class EnrichmentSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: str = Field(pattern=r"^1$")
    event_type: str = Field(min_length=1)
    joins: list[JoinSpec] = Field(min_length=1)


@dataclass(frozen=True)
class PackEnrichment:
    pack: str
    config: EnrichmentSet


class _Join:
    def __init__(self, pack: str, spec: JoinSpec, data_dir: Path) -> None:
        self.spec = spec
        self._pack = pack
        self._data_dir = data_dir
        self._documents: dict[str, dict[str, Any]] | None = None

    def _load(self) -> dict[str, dict[str, Any]]:
        if self._documents is None:
            self._documents = _load_documents(self._data_dir, self._pack, self.spec)
        return self._documents

    def apply(self, payload: dict[str, Any], context: str) -> dict[str, Any]:
        key = payload.get(self.spec.event_field)
        if not isinstance(key, str) or not key:
            raise EnrichmentError(f"{context}: no string '{self.spec.event_field}' to join on")
        document = self._load().get(key)
        if document is None:
            raise EnrichmentError(f"{context}: no '{self.spec.name}' record for '{key}'")
        merged = dict(payload)
        for item in self.spec.fields:
            if item.source not in document:
                raise EnrichmentError(
                    f"{context}: '{self.spec.name}' record for '{key}' has no "
                    f"'{item.source}' field"
                )
            merged[item.target] = document[item.source]
        return merged


class ContextEnricher:
    def __init__(self, joins: dict[tuple[str, str], list[_Join]]) -> None:
        self._joins = joins

    @classmethod
    def from_packs(cls, packs: Iterable[Pack], data_dir: Path) -> "ContextEnricher":
        joins: dict[tuple[str, str], list[_Join]] = {}
        for pack in packs:
            for item in _load_pack_enrichment(pack):
                joins[(pack.name, item.config.event_type)] = [
                    _Join(pack.name, spec, data_dir) for spec in item.config.joins
                ]
        return cls(joins)

    def context(self, envelope: EventEnvelope) -> dict[str, Any]:
        """Return joined reference fields for an event, without changing the event."""
        joins = self._joins.get((envelope.pack, envelope.event_type))
        if not joins:
            return {}
        payload = dict(envelope.payload)
        context = f"{envelope.pack}.{envelope.event_type} event '{envelope.event_id}'"
        merged: dict[str, Any] = {}
        for join in joins:
            payload = join.apply(payload, context)
            for item in join.spec.fields:
                merged[item.target] = payload[item.target]
        return merged


def _load_pack_enrichment(pack: Pack) -> list[PackEnrichment]:
    path = pack.path / "enrichment.yaml"
    if not path.is_file():
        return []
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EnrichmentError(f"{path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise EnrichmentError(f"{path}: expected a mapping")
    try:
        config = EnrichmentSet.model_validate(raw)
    except ValidationError as exc:
        raise EnrichmentError(f"{path}: {exc}") from exc
    return [PackEnrichment(pack=pack.name, config=config)]


def _load_documents(
    data_dir: Path,
    pack_name: str,
    spec: JoinSpec,
) -> dict[str, dict[str, Any]]:
    path = data_dir / "packs" / pack_name / spec.file
    if not path.is_file():
        raise EnrichmentError(
            f"{path}: reference data for join '{spec.name}' is missing; run the seed job"
        )

    documents: dict[str, dict[str, Any]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            document = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EnrichmentError(f"{path}:{number}: {exc}") from exc
        if not isinstance(document, dict):
            raise EnrichmentError(f"{path}:{number}: expected an object")
        key = document.get(spec.key_field)
        if not isinstance(key, str) or not key:
            raise EnrichmentError(f"{path}:{number}: no string '{spec.key_field}' key")
        documents[key] = document
    return documents
