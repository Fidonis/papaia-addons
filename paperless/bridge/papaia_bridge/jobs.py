"""The bridge's jobs: `python3 -m papaia_bridge.jobs`, service paperless-bridge-jobs.

Runs in the Paperless image beside Paperless, as Paperless' user, with Paperless'
settings. Compose starts it once Paperless is healthy, that is after Paperless has
migrated the database.

- Start tasks run once after start and are tried again every RETRY_SECONDS until they
  succeed (a database that is briefly away does not leave them undone).
- Periodic tasks run when due (`due`).

Each run is recorded in the state file that the health check reads (state.py).
"""

from __future__ import annotations

import os
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import groups, log, state

TICK = 30
RETRY_SECONDS = 300
COMPONENT = "paperless-bridge-jobs"


@dataclass
class Task:
    name: str
    run: Callable[[], dict]
    # Start task: until it succeeded once. Periodic: `due(last_success, now)`.
    due: Callable[[float | None, float], bool] | None = None
    last_success: float | None = None
    last_attempt: float | None = None
    done: bool = field(default=False)

    def wanted(self, now: float) -> bool:
        if self.due is None:
            if self.done:
                return False
            return self.last_attempt is None or now - self.last_attempt >= RETRY_SECONDS
        if self.last_attempt is not None and self.last_success != self.last_attempt \
                and now - self.last_attempt < RETRY_SECONDS:
            return False
        return self.due(self.last_success, now)


def bootstrap_groups() -> dict:
    names = groups.parse(os.environ.get(groups.ENV))
    if not names:
        return {"created": 0, "present": 0}
    # One correlation id for the rows of one run.
    return groups.ensure(names, correlation=log.correlation_id(""))


def tasks() -> list[Task]:
    """The tasks of this release, in the order they run."""
    return [
        Task("groups", bootstrap_groups),
    ]


class Stop(Exception):
    pass


def _stop(_signum, _frame) -> None:
    raise Stop


def run_once(task: Task, current: dict, now: float) -> None:
    task.last_attempt = now
    try:
        numbers = task.run() or {}
    except Stop:
        raise
    except Exception as exc:  # noqa: BLE001 - a failed task is reported, the loop goes on
        reason = getattr(exc, "reason", None) or type(exc).__name__
        detail = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else ""
        state.record(current, task.name, False, reason=reason)
        log.emit(COMPONENT, "task_failed", task=task.name, reason=reason, detail=detail[:300])
        return
    task.last_success = now
    if task.due is None:
        task.done = True
    state.record(current, task.name, True, **numbers)
    log.emit(COMPONENT, "task_done", task=task.name, **numbers)


def loop(task_list: list[Task], *, clock=time.time, sleep=time.sleep, rounds: int | None = None,
         current: dict | None = None) -> dict:
    current = {} if current is None else current
    done_rounds = 0
    while rounds is None or done_rounds < rounds:
        now = clock()
        for task in task_list:
            if task.wanted(now):
                run_once(task, current, now)
        current["heartbeat"] = int(clock())
        state.save(current)
        done_rounds += 1
        if rounds is None or done_rounds < rounds:
            sleep(TICK)
    return current


def main() -> int:
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    from . import paperless

    try:
        paperless.setup()
        log.emit(COMPONENT, "started", paperless=paperless.version())
        loop(tasks())
    except Stop:
        log.emit(COMPONENT, "stopped")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
