"""The bridge's jobs: `python3 -m papaia_bridge.jobs`, service paperless-bridge-jobs.

Runs in the Paperless image beside Paperless, as Paperless' user, with Paperless'
settings. Compose starts it once Paperless is healthy, that is after Paperless has
migrated the database.

- Start tasks run once after start and are tried again every RETRY_SECONDS until they
  succeed (a database that is briefly away does not leave them undone).
- Periodic tasks run when due (`due`); a failed run is tried again after its
  `retry_seconds`. Their last success is read back from what they wrote, so a restart
  does not run them again early.

Tasks of this release: `groups` and `retention-field` (start: the retention date field
exists and the retention table can be read, retention.py), `export` and `sanity`
(periodic, each off unless its interval is set, export.py), `retention` (the daily repair
pass while the retention table lists document types).

Each run is recorded in the state file that the health check reads (state.py). A sanity
check that finds errors is recorded and reported, but never turns the health bad.
"""

from __future__ import annotations

import os
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import export, groups, log, retention, state

TICK = 30
RETRY_SECONDS = 300
PERIODIC_RETRY_SECONDS = 3600
SANITY_RETRY_SECONDS = 24 * 3600
RETENTION_HOURS = 24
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
    retry_seconds: int = RETRY_SECONDS

    def wanted(self, now: float) -> bool:
        if self.due is None:
            if self.done:
                return False
            return self.last_attempt is None or now - self.last_attempt >= RETRY_SECONDS
        if self.last_attempt is not None and self.last_success != self.last_attempt \
                and now - self.last_attempt < self.retry_seconds:
            return False
        return self.due(self.last_success, now)


def bootstrap_groups() -> dict:
    names = groups.parse(os.environ.get(groups.ENV))
    if not names:
        return {"created": 0, "present": 0}
    # One correlation id for the rows of one run.
    return groups.ensure(names, correlation=log.correlation_id(""))


def _since(stamp: str | None) -> float | None:
    if not stamp:
        return None
    try:
        return export.parse_iso(stamp)
    except ValueError:
        return None


def _last_clean_sanity() -> float | None:
    """When the last check without errors ran; None after one with errors, so the check
    runs again soon after a restart (an operator may have repaired the archive)."""
    previous = export.last_sanity()
    return None if previous.get("has_error") else _since(previous.get("at"))


def tasks(current: dict | None = None) -> list[Task]:
    """The tasks of this release, in the order they run. A malformed interval is a
    failed task of its own, so the others still run."""
    current = {} if current is None else current
    found = [Task("groups", bootstrap_groups),
             Task("retention-field", retention.ensure_field_task)]
    # A failed export is tried again after an hour; a check that found errors once a
    # day (the errors stay until someone repairs them, and the check reads every file).
    for name, env, default, run, last, retry in (
        ("export", export.EXPORT_ENV, export.EXPORT_DEFAULT, export.run_export,
         export.last_export, PERIODIC_RETRY_SECONDS),
        ("sanity", export.SANITY_ENV, export.SANITY_DEFAULT, export.run_sanity,
         _last_clean_sanity, SANITY_RETRY_SECONDS),
    ):
        try:
            hours = export.interval_hours(env, default)
        except export.JobError as exc:
            message = str(exc)
            found.append(Task(name, lambda message=message: _raise(message)))
            continue
        if hours:
            found.append(Task(name, run, due=export.every(hours), last_success=last(),
                              retry_seconds=retry))
    try:
        listed = bool(retention.load_table())
    except retention.TableError:
        # The start task `retention-field` reports it.
        listed = False
    if listed:
        # Once after start, then daily; each run only fills missing dates.
        found.append(Task("retention", retention.apply,
                          due=export.every(RETENTION_HOURS),
                          retry_seconds=PERIODIC_RETRY_SECONDS))
    checking = any(task.name == "sanity" and task.due for task in found)
    if checking and export.last_sanity().get("has_error"):
        # Reported from before the restart, until the next check says otherwise.
        state.record(current, "sanity", False, reason="sanity_errors")
    return found


def _raise(message: str) -> dict:
    raise export.JobError("bad_interval", message)


class Stop(Exception):
    pass


def _stop(_signum, _frame) -> None:
    raise Stop


def run_once(task: Task, current: dict, now: float) -> None:
    task.last_attempt = now
    # The health check accepts a still heartbeat while a task runs (state.py).
    current["running"] = {"task": task.name, "since": int(now)}
    state.save(current)
    try:
        numbers = task.run() or {}
    except Stop:
        raise
    except Exception as exc:  # noqa: BLE001 - a failed task is reported, the loop goes on
        current.pop("running", None)
        reason = getattr(exc, "reason", None) or type(exc).__name__
        detail = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else ""
        state.record(current, task.name, False, reason=reason)
        log.emit(COMPONENT, "task_failed", task=task.name, reason=reason, detail=detail[:300])
        return
    current.pop("running", None)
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
        current: dict = {}
        loop(tasks(current), current=current)
    except Stop:
        log.emit(COMPONENT, "stopped")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
