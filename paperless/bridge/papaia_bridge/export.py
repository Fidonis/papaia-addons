"""Scheduled export and sanity check of the archive (jobs `export` and `sanity`).

Export: Paperless' own `document_exporter` into `<EXPORT_DIR>/paperless-export`, in
mirror mode (`--delete`): one copy, updated in place, never a growing series, so it does
not fill the disk over time. Beside it:

- `paperless-export.SHA256SUMS`: a checksum of every exported file (`sha256sum -c`);
- `paperless-export.json`: the Paperless version (an export imports only into the same
  version), start and end, counts, whether sensitive fields are encrypted, and `ok`.

While an export runs, `paperless-export.json` says `"ok": false, "state": "running"`, so
a copy taken in between is never mistaken for a whole one. Before it starts, the free
space of the export file system is compared with what the export still needs; too little
skips the run with the reason `insufficient_space`.

Sanity: Paperless' own sanity check (`documents.sanity_checker.check_sanity`, read-only).
Its last result is kept in Paperless' data volume: counts, and per document with errors
its id and the codes of PROBLEMS (never a title, a file name or content), which the
action `sanity-check` prints. The jobs report a failing check in their state; it never
turns their health bad (state.py), since errors of an old archive are not a fault of the
jobs.

Both are off unless set (hours between runs; 0 is off).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

EXPORT_DIR = Path(os.environ.get("PAPAIA_BRIDGE_EXPORT_DIR", "/usr/src/paperless/export"))
MEDIA_DIR = Path(os.environ.get("PAPAIA_BRIDGE_MEDIA_DIR", "/usr/src/paperless/media"))
DATA_DIR = Path(os.environ.get("PAPAIA_BRIDGE_DATA_DIR", "/usr/src/paperless/data"))
TARGET_NAME = "paperless-export"
SUMS_NAME = "paperless-export.SHA256SUMS"
INFO_NAME = "paperless-export.json"
INFO_FORMAT = "papaia.paperless-export/1"
SANITY_FILE_NAME = "papaia-bridge/sanity.json"

EXPORT_ENV = "PAPERLESS_EXPORT_INTERVAL_HOURS"
SANITY_ENV = "PAPERLESS_SANITY_INTERVAL_HOURS"
PASSPHRASE_ENV = "PAPERLESS_EXPORT_PASSPHRASE"
EXPORT_DEFAULT = 0  # off: an export doubles the space of the documents
SANITY_DEFAULT = 0  # off: an opt-in, an existing installation keeps its behaviour
MAX_HOURS = 24 * 90
# Room kept free beyond what the export still needs.
SPARE_BYTES = 512 * 1024 * 1024


class JobError(RuntimeError):
    """A run that did not succeed; `reason` is a short code for the health check,
    `numbers` the counts it found (a sanity check with errors)."""

    def __init__(self, reason: str, message: str = "", numbers: dict | None = None) -> None:
        super().__init__(message or reason)
        self.reason = reason
        self.numbers = numbers or {}


# The problems of Paperless' sanity check, by the start of its message (3.5.1,
# documents/sanity_checker.py). A message not listed here is `other`.
PROBLEMS = (
    ("Original of document does not exist", "original_missing"),
    ("Cannot read original file", "original_unreadable"),
    ("Checksum mismatch. Stored", "original_changed"),
    ("Archived version of document does not exist", "archive_missing"),
    ("Cannot read archive file", "archive_unreadable"),
    ("Checksum mismatch of archived document", "archive_changed"),
    ("Document has an archive file checksum, but no archive filename", "archive_inconsistent"),
    ("Document has an archive file, but its checksum is missing", "archive_inconsistent"),
    ("Thumbnail of document does not exist", "thumbnail_missing"),
    ("Cannot read thumbnail file", "thumbnail_unreadable"),
    ("Orphaned file in media dir", "orphaned_file"),
    ("Document contains no OCR data", "no_text"),
)


def problem_code(message: str) -> str:
    for start, code in PROBLEMS:
        if message.startswith(start):
            return code
    return "other"


def problems(messages) -> list[dict]:
    """Per document with an error or warning: its id and the sorted codes of them; the
    global warnings (orphaned files) as document None. Infos are left out."""
    rows = []
    for doc, entries in messages.iter_messages():
        codes = sorted({problem_code(e["message"]) for e in entries if e["level"] >= 30})
        if codes:
            rows.append({"document": doc, "problems": codes})
    rows.sort(key=lambda row: (row["document"] is None, row["document"] or 0))
    return rows


def interval_hours(name: str, default: int, environ: dict | None = None) -> int:
    """Hours between runs from `name`; 0 is off. A malformed value refuses to guess."""
    raw = (environ if environ is not None else os.environ).get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) > MAX_HOURS:
        raise JobError("bad_interval", f"{name}: whole hours from 0 (off) to {MAX_HOURS}")
    return int(raw)


def every(hours: int):
    """A `due(last_success, now)` for a run every `hours` (never when 0)."""
    def due(last: float | None, now: float) -> bool:
        if hours <= 0:
            return False
        return last is None or now - last >= hours * 3600
    return due


def usable_passphrase(value: str | None) -> str | None:
    """The passphrase, or None when unset or still the template's placeholder."""
    if not value or value.startswith("GENERATE_"):
        return None
    return value


