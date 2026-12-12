"""The reserved restore actions: erasure-replay and post-restore (contract generation 14).

`papaia-ctl restore`, `rollback` and `recover-snapshot` run both before the add-on
starts, with PAPAIA_ERASURE_TRIGGER (restore|rollback|recover-snapshot) and
PAPAIA_CORRELATION_ID; never `addon run`. A failure (exit status other than 0) keeps the
add-on stopped, and the next start runs the step again; both are safe to repeat.

erasure-replay applies the add-on's erasure journal again (person.replay), entry by entry
in `seq` order: a journaled transfer hands the restored account's objects to the new
owner again (to the owner a later transfer of that new owner named, or to the add-on's
administrator, when the new owner is gone), the erase follows. It never stops for
ownership: whatever an erased person owned has an owner afterwards. It prints one
`erasure_replayed` row (papaia.audit/1) on standard output, whose `detail.by_kind` the
core reads. Where the journal stands (journal.locate):

- the core bound it in: it is applied; an empty journal is nothing to replay;
- no journal folder, and the add-on never wrote a journal (no marker in the data
  volume): the installation keeps no erasure journal (lifecycle profile or backup target
  off) and person-erase refuses there, so nothing can be replayed; exit 0 with the
  reason `no_journal_kept` and a warning on standard error: an erasure made while the
  profile was on, after the restored point, is not applied again (the restored data
  volume may predate the marker); the operator turns the profile on and restores again;
- no journal folder although the add-on wrote one before, or a folder without the file:
  exit 5, the journal is not where the core binds it; nothing is changed;
- entries but no key: exit 5.

post-restore makes the restored archive usable and checks it, in this order:

1. `document_index reindex`: the search index lives in the data volume and may be older
   or newer than the database it was restored with;
2. `document_create_classifier`: the automatic matching is retrained on the restored
   documents (it does nothing when no tag, correspondent, type or path matches
   automatically);
3. Paperless' sanity check (`documents.sanity_checker.check_sanity`): every original,
   archive file and thumbnail exists and matches its checksum.

A step that fails ends with exit 1 and the reason on standard error (counts and codes,
never file names or content). Errors the sanity check finds are reported by default
(PAPERLESS_POST_RESTORE_SANITY=report: exit 0, recorded for the jobs' health and listed
by `sanity-check`); with PAPERLESS_POST_RESTORE_SANITY=fail they end with exit 1 too, and
the add-on stays stopped until the archive is repaired (README, Restore). The ids and codes of the documents with errors are written to the data volume
and listed by the action `sanity-check`.
"""

from __future__ import annotations

import json
import os
import sys

from . import journal, log

TRIGGERS = ("restore", "rollback", "recover-snapshot")
WRITER = "paperless-bridge-lifecycle"
SANITY_MODE_ENV = "PAPERLESS_POST_RESTORE_SANITY"


def replayed_row(result: dict, trigger: str, correlation: str,
                 module: str = journal.MODULE) -> dict:
    """The `erasure_replayed` row: counts and positions, no entry."""
    return {
        "format": "papaia.audit/1",
        "time": log.now_iso(),
        "correlation_id": correlation,
        "writer": f"paperless/{WRITER}",
        "role": "server",
        "identity_kind": "service",
        "service_account": "papaia-ctl",
        "object_ref": {"type": "erasure_journal", "id": module},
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


EMPTY = {"by_kind": {}, "subjects": 0, "handed_over": 0, "to_fallback": 0, "journal_end": 0}


def _refuse(reason: str, message: str) -> int:
    log.emit(WRITER, "refused", action="erasure-replay", code=5, reason=reason,
             message=message)
    print(f"erasure-replay: {message}", file=sys.stderr, flush=True)
    return 5


def replay_main(key, journal_fd, correlation: str, out=None, *,
                state: str = "open", module: str = journal.MODULE,
                data_dir=None) -> int:
    from pathlib import Path

    from . import person

    trigger = os.environ.get("PAPAIA_ERASURE_TRIGGER", "")
    if trigger not in TRIGGERS:
        trigger = "restore"
    if journal_fd is None:
        if data_dir is None:
            from django.conf import settings

            data_dir = Path(settings.DATA_DIR)
        used = journal.read_marker(Path(data_dir))
        if state == "no_file":
            return _refuse("journal_missing", "the journal folder holds no journal; the "
                           "core's binding is broken, nothing was replayed")
        if used:
            return _refuse("journal_missing", "this add-on wrote an erasure journal, but "
                           "none is bound in (lifecycle profile or backup target off?); "
                           "nothing was replayed")
        log.emit(WRITER, "erasure_replay", reason="no_journal_kept", trigger=trigger,
                 warning="erasures_not_replayable")
        print(f"erasure-replay: WARNING: no erasure journal is bound in (the core's lifecycle "
              f"profile or backup target is off), so no erasure is applied again after this "
              f"{trigger}. If persons were erased in this add-on after the restored point "
              f"while the profile was on, turn it on and run the {trigger} again.",
              file=sys.stderr, flush=True)
        result = dict(EMPTY)
    else:
        entries = journal.Journal(journal_fd, module).entries()
        if entries and key is None:
            return _refuse("key_missing", "the journal has entries but the erasure key is "
                           "not mounted; nothing was replayed")
        result = person.replay(key, journal_fd, module) if entries else dict(EMPTY)
        log.emit(WRITER, "erasure_replay", subjects=result["subjects"],
                 handed_over=result["handed_over"], to_fallback=result["to_fallback"],
                 journal_end=result["journal_end"])
    row = replayed_row(result, trigger, correlation, module)
    print(json.dumps(row, ensure_ascii=True, separators=(",", ":")), file=out or sys.stdout,
          flush=True)
    return 0


def sanity_mode(environ) -> str:
    """`report` (default: upgrade-safe, errors recorded) or `fail` (opt-in)."""
    value = environ.get(SANITY_MODE_ENV, "").strip().lower()
    return "fail" if value == "fail" else "report"


def post_restore(manage=None, sanity=None, environ: dict | None = None) -> tuple[int, dict]:
    """(exit status, what was done) of post-restore; see the module's description."""
    from . import export

    env = os.environ if environ is None else environ
    if manage is None:
        from . import paperless

        manage = paperless.manage
    sanity = sanity or export.run_sanity
    done: dict = {}
    for step, args in (("reindex", ("document_index", "reindex", "--no-progress-bar")),
                       ("classifier", ("document_create_classifier",))):
        try:
            status = manage(*args)
        except Exception as exc:  # noqa: BLE001 - the step's failure is the answer
            done[step] = type(exc).__name__
            return 1, done
        done[step] = "done" if not status else f"exit_{status}"
        if status:
            return 1, done
    try:
        numbers = sanity()
        done["sanity"] = "clean"
        done.update(numbers)
    except export.JobError as exc:
        done["sanity"] = exc.reason
        done.update(exc.numbers)
        if sanity_mode(env) == "report":
            done["accepted"] = True
            return 0, done
        return 1, done
    return 0, done


def post_restore_main(correlation: str, module: str = journal.MODULE) -> int:
    status, done = post_restore()
    log.emit(WRITER, "post_restore", **done)
    log.audit(WRITER, "restore.post_restore",
              event="post_restore_done" if status == 0 else "post_restore_failed",
              object_ref={"type": "module", "id": module}, correlation=correlation,
              detail=done)
    if status:
        print("post-restore: the restored archive is not usable as it is "
              f"({json.dumps(done, separators=(',', ':'))}); the action sanity-check lists "
              "the documents, README Restore says what to do", file=sys.stderr, flush=True)
    return status
