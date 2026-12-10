"""The add-on's actions: `python3 -m papaia_bridge.actions <action> [arguments]`.

Run by the core as `docker compose run --rm -T paperless-bridge-actions <args>` (the
manifest's `actions:`), in the Paperless image with Paperless' settings and models.
Standard input is closed; the result goes to standard output, messages to standard
error. Each action's module documents its contract.
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: papaia_bridge.actions <action> [arguments]", file=sys.stderr)
        return 2
    name, rest = argv[0], argv[1:]
    if name == "events-setup":
        from . import events

        return events.main(rest)
    print(f"unknown action: {name}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
