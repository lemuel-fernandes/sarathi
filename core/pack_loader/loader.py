from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import ValidationError

from core.pack_loader.models import PackManifest, SchemaRef


class PackError(Exception):
    def __init__(self, issues: Iterable[str]) -> None:
        self.issues = list(issues)
        super().__init__("\n".join(self.issues))


@dataclass(frozen=True)
class Pack:
    path: Path
    manifest: PackManifest

    @property
    def name(self) -> str:
        return self.manifest.name


class PackRegistry:
    def __init__(self, packs: Iterable[Pack]) -> None:
        self._packs = {pack.name: pack for pack in packs}

    def names(self) -> list[str]:
        return sorted(self._packs)

    def get(self, name: str) -> Pack:
        return self._packs[name]

    def __contains__(self, name: object) -> bool:
        return name in self._packs

    def __iter__(self) -> Iterator[Pack]:
        return iter([self._packs[name] for name in self.names()])

    def __len__(self) -> int:
        return len(self._packs)


class PackLoader:
    def __init__(self, root: Path | str = "packs") -> None:
        self.root = Path(root)

    def discover(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return sorted(
            path for path in self.root.iterdir() if path.is_dir() and (path / "pack.yaml").is_file()
        )

    def validate(self, path: Path | str) -> list[str]:
        _, issues = self._inspect(Path(path))
        return issues

    def load(self, path: Path | str) -> Pack:
        pack, issues = self._inspect(Path(path))
        if pack is None:
            raise PackError(issues)
        return pack

    def load_all(self) -> PackRegistry:
        if not self.root.is_dir():
            raise PackError([f"{self.root}: packs directory not found"])

        issues: list[str] = []
        packs: dict[str, Pack] = {}
        for path in self.discover():
            pack, pack_issues = self._inspect(path)
            issues.extend(pack_issues)
            if pack is None:
                continue
            if pack.name in packs:
                issues.append(
                    f"{path}: duplicate pack name '{pack.name}' "
                    f"(already loaded from {packs[pack.name].path})"
                )
                continue
            packs[pack.name] = pack

        if issues:
            raise PackError(issues)
        return PackRegistry(packs.values())

    def _inspect(self, path: Path) -> tuple[Pack | None, list[str]]:
        pack_path = path.resolve()
        if not pack_path.is_dir():
            return None, [f"{path}: not a directory"]

        manifest_file = pack_path / "pack.yaml"
        if not manifest_file.is_file():
            return None, [f"{manifest_file}: missing"]

        try:
            raw = yaml.safe_load(manifest_file.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            return None, [f"{manifest_file}: {exc}"]

        if not isinstance(raw, dict):
            return None, [f"{manifest_file}: expected a mapping"]

        try:
            manifest = PackManifest.model_validate(raw)
        except ValidationError as exc:
            issues = []
            for error in exc.errors():
                location = ".".join(str(part) for part in error["loc"])
                issues.append(f"{manifest_file}: {location}: {error['msg']}")
            return None, issues

        issues: list[str] = []
        self._validate_schema_refs(pack_path, manifest, issues)

        generator = self._resolve(pack_path, manifest.seed.generator)
        if generator is None:
            issues.append(f"{manifest_file}: generator escapes the pack directory")
        elif not generator.is_file():
            issues.append(f"{manifest_file}: generator '{manifest.seed.generator}' not found")

        features_dir = pack_path / "features"
        feature_files = (
            sorted([*features_dir.glob("*.yaml"), *features_dir.glob("*.yml")])
            if features_dir.is_dir()
            else []
        )
        if not feature_files:
            issues.append(f"{pack_path}: features/ must contain at least one YAML file")

        if issues:
            return None, issues
        return Pack(path=pack_path, manifest=manifest), []

    def _validate_schema_refs(
        self, pack_path: Path, manifest: PackManifest, issues: list[str]
    ) -> None:
        refs: list[SchemaRef] = [*manifest.event_types, *manifest.entity_types]
        seen: set[str] = set()

        for ref in refs:
            if ref.name in seen:
                issues.append(f"{pack_path / 'pack.yaml'}: duplicate schema name '{ref.name}'")
                continue
            seen.add(ref.name)

            schema_file = self._resolve(pack_path, ref.schema_path)
            if schema_file is None:
                issues.append(
                    f"{pack_path / 'pack.yaml'}: schema path '{ref.schema_path}' "
                    "escapes the pack directory"
                )
                continue
            if not schema_file.is_file():
                issues.append(f"{schema_file}: schema not found")
                continue

            try:
                document: Any = json.loads(schema_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                issues.append(f"{schema_file}: {exc}")
                continue

            try:
                Draft202012Validator.check_schema(document)
            except SchemaError as exc:
                issues.append(f"{schema_file}: invalid JSON Schema: {exc.message}")

    @staticmethod
    def _resolve(pack_path: Path, relative: str) -> Path | None:
        candidate = (pack_path / relative).resolve()
        try:
            candidate.relative_to(pack_path.resolve())
        except ValueError:
            return None
        return candidate
