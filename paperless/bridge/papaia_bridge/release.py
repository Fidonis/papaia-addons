"""The per-request release of a person export (README, Requests of a person).

By default person-export hands out no title, content or original of any document. After
review, a second person releases single documents for one request in a release file:

    <RELEASE_DIR>/<sha256 of the person's sub, hex>.json
    {
      "format": "papaia.paperless-export-release/1",
      "subject_sha256": "<the same hash>",
      "document_ids": [12, 31],
      "reviewed_by": "<name of the reviewer>",
      "reviewed_at": "2026-12-10T09:00:00+01:00",
      "expires_at": "2026-12-12T09:00:00+01:00"
    }

RELEASE_DIR is `${PAPAIA_CONFIG_DIR}/security/paperless-export-release` on the host,
mounted read-only into paperless-bridge-lifecycle: the operator writes it, the add-on only
reads it. A release is valid for at most MAX_DAYS after its review and only before
`expires_at`. It is used by one successful export: then a record (hash of the release
file, the time, the ids, the reviewer) is written to Paperless' data volume
(`papaia-bridge/export-releases-used/`), and the same file is never used again. (The file
itself cannot be renamed: the mount is read-only.) A release that is malformed, expired,
used, or names another person is ignored with a warning: the export is the default one.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

FORMAT = "papaia.paperless-export-release/1"
RELEASE_DIR = Path(os.environ.get("PAPERLESS_EXPORT_RELEASE_DIR",
                                  "/etc/papaia/paperless-export-release"))
MAX_BYTES = 65_536
MAX_DAYS = 30
MAX_IDS = 10_000
_HEX = re.compile(r"\A[0-9a-f]{64}\Z")
KEYS = {"format", "subject_sha256", "document_ids", "reviewed_by", "reviewed_at",
        "expires_at"}


@dataclass(frozen=True)
class Release:
    document_ids: tuple[int, ...]
    reviewed_by: str
    reviewed_at: str
    expires_at: str
    digest: str  # SHA-256 of the release file: the key of its use record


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


def parse(raw: bytes, sub: str, now: _dt.datetime) -> Release:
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
    return Release(tuple(sorted(set(ids))), reviewer.strip(), data["reviewed_at"],
                   data["expires_at"], hashlib.sha256(raw).hexdigest())


def find(sub: str, data_dir: Path, folder: Path | None = None,
         now: _dt.datetime | None = None) -> Release | None:
    """The valid release for `sub`, None when there is none; Ignored when there is one
    that cannot be used."""
    folder = folder or RELEASE_DIR
    path = folder / f"{subject_hash(sub)}.json"
    try:
        with path.open("rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return None
    except OSError:
        raise Ignored("unreadable", "the release file cannot be read") from None
    if len(raw) > MAX_BYTES:
        raise Ignored("malformed", "the release file is too large")
    found = parse(raw, sub, now or _dt.datetime.now(_dt.UTC))
    if (used_dir(data_dir) / f"{found.digest}.json").exists():
        raise Ignored("used", "the release was used by an earlier export")
    return found


def consume(found: Release, data_dir: Path, released: list[int],
            now: _dt.datetime | None = None) -> None:
    """Record the use of `found` (after a successful export): never used again."""
    folder = used_dir(data_dir)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {"used_at": (now or _dt.datetime.now(_dt.UTC)).isoformat(timespec="seconds"),
              "document_ids": released, "reviewed_by": found.reviewed_by,
              "reviewed_at": found.reviewed_at}
    tmp = folder / f".{found.digest}.tmp"
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, folder / f"{found.digest}.json")
