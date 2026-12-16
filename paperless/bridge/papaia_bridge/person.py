"""The reserved person actions: person-export, person-erase, transfer-ownership.

The core runs them for `papaia-ctl person export|erase` (contract generation 15) with
PAPAIA_PERSON_SUB, PAPAIA_PERSON_OPERATION, PAPAIA_CORRELATION_ID and, for a transfer,
PAPAIA_NEW_OWNER_SUB. The person is the Paperless account linked to the sign-in service
under that `sub` (allauth social account, provider PROVIDER). Only when no account is
linked to the `sub`, and PAPAIA_PERSON_USERNAME names one, the account of that user name
is taken, provided it is linked to no other `sub` and was made by a sign-in service (a
sign-in link, or no local password: `federated`); never a local-only account, never by
mail address.
Standard output carries the answer only; standard error carries counts and reason codes,
never content.

person-export (Art. 15 and 20 GDPR): one JSON object of at most 100 MiB. In Paperless a
document's owner is whoever filed it (a clerk, the owner of a mail rule), not the person
it is about; so by default the answer holds no title, no content and no original of any
document. Under `manifest`, as rows of Paperless' own exporter (`{model, pk, fields}`,
the item shape of the exit export, schemas/paperless-export-1.json), it holds what
Paperless keeps about the person herself: her account and groups, settings, saved views,
share links (without their secret address), mail accounts (without credentials), mail
rules and processed mails (without subjects), her tasks (without inputs), her notes
(without text) and the history she caused (which fields, not their values). Under
`needs_review` it lists every document linked to her: filed under her account (`owner`),
changed by her (`changed`), annotated by her (`note`), or, only with
PAPERLESS_PERSON_EXPORT_MATCH_NAMES=true, with a correspondent carrying her name
(`candidate`); each with id, date, document type, the correspondent only when it is her,
the names (not values) of the custom fields of a document filed under her, and why it
matched. A reviewer checks them (Art. 15(4) GDPR) and assembles the copy (Art.
15(3)) as the README describes; whether that must be a second person follows the
installation's four-eyes setting (approvals.four_eyes), as for every approval.

After review, the reviewer may release single documents of `needs_review` for one
request in a release file (release.py): only those documents then come with title,
content, custom field values, original and the person's note texts on them. A release is
for one subject, expires, and is used by one successful export; one that cannot be used
is ignored with a warning, and the export is the default one. `review.release` records
which documents were released and by whom. The answer is always marked `review.state:
draft`.

transfer-ownership: hands what the person owns and others work with (documents, tags,
correspondents, document types, storage paths, OCR templates, and workflows that assign
new documents to her) to the new owner, who needs an active Paperless account (signed in
once). Her mail accounts and rules are not handed over: they hold her credentials. Her enabled
rules are switched off (`halted`) and erased with her. A mail account of hers that rules
of other owners use is handed over without its password and tokens, and those rules are
switched off too, until the new owner enters credentials. The transfer leaves a note
(two references, no name) in the data volume for the erase that follows.

person-erase: refuses (exit 3, nothing changed) while the person still owns objects that
others work with, or a workflow assigns documents to her: run transfer-ownership first.
Otherwise it deletes the account with its sign-in links, tokens and multi-factor devices
(`accounts`); the person's UI settings, saved views, share links, mail accounts, mail
rules and processed mails (`settings`); the person's notes with their history entries,
except on documents whose retention date (retention.py) lies ahead (`notes`, kept until
the latest such date); her tasks, and it pseudonymises the change history the person
caused: actor, mail address and network address go, the entries stay as evidence of
changes to records (`history`). Kept notes lose their link to the account when the
account goes. One `erase_subject` journal entry per category with changes, plus one
`transfer_to:<reference>` entry when a transfer preceded it, all written and synced
before the database commits. A second run finds no account and deletes nothing.

erasure-replay (replay()): after a restore, applies the journal again in `seq` order.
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
MATCH_NAMES_ENV = "PAPERLESS_PERSON_EXPORT_MATCH_NAMES"
USERNAME_ENV = "PAPAIA_PERSON_USERNAME"
# The ids of the manifest's storage categories, in order. A receipt names each exactly
# once (tools/test_paperless_person.py holds this to the manifest).
CATEGORIES = ("accounts", "documents", "notes", "settings", "history")
WRITER = "paperless-bridge-lifecycle"
TRANSFER_PREFIX = "transfer_to:"
ADMIN_ENV = "PAPERLESS_ADMIN_USER"
_REF = re.compile(r"\A[0-9a-f]{64}\Z")


def transfers_dir() -> Path:
    from django.conf import settings

    return Path(settings.DATA_DIR) / "papaia-bridge" / "transfers"


class Refused(RuntimeError):
    """The action refuses; nothing was changed. `code` is the exit status."""

    def __init__(self, message: str, code: int = 3) -> None:
        super().__init__(message)
        self.code = code


def find_user(sub: str, environ: dict | None = None) -> tuple[object | None, str | None]:
    """(account, how it was found: "sub" or "username") or (None, None)."""
    from allauth.socialaccount.models import SocialAccount
    from django.contrib.auth.models import User

    link = SocialAccount.objects.select_related("user").filter(provider=PROVIDER, uid=sub).first()
    if link is not None:
        return link.user, "sub"
    name = (os.environ if environ is None else environ).get(USERNAME_ENV, "").strip()
    if not name:
        return None, None
    user = User.objects.filter(username=name).first()
    if user is None:
        return None, None
    # An account another sub signs in to is someone else's.
    if SocialAccount.objects.filter(user=user, provider=PROVIDER).exclude(uid=sub).exists():
        return None, None
    if not federated(user):
        return None, None
    return user, "username"


def federated(user) -> bool:
    """The account was made by a sign-in service, not by hand: it has a sign-in link
    (allauth) or no local password (made from the gate's remote-user header). A
    local-only account with a password is never taken by its user name."""
    from allauth.socialaccount.models import SocialAccount

    if SocialAccount.objects.filter(user=user).exists():
        return True
    return not user.password or not user.has_usable_password()


def iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def reindex(document_ids) -> None:
    """The search index holds note texts and authors: rewrite these documents' entries."""
    from . import paperless

    paperless.reindex(document_ids, WRITER)


# ── export ──────────────────────────────────────────────────────────────────


# The fields of each model the export carries by default: what Paperless keeps about the
# person herself. Never a credential or a secret address (password hashes, mail passwords
# and tokens, share link slugs), never the values of a change in the history, never text
# that may quote documents or name others (titles, contents, note texts, mail subjects,
# task inputs). The interface settings only by UI_SETTINGS (ui_settings()).
EXPORT_FIELDS = {
    "auth.user": ("username", "first_name", "last_name", "email", "date_joined",
                  "last_login", "is_active", "groups"),
    "documents.savedview": ("owner", "name", "sort_field", "sort_reverse"),
    "documents.sharelink": ("owner", "document", "created", "expiration", "file_version"),
    "documents.sharelinkbundle": ("owner", "created", "expiration", "file_version",
                                  "status"),
    "paperless_mail.mailaccount": ("owner", "name", "imap_server", "imap_port",
                                   "imap_security", "username", "account_type"),
    "paperless_mail.mailrule": ("owner", "name", "account", "enabled", "folder"),
    "paperless_mail.processedmail": ("owner", "rule", "folder", "received", "processed",
                                     "status"),
    "documents.paperlesstask": ("owner", "task_type", "trigger_source", "status",
                                "date_created", "date_done"),
    "documents.note": ("document", "user", "created"),
    "auditlog.logentry": ("content_type", "object_pk", "action", "timestamp", "actor"),
}
# Added for the documents a release names (release.py): the document in full, its custom
# field values and the person's note texts on it. Mail subjects and task inputs belong to
# no single document and are never exported.
RELEASED_FIELDS = {
    "documents.note": ("note",),
    "documents.document": ("owner", "title", "content", "created", "modified", "added",
                           "correspondent", "document_type", "storage_path", "tags",
                           "archive_serial_number", "mime_type", "checksum",
                           "original_filename", "filename"),
    "documents.customfieldinstance": None,  # every field: the value columns vary by type
}

# The interface settings Paperless-ngx 3.6.1's web app writes (its SETTINGS_KEYS:
# `general-settings:a:b-c` is stored at a.b_c), exported with their values. Defaults
# for who may see or edit new documents name other accounts and are listed by key only,
# like any key not in this list.
UI_SETTINGS = frozenset({
    "language", "attributes_sections_collapsed", "bulk_edit.apply_on_close",
    "bulk_edit.confirmation_dialogs", "dark_mode.enabled", "dark_mode.thumb_inverted",
    "dark_mode.use_system", "date_display.date_format", "date_display.date_locale",
    "document_details.hidden_fields", "document_details.native_pdf_viewer",
    "document_details.pdf_viewer_zoom_setting", "document_editing.auto_suggest",
    "document_editing.default_edit_mode", "document_editing.overlay_thumbnail",
    "document_editing.remove_inbox_tags", "document_editing.suggestion_source",
    "documentListSize", "notes_enabled", "notifications.consumer_failed",
    "notifications.consumer_success", "object_list_sizes",
    "saved_views.dashboard_views_sort_order", "saved_views.dashboard_views_visible_ids",
    "saved_views.sidebar_views_show_count", "saved_views.sidebar_views_sort_order",
    "saved_views.sidebar_views_visible_ids", "saved_views.warn_on_unsaved_change",
    "search.db_only", "search.more_link", "sidebar.hidden_items", "slim_sidebar",
    "tags.show_hierarchy", "theme.color", "tour_complete", "update_checking.enabled",
    "whats_new.last_seen_version",
})


def _leaves(value, prefix: str = ""):
    """(dotted path, value) of every leaf of a settings object; a known path whose value
    is an object (object_list_sizes) is one leaf."""
    if isinstance(value, dict) and prefix not in UI_SETTINGS:
        for key, inner in value.items():
            yield from _leaves(inner, f"{prefix}.{key}" if prefix else str(key))
    else:
        yield prefix, value


def ui_settings(user) -> list[dict]:
    """The person's interface settings as one exporter row: values of UI_SETTINGS only;
    every other key by its dotted name in `other_keys`."""
    from documents.models import UiSettings

    rows = []
    for row in UiSettings.objects.filter(user=user).order_by("pk"):
        kept: dict = {}
        others = []
        for path, value in _leaves(row.settings or {}):
            if path in UI_SETTINGS:
                node = kept
                *parents, last = path.split(".")
                for part in parents:
                    node = node.setdefault(part, {})
                node[last] = _plain(value)
            elif path:
                others.append(path)
        rows.append({"model": "documents.uisettings", "pk": row.pk,
                     "fields": {"user": user.pk, "settings": kept,
                                "other_keys": sorted(others)}})
    return rows


def entries(queryset, label: str, released: bool = False) -> list[dict]:
    """Paperless' exporter rows `{model, pk, fields}` of `queryset`, restricted to the
    fields of EXPORT_FIELDS, plus RELEASED_FIELDS for documents a release names (the
    shape of the exit export, schemas/paperless-export-1.json)."""
    from django.core import serializers

    if label in EXPORT_FIELDS:
        wanted = list(EXPORT_FIELDS[label])
        if released:
            wanted += list(RELEASED_FIELDS.get(label) or ())
    else:
        wanted = RELEASED_FIELDS[label]
    rows = serializers.serialize("python", queryset, fields=wanted)
    return [{"model": row["model"], "pk": row["pk"],
             "fields": {k: _plain(v) for k, v in row["fields"].items()}} for row in rows]


def _plain(value):
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def name_variants(first: str, last: str) -> list[str]:
    """Spellings of a person's name a correspondent may carry; none shorter than 5."""
    first, last = (first or "").strip(), (last or "").strip()
    names = {f"{first} {last}".strip(), f"{last}, {first}".strip(", ")} - {""}
    return sorted(name for name in names if len(name) >= 5)


def match_names(environ: dict | None = None) -> bool:
    value = (os.environ if environ is None else environ).get(MATCH_NAMES_ENV, "")
    return value.strip().lower() in ("1", "true", "yes", "on")


REVIEW_NOTE = (
    "Draft. It holds what Paperless keeps about the person (account, settings, mail "
    "settings without credentials, tasks, her notes and the history she caused, without "
    "texts that may name others) and references to the documents linked to her (filed "
    "under her account, changed or annotated by her): id, date, type, the reasons, no "
    "title, no content, no original. Filed under her account does not mean about her. A "
    "reviewer checks every reference (Art. 15(4) GDPR) and assembles the copy "
    "(README, Requests of a person); a release (README) adds single documents in full."
)


def export(sub: str, *, budget: int = ORIGINALS_BUDGET, environ: dict | None = None,
           granted=None, release_state: dict | None = None) -> dict:
    """The answer of person-export: one JSON object (see the module's description)."""
    from auditlog.models import LogEntry
    from django.conf import settings
    from django.db.models import Q
    from documents.models import (
        CustomFieldInstance,
        Document,
        Note,
        PaperlessTask,
        SavedView,
        ShareLink,
        ShareLinkBundle,
    )
    from paperless_mail.models import MailAccount, MailRule, ProcessedMail

    user, matched_by = find_user(sub, environ)
    result: dict = {
        "format": EXPORT_FORMAT,
        "review": {"state": "draft", "required": "four_eyes", "content": "excluded",
                   "note": REVIEW_NOTE},
        "subject": {"found": user is not None, "matched_by": matched_by},
        "created_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        "manifest": [],
        "needs_review": [],
        "originals": [],
        "originals_by_path": [],
        "counts": {},
    }
    if user is None:
        return result
    # Documents in the trash are filed under her too: they come back from it.
    owned = Document.global_objects.filter(owner=user).order_by("pk")
    owned_ids = set(owned.values_list("pk", flat=True))
    notes = Note.global_objects.filter(user=user).order_by("pk")
    history = LogEntry.objects.filter(actor=user).order_by("timestamp", "pk")
    linked: dict[int, set[str]] = {pk: {"owner"} for pk in owned_ids}
    for doc_id in notes.values_list("document_id", flat=True):
        linked.setdefault(doc_id, set()).add("note")
    for model, obj in history.values_list("content_type__model", "object_id"):
        if model == "document" and obj:
            linked.setdefault(int(obj), set()).add("changed")
    names = name_variants(user.first_name, user.last_name)
    is_her = Q()
    for name in names:
        is_her |= Q(name__iexact=name)
    if names and match_names(environ):
        for doc_id in Document.global_objects.filter(
                correspondent__in=_correspondents(is_her)).exclude(owner=user).values_list(
                "pk", flat=True):
            linked.setdefault(doc_id, set()).add("candidate")
    her_correspondents = set(_correspondents(is_her).values_list("pk", flat=True)) \
        if names else set()
    fields_of: dict[int, list[str]] = {}
    for doc_id, field in CustomFieldInstance.global_objects.filter(
            document_id__in=owned_ids).values_list("document_id", "field__name"):
        fields_of.setdefault(doc_id, []).append(field)
    # Only documents linked to her: a release cannot reach beyond her references.
    released = sorted(set(granted.document_ids) & set(linked)) if granted else []
    manifest = (
        entries(type(user).objects.filter(pk=user.pk), "auth.user")
        + ui_settings(user)
        + entries(SavedView.objects.filter(owner=user).order_by("pk"), "documents.savedview")
        + entries(ShareLink.global_objects.filter(owner=user).order_by("pk"),
                  "documents.sharelink")
        + entries(ShareLinkBundle.objects.filter(owner=user).order_by("pk"),
                  "documents.sharelinkbundle")
        + entries(MailAccount.objects.filter(owner=user).order_by("pk"),
                  "paperless_mail.mailaccount")
        + entries(MailRule.objects.filter(owner=user).order_by("pk"), "paperless_mail.mailrule")
        + entries(ProcessedMail.objects.filter(owner=user).order_by("pk"),
                  "paperless_mail.processedmail")
        + entries(PaperlessTask.objects.filter(owner=user).order_by("pk"),
                  "documents.paperlesstask")
        + entries(notes.exclude(document_id__in=released), "documents.note")
        + entries(notes.filter(document_id__in=released), "documents.note", True)
        + entries(history, "auditlog.logentry")
    )
    inline, by_path = [], []
    if released:
        docs = Document.global_objects.filter(pk__in=released).order_by("pk")
        manifest += entries(docs, "documents.document", True) + entries(
            CustomFieldInstance.global_objects.filter(document_id__in=released).order_by(
                "pk"), "documents.customfieldinstance", True)
        inline, by_path = originals(list(docs), Path(settings.ORIGINALS_DIR), budget)
        files = {row["document"]: row["path"] for row in inline + by_path if row.get("path")}
        for row in manifest:
            if row["model"] == "documents.document" and row["pk"] in files:
                row["__exported_file_name__"] = files[row["pk"]]
    review = []
    for doc in Document.global_objects.filter(pk__in=linked).order_by("pk"):
        reasons = sorted(linked[doc.pk])
        item = {"document": doc.pk, "created": iso(doc.created),
                "document_type": doc.document_type_id, "reasons": reasons,
                "included": doc.pk in released}
        if doc.correspondent_id in her_correspondents:
            item["correspondent"] = doc.correspondent_id
        if doc.pk in owned_ids:
            item["custom_fields"] = sorted(fields_of.get(doc.pk, []))
        if "candidate" in reasons:
            item["matched"] = "correspondent_name"
        review.append(item)
    if granted is not None:
        result["review"]["content"] = "released" if released else "excluded"
        result["review"]["release"] = {
            "state": "used", "request_id": granted.request_id,
            "document_ids": sorted(released),
            "not_linked": len(set(granted.document_ids) - set(released)),
            "reviewed_by": granted.reviewed_by, "reviewed_at": granted.reviewed_at,
            "expires_at": granted.expires_at}
    elif release_state is not None:
        result["review"]["release"] = release_state
    result["manifest"] = manifest
    result["needs_review"] = review
    result["originals"] = inline
    result["originals_by_path"] = by_path
    result["counts"] = {"documents_filed": len(owned_ids), "notes": notes.count(),
                        "history": history.count(), "needs_review": len(review),
                        "documents_released": len(released),
                        "originals_inline": len(inline), "originals_by_path": len(by_path)}
    return result


def _correspondents(query):
    from documents.models import Correspondent

    return Correspondent.objects.filter(query)


def originals(documents, folder: Path, budget: int) -> tuple[list, list]:
    """(inline, by path) rows of the originals of `documents` (the person's own): inline
    as base64 while the sum stays within `budget`, the rest by path and SHA-256."""
    inline, by_path, used = [], [], 0
    for doc in documents:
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


def _too_large(text: str, limit: int) -> bool:
    """Counted as the core reads it: the object and the line feed after it."""
    return len(text.encode()) + 1 > limit


def render_export(data: dict, limit: int = MAX_OUTPUT) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if _too_large(text, limit) and data.get("originals"):
        # Name every original by path instead and render once more.
        data["originals_by_path"] = data["originals_by_path"] + [
            {**{k: v for k, v in row.items() if k != "content_base64"}, "reason": "budget"}
            for row in data["originals"]]
        data["originals"] = []
        data["counts"]["originals_by_path"] = len(data["originals_by_path"])
        data["counts"]["originals_inline"] = 0
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if _too_large(text, limit):
        raise Refused("the export exceeds 100 MiB even without originals", 6)
    return text


def export_main(sub: str, correlation: str, out=None, data_dir: Path | None = None) -> int:
    """person-export: the release for this request (release.py) is claimed before
    anything is read and given back when the answer cannot be written."""
    from . import release

    if data_dir is None:
        from django.conf import settings

        data_dir = Path(settings.DATA_DIR)
    granted, state, claimed = None, None, None
    try:
        granted = release.find(sub, correlation, data_dir)
        if granted is not None:
            claimed = release.claim(granted, data_dir)
    except release.Ignored as exc:
        granted, state = None, {"state": "ignored", "reason": exc.reason}
        log.emit(WRITER, "release_ignored", reason=exc.reason, message=str(exc))
        print(f"person-export: WARNING: the release for this person is ignored ({exc}); "
              "the export holds no document content", file=sys.stderr, flush=True)
    try:
        data = export(sub, granted=granted, release_state=state)
        text = render_export(data)
        (out or sys.stdout).write(text + "\n")
        (out or sys.stdout).flush()
    except BaseException:
        if claimed is not None:
            release.unclaim(claimed)
        raise
    used = data["review"].get("release", {})
    if claimed is not None:
        release.mark_used(granted, claimed, used.get("document_ids", []))
    log.audit(WRITER, "person.export", effect="read", event="person_exported",
              object_ref={"type": "person", "id": "subject"}, correlation=correlation,
              detail={"found": data["subject"]["found"], "bytes": len(text.encode()),
                      "release": {k: used[k] for k in ("state", "reason", "request_id",
                                                       "document_ids", "reviewed_by")
                                  if k in used},
                      **data.get("counts", {})})
    return 0


# ── transfer ────────────────────────────────────────────────────────────────


# What the person owns and others work with: handed over, and erase refuses while any is
# left. Mail accounts and rules are hers (credentials) and are erased with her.
HANDED = (
    ("documents", "Document"), ("documents", "Tag"), ("documents", "Correspondent"),
    ("documents", "DocumentType"), ("documents", "StoragePath"),
)
# Handed over too where Paperless-ngx has them (from 3.6 on).
HANDED_IF_PRESENT = (("documents", "OcrTemplate"),)


def _models():
    from django.apps import apps

    found = [(name, apps.get_model(app, name)) for app, name in HANDED]
    for app, name in HANDED_IF_PRESENT:
        try:
            found.append((name, apps.get_model(app, name)))
        except LookupError:
            pass
    return found


def _manager(model):
    return getattr(model, "global_objects", model.objects)


def _shared_mail_accounts(user):
    """The ids of the person's mail accounts that rules of other owners use."""
    from paperless_mail.models import MailAccount, MailRule

    others = MailRule.objects.exclude(owner=user).values_list("account_id", flat=True)
    return list(MailAccount.objects.filter(owner=user, pk__in=others).values_list(
        "pk", flat=True))


def blocking(user) -> dict[str, int]:
    """What erase refuses for: objects others work with, by kind."""
    from documents.models import WorkflowAction

    found = {name: _manager(model).filter(owner=user).count() for name, model in _models()}
    found["WorkflowAction"] = WorkflowAction.objects.filter(assign_owner=user).count()
    found["MailAccount used by others"] = len(_shared_mail_accounts(user))
    return {name: n for name, n in found.items() if n}


def hand_over(user, new_owner) -> tuple[int, int, list[int]]:
    """(objects handed over, mail rules halted, document ids) from `user` to `new_owner`."""
    from documents.models import Document, WorkflowAction
    from paperless_mail.models import MailAccount, MailRule

    doc_ids = list(Document.global_objects.filter(owner=user).values_list("pk", flat=True))
    halted = MailRule.objects.filter(owner=user, enabled=True).update(enabled=False)
    shared = _shared_mail_accounts(user)
    transferred = 0
    if shared:
        halted += MailRule.objects.filter(account_id__in=shared, enabled=True).exclude(
            owner=user).update(enabled=False)
        transferred += MailAccount.objects.filter(pk__in=shared).update(
            owner=new_owner, password="", refresh_token=None, expiration=None)
    for _name, model in _models():
        transferred += _manager(model).filter(owner=user).update(owner=new_owner)
    transferred += WorkflowAction.objects.filter(assign_owner=user).update(
        assign_owner=new_owner)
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
    new_owner, _how = find_user(new_sub, {})
    if new_owner is None or not new_owner.is_active:
        raise Refused("the new owner has no active Paperless account (sign in once first)", 4)
    user, _how = find_user(sub)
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
    kept = retention.future(retention.dates_for({doc for _pk, doc in notes}), today)
    plan = split(notes, kept)
    plan["history"] = list(LogEntry.objects.filter(actor=user).values_list("pk", flat=True))
    return plan


def split(notes: list, kept: dict) -> dict:
    """The plan from (note id, document id) pairs and the retention dates ahead (`kept`,
    document id -> date)."""
    return {
        "notes_delete": [pk for pk, doc in notes if doc not in kept],
        "notes_until": max((kept[doc] for _pk, doc in notes if doc in kept), default=None),
        "documents": sorted({doc for _pk, doc in notes}),
    }


def _hard_delete(queryset) -> int:
    """Delete the rows for good (a soft-delete model's `delete` only marks them); the
    number of rows of the model itself."""
    count = queryset.count()
    if hasattr(queryset, "hard_delete"):
        queryset.hard_delete()
    else:
        queryset.delete()
    return count


def apply_erase(user, plan: dict) -> dict[str, int]:
    """Carry out `plan` and delete the account; counts per category. Paperless' own
    history is off meanwhile: it would copy the deleted rows into new history rows."""
    from auditlog.context import disable_auditlog
    from auditlog.models import LogEntry
    from django.contrib.contenttypes.models import ContentType
    from documents.models import (
        Note,
        PaperlessTask,
        SavedView,
        ShareLink,
        ShareLinkBundle,
        UiSettings,
    )
    from paperless_mail.models import MailAccount, MailRule, ProcessedMail

    counts = dict.fromkeys(CATEGORIES, 0)
    with disable_auditlog():
        counts["notes"] = _hard_delete(Note.global_objects.filter(pk__in=plan["notes_delete"]))
        # The history of a deleted note holds its text, whoever wrote the entry.
        LogEntry.objects.filter(content_type=ContentType.objects.get_for_model(Note),
                                object_pk__in=[str(pk) for pk in plan["notes_delete"]]).delete()
        counts["history"] = LogEntry.objects.filter(pk__in=plan["history"]).update(
            actor=None, actor_email=None, remote_addr=None, remote_port=None)
        counts["history"] += _hard_delete(PaperlessTask.objects.filter(owner=user))
        counts["settings"] += _hard_delete(UiSettings.objects.filter(user=user))
        counts["settings"] += _hard_delete(SavedView.objects.filter(owner=user))
        counts["settings"] += _hard_delete(ShareLink.global_objects.filter(owner=user))
        counts["settings"] += _hard_delete(ShareLinkBundle.objects.filter(owner=user))
        # Processed mails go with their rules (CASCADE); counted before, their own too.
        counts["settings"] += _hard_delete(ProcessedMail.objects.filter(owner=user))
        counts["settings"] += _hard_delete(MailRule.objects.filter(owner=user))
        counts["settings"] += _hard_delete(MailAccount.objects.filter(owner=user))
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
          today: _dt.date | None = None, module: str = journal.MODULE) -> dict:
    from django.conf import settings
    from django.db import transaction

    user, _how = find_user(sub)
    if user is None:
        return receipt({}, {}, [])
    if key is None or journal_fd is None:
        raise Refused("erasure key or journal not mounted; nothing was erased", 5)
    found = blocking(user)
    if found:
        raise Refused("the person still owns objects others work with; run "
                      "transfer-ownership first: "
                      + ", ".join(f"{name} {n}" for name, n in sorted(found.items())))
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
        written = journal.Journal(journal_fd, module).append(items)
    if written:
        journal.write_marker(Path(settings.DATA_DIR), module, written[-1].seq)
    if target:
        (transfers_dir() / f"{subject}.json").unlink(missing_ok=True)
    reindex(plan["documents"])
    return receipt(counts, plan, written)


