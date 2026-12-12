"""The add-on's actions: `python3 -m papaia_bridge.actions <action> [arguments]`.

Run by the core as `docker compose run --rm -T <service> <args>` (the manifest's
`actions:`), in the Paperless image with Paperless' settings and models. Standard input
is closed; the result goes to standard output, messages to standard error. Each action's
module documents its contract.

The person actions (person.py) and the restore actions (restore.py) run in
paperless-bridge-lifecycle, which starts as root
with DAC_OVERRIDE, SETUID and SETGID only: the erasure key and journal are opened first,
then the process becomes Paperless' user (privileges.py) before any Paperless code is
loaded. A refusal exits with its own code and changes nothing.

The operator actions `events-setup` and `sanity-check` run in paperless-bridge-actions as
Paperless' user and refuse to run as root.
"""

from __future__ import annotations

import os
import sys

PERSON = ("person-export", "person-erase", "transfer-ownership")
RESTORE = ("erasure-replay", "post-restore")


def _person(name: str) -> int:
    from . import log, privileges

    opened = privileges.open_then_drop()
    os.umask(0o077)
    from . import paperless

    paperless.setup()
    from . import person

    sub = os.environ.get("PAPAIA_PERSON_SUB", "")
    correlation = log.correlation_id()
    if not sub:
        print(f"{name}: PAPAIA_PERSON_SUB is not set", file=sys.stderr)
        return 2
    try:
        if name == "person-export":
            return person.export_main(sub, correlation)
        if name == "transfer-ownership":
            return person.transfer_main(sub, os.environ.get("PAPAIA_NEW_OWNER_SUB", ""),
                                        opened.key, correlation)
        return person.erase_main(sub, opened.key, opened.journal_fd, correlation,
                                 module=opened.module)
    except person.Refused as exc:
        log.emit(person.WRITER, "refused", action=name, code=exc.code, reason=str(exc))
        return exc.code


def _restore(name: str) -> int:
    from . import log, privileges

    opened = privileges.open_then_drop()
    os.umask(0o077)
    from . import paperless

    paperless.setup()
    from . import person, restore

    correlation = log.correlation_id()
    try:
        if name == "erasure-replay":
            return restore.replay_main(opened.key, opened.journal_fd, correlation,
                                       state=opened.journal_state, module=opened.module)
        return restore.post_restore_main(correlation, opened.module)
    except person.Refused as exc:
        log.emit(restore.WRITER, "refused", action=name, code=exc.code, reason=str(exc))
        return exc.code


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: papaia_bridge.actions <action> [arguments]", file=sys.stderr)
        return 2
    name, rest = argv[0], argv[1:]
    if name in PERSON:
        return _person(name)
    if name in RESTORE:
        return _restore(name)
    if name in ("events-setup", "sanity-check"):
        from . import privileges

        try:
            privileges.refuse_root(name)
        except PermissionError as exc:
            print(f"{name}: {exc}", file=sys.stderr)
            return 2
        if name == "sanity-check":
            from . import export, paperless

            paperless.setup()
            return export.sanity_check_main()
        from . import events

        return events.main(rest)
    print(f"unknown action: {name}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