def iso(moment: float) -> str:
    return _dt.datetime.fromtimestamp(moment, _dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(stamp: str) -> float:
    moment = _dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    return moment.replace(tzinfo=_dt.UTC).timestamp()


def _write_json(path: Path, data: dict) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(part, path)


def read_info(export_dir: Path | None = None) -> dict:
    export_dir = export_dir or EXPORT_DIR
    try:
        return json.loads((export_dir / INFO_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def last_export(export_dir: Path | None = None) -> float | None:
    """When the last whole export finished, from its info file; None when there is none."""
    info = read_info(export_dir)
    if info.get("ok") is not True:
        return None
    try:
        return parse_iso(info["finished_at"])
    except (KeyError, TypeError, ValueError):
        return None


def tree_bytes(root: Path) -> int:
    total = 0
    for folder, _dirs, files in os.walk(root):
        for name in files:
            try:
                total += (Path(folder) / name).lstat().st_size
            except OSError:
                continue
    return total


def needed_bytes(media_dir: Path, target: Path) -> int:
    """What the export may still add: originals and archive files not yet exported, as
    the difference of their sizes, plus a spare."""
    source = tree_bytes(media_dir / "documents" / "originals") + \
        tree_bytes(media_dir / "documents" / "archive")
    present = tree_bytes(target) if target.is_dir() else 0
    return max(source - present, 0) + SPARE_BYTES


def checksums(target: Path) -> list[tuple[str, str]]:
    """(sha256, path relative to the export's parent) of every file, sorted by path."""
    rows = []
    for folder, _dirs, files in os.walk(target):
        for name in files:
            path = Path(folder) / name
            digest = hashlib.sha256()
            with path.open("rb") as fh:
                for block in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(block)
            rows.append((digest.hexdigest(), path.relative_to(target.parent).as_posix()))
    rows.sort(key=lambda row: row[1])
    return rows


def write_sums(export_dir: Path, rows: list[tuple[str, str]]) -> None:
    """`sha256sum -c` format, run from the export directory."""
    part = export_dir / (SUMS_NAME + ".part")
    part.write_text("".join(f"{digest}  {path}\n" for digest, path in rows), encoding="utf-8")
    os.replace(part, export_dir / SUMS_NAME)


def run_export(*, export_dir: Path | None = None, media_dir: Path | None = None,
               exporter=None, version: str | None = None, clock=time.time,
               free_bytes=None) -> dict:
    """One export; its numbers. `exporter(target, passphrase)` runs Paperless' exporter."""
    export_dir = export_dir or EXPORT_DIR
    media_dir = media_dir or MEDIA_DIR
    if exporter is None or version is None:
        from . import paperless

        exporter = exporter or _paperless_exporter
        version = version or paperless.version()
    if not export_dir.is_dir():
        raise JobError("no_export_dir", f"{export_dir} is not a directory")
    target = export_dir / TARGET_NAME
    need = needed_bytes(media_dir, target)
    free = (free_bytes or (lambda p: shutil.disk_usage(p).free))(export_dir)
    if free < need:
        raise JobError("insufficient_space",
                       f"{free // 2**20} MiB free, the export needs about {need // 2**20} MiB")
    passphrase = usable_passphrase(os.environ.get(PASSPHRASE_ENV))
    started = clock()
    info = {"format": INFO_FORMAT, "paperless_version": version, "started_at": iso(started),
            "ok": False, "state": "running", "encrypted": passphrase is not None}
    _write_json(export_dir / INFO_NAME, info)
    target.mkdir(exist_ok=True)
    step = "export_failed"
    try:
        exporter(target, passphrase)
        step = "checksums_failed"
        rows = checksums(target)
        write_sums(export_dir, rows)
    except Exception as exc:
        # Never leave "running" behind: a copy taken later must not wait for it.
        info.update(state="failed", finished_at=iso(clock()))
        _write_json(export_dir / INFO_NAME, info)
        raise JobError(step, type(exc).__name__) from exc
    finished = clock()
    info.update(ok=True, state="done", finished_at=iso(finished), files=len(rows),
                bytes=tree_bytes(target), seconds=int(finished - started))
    _write_json(export_dir / INFO_NAME, info)
    return {"files": len(rows), "bytes": info["bytes"], "encrypted": info["encrypted"]}


def _paperless_exporter(target: Path, passphrase: str | None) -> None:
    from . import paperless

    args = ["document_exporter", str(target), "--delete", "--no-thumbnail",
            "--no-progress-bar"]
    if passphrase:
        args += ["--passphrase", passphrase]
    status = paperless.manage(*args)
    if status:
        raise RuntimeError(f"document_exporter exited with {status}")


def summarise(messages) -> dict:
    """Counts of a SanityCheckMessages, never its texts (they name files)."""
    return {
        "documents": int(getattr(messages, "document_count", 0)),
        "documents_with_errors": int(getattr(messages, "document_error_count", 0)),
        "documents_with_warnings": int(getattr(messages, "document_warning_count", 0)),
        "global_warnings": int(getattr(messages, "global_warning_count", 0)),
        "has_error": bool(messages.has_error),
        "has_warning": bool(messages.has_warning),
    }


def sanity_file(data_dir: Path | None = None) -> Path:
    return (data_dir or DATA_DIR) / SANITY_FILE_NAME


def last_sanity(data_dir: Path | None = None) -> dict:
    try:
        return json.loads(sanity_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def run_sanity(*, data_dir: Path | None = None, checker=None, clock=time.time) -> dict:
    """One sanity check; raises JobError("sanity_errors") when Paperless found errors.
    The counts are kept in Paperless' data volume either way."""
    if checker is None:
        from . import paperless

        paperless.setup()
        from documents.sanity_checker import check_sanity

        checker = check_sanity
    # Only counts: Paperless' messages name titles and files. The operator reads them
    # with `document_sanity_checker` (README).
    messages = checker()
    numbers = summarise(messages)
    record = {**numbers, "at": iso(clock()), "problems": problems(messages)}
    path = sanity_file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, record)
    if numbers["has_error"]:
        raise JobError("sanity_errors",
                       f"{numbers['documents_with_errors']} documents with errors", numbers)
    return numbers


def sanity_check_main(out=None) -> int:
    """The action `sanity-check`: run the check now (read-only) and print one JSON
    object: counts and, per document with problems, its id and problem codes. Exit 1
    when Paperless found errors, 0 otherwise."""
    try:
        run_sanity()
        status = 0
    except JobError as exc:
        if exc.reason != "sanity_errors":
            raise
        status = 1
    record = last_sanity()
    (out or sys.stdout).write(json.dumps(record, separators=(",", ":")) + "\n")
    return status