def erase_main(sub: str, key, journal_fd, correlation: str,
               module: str = journal.MODULE) -> int:
    result = erase(sub, key, journal_fd, module=module)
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


def joined_after(user, at: str) -> bool:
    """The account was made after the journal entry was written: the person signed in
    again after the erasure under the same `sub` (an identity provider that keeps the
    subject), and the restored point already holds that new account. It is not the
    account the entry names, so the replay leaves it alone. `at` has milliseconds,
    rounded down: an account made within the millisecond of the entry counts as older.
    An `at` or join date that cannot be read counts as older: the entry applies."""
    joined = getattr(user, "date_joined", None)
    if not isinstance(joined, _dt.datetime):
        return False
    try:
        moment = _dt.datetime.strptime(at, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=_dt.UTC)
    except (TypeError, ValueError):
        return False
    if joined.tzinfo is None:
        joined = joined.replace(tzinfo=_dt.UTC)
    return joined >= moment + _dt.timedelta(milliseconds=1)


def fallback_owner(environ: dict | None = None, excluded=()):
    """Who takes objects whose journaled new owner no longer exists: the add-on's
    break-glass administrator (PAPERLESS_ADMIN_USER), else the oldest active superuser;
    never an account in `excluded` (the persons the journal erases). Refused (exit 3)
    when there is none: an object is never left without an owner."""
    from django.contrib.auth.models import User

    name = (os.environ if environ is None else environ).get(ADMIN_ENV, "") or "paperless-admin"
    admins = User.objects.filter(is_superuser=True, is_active=True).exclude(
        pk__in=list(excluded))
    found = admins.filter(username=name).first() or admins.order_by("pk").first()
    if found is None:
        raise Refused("objects of an erased person need a new owner, and no active "
                      "administrator account exists that the journal does not erase; "
                      "create one and run the restore again")
    return found


