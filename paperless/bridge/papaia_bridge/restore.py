"""The reserved restore actions: erasure-replay and post-restore (contract generation 14).

`papaia-ctl restore`, `rollback` and `recover-snapshot` run both before the add-on
starts, with PAPAIA_ERASURE_TRIGGER (restore|rollback|recover-snapshot) and
PAPAIA_CORRELATION_ID; never `addon run`. A failure keeps the add-on stopped, and the
next start runs the step again; both are safe to repeat.

erasure-replay applies the add-on's erasure journal again (person.replay): every person
erased since the restored point is erased again, after a journaled transfer is repeated.
It prints one `erasure_replayed` row (papaia.audit/1) on standard output, whose
`detail.by_kind` the core reads. Without a journal file (lifecycle profile off) there is
nothing to replay; a journal with entries but no key is a failure (exit 5).

post-restore runs Paperless' sanity check once (read-only, counts only, kept for the
health of paperless-bridge-jobs): a restore whose originals and database do not match
shows up before anyone works with it. Errors it finds are reported, not fatal: the
jobs' health stays unhealthy until a clean check, and the operator reads the details
with `document_sanity_checker` (README, Bridge jobs).
"""

from __future__ import annotations

import json
import os
import sys

from . import journal, log

TRIGGERS = ("restore", "rollback", "recover-snapshot")
WRITER = "paperless-bridge-lifecycle"


def replayed_row(result: dict, trigger: str, correlation: str) -> dict:
    """The `erasure_replayed` row: counts and positions, no entry."""
    return {
        "format": "papaia.audit/1",
        "time": log.now_iso(),
        "correlation_id": correlation,
        "writer": f"paperless/{WRITER}",
        "role": "server",
        "identity_kind": "service",
        "service_account": "papaia-ctl",
        "object_ref": {"type": "erasure_journal", "id": journal.MODULE},
        "result": "allowed",
        "error_code": None,
        "event": "erasure_replayed",
        # The fields of the kit's `replay_detail`: every entry is applied again from the
        # start of the journal (the operations are idempotent), so `replayed_from` is 0
        # and `seq` is the journal's end.
        "detail": {
            "count": sum(result["by_kind"].values()),
            **({"seq": result["journal_end"]} if result["journal_end"] else {}),
            "trigger": trigger,
            "by_kind": result["by_kind"],
            "replayed_from": 0,
            "journal_end": result["journal_end"],
            "journal_behind": False,
        },
    }


def replay_main(key, journal_fd, correlation: str, out=None) -> int:
    from . import person

    trigger = os.environ.get("PAPAIA_ERASURE_TRIGGER", "")
    if trigger not in TRIGGERS:
        trigger = "restore"
    if journal_fd is None:
        result = {"by_kind": {}, "subjects": 0, "handed_over": 0, "journal_end": 0}
        log.emit(WRITER, "replay_without_journal", trigger=trigger)
    else:
        if key is None and journal.Journal(journal_fd).entries():
            log.emit(WRITER, "refused", action="erasure-replay", code=5,
                     reason="the journal has entries but the erasure key is not mounted")
            return 5
        result = (person.replay(key, journal_fd) if key is not None else
                  {"by_kind": {}, "subjects": 0, "handed_over": 0, "journal_end": 0})
    if journal_fd is not None:
        log.emit(WRITER, "erasure_replay", subjects=result["subjects"],
                 handed_over=result["handed_over"])
    row = replayed_row(result, trigger, correlation)
    print(json.dumps(row, ensure_ascii=True, separators=(",", ":")), file=out or sys.stdout,
          flush=True)
    return 0


def post_restore_main(correlation: str) -> int:
    from . import export

    try:
        numbers = export.run_sanity()
        log.emit(WRITER, "post_restore", sanity="clean", **numbers)
    except export.JobError as exc:
        log.emit(WRITER, "post_restore", sanity=exc.reason, message=str(exc))
    log.audit(WRITER, "restore.post_restore", event="post_restore_done",
              object_ref={"type": "module", "id": journal.MODULE}, correlation=correlation)
    return 0
