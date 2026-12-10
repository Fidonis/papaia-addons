"""The reserved person actions: person-export, person-erase, transfer-ownership.

The core runs them for `papaia-ctl person export|erase` (contract generation 15) with
PAPAIA_PERSON_SUB, PAPAIA_PERSON_OPERATION, PAPAIA_CORRELATION_ID and, for a transfer,
PAPAIA_NEW_OWNER_SUB. The person is the Paperless account linked to the sign-in service
under that `sub` (allauth social account, provider PROVIDER). Standard output carries
the answer only; standard error carries counts and reason codes, never content.

person-export (Art. 15 and 20 GDPR): one JSON object of at most 100 MiB, marked as a
DRAFT for a second person's review before anything reaches the person (Art. 15(4) GDPR:
rights of others). Its `manifest` holds rows of Paperless' own exporter (`{model, pk,
fields}`, the item shape of the exit export, schemas/paperless-export-1.json): the
account, the person's settings, saved views, mail accounts and rules (no credential), the
metadata of every document with a reference to the person (owned, annotated or changed by
the person, and, flagged `candidate` under `references`, documents whose correspondent
carries the person's name), the person's notes and the history the person caused (which
fields, not their values). Originals of owned and candidate documents are included as
base64 up to ORIGINALS_BUDGET; the rest are named by path below the media directory and
SHA-256, for the reviewer to add.

transfer-ownership: hands every object the person owns to the new owner, who needs an
active Paperless account (signed in once). Enabled mail rules would fetch mail on the
new owner's behalf, so they are switched off and counted as `halted`, for the new owner
and a second person to enable again. The transfer leaves a note (two references, no
name) in the data volume for the erase that follows.

person-erase: refuses (exit 3, nothing changed) while the person still owns objects that
others work with: run transfer-ownership first. Otherwise it deletes the account with its
settings, sign-in links, tokens, saved views and share links; the person's notes, except
on documents whose retention date (retention.py) lies ahead; and the document history
the person caused, except on such documents. What is kept loses its link to the account
when the account goes. One `erase_subject` journal entry per category with deletions,
plus one `transfer_to:<reference>` entry when a transfer preceded it, all written and
synced before the database commits. A second run finds no account and deletes nothing.

erasure-replay (replay()): after a restore, applies every journal entry again: a
restored account is handed over again where a transfer was journaled, then erased.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from . import journal, log, retention

PROVIDER = "keycloak"
EXPORT_FORMAT = "papaia.paperless-person-export/1"
MAX_OUTPUT = 100 * 1024 * 1024
ORIGINALS_BUDGET = 64 * 1024 * 1024
# The ids of the manifest's storage categories, in order. A receipt names each exactly
# once (tools/test_paperless_person.py holds this to the manifest).
CATEGORIES = ("accounts", "documents", "notes", "history")
WRITER = "paperless-bridge-lifecycle"
TRANSFER_PREFIX = "transfer_to:"
_REF = re.compile(r"\A[0-9a-f]{64}\Z")


def transfers_dir() -> Path:
    from django.conf import settings

    return Path(settings.DATA_DIR) / "papaia-bridge" / "transfers"


class Refused(RuntimeError):
    """The action refuses; nothing was changed. `code` is the exit status."""

    def __init__(self, message: str, code: int = 3) -> None:
        super().__init__(message)
        self.code = code


def find_user(sub: str):
    from allauth.socialaccount.models import SocialAccount

    link = SocialAccount.objects.select_related("user").filter(provider=PROVIDER, uid=sub).first()
    return link.user if link else None


def iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def reindex(document_ids) -> None:
    """Rewrite the search index entries of these documents (it holds note texts and
    authors). A failure is logged with its count; the database change stands."""
    ids = sorted(set(document_ids))
    if not ids:
        return
    try:
        from documents.search import get_backend

        with get_backend().batch_update() as batch:
            batch.add_or_update_ids(ids)
    except Exception as exc:  # noqa: BLE001 - report the gap, keep the erase
        log.emit(WRITER, "reindex_failed", documents=len(ids), error=type(exc).__name__)


# ── export ──────────────────────────────────────────────────────────────────


# The fields of each model the export carries: what Paperless keeps about the person or
# her documents, never a credential (password hashes, mail passwords and tokens are left
# out), and no value of a change in the history (it may name others; the reviewer can
# add them from Paperless).
EXPORT_FIELDS = {
    "auth.user": ("username", "first_name", "last_name", "email", "date_joined",
                  "last_login", "is_active", "groups"),
    "documents.uisettings": ("user", "settings"),
    "documents.savedview": ("owner", "name", "sort_field", "sort_reverse"),
    "paperless_mail.mailaccount": ("owner", "name", "imap_server", "imap_port",
                                   "imap_security", "username"),
    "paperless_mail.mailrule": ("owner", "name", "account", "enabled", "folder"),
    "documents.document": ("owner", "title", "content", "created", "modified", "added",
                           "correspondent", "document_type", "storage_path", "tags",
                           "archive_serial_number", "mime_type", "checksum",
                           "original_filename", "filename"),
    "documents.note": ("document", "user", "note", "created"),
    "auditlog.logentry": ("content_type", "object_pk", "action", "timestamp", "actor"),
}


def entries(queryset, label: str) -> list[dict]:
    """Paperless' exporter rows `{model, pk, fields}` of `queryset`, restricted to the
    fields of EXPORT_FIELDS (the shape of the exit export, schemas/paperless-export-1.json)."""
    from django.core import serializers

    wanted = EXPORT_FIELDS[label]
    rows = serializers.serialize("python", queryset, fields=wanted)
    return [{"model": row["model"], "pk": row["pk"],
             "fields": {k: _plain(v) for k, v in row["fields"].items()}} for row in rows]


def _plain(value):
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def name_variants(first: str, last: str) -> list[str]:
    """Spellings of a person's name a correspondent may carry; none shorter than 5."""
    first, last = (first or "").strip(), (last or "").strip()
    names = {f"{first} {last}".strip(), f"{last}, {first}".strip(", ")} - {""}
    return sorted(name for name in names if len(name) >= 5)