class _Replay:
    """The state of one replay: the accounts by subject as they are now, and the
    transfers of the journal by subject, in `seq` order."""

    def __init__(self, key: bytes, entries: list, environ: dict | None = None) -> None:
        self.users = users_by_subject(key)
        self.environ = environ
        self.transfers: dict[str, list[tuple[int, str]]] = {}
        for entry in entries:
            if entry.kind == "erase_subject" and entry.object_ref.startswith(TRANSFER_PREFIX):
                target = entry.object_ref[len(TRANSFER_PREFIX):]
                if _REF.match(target):
                    self.transfers.setdefault(entry.subject_ref, []).append((entry.seq, target))
        # Every account the journal erases, at any position: never a fallback owner.
        self.erased_users = {self.users[e.subject_ref].pk for e in entries
                             if e.kind == "erase_subject" and e.object_ref == "accounts"
                             and e.subject_ref in self.users
                             and not joined_after(self.users[e.subject_ref], e.at)}
        self.fallback = None
        self.handed = self.to_fallback = self.erased = 0
        self.documents: list[int] = []

    def resolve(self, target: str | None, after: int):
        """The account that takes over at `seq` > `after`: the journaled new owner if it
        exists and is active; else the owner its own later transfer named (A to B, then B
        to C: A's objects end at C), followed as far as the journal goes; else the
        fallback owner."""
        seen: set[str] = set()
        while target and target not in seen:
            seen.add(target)
            user = self.users.get(target)
            if user is not None and user.is_active:
                return user
            later = [(seq, nxt) for seq, nxt in self.transfers.get(target, []) if seq > after]
            if not later:
                break
            after, target = later[0]
        if self.fallback is None:
            self.fallback = fallback_owner(self.environ, self.erased_users)
        self.to_fallback += 1
        return self.fallback

    def transfer(self, subject: str, target: str, seq: int, at: str = "") -> None:
        user = self.users.get(subject)
        if user is None or joined_after(user, at):
            return
        new_owner = self.resolve(target, seq)
        if new_owner.pk == user.pk:
            return
        moved, _halted, doc_ids = hand_over(user, new_owner)
        self.handed += moved
        self.documents += doc_ids

    def erase(self, subject: str, seq: int, at: str = "") -> None:
        user = self.users.get(subject)
        if user is None or joined_after(user, at):
            return
        if blocking(user):
            # Objects the person owned at the restored point and gave away before the
            # erase without a journaled transfer: the last journaled new owner, or the
            # fallback owner.
            earlier = [t for s, t in self.transfers.get(subject, []) if s < seq]
            new_owner = self.resolve(earlier[-1] if earlier else None, seq)
            moved, _halted, doc_ids = hand_over(user, new_owner)
            self.handed += moved
            self.documents += doc_ids
        plan = plan_erase(user)
        apply_erase(user, plan)
        self.documents += plan["documents"]
        self.users.pop(subject, None)
        self.erased += 1


