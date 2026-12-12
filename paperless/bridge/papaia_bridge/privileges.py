"""Open the erasure key and journal as root, then run as Paperless' user.

Key and journal are owned by the account of the core's configuration directory, mode
0600. The service of the lifecycle actions (paperless-bridge-lifecycle) therefore starts
as root with the capabilities DAC_OVERRIDE (open those two files regardless of their
owner), SETUID and SETGID (leave root) and no other. This module opens what exists of the
two, then sets the supplementary groups to none, the real, effective and saved group id
to USERMAP_GID and the user ids to USERMAP_UID (Paperless' user, 1000 by default), before
Django or any Paperless code is imported.

After the switch the process has no capability left: a change of all user ids away from
0 clears the permitted and effective sets (capabilities(7), unless SECBIT_KEEP_CAPS is
set, which nothing here does), and no-new-privileges keeps an exec from granting any. The
bounding set is not touched; it does not matter once the permitted set is empty and no
file capability can apply.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from . import journal


@dataclass
class Opened:
    key: bytes | None
    journal_fd: int | None
    # Where the journal stands (journal.locate) and the module name it names.
    journal_state: str = "no_folder"
    module: str = journal.MODULE


def open_then_drop(environ: dict | None = None, *, setter=None, folder=None) -> Opened:
    env = os.environ if environ is None else environ
    key: bytes | None = None
    fd: int | None = None
    try:
        with journal.KEY_PATH.open("rb") as fh:
            key = journal.parse_key(fh.read(4097))
    except FileNotFoundError:
        key = None
    where = journal.locate(folder)
    if where.state == "open":
        fd = os.open(where.path, os.O_RDWR | os.O_APPEND | os.O_CLOEXEC
                     | getattr(os, "O_NOFOLLOW", 0))
    uid = int(env.get("USERMAP_UID") or 1000)
    gid = int(env.get("USERMAP_GID") or 1000)
    if uid == 0 or gid == 0:
        raise PermissionError("USERMAP_UID and USERMAP_GID must not be root")
    if os.geteuid() == 0:
        (setter or _drop)(uid, gid)
    return Opened(key, fd, where.state, where.module or journal.MODULE)


def refuse_root(what: str) -> None:
    """Stop an action that must never run as root (it is not one of the lifecycle steps)."""
    if os.geteuid() == 0:
        raise PermissionError(f"{what} does not run as root; use paperless-bridge-actions")


def _drop(uid: int, gid: int) -> None:
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    if os.geteuid() == 0 or os.getegid() == 0:
        raise PermissionError("could not leave root")