def export(sub: str, *, budget: int = ORIGINALS_BUDGET) -> dict:
    """The answer of person-export: one JSON object. `manifest` holds the person's data
    as rows of Paperless' exporter (`{model, pk, fields}`, files named by
    `__exported_file_name__`), the item shape of the exit export's schema; `review`
    marks the answer as a draft for a second person."""
    from auditlog.models import LogEntry
    from django.conf import settings
    from django.db.models import Q
    from documents.models import Document, Note, SavedView, UiSettings
    from paperless_mail.models import MailAccount, MailRule

    user = find_user(sub)
    result: dict = {
        "format": EXPORT_FORMAT,
        "review": {
            "state": "draft",
            "required": "four_eyes",
            "note": (
                "Draft. A second person checks it before anything reaches the person: "
                "remove what names other persons or their secrets (Art. 15(4) GDPR), "
                "decide on the documents listed with the reference 'candidate', and add "
                "the originals listed under originals_by_path."
            ),
        },
        "subject": {"found": user is not None},
        "created_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        "manifest": [],
        "references": {},
        "originals": [],
        "originals_by_path": [],
        "counts": {},
    }
    if user is None:
        return result
    reasons: dict[int, set[str]] = {}
    for doc_id in Document.global_objects.filter(owner=user).values_list("pk", flat=True):
        reasons.setdefault(doc_id, set()).add("owner")
    notes = Note.global_objects.filter(user=user).order_by("pk")
    for doc_id in notes.values_list("document_id", flat=True):
        reasons.setdefault(doc_id, set()).add("note")
    history = LogEntry.objects.filter(actor=user).order_by("timestamp", "pk")
    for model, obj in history.values_list("content_type__model", "object_id"):
        if model == "document" and obj:
            reasons.setdefault(int(obj), set()).add("changed")
    names = name_variants(user.first_name, user.last_name)
    if names:
        query = Q()
        for name in names:
            query |= Q(correspondent__name__iexact=name)
        for doc_id in Document.global_objects.filter(query).values_list("pk", flat=True):
            reasons.setdefault(doc_id, set()).add("candidate")
    documents = Document.global_objects.filter(pk__in=reasons).order_by("pk")
    manifest = (
        entries(type(user).objects.filter(pk=user.pk), "auth.user")
        + entries(UiSettings.objects.filter(user=user), "documents.uisettings")
        + entries(SavedView.objects.filter(owner=user).order_by("pk"), "documents.savedview")
        + entries(MailAccount.objects.filter(owner=user).order_by("pk"),
                  "paperless_mail.mailaccount")
        + entries(MailRule.objects.filter(owner=user).order_by("pk"), "paperless_mail.mailrule")
        + entries(documents, "documents.document")
        + entries(notes, "documents.note")
        + entries(history, "auditlog.logentry")
    )
    docs = list(documents)
    inline, by_path = originals(docs, reasons, Path(settings.ORIGINALS_DIR), budget)
    files = {row["document"]: row["path"] for row in inline + by_path if row.get("path")}
    for row in manifest:
        if row["model"] == "documents.document" and row["pk"] in files:
            row["__exported_file_name__"] = files[row["pk"]]
    result["manifest"] = manifest
    result["references"] = {str(doc): sorted(why) for doc, why in sorted(reasons.items())}
    result["originals"] = inline
    result["originals_by_path"] = by_path
    result["counts"] = {"documents": len(docs), "notes": notes.count(),
                        "history": history.count(), "originals_inline": len(inline),
                        "originals_by_path": len(by_path)}
    return result