def replay(key: bytes, journal_fd: int, module: str = journal.MODULE,
           environ: dict | None = None) -> dict:
    """Apply the journal again, entry by entry in `seq` order (see _Replay): a journaled
    transfer hands the restored account's objects over again, the `accounts` entry erases
    it (the other categories of the same erase are covered by it). An account made after
    an entry (the person signed in again under the same `sub`) is left alone by that
    entry (joined_after). Everything runs in one transaction; a second run finds nothing
    left to do. Returns counts by kind and what was done again."""
    from auditlog.context import disable_auditlog
    from django.db import transaction

    entries = journal.Journal(journal_fd, module).entries()
    state = _Replay(key, entries, environ) if entries else None
    with transaction.atomic(), disable_auditlog():
        for entry in entries:
            if entry.kind != "erase_subject":
                continue
            if entry.object_ref.startswith(TRANSFER_PREFIX):
                state.transfer(entry.subject_ref, entry.object_ref[len(TRANSFER_PREFIX):],
                               entry.seq, entry.at)
            elif entry.object_ref == "accounts":
                state.erase(entry.subject_ref, entry.seq, entry.at)
    by_kind: dict[str, int] = {}
    for entry in entries:
        by_kind[entry.kind] = by_kind.get(entry.kind, 0) + 1
    if state is not None:
        reindex(state.documents)
    return {"by_kind": by_kind,
            "subjects": state.erased if state else 0,
            "handed_over": state.handed if state else 0,
            "to_fallback": state.to_fallback if state else 0,
            "journal_end": entries[-1].seq if entries else 0}
