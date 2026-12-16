"""The per-request release of a person export (README, Requests of a person).

By default person-export hands out no title, content or original of any document. After
review, the reviewer releases single documents for one export request of the core in a
release file (whether the reviewer must be a second person follows the installation's
four-eyes setting, approvals.four_eyes):

    <RELEASE_DIR>/<sha256 of the person's sub, hex>.json
    {
      "format": "papaia.paperless-export-release/1",
      "subject_sha256": "<the same hash>",
      "request_id": "<the id `papaia-ctl person export` printed for the new request>",
      "document_ids": [12, 31],
      "reviewed_by": "<name of the reviewer>",
      "reviewed_at": "2026-12-10T09:00:00+01:00",
      "expires_at": "2026-12-12T09:00:00+01:00"
    }

RELEASE_DIR is `${PAPAIA_CONFIG_DIR}/security/paperless-export-release` on the host,
mounted read-only into paperless-bridge-lifecycle (Compose creates it, root-owned, 0755,
when it is missing): the operator writes it, the add-on only reads it, never through a
symbolic link. A release is valid only for the request it names (the core passes the
request id as PAPAIA_CORRELATION_ID and runs a request once), for at most MAX_DAYS after
its review and only before `expires_at`.

Before the export reads anything, it claims the release: a record named by the SHA-256 of
the release file is created exclusively (O_CREAT|O_EXCL) in Paperless' data volume
(`papaia-bridge/export-releases-used/`); of two exports at the same time only one gets
it. If the export fails before its answer is written, the claim is removed again; after
the answer is written (exit 0) the record says `used`. What the core does with the answer
afterwards (the archive) the add-on does not learn. A restore of the data volume removes
the records; the request id keeps such a release from being used again. A release that is
malformed, a symbolic link, expired, used, or names another person or request is ignored
with a warning: the export is the default one.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

FORMAT = "papaia.paperless-export-release/1"
RELEASE_DIR = Path(os.environ.get("PAPERLESS_EXPORT_RELEASE_DIR",
                                  "/etc/papaia/paperless-export-release"))
MAX_BYTES = 65_536
MAX_DAYS = 7
MAX_IDS = 10_000
_HEX = re.compile(r"\A[0-9a-f]{64}\Z")
_UUID = re.compile(r"\A[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}\Z")
KEYS = {"format", "subject_sha256", "request_id", "document_ids", "reviewed_by",
        "reviewed_at", "expires_at"}


@dataclass(frozen=True)
class Release:
    document_ids: tuple[int, ...]
    request_id: str
    reviewed_by: str
    reviewed_at: str
    expires_at: str
    digest: str  # SHA-256 of the release file: the name of its use record


class Ignored(ValueError):
    """The release cannot be used; `reason` is a short code, the message names no value."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def subject_hash(sub: str) -> str:
    return hashlib.sha256(sub.encode("utf-8")).hexdigest()


def used_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "papaia-bridge" / "export-releases-used"


def _when(value, name: str) -> _dt.datetime:
    if not isinstance(value, str):
        raise Ignored("malformed", f"{name} is not a date and time")
    try:
        when = _dt.datetime.fromisoformat(value)
    except ValueError:
        raise Ignored("malformed", f"{name} is not an ISO 8601 date and time") from None
    if when.tzinfo is None:
        raise Ignored("malformed", f"{name} has no time zone")
    return when


def _same_request(a: str, b: str | None) -> bool:
    return b is not None and a.replace("-", "") == b.lower().replace("-", "")


