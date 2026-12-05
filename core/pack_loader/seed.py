import argparse
import subprocess
import sys
from pathlib import Path

from core.pack_loader.loader import Pack, PackLoader, PackRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PACKS_ROOT = REPO_ROOT / "packs"
DEFAULT_DATA_ROOT = REPO_ROOT / "data" / "packs"


def seed_pack(
    pack: Pack,
    out_dir: Path,
    seed: int = 42,
    rows: int | None = None,
) -> Path:
    generator = pack.path / pack.manifest.seed.generator
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        str(generator),
        "--out",
        str(out_dir.resolve()),
        "--seed",
        str(seed),
        "--rows",
        str(rows if rows is not None else pack.manifest.seed.default_rows),
    ]
    subprocess.run(command, cwd=pack.path, check=True)
    return out_dir


def seed_registry(
    registry: PackRegistry,
    data_root: Path,
    seed: int = 42,
    rows: int | None = None,
) -> list[Path]:
    return [seed_pack(pack, data_root / pack.name, seed, rows) for pack in registry]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate seeded data for installed packs.")
    parser.add_argument("pack", nargs="?", help="Pack name; omit to seed every pack")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rows", type=int, help="Override the pack's default row count")
    parser.add_argument("--packs-root", type=Path, default=DEFAULT_PACKS_ROOT)
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    args = parser.parse_args(argv)

    registry = PackLoader(args.packs_root).load_all()
    if args.pack is None:
        targets = list(registry)
    else:
        try:
            targets = [registry.get(args.pack)]
        except KeyError:
            names = ", ".join(registry.names()) or "none"
            parser.error(f"unknown pack '{args.pack}'; installed: {names}")

    for pack in targets:
        seed_pack(pack, args.data_root / pack.name, args.seed, args.rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