def originals(documents, reasons: dict, folder: Path, budget: int) -> tuple[list, list]:
    """(inline, by path) rows of the originals of owned and candidate documents: inline
    as base64 while the sum stays within `budget`, the rest by path and SHA-256."""
    inline, by_path, used = [], [], 0
    for doc in documents:
        if not reasons[doc.pk] & {"owner", "candidate"}:
            continue
        path = folder / (doc.filename or "")
        if not doc.filename or not path.is_file():
            by_path.append({"document": doc.pk, "path": None, "sha256": None,
                            "reason": "missing"})
            continue
        size = path.stat().st_size
        row = {"document": doc.pk, "path": f"documents/originals/{doc.filename}",
               "sha256": sha256_of(path), "bytes": size}
        if used + size <= budget:
            row["content_base64"] = base64.b64encode(path.read_bytes()).decode("ascii")
            used += size
            inline.append(row)
        else:
            by_path.append({**row, "reason": "budget"})
    return inline, by_path


def render_export(data: dict, limit: int = MAX_OUTPUT) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode()) > limit and data.get("originals"):
        # Name every original by path instead and render once more.
        data["originals_by_path"] = data["originals_by_path"] + [
            {**{k: v for k, v in row.items() if k != "content_base64"}, "reason": "budget"}
            for row in data["originals"]]
        data["originals"] = []
        data["counts"]["originals_by_path"] = len(data["originals_by_path"])
        data["counts"]["originals_inline"] = 0
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode()) > limit:
        raise Refused("the export exceeds 100 MiB even without originals", 6)
    return text


def export_main(sub: str, correlation: str, out=None) -> int:
    data = export(sub)
    text = render_export(data)
    (out or sys.stdout).write(text + "\n")
    log.audit(WRITER, "person.export", effect="read", event="person_exported",
              object_ref={"type": "person", "id": "subject"}, correlation=correlation,
              detail={"found": data["subject"]["found"], "bytes": len(text.encode()),
                      **data.get("counts", {})})
    return 0


# ── transfer ────────────────────────────────────────────────────────────────


OWNED_MODELS = (
    ("documents", "Document"), ("documents", "Tag"), ("documents", "Correspondent"),
    ("documents", "DocumentType"), ("documents", "StoragePath"), ("documents", "ShareLink"),
    ("documents", "ShareLinkBundle"), ("paperless_mail", "MailAccount"),
    ("paperless_mail", "MailRule"),
)
# Owned objects others work with: erase refuses while the person has any.
SHARED = ("Document", "Tag", "Correspondent", "DocumentType", "StoragePath",
          "MailAccount", "MailRule")


def _models():
    from django.apps import apps

    return [(name, apps.get_model(app, name)) for app, name in OWNED_MODELS]


def _manager(model):
    return getattr(model, "global_objects", model.objects)


def owned_counts(user) -> dict[str, int]:
    return {name: _manager(model).filter(owner=user).count() for name, model in _models()}


def hand_over(user, new_owner) -> tuple[int, int, list[int]]:
    """(objects handed over, mail rules halted, document ids) from `user` to `new_owner`."""
    from documents.models import Document
    from paperless_mail.models import MailRule

    doc_ids = list(Document.global_objects.filter(owner=user).values_list("pk", flat=True))
    halted = MailRule.objects.filter(owner=user, enabled=True).update(enabled=False)
    transferred = 0
    for _name, model in _models():
        transferred += _manager(model).filter(owner=user).update(owner=new_owner)
    return transferred, halted, doc_ids


def note_transfer(key: bytes, sub: str, new_sub: str) -> None:
    """Leave the references of person and new owner for the erase that follows."""
    folder = transfers_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    subject = journal.subject_ref(key, sub)
    tmp = folder / f".{subject}.tmp"
    tmp.write_text(json.dumps({"to": journal.subject_ref(key, new_sub)}), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, folder / f"{subject}.json")