def parse(raw: bytes, sub: str, request: str | None, now: _dt.datetime) -> Release:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Ignored("malformed", "the release is not JSON") from None
    if not isinstance(data, dict) or set(data) != KEYS or data["format"] != FORMAT:
        raise Ignored("malformed", f"the release needs exactly the keys {sorted(KEYS)} and "
                                   f"format {FORMAT}")
    if not isinstance(data["subject_sha256"], str) or not _HEX.match(data["subject_sha256"]):
        raise Ignored("malformed", "subject_sha256 is not a SHA-256 in hex")
    if data["subject_sha256"] != subject_hash(sub):
        raise Ignored("other_subject", "the release names another person")
    if not isinstance(data["request_id"], str) or not _UUID.match(data["request_id"]):
        raise Ignored("malformed", "request_id is not the id of a request")
    if not _same_request(data["request_id"], request):
        raise Ignored("other_request", "the release names another request")
    ids = data["document_ids"]
    if not isinstance(ids, list) or not ids or len(ids) > MAX_IDS or any(
            isinstance(i, bool) or not isinstance(i, int) or i < 1 for i in ids):
        raise Ignored("malformed", "document_ids is not a non-empty list of document ids")
    reviewer = data["reviewed_by"]
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 200:
        raise Ignored("malformed", "reviewed_by is empty")
    reviewed = _when(data["reviewed_at"], "reviewed_at")
    expires = _when(data["expires_at"], "expires_at")
    if reviewed > now:
        raise Ignored("malformed", "reviewed_at lies in the future")
    if expires <= reviewed or expires - reviewed > _dt.timedelta(days=MAX_DAYS):
        raise Ignored("malformed", f"expires_at must lie after reviewed_at, at most "
                                   f"{MAX_DAYS} days")
    if expires <= now:
        raise Ignored("expired", "the release has expired")
    return Release(tuple(sorted(set(ids))), data["request_id"], reviewer.strip(),
                   data["reviewed_at"], data["expires_at"], hashlib.sha256(raw).hexdigest())


def _read(path: Path) -> bytes | None:
    """The release file's bytes, None when there is none; never through a symbolic link."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        if path.is_symlink():
            raise Ignored("symlink", "the release file is a symbolic link") from None
        raise Ignored("unreadable", f"the release file cannot be read ({exc.strerror})") from None
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise Ignored("unreadable", "the release is not a regular file")
        raw = fh.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise Ignored("malformed", "the release file is too large")
    return raw


def find(sub: str, request: str | None, data_dir: Path, folder: Path | None = None,
         now: _dt.datetime | None = None) -> Release | None:
    """The valid release for `sub` and `request`, None when there is none; Ignored when
    there is one that cannot be used."""
    raw = _read((folder or RELEASE_DIR) / f"{subject_hash(sub)}.json")
    if raw is None:
        return None
    found = parse(raw, sub, request, now or _dt.datetime.now(_dt.UTC))
    if (used_dir(data_dir) / f"{found.digest}.json").exists():
        raise Ignored("used", "the release was used by an earlier export")
    return found


def _record(found: Release, state: str, now: _dt.datetime | None,
            released: list[int] | None = None) -> bytes:
    return json.dumps({
        "state": state, "at": (now or _dt.datetime.now(_dt.UTC)).isoformat(timespec="seconds"),
        "request_id": found.request_id, "document_ids": released
        if released is not None else list(found.document_ids),
        "reviewed_by": found.reviewed_by, "reviewed_at": found.reviewed_at,
    }).encode("utf-8")


def claim(found: Release, data_dir: Path, now: _dt.datetime | None = None) -> Path:
    """Take `found` for this export before anything is read: the use record is created
    exclusively, so of two exports at the same time only one gets it (Ignored `used`)."""
    folder = used_dir(data_dir)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f"{found.digest}.json"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise Ignored("used", "the release was used by an earlier export") from None
    with os.fdopen(fd, "wb") as fh:
        fh.write(_record(found, "claimed", now))
    return path


def unclaim(path: Path) -> None:
    """Give a claim back: the export failed before its answer was written."""
    path.unlink(missing_ok=True)


def mark_used(found: Release, path: Path, released: list[int],
              now: _dt.datetime | None = None) -> None:
    """The answer is written: the record says which documents were released."""
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(_record(found, "used", now, released))
    os.replace(tmp, path)
