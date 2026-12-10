"""The add-on's erasure journal: references only, never content.

The core binds the journal file `<backup target>/erasure-journal/paperless.jsonl` into
the services of the reserved actions `person-erase` and `erasure-replay` at JOURNAL_PATH
(mode 0600, owned by the account of the configuration directory) and the add-on mounts
the installation key `erasure-hmac` read-only at KEY_PATH. Both are opened before the
action drops its privileges (privileges.py); this module works on the open file.

One line per entry, compact JSON, at most 4096 bytes, in this field order:

    {"id": <uuid4>, "module": "paperless", "seq": <n>, "kind": "erase"|"erase_subject",
     "object_ref": ..., "subject_ref": <HMAC-SHA256(key, sub) hex>, "at":
     "YYYY-MM-DDTHH:MM:SS.mmmZ", "reason": ...}

`seq` continues the file without a gap, under an exclusive lock; a torn last line (a
write cut off before its line feed) is cut off before appending. The add-on writes
`erase_subject` lines: "erase what this module keeps of the subject in `object_ref`
(a category)"; its `erasure-replay` finds the subject again by the same HMAC over the
`sub` of each Paperless account.
"""

from __future__ import annotations

import datetime as _dt
import fcntl
import hashlib
import hmac
import json
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

MODULE = "paperless"
JOURNAL_PATH = Path(os.environ.get(
    "PAPAIA_ERASURE_JOURNAL", "/var/lib/papaia-backup/erasure-journal/paperless.jsonl"))
KEY_PATH = Path(os.environ.get("PAPAIA_ERASURE_KEY", "/run/papaia/erasure-hmac"))
MAX_LINE = 4096
KINDS = ("erase", "erase_subject")
_KEY = re.compile(rb"\A([0-9A-Fa-f]{64,2048})(?:\r?\n)?\Z")
_OBJECT_REF = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:@+#=-]{0,255}\Z")
_REASON = re.compile(r"\A[a-z][a-z0-9_.-]{0,63}\Z")
_SUBJECT_REF = re.compile(r"\A[0-9a-f]{64}\Z")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
FIELDS = ("id", "module", "seq", "kind", "object_ref", "subject_ref", "at", "reason")


class JournalError(RuntimeError):
    pass


def parse_key(raw: bytes) -> bytes:
    """The key of `erasure-hmac`: 64 to 2048 hex digits, one optional line break."""
    found = _KEY.match(raw)
    if not found or len(found[1]) % 2:
        raise JournalError("erasure-hmac must hold 64 to 2048 hex digits")
    return bytes.fromhex(found[1].decode("ascii"))


def subject_ref(key: bytes, sub: str) -> str:
    if not sub or len(sub) > 255 or _CONTROL.search(sub):
        raise ValueError("sub must be 1 to 255 characters without control characters")
    return hmac.new(key, sub.encode("utf-8"), hashlib.sha256).hexdigest()


def now_at() -> str:
    moment = _dt.datetime.now(_dt.UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


@dataclass(frozen=True)
class Entry:
    id: str
    seq: int
    kind: str
    object_ref: str
    subject_ref: str
    at: str
    reason: str
    module: str = MODULE

    def line(self) -> bytes:
        record = {name: getattr(self, name) for name in FIELDS}
        data = (json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n").encode()
        if len(data) > MAX_LINE:
            raise JournalError("journal line longer than 4096 bytes")
        return data


def parse_line(raw: bytes) -> Entry:
    record = json.loads(raw)
    if not isinstance(record, dict) or set(record) != set(FIELDS):
        raise JournalError("journal line with unknown or missing fields")
    if record["module"] != MODULE:
        raise JournalError("journal line of another module")
    if record["kind"] not in KINDS:
        raise JournalError("journal line of an unknown kind")
    if not isinstance(record["seq"], int) or record["seq"] < 1:
        raise JournalError("journal line without a positive seq")
    if not _SUBJECT_REF.match(str(record["subject_ref"])):
        raise JournalError("journal line with a malformed subject_ref")
    return Entry(**{name: record[name] for name in FIELDS})


def read_fd(fd: int) -> list[Entry]:
    """Every whole line of the journal, checked; a torn last line is left out."""
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = []
    while True:
        block = os.read(fd, 1 << 16)
        if not block:
            break
        chunks.append(block)
    data = b"".join(chunks)
    entries = []
    for raw in data.split(b"\n")[:-1] if data else []:
        if raw:
            entries.append(parse_line(raw))
    for expected, entry in enumerate(entries, start=1):
        if entry.seq != expected:
            raise JournalError(f"journal has a gap before seq {entry.seq}")
    return entries


class Journal:
    """Appends entries to the journal file open at `fd`."""

    def __init__(self, fd: int) -> None:
        self.fd = fd

    def append(self, items: list[tuple[str, str, str, str]]) -> list[Entry]:
        """Write (kind, object_ref, subject_ref, reason) entries; the written entries.
        All lines are written and synced before this returns."""
        for kind, object_ref, subject, reason in items:
            if kind not in KINDS or not _OBJECT_REF.match(object_ref) \
                    or not _SUBJECT_REF.match(subject) or not _REASON.match(reason):
                raise JournalError("malformed journal entry")
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        try:
            size = os.lseek(self.fd, 0, os.SEEK_END)
            if size:
                os.lseek(self.fd, size - 1, os.SEEK_SET)
                if os.read(self.fd, 1) != b"\n":
                    # A torn last line: cut it off, the entry it began was never complete.
                    os.lseek(self.fd, 0, os.SEEK_SET)
                    data = os.read(self.fd, size)
                    os.ftruncate(self.fd, data.rfind(b"\n") + 1)
            last = read_fd(self.fd)
            seq = last[-1].seq if last else 0
            written = []
            payload = b""
            at = now_at()
            for kind, object_ref, subject, reason in items:
                seq += 1
                entry = Entry(str(uuid.uuid4()), seq, kind, object_ref, subject, at, reason)
                payload += entry.line()
                written.append(entry)
            os.lseek(self.fd, 0, os.SEEK_END)
            view = memoryview(payload)
            while view:
                view = view[os.write(self.fd, view):]
            os.fsync(self.fd)
            return written
        finally:
            fcntl.flock(self.fd, fcntl.LOCK_UN)

    def entries(self) -> list[Entry]:
        fcntl.flock(self.fd, fcntl.LOCK_SH)
        try:
            return read_fd(self.fd)
        finally:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