def noted_transfer(key: bytes, sub: str) -> str | None:
    path = transfers_dir() / f"{journal.subject_ref(key, sub)}.json"
    try:
        target = json.loads(path.read_text(encoding="utf-8")).get("to")
    except (OSError, ValueError, AttributeError):
        return None
    return target if isinstance(target, str) and _REF.match(target) else None


def transfer(sub: str, new_sub: str, key: bytes | None) -> dict:
    from auditlog.context import disable_auditlog
    from django.db import transaction

    if not new_sub or new_sub == sub:
        raise Refused("PAPAIA_NEW_OWNER_SUB is missing or names the same person", 2)
    new_owner = find_user(new_sub)
    if new_owner is None or not new_owner.is_active:
        raise Refused("the new owner has no active Paperless account (sign in once first)", 4)
    user = find_user(sub)
    if user is None:
        return {"transferred": 0, "halted": 0}
    with transaction.atomic(), disable_auditlog():
        transferred, halted, doc_ids = hand_over(user, new_owner)
    if key is not None and transferred:
        note_transfer(key, sub, new_sub)
    reindex(doc_ids)
    return {"transferred": transferred, "halted": halted}


def transfer_main(sub: str, new_sub: str, key, correlation: str) -> int:
    result = transfer(sub, new_sub, key)
    log.audit(WRITER, "person.transfer_ownership", event="ownership_transferred",
              object_ref={"type": "person", "id": "subject"}, correlation=correlation,
              detail=result)
    print(json.dumps(result, separators=(",", ":")))
    return 0


# ── erase ───────────────────────────────────────────────────────────────────


def plan_erase(user, today: _dt.date | None = None) -> dict:
    """What erasing `user` deletes and keeps, without changing anything."""
    from auditlog.models import LogEntry
    from documents.models import Note

    notes = list(Note.global_objects.filter(user=user).values_list("pk", "document_id"))
    history = [(pk, int(obj) if model == "document" and obj else None) for pk, model, obj
               in LogEntry.objects.filter(actor=user).values_list(
                   "pk", "content_type__model", "object_id")]
    doc_ids = {doc for _pk, doc in notes} | {doc for _pk, doc in history if doc}
    kept = retention.future(retention.dates_for(doc_ids), today)
    return split(notes, history, kept)


def split(notes: list, history: list, kept: dict) -> dict:
    """The plan from (note id, document id) and (history id, document id or None) pairs
    and the retention dates ahead (`kept`, document id -> date)."""
    return {
        "notes_delete": [pk for pk, doc in notes if doc not in kept],
        "notes_until": max((kept[doc] for _pk, doc in notes if doc in kept), default=None),
        "history_delete": [pk for pk, doc in history if doc not in kept],
        "history_until": max((kept[doc] for _pk, doc in history if doc in kept),
                             default=None),
        "documents": sorted({doc for _pk, doc in notes}),
    }


def apply_erase(user, plan: dict) -> dict[str, int]:
    """Delete what `plan` names and the account; counts per category. Paperless' own
    history is off meanwhile: it would copy the deleted notes into new history rows."""
    from auditlog.context import disable_auditlog
    from auditlog.models import LogEntry
    from documents.models import Note, SavedView, ShareLink, ShareLinkBundle

    counts = dict.fromkeys(CATEGORIES, 0)
    with disable_auditlog():
        for note in Note.global_objects.filter(pk__in=plan["notes_delete"]):
            note.hard_delete()
            counts["notes"] += 1
        counts["history"] = LogEntry.objects.filter(pk__in=plan["history_delete"]).delete()[0]
        SavedView.objects.filter(owner=user).delete()
        ShareLink.objects.filter(owner=user).delete()
        ShareLinkBundle.objects.filter(owner=user).delete()
        user.delete()
    counts["accounts"] = 1
    return counts


def receipt(counts: dict[str, int], plan: dict, entries: list) -> dict:
    """The receipt: every category of CATEGORIES once."""
    rows = []
    for category in CATEGORIES:
        until = plan.get(f"{category}_until")
        if until is not None:
            rows.append({"id": category, "state": "kept", "until": until.isoformat(),
                         "reason": "legal_obligation"})
        else:
            rows.append({"id": category, "state": "done", "deleted": counts.get(category, 0)})
    return {"categories": rows, "journal": [{"id": e.id, "seq": e.seq} for e in entries]}


