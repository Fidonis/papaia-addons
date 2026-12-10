"""Open the erasure key and journal as root, then run as Paperless' user.

Key and journal are owned by the account of the core's configuration directory, mode
0600; the service of the lifecycle actions therefore starts as root with only the
capabilities DAC_OVERRIDE (open those two files), SETUID and SETGID (leave root). It opens
what exists of the two, then switches to USERMAP_UID/USERMAP_GID (Paperless' user, 1000
by default) and drops every group, before Django or any Paperless code runs. With
no-new-privileges and an empty bounding set after the switch, the process cannot regain
root.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from . import journal


@dataclass
class Opened:
    key: bytes | None
    journal_fd: int | None


def open_then_drop(environ: dict | None = None, *, setter=None) -> Opened:
    env = os.environ if environ is None else environ
    key: bytes | None = None
    fd: int | None = None
    try:
        with journal.KEY_PATH.open("rb") as fh:
            key = journal.parse_key(fh.read(4097))
    except FileNotFoundError:
        key = None
    try:
        fd = os.open(journal.JOURNAL_PATH, os.O_RDWR | os.O_APPEND | os.O_CLOEXEC
                     | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        fd = None
    uid = int(env.get("USERMAP_UID") or 1000)
    gid = int(env.get("USERMAP_GID") or 1000)
    if uid == 0 or gid == 0:
        raise PermissionError("USERMAP_UID and USERMAP_GID must not be root")
    if os.geteuid() == 0:
        (setter or _drop)(uid, gid)
    return Opened(key, fd)


def _drop(uid: int, gid: int) -> None:
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    if os.geteuid() == 0 or os.getegid() == 0:
        raise PermissionError("could not leave root")
