"""Print the local stack's health after it becomes available."""

import json
import sys
import time
import urllib.error
import urllib.request

HEALTH_URL = "http://localhost:8000/v1/health"
DEADLINE_SECONDS = 30


def main() -> int:
    deadline = time.monotonic() + DEADLINE_SECONDS
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(HEALTH_URL, timeout=3) as response:
                body = json.load(response)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(1)
            continue

        print(f"Sarathi API: {body['status']} (version {body['version']})")
        for name, component in body["components"].items():
            print(f"  {name:<9} {component['status']:<4} {component['latency_ms']:.1f} ms")
        print(f"  request_id {body['request_id']}")
        # TODO: replace with an event -> score -> approval flow once those services exist.
        return 0

    print(f"API not reachable at {HEALTH_URL}. Start the stack with 'make up'.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
