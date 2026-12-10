"""The jobs' state on the container's tmpfs, and the health check that reads it.

The jobs write one JSON file (`STATE_FILE`) after every step: a heartbeat and, per task,
whether its last run succeeded, when, and its numbers (never content). The Docker health
check (`python3 -m papaia_bridge.state`) turns unhealthy when the heartbeat is old or a
task's last run failed, so a failing start-up step, export or sanity check shows in
`docker compose ps` and the manager without reading logs.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

STATE_FILE = Path(os.environ.get("PAPAIA_BRIDGE_STATE", "/tmp/papaia-bridge/state.json"))
# A heartbeat older than this is a hung loop (the loop beats every TICK seconds), unless
# a task is running: an export of a large archive takes long, but not longer than this.
STALE_SECONDS = 300
LONGEST_RUN_SECONDS = 12 * 3600


def load(path: Path = STATE_FILE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(state: dict, path: Path = STATE_FILE) -> None:
    """Written beside and renamed into place, so a reader sees a whole file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".new")
    part.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.replace(part, path)


def record(state: dict, task: str, ok: bool, **numbers: object) -> None:
    state.setdefault("tasks", {})[task] = {"ok": ok, "at": int(time.time()), **numbers}


def problems(state: dict, now: float | None = None) -> list[str]:
    """Why the jobs are unhealthy; [] when healthy."""
    now = time.time() if now is None else now
    found = []
    beat = state.get("heartbeat")
    running = state.get("running") or {}
    if isinstance(running.get("since"), (int, float)):
        if now - running["since"] > LONGEST_RUN_SECONDS:
            found.append(f"{running.get('task')}: running for {int(now - running['since'])} s")
    elif not isinstance(beat, (int, float)):
        found.append("no heartbeat yet")
    elif now - beat > STALE_SECONDS:
        found.append(f"heartbeat {int(now - beat)} s old")
    for name, entry in sorted((state.get("tasks") or {}).items()):
        if not entry.get("ok"):
            reason = entry.get("reason") or "failed"
            found.append(f"{name}: {reason}")
    return found


def main() -> int:
    found = problems(load())
    if found:
        print("unhealthy: " + "; ".join(found))
        return 1
    print("healthy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
