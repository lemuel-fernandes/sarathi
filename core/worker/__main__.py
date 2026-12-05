import argparse

from core.config import get_settings
from core.logging import configure_logging
from core.worker.runner import run


def main() -> int:
    parser = argparse.ArgumentParser(description="Consume pack events and write decisions.")
    parser.add_argument("--model", default="fraud", help="model name to score with")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    run(settings, model=args.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
