import json
import shutil
from pathlib import Path

import pytest
import yaml

from core.pack_loader import PackError, PackLoader

PACKS_ROOT = Path(__file__).resolve().parents[2] / "packs"
PAYMENTS_PACK = PACKS_ROOT / "payments"


def copy_payments(tmp_path: Path, name: str = "payments") -> Path:
    destination = tmp_path / name
    shutil.copytree(PAYMENTS_PACK, destination)
    return destination


def edit_manifest(pack_dir: Path, **changes: object) -> None:
    manifest_file = pack_dir / "pack.yaml"
    manifest = yaml.safe_load(manifest_file.read_text(encoding="utf-8"))
    manifest.update(changes)
    manifest_file.write_text(yaml.safe_dump(manifest), encoding="utf-8")


def test_payments_pack_loads() -> None:
    pack = PackLoader(PACKS_ROOT).load(PAYMENTS_PACK)

    assert pack.name == "payments"
    assert pack.manifest.version == "0.1.0"
    assert pack.manifest.currency == "INR"
    assert pack.manifest.seed.default_rows == 5000
    assert pack.manifest.event_types[0].schema_path.endswith("payment_event.schema.json")


def test_registry_lists_installed_packs() -> None:
    registry = PackLoader(PACKS_ROOT).load_all()

    assert registry.names() == ["card_fraud", "payments"]
    assert "payments" in registry
    assert registry.get("payments").manifest.domain == "payments"
    assert registry.get("card_fraud").manifest.currency == "EUR"
    assert len(registry) == 2


def test_card_fraud_pack_has_no_validation_issues() -> None:
    pack = PackLoader(PACKS_ROOT).load(PACKS_ROOT / "card_fraud")

    assert pack.name == "card_fraud"
    assert pack.manifest.event_types[0].name == "transaction"
    assert PackLoader(PACKS_ROOT).validate(PACKS_ROOT / "card_fraud") == []


def test_payments_pack_has_no_validation_issues() -> None:
    assert PackLoader(PACKS_ROOT).validate(PAYMENTS_PACK) == []


def test_missing_manifest_is_reported(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()

    issues = PackLoader(tmp_path).validate(empty)

    assert any("missing" in issue for issue in issues)


def test_unknown_manifest_fields_are_rejected(tmp_path: Path) -> None:
    pack_dir = copy_payments(tmp_path)
    edit_manifest(pack_dir, unexpected_field=True)

    issues = PackLoader(tmp_path).validate(pack_dir)

    assert any("unexpected_field" in issue for issue in issues)


def test_missing_schema_version_is_rejected(tmp_path: Path) -> None:
    pack_dir = copy_payments(tmp_path)
    manifest_file = pack_dir / "pack.yaml"
    manifest = yaml.safe_load(manifest_file.read_text(encoding="utf-8"))
    del manifest["event_types"][0]["schema_version"]
    manifest_file.write_text(yaml.safe_dump(manifest), encoding="utf-8")

    issues = PackLoader(tmp_path).validate(pack_dir)

    assert any("schema_version" in issue for issue in issues)


def test_invalid_json_schema_is_reported(tmp_path: Path) -> None:
    pack_dir = copy_payments(tmp_path)
    schema_file = pack_dir / "schemas" / "merchant.schema.json"
    schema_file.write_text(json.dumps({"type": "not-a-type"}), encoding="utf-8")

    issues = PackLoader(tmp_path).validate(pack_dir)

    assert any("invalid JSON Schema" in issue for issue in issues)


def test_schema_path_outside_pack_is_rejected(tmp_path: Path) -> None:
    pack_dir = copy_payments(tmp_path)
    manifest_file = pack_dir / "pack.yaml"
    manifest = yaml.safe_load(manifest_file.read_text(encoding="utf-8"))
    manifest["event_types"][0]["schema"] = "../outside.json"
    manifest_file.write_text(yaml.safe_dump(manifest), encoding="utf-8")

    issues = PackLoader(tmp_path).validate(pack_dir)

    assert any("escapes the pack directory" in issue for issue in issues)


def test_missing_features_file_is_reported(tmp_path: Path) -> None:
    pack_dir = copy_payments(tmp_path)
    shutil.rmtree(pack_dir / "features")

    issues = PackLoader(tmp_path).validate(pack_dir)

    assert any("features/" in issue for issue in issues)


def test_duplicate_pack_names_are_rejected(tmp_path: Path) -> None:
    copy_payments(tmp_path, "payments")
    copy_payments(tmp_path, "payments_copy")

    with pytest.raises(PackError, match="duplicate pack name"):
        PackLoader(tmp_path).load_all()