def erase(sub: str, key: bytes | None, journal_fd: int | None,
          today: _dt.date | None = None) -> dict:
    from django.db import transaction

    user = find_user(sub)
    if user is None:
        return receipt({}, {}, [])
    if key is None or journal_fd is None:
        raise Refused("erasure key or journal not mounted; nothing was erased", 5)
    blocking = {name: n for name, n in owned_counts(user).items() if name in SHARED and n}
    if blocking:
        raise Refused("the person still owns objects; run transfer-ownership first: "
                      + ", ".join(f"{name} {n}" for name, n in sorted(blocking.items())))
    subject = journal.subject_ref(key, sub)
    target = noted_transfer(key, sub)
    with transaction.atomic():
        plan = plan_erase(user, today)
        counts = apply_erase(user, plan)
        items = [("erase_subject", category, subject, "person_erase")
                 for category in CATEGORIES if counts[category]]
        if target:
            items.insert(0, ("erase_subject", TRANSFER_PREFIX + target, subject,
                             "person_erase"))
        # Written and synced before the commit: a commit that fails leaves an entry the
        # next replay applies, never a deletion without an entry.
        entries = journal.Journal(journal_fd).append(items)
    if target:
        (transfers_dir() / f"{subject}.json").unlink(missing_ok=True)
    reindex(plan["documents"])
    return receipt(counts, plan, entries)


def erase_main(sub: str, key, journal_fd, correlation: str) -> int:
    result = erase(sub, key, journal_fd)
    deleted = sum(row.get("deleted", 0) for row in result["categories"])
    log.audit(WRITER, "person.erase", effect="delete", event="data_erased",
              object_ref={"type": "person", "id": "subject"}, correlation=correlation,
              detail={"count": deleted, "journal": len(result["journal"]),
                      "kept": [r["id"] for r in result["categories"] if r["state"] == "kept"]})
    print(json.dumps(result, separators=(",", ":")))
    return 0


# ── replay (erasure-replay) ─────────────────────────────────────────────────


def users_by_subject(key: bytes) -> dict[str, object]:
    from allauth.socialaccount.models import SocialAccount

    found = {}
    for link in SocialAccount.objects.select_related("user").filter(provider=PROVIDER):
        try:
            found[journal.subject_ref(key, link.uid)] = link.user
        except ValueError:
            continue
    return found


def subjects_of(entries) -> dict[str, str | None]:
    """subject_ref -> the journaled new owner's reference (or None), of every
    `erase_subject` entry."""
    subjects: dict[str, str | None] = {}
    for entry in entries:
        if entry.kind != "erase_subject":
            continue
        subjects.setdefault(entry.subject_ref, None)
        if entry.object_ref.startswith(TRANSFER_PREFIX):
            subjects[entry.subject_ref] = entry.object_ref[len(TRANSFER_PREFIX):]
    return subjects


def replay(key: bytes, journal_fd: int) -> dict:
    """Apply every journal entry again. A restored account that owns objects is handed to
    the owner its journaled transfer named; without one, or with that owner gone, the
    replay refuses (exit 3) and changes nothing, since an erase would leave the objects
    without an owner. Returns counts by kind and what was done again."""
    from auditlog.context import disable_auditlog
    from django.db import transaction

    entries = journal.Journal(journal_fd).entries()
    subjects = subjects_of(entries)
    by_subject = users_by_subject(key) if subjects else {}
    erased = handed = 0
    reindexed: list[int] = []
    with transaction.atomic():
        for subject in sorted(subjects):
            user = by_subject.get(subject)
            if user is None:
                continue
            if any(n for name, n in owned_counts(user).items() if name in SHARED):
                target = by_subject.get(subjects[subject] or "")
                if target is None or not target.is_active:
                    raise Refused(
                        "a restored account erased earlier owns objects and no active new "
                        "owner is journaled; hand them over (transfer-ownership) and run "
                        "the replay again")
                with disable_auditlog():
                    moved, _halted, doc_ids = hand_over(user, target)
                handed += moved
                reindexed += doc_ids
            plan = plan_erase(user)
            apply_erase(user, plan)
            reindexed += plan["documents"]
            erased += 1
    reindex(reindexed)
    return {"by_kind": {"erase_subject": sum(1 for e in entries if e.kind == "erase_subject")},
            "subjects": erased, "handed_over": handed,
            "journal_end": entries[-1].seq if entries else 0}
