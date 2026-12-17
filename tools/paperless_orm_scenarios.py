"""Scenarios of the paperless bridge against Paperless' own models, run inside the
Paperless-ngx image by tools/test_paperless_bridge_orm_live.py (not a test module).

Paperless runs on SQLite in a scratch directory (WORK); the database is migrated once,
then each scenario builds its persons and documents with Paperless' models, calls the
bridge's functions as the actions do and checks the rows afterwards. A restore is a copy
of the SQLite file taken before and put back. The result is one JSON object on standard
output: the checks that failed, and the answers of the reserved actions for the
contract fixtures (tools/fixtures/paperless-actions).

Standard library and what the Paperless image has; never run on a real installation.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import io
import json
import os
import shutil
import sys
import time
import traceback
from contextlib import redirect_stdout
from pathlib import Path

WORK = Path(os.environ["SCENARIO_WORK"])
DATA = WORK / "data"
MEDIA = WORK / "media"
FOLDER = WORK / "erasure-journal"
KEY = bytes.fromhex("5a" * 32)
FAILURES: list[str] = []
PASSED: list[str] = []
FIXTURES: dict[str, str] = {}


def check(condition, name: str) -> None:
    (PASSED if condition else FAILURES).append(name)


def setup() -> None:
    from papaia_bridge import journal, paperless

    journal.FOLDER = FOLDER
    for sub in ("originals", "archive", "thumbnails"):
        (MEDIA / "documents" / sub).mkdir(parents=True, exist_ok=True)
    paperless.setup()
    from django.core.management import call_command

    call_command("migrate", verbosity=0, interactive=False)


def db_file() -> Path:
    from django.conf import settings

    return Path(settings.DATABASES["default"]["NAME"])


def snapshot(name: str) -> Path:
    from django.db import connections

    connections.close_all()
    target = WORK / f"{name}.sqlite3"
    shutil.copyfile(db_file(), target)
    shutil.copytree(MEDIA, WORK / f"{name}.media", dirs_exist_ok=True)
    return target


def restore(name: str) -> None:
    from django.db import connections

    connections.close_all()
    shutil.copyfile(WORK / f"{name}.sqlite3", db_file())
    shutil.rmtree(MEDIA)
    shutil.copytree(WORK / f"{name}.media", MEDIA)


def new_journal(name: str = "paperless") -> int:
    shutil.rmtree(FOLDER, ignore_errors=True)
    FOLDER.mkdir()
    path = FOLDER / f"{name}.jsonl"
    path.touch(mode=0o600)
    return os.open(path, os.O_RDWR | os.O_APPEND)


# ── building blocks ────────────────────────────────────────────────────────


def account(username: str, sub: str, *, first: str = "", last: str = "", superuser=False):
    from allauth.socialaccount.models import SocialAccount
    from django.contrib.auth.models import User

    user = User.objects.create(username=username, first_name=first, last_name=last,
                               email=f"{username}@example.test", is_superuser=superuser,
                               is_staff=superuser)
    if sub:
        SocialAccount.objects.create(user=user, provider="keycloak", uid=sub)
    return user


def document(title: str, owner, *, content="", correspondent=None, doc_type=None,
             created=None):
    from documents.models import Document

    body = (content or title).encode()
    doc = Document.objects.create(
        title=title, content=content or f"Text of {title}", owner=owner,
        checksum=hashlib.sha256(body).hexdigest(), mime_type="text/plain",
        correspondent=correspondent, document_type=doc_type,
        created=created or _dt.date(2026, 3, 1))
    doc.filename = f"{doc.pk:07d}.txt"
    Document.objects.filter(pk=doc.pk).update(filename=doc.filename)
    source = MEDIA / "documents" / "originals" / doc.filename
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(body)
    thumb = MEDIA / "documents" / "thumbnails" / f"{doc.pk:07d}.webp"
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b"thumbnail")
    return Document.objects.get(pk=doc.pk)


def changed_by(user, doc, title: str) -> None:
    from auditlog.context import set_actor

    with set_actor(user):
        doc.title = title
        doc.save()


def mail_setup(owner, name: str):
    from paperless_mail.models import MailAccount, MailRule, ProcessedMail

    account = MailAccount.objects.create(name=name, imap_server="imap.example.test",
                                         username=f"{name}@example.test",
                                         password="secret-password", owner=owner)
    rule = MailRule.objects.create(name=f"{name} rule", account=account, owner=owner,
                                   enabled=True)
    ProcessedMail.objects.create(rule=rule, folder="INBOX", uid="1", subject="Invoice",
                                 received=_dt.datetime.now(_dt.UTC),
                                 status="SUCCESS", owner=owner)
    return account, rule


def personal_rows(user, doc) -> None:
    from documents.models import PaperlessTask, SavedView, ShareLink, UiSettings

    UiSettings.objects.create(user=user, settings={"dark_mode": True})
    SavedView.objects.create(owner=user, name=f"{user.username}'s view",
                             sort_reverse=False)
    ShareLink.objects.create(owner=user, document=doc, slug=f"slug-{user.pk}-{doc.pk}")
    PaperlessTask.objects.create(owner=user, task_id=f"task-{user.pk}",
                                 task_type="consume_file", trigger_source="web_ui",
                                 status="SUCCESS")


def run_action(fn, *args, **kwargs) -> tuple[object, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        result = fn(*args, **kwargs)
    return result, out.getvalue()


# ── scenarios ──────────────────────────────────────────────────────────────


def scenario_export_transfer_erase() -> None:
    """Person-export, transfer-ownership, person-erase and erasure-replay of one person
    (erin), whose answers become the contract fixtures."""
    from django.contrib.auth.models import User
    from documents.models import (
        Correspondent,
        CustomField,
        CustomFieldInstance,
        Document,
        Note,
        OcrTemplate,
        PaperlessTask,
        SavedView,
        ShareLink,
        UiSettings,
    )
    from papaia_bridge import journal, person
    from papaia_bridge import restore as restore_mod
    from paperless_mail.models import MailAccount, MailRule, ProcessedMail

    account("paperless-admin", "", superuser=True)
    erin = account("erin", "sub-erin", first="Erika", last="Beispiel")
    finn = account("finn", "sub-finn")
    gina = account("gina", "sub-gina")
    named = Correspondent.objects.create(name="Erika Beispiel", owner=finn)
    own = document("Erin's own letter", erin, content="Erin's own text")
    other = document("Finn's contract", finn, content="Finn's confidential text")
    candidate = document("About Erika", finn, content="Third party text",
                         correspondent=named)
    kept = document("Booking record", finn, content="Booking text")
    Note.objects.create(document=other, user=erin, note="Erin's note on Finn's contract")
    Note.objects.create(document=other, user=finn, note="Finn's own note")
    Note.objects.create(document=kept, user=erin, note="Erin's note on a kept record")
    field = CustomField.objects.create(name="Retain until", data_type="date")
    CustomFieldInstance.objects.create(field=field, document=kept,
                                       value_date=_dt.date(2036, 12, 31))
    changed_by(erin, other, "Finn's contract (edited)")
    personal_rows(erin, own)
    shared_account, erin_rule = mail_setup(erin, "erin-mail")
    finn_rule = MailRule.objects.create(name="finn uses erin's account",
                                        account=shared_account, owner=finn, enabled=True)
    template = OcrTemplate.objects.create(name="Invoice layout", owner=erin,
                                          source_width=1240, source_height=1754)

    # Export by default: references only, no title, content or original of any document.
    ref_field = CustomField.objects.create(name="Reference", data_type="string")
    CustomFieldInstance.objects.create(field=ref_field, document=own, value_text="REF-4711")
    Document.objects.filter(pk=own.pk).update(correspondent=named)
    data = person.export("sub-erin")
    text = person.render_export(data)
    FIXTURES["person-export.json"] = text
    rows = data["manifest"]
    models = {row["model"] for row in rows}
    check("documents.document" not in models and not data["originals"]
          and not data["originals_by_path"], "export: by default no document row, no original")
    check(data["review"]["content"] == "excluded", "export: marked as without content")
    check(all(s not in text for s in ("Erin's own letter", "Erin's own text",
                                      "Finn's contract", "Finn's confidential text",
                                      "Booking record", "Third party text")),
          "export: no title and no content of any document, also of her own")
    check("REF-4711" not in text and "Invoice" not in text and "Erin's note" not in text,
          "export: no custom field value, mail subject or note text by default")
    review = {r["document"]: r for r in data["needs_review"]}
    check(set(review) == {own.pk, other.pk, kept.pk},
          "export: every linked document as a reference, no name match by default")
    check(review[own.pk]["reasons"] == ["owner"] and review[own.pk]["included"] is False
          and review[own.pk]["custom_fields"] == ["Reference"]
          and review[own.pk].get("correspondent") == named.pk,
          "export: her filed document: reason owner, field names, correspondent that is her")
    check(review[other.pk]["reasons"] == ["changed", "note"]
          and "correspondent" not in review[other.pk]
          and "custom_fields" not in review[other.pk], "export: reasons of others' documents")
    check(all(set(r) <= {"document", "created", "document_type", "correspondent",
                         "reasons", "included", "custom_fields", "matched"}
              for r in data["needs_review"]), "export: references carry no title or content")
    notes = [row["fields"] for row in rows if row["model"] == "documents.note"]
    check(len(notes) == 2 and all("note" not in f for f in notes),
          "export: her notes as rows without their text")
    check("secret-password" not in text, "export: no mail password")
    check({"paperless_mail.mailaccount", "paperless_mail.mailrule",
           "paperless_mail.processedmail", "documents.paperlesstask",
           "documents.sharelink", "documents.savedview", "documents.uisettings",
           "auditlog.logentry"} <= models, "export: mail, tasks, links, settings, history")
    check(not any("slug" in row["fields"] for row in rows), "export: no share link address")
    check(data["subject"] == {"found": True, "matched_by": "sub"}, "export: found by sub")

    # Releases: only the listed documents of that subject, before expiry, once.
    from papaia_bridge import release

    releases = WORK / "releases"
    releases.mkdir(exist_ok=True)
    release_file = releases / f"{release.subject_hash('sub-erin')}.json"
    now = _dt.datetime.now(_dt.UTC)
    request = "5d0c7a3e-2b41-4f6a-8e9d-7c1b2a3f4e50"  # the core's request id

    def write_release(sub="sub-erin", ids=(own.pk, other.pk, candidate.pk), **change):
        body = {"format": release.FORMAT, "subject_sha256": release.subject_hash(sub),
                "request_id": request, "document_ids": list(ids),
                "reviewed_by": "Rita Review",
                "reviewed_at": (now - _dt.timedelta(hours=1)).isoformat(),
                "expires_at": (now + _dt.timedelta(days=1)).isoformat(), **change}
        release_file.write_text(json.dumps(body))

    def export_with_release() -> tuple[dict, str]:
        err = io.StringIO()
        old = release.RELEASE_DIR
        release.RELEASE_DIR = releases
        try:
            from contextlib import redirect_stderr

            with redirect_stderr(err):
                _status, out = run_action(person.export_main, "sub-erin", request,
                                          data_dir=DATA)
        finally:
            release.RELEASE_DIR = old
        return json.loads(out), err.getvalue()

    write_release(expires_at=(now - _dt.timedelta(minutes=1)).isoformat())
    expired, warning = export_with_release()
    check(expired["review"]["release"] == {"state": "ignored", "reason": "expired"}
          and "WARNING" in warning and "Erin's own text" not in json.dumps(expired),
          "release: an expired one is ignored with a warning, default export")
    write_release(sub="sub-finn")
    foreign, _warning = export_with_release()
    check(foreign["review"]["release"] == {"state": "ignored", "reason": "other_subject"}
          and foreign["review"]["content"] == "excluded",
          "release: one for another person is ignored")
    write_release(request_id="6d0c7a3e-2b41-4f6a-8e9d-7c1b2a3f4e50")
    other_request, _warning = export_with_release()
    check(other_request["review"]["release"] == {"state": "ignored",
                                                 "reason": "other_request"},
          "release: one for another request is ignored")
    write_release()
    full, _warning = export_with_release()
    full_text = json.dumps(full)
    FIXTURES["person-export-released.json"] = person.render_export(full)
    docs = {row["pk"]: row for row in full["manifest"] if row["model"] == "documents.document"}
    check(set(docs) == {own.pk, other.pk}
          and docs[own.pk]["fields"]["content"] == "Erin's own text",
          "release: exactly the listed documents linked to her, in full")
    check(full["review"]["release"]["not_linked"] == 1
          and "Third party text" not in full_text,
          "release: a listed document not linked to her is never included")
    check({r["document"] for r in full["originals"]} == {own.pk, other.pk}
          and "Booking text" not in full_text, "release: originals of the listed only")
    values = [row["fields"] for row in full["manifest"]
              if row["model"] == "documents.customfieldinstance"]
    check(any(v.get("value_text") == "REF-4711" for v in values),
          "release: custom field values of a released document")
    note_texts = [row["fields"].get("note") for row in full["manifest"]
                  if row["model"] == "documents.note"]
    check("Erin's note on Finn's contract" in note_texts
          and "Erin's note on a kept record" not in full_text
          and "Finn's own note" not in full_text,
          "release: her note texts on released documents only, never others' notes")
    check(full["review"]["content"] == "released"
          and full["review"]["release"]["reviewed_by"] == "Rita Review"
          and full["review"]["release"]["document_ids"] == sorted([own.pk, other.pk]),
          "release: recorded in the export")
    again, _warning = export_with_release()
    check(again["review"]["release"] == {"state": "ignored", "reason": "used"}
          and "Erin's own text" not in json.dumps(again),
          "release: used once, a second export is the default one")

    # A failed export gives its claim back; of two exports at once only one gets it.
    write_release(reviewed_by="Rita Review (second)")

    class Broken(io.StringIO):
        def write(self, _text):
            raise OSError("the pipe to the core broke")

    release.RELEASE_DIR, kept_dir = releases, release.RELEASE_DIR
    try:
        try:
            person.export_main("sub-erin", request, out=Broken(), data_dir=DATA)
            failed = False
        except OSError:
            failed = True
        digest = hashlib.sha256(release_file.read_bytes()).hexdigest()
        check(failed and not (release.used_dir(DATA) / f"{digest}.json").exists(),
              "release: an export that fails before its answer gives the claim back")
        import threading

        from django.db import connection

        outs, barrier = [], threading.Barrier(2)

        def one_export() -> None:
            buffer = io.StringIO()
            barrier.wait()
            try:
                person.export_main("sub-erin", request, out=buffer, data_dir=DATA)
            finally:
                connection.close()
            outs.append(buffer.getvalue())

        from contextlib import redirect_stderr

        with redirect_stderr(io.StringIO()):
            threads = [threading.Thread(target=one_export) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
    finally:
        release.RELEASE_DIR = kept_dir
    check(len(outs) == 2 and sum("Erin's own text" in out for out in outs) == 1,
          "release: two exports at once, exactly one gets the content")
    check(json.loads((release.used_dir(DATA) / f"{digest}.json").read_text())["state"]
          == "used", "release: the record says used after the answer is written")
    release_file.unlink()
    none, _warning = export_with_release()
    check("release" not in none["review"] and none["review"]["content"] == "excluded",
          "release: none, the default export")
    os.environ[person.MATCH_NAMES_ENV] = "true"
    try:
        matched = person.export("sub-erin")
    finally:
        del os.environ[person.MATCH_NAMES_ENV]
    found = {r["document"]: r for r in matched["needs_review"]}
    check(found.get(candidate.pk, {}).get("reasons") == ["candidate"]
          and found[candidate.pk].get("matched") == "correspondent_name",
          "export: name match only when switched on, as a reference")
    check("Third party text" not in person.render_export(matched),
          "export: a candidate never with content")
    os.environ[person.USERNAME_ENV] = "gina"
    try:
        by_name = person.export("sub-unlinked")
    finally:
        del os.environ[person.USERNAME_ENV]
    check(by_name["subject"] == {"found": False, "matched_by": None},
          "export: a user name linked to another sub is not taken")
    from django.contrib.auth.models import User as _User

    local = _User.objects.create_user("lena", password="a-local-password")
    remote = _User.objects.create(username="rémy")  # made from the gate's header: no password
    for name, expected in (("lena", None), ("rémy", "username")):
        os.environ[person.USERNAME_ENV] = name
        try:
            found = person.export("sub-not-linked-yet")
        finally:
            del os.environ[person.USERNAME_ENV]
        what = "refuses a local-only" if expected is None else "takes a sign-in made"
        check(found["subject"]["matched_by"] == expected,
              f"export: user name fallback {what} account")
    local.delete()
    remote.delete()
    nobody = person.export("sub-nobody")
    FIXTURES["person-export-not-found.json"] = person.render_export(nobody)

    # Erase refuses while she owns what others work with.
    fd = new_journal()
    try:
        person.erase("sub-erin", KEY, fd)
        check(False, "erase: refuses before the transfer")
    except person.Refused as exc:
        check(exc.code == 3 and "MailAccount used by others" in str(exc),
              "erase: refuses before the transfer, naming the shared mail account")
        check("OcrTemplate" in str(exc), "erase: refuses while she owns an OCR template")
    check(not journal.Journal(fd).entries(), "erase: a refusal writes no entry")

    snapshot("before-transfer")
    _status, out = run_action(person.transfer_main, "sub-erin", "sub-gina", KEY, "corr")
    FIXTURES["transfer-ownership.json"] = out.strip()
    check(Document.objects.get(pk=own.pk).owner_id == gina.pk, "transfer: document handed")
    check(OcrTemplate.objects.get(pk=template.pk).owner_id == gina.pk,
          "transfer: OCR template handed")
    handed = MailAccount.objects.get(pk=shared_account.pk)
    check(handed.owner_id == gina.pk and handed.password == "",
          "transfer: a shared mail account goes without its password")
    check(not MailRule.objects.get(pk=finn_rule.pk).enabled,
          "transfer: rules on the shared account are halted")
    rule = MailRule.objects.get(pk=erin_rule.pk)
    check(rule.owner_id == erin.pk and not rule.enabled,
          "transfer: her own rule stays hers, halted")
    check(json.loads(out)["halted"] == 2, "transfer: halted counts both rules")

    links = ShareLink.global_objects.filter(owner=erin).count()
    _status, out = run_action(person.erase_main, "sub-erin", KEY, fd, "corr")
    FIXTURES["person-erase.json"] = out.strip()
    receipt = json.loads(out)
    check(not User.objects.filter(username="erin").exists(), "erase: account deleted")
    check(links == 1 and not ShareLink.global_objects.filter(document=own).exists(),
          "erase: share link removed for good, not only marked")
    check(not PaperlessTask.objects.filter(task_id=f"task-{erin.pk}").exists(),
          "erase: her tasks deleted")
    check(not MailRule.objects.filter(pk=erin_rule.pk).exists()
          and not ProcessedMail.objects.filter(owner_id=erin.pk).exists(),
          "erase: her mail rule and processed mails deleted")
    check(not UiSettings.objects.filter(user_id=erin.pk).exists()
          and not SavedView.objects.filter(owner_id=erin.pk).exists(),
          "erase: settings and views deleted")
    check(Note.objects.filter(note="Erin's note on a kept record").exists()
          and not Note.global_objects.filter(note="Erin's note on Finn's contract").exists(),
          "erase: notes deleted except under a retention date")
    states = {row["id"]: row for row in receipt["categories"]}
    check(states["notes"]["state"] == "kept" and states["notes"]["until"] == "2036-12-31",
          "erase: kept notes in the receipt")
    check(states["settings"]["deleted"] == 5,
          "erase: settings count is true (settings, view, link, processed mail, rule; the "
          "shared account went to the new owner)")
    entries = journal.Journal(fd).entries()
    check(entries[0].object_ref.startswith("transfer_to:")
          and [e.object_ref for e in entries[1:]] == ["accounts", "notes", "settings",
                                                     "history"],
          "erase: journal entries, transfer first")
    check(journal.read_marker(DATA) == {"module": "paperless", "seq": len(entries)},
          "erase: marker names the journal")
    _status, out = run_action(person.erase_main, "sub-erin", KEY, fd, "corr")
    FIXTURES["person-erase-repeat.json"] = out.strip()
    check(json.loads(out)["journal"] == [], "erase: a second run changes nothing")
    FIXTURES["paperless.jsonl"] = (FOLDER / "paperless.jsonl").read_text()

    # Restore to before the transfer, then replay.
    restore("before-transfer")
    os.environ["PAPAIA_ERASURE_TRIGGER"] = "restore"
    status, out = run_action(restore_mod.replay_main, KEY, fd, "run-erasure-replay",
                             state="open", module="paperless", data_dir=DATA)
    FIXTURES["erasure-replay.out"] = out.strip()
    check(status == 0, "replay: exit 0")
    check(not User.objects.filter(username="erin").exists(), "replay: erased again")
    check(Document.objects.get(pk=own.pk).owner_id == gina.pk,
          "replay: the transfer is repeated")
    check(MailAccount.objects.get(pk=shared_account.pk).password == "",
          "replay: no credentials handed over")
    status, out = run_action(restore_mod.replay_main, KEY, fd, "run-erasure-replay",
                             state="open", module="paperless", data_dir=DATA)
    check(status == 0 and json.loads(out)["detail"]["count"] == len(entries),
          "replay: a second run succeeds")
    os.close(fd)


def scenario_replay_chain() -> None:
    """A→B, then B→C: after a restore to before both, A's objects end at C; a target that
    is gone without a later transfer hands to the administrator; seq order is kept."""
    from django.contrib.auth.models import User
    from documents.models import Document
    from papaia_bridge import person

    admin = account("paperless-admin", "", superuser=True)
    anna = account("anna", "sub-anna")
    ben = account("ben", "sub-ben")
    carl = account("carl", "sub-carl")
    dora = account("dora", "sub-dora")
    a_doc = document("Anna's file", anna)
    b_doc = document("Ben's file", ben)
    d_doc = document("Dora's file", dora)
    fd = new_journal()
    snapshot("before-chain")
    person.transfer("sub-anna", "sub-ben", KEY)
    person.erase("sub-anna", KEY, fd)
    person.transfer("sub-ben", "sub-carl", KEY)
    person.erase("sub-ben", KEY, fd)
    # Dora hands to Carl; Carl is erased later without a transfer of his own.
    person.transfer("sub-dora", "sub-carl", KEY)
    person.erase("sub-dora", KEY, fd)
    Document.objects.filter(owner=carl).update(owner=admin)
    person.erase("sub-carl", KEY, fd)
    check(Document.objects.get(pk=a_doc.pk).owner_id == admin.pk, "chain: live state")

    restore("before-chain")
    first = person.replay(KEY, fd)
    owners = {d.pk: d.owner.username if d.owner else None
              for d in Document.objects.filter(pk__in=[a_doc.pk, b_doc.pk, d_doc.pk])}
    check(owners == {a_doc.pk: "paperless-admin", b_doc.pk: "paperless-admin",
                     d_doc.pk: "paperless-admin"},
          "chain: A→B→C with C erased untransferred ends at the administrator")
    check(not User.objects.filter(username__in=["anna", "ben", "carl", "dora"]).exists(),
          "chain: every erased person is erased again")
    check(first["subjects"] == 4, "chain: four subjects")
    second = person.replay(KEY, fd)
    check(second["subjects"] == 0 and second["handed_over"] == 0, "chain: idempotent")
    os.close(fd)


def scenario_replay_chain_to_c() -> None:
    from documents.models import Document
    from papaia_bridge import person

    account("paperless-admin", "", superuser=True)
    anna = account("anna", "sub-anna")
    carl = account("carl", "sub-carl")
    a_doc = document("Anna's file", anna)
    fd = new_journal()
    snapshot("before-chain-c")
    # Ben signs in after the backup: at the replay his account does not exist.
    account("ben", "sub-ben")
    person.transfer("sub-anna", "sub-ben", KEY)
    person.erase("sub-anna", KEY, fd)
    person.transfer("sub-ben", "sub-carl", KEY)
    person.erase("sub-ben", KEY, fd)
    restore("before-chain-c")
    person.replay(KEY, fd)
    check(Document.objects.get(pk=a_doc.pk).owner_id == carl.pk,
          "chain: A→B, B→C with B absent after the restore: A's objects end at C")
    os.close(fd)


def scenario_replay_spares_a_later_account() -> None:
    """The person signs in again after her erasure under the same `sub` (an identity
    provider that keeps the subject); a restore to a point after that keeps the new
    account and what it owns: the journal names the account erased before it."""
    from django.contrib.auth.models import User
    from documents.models import Document
    from papaia_bridge import person

    account("paperless-admin", "", superuser=True)
    account("erik", "sub-erik")
    fd = new_journal()
    person.erase("sub-erik", KEY, fd)
    time.sleep(0.01)
    again = account("erik", "sub-erik")
    again_doc = document("Erik's new file", again)
    snapshot("after-sign-in-again")
    restore("after-sign-in-again")
    result = person.replay(KEY, fd)
    check(User.objects.filter(pk=again.pk).exists(), "later account: kept by the replay")
    check(Document.objects.get(pk=again_doc.pk).owner_id == again.pk,
          "later account: its documents stay with it")
    check(result["subjects"] == 0 and result["handed_over"] == 0,
          "later account: nothing erased or handed over")
    os.close(fd)


def scenario_replay_fallback_never_an_erased_admin() -> None:
    """The only administrator is erased later in the journal: never the fallback owner;
    with no other administrator the replay refuses instead of leaving objects ownerless."""
    from documents.models import Document
    from papaia_bridge import person

    account("paperless-admin", "", superuser=True)
    boss = account("boss", "sub-boss", superuser=True)
    olga = account("olga", "sub-olga")
    account("paul", "sub-paul")
    o_doc = document("Olga's file", olga)
    fd = new_journal()
    snapshot("before-fallback")
    person.transfer("sub-olga", "sub-paul", KEY)
    person.erase("sub-olga", KEY, fd)
    person.transfer("sub-paul", "sub-boss", KEY)
    person.erase("sub-paul", KEY, fd)
    Document.objects.filter(owner=boss).update(owner=None)
    person.erase("sub-boss", KEY, fd)
    restore("before-fallback")
    result = person.replay(KEY, fd)
    owner = Document.objects.get(pk=o_doc.pk).owner
    check(owner is not None and owner.username == "paperless-admin"
          and result["to_fallback"] >= 1,
          "fallback: the erased administrator is skipped, the add-on's one takes over")
    restore("before-fallback")
    from django.contrib.auth.models import User

    User.objects.filter(username="paperless-admin").delete()
    try:
        person.replay(KEY, fd)
        check(False, "fallback: refuses without an administrator the journal keeps")
    except person.Refused as exc:
        check(exc.code == 3 and "administrator" in str(exc),
              "fallback: refuses without an administrator the journal keeps")
    check(Document.objects.get(pk=o_doc.pk).owner_id == olga.pk,
          "fallback: a refused replay changes nothing")
    # The README's remedy: create an administrator the way the image's createsuperuser
    # command does (manage.py createsuperuser), then the replay succeeds.
    from django.core.management import call_command

    os.environ["DJANGO_SUPERUSER_PASSWORD"] = "a-new-admin-password-42"
    try:
        call_command("createsuperuser", interactive=False, username="rescue-admin",
                     email="rescue@example.test", verbosity=0)
    finally:
        del os.environ["DJANGO_SUPERUSER_PASSWORD"]
    person.replay(KEY, fd)
    check(Document.objects.get(pk=o_doc.pk).owner.username == "rescue-admin",
          "fallback: after createsuperuser the replay hands over to the new administrator")
    os.close(fd)


def scenario_replay_journal_states() -> None:
    from papaia_bridge import journal
    from papaia_bridge import restore as restore_mod

    shutil.rmtree(FOLDER, ignore_errors=True)
    marker = journal.marker_path(DATA)
    marker.unlink(missing_ok=True)
    status, _ = run_action(restore_mod.replay_main, KEY, None, "c", state="no_folder",
                           data_dir=DATA)
    check(status == 0, "journal: none kept, nothing written before: exit 0")
    journal.write_marker(DATA, "paperless", 3)
    status, _ = run_action(restore_mod.replay_main, KEY, None, "c", state="no_folder",
                           data_dir=DATA)
    check(status == 5, "journal: written before, not bound now: exit 5")
    status, _ = run_action(restore_mod.replay_main, KEY, None, "c", state="no_file",
                           data_dir=DATA)
    check(status == 5, "journal: folder without file: exit 5")
    fd = new_journal("paperless-two")
    where = journal.locate(FOLDER)
    check(where.module == "paperless-two", "journal: module from the file name")
    status, out = run_action(restore_mod.replay_main, KEY, fd, "c", state="open",
                             module=where.module, data_dir=DATA)
    check(status == 0 and json.loads(out)["object_ref"]["id"] == "paperless-two",
          "journal: an empty journal is nothing to replay, under its module name")
    marker.unlink(missing_ok=True)
    os.close(fd)


def scenario_retention() -> None:
    from documents.models import CustomField, CustomFieldInstance, DocumentType
    from papaia_bridge import retention

    owner = account("rita", "sub-rita")
    booking = DocumentType.objects.create(name="Booking record")
    table = WORK / "retention.yaml"
    env = {retention.TABLE_ENV: str(table)}
    table.write_text("# comments only\n")
    result = retention.ensure_field_task(env)
    check(CustomField.objects.filter(name="Retain until", data_type="date").count() == 1
          and result["document_types"] == 0, "retention: field created without a table")
    retention.ensure_field_task(env)
    check(CustomField.objects.filter(name="Retain until").count() == 1,
          "retention: field creation is idempotent")
    table.write_text(f"document_types:\n  {booking.pk}: 10\n")
    doc = document("Invoice", owner, doc_type=booking, created=_dt.date(2026, 3, 1))
    check(retention.fill_one(doc.pk, env), "retention: filled on filing")
    field = CustomField.objects.get(name="Retain until")
    value = CustomFieldInstance.objects.get(field=field, document=doc).value_date
    check(value == _dt.date(2036, 12, 31), "retention: 31 Dec of the creation year + years")
    table.write_text(f"document_types:\n  {booking.pk}: 2\n")
    retention.fill_one(doc.pk, env)
    retention.apply(env)
    check(CustomFieldInstance.objects.get(field=field, document=doc).value_date == value,
          "retention: a changed table never lowers a date")
    later = document("Invoice 2", owner, doc_type=booking, created=_dt.date(2026, 5, 1))
    check(retention.apply(env)["set"] == 1, "retention: the repair pass fills a missed one")
    check(CustomFieldInstance.objects.get(field=field, document=later).value_date
          == _dt.date(2028, 12, 31), "retention: the changed table applies to new ones")
    table.write_text(f"document_types:\n  {booking.pk}: 10\n  {booking.pk}: 6\n")
    try:
        retention.ensure_field_task(env)
        check(False, "retention: a key given twice is refused")
    except retention.TableError as exc:
        check("given twice" in str(exc), "retention: a key given twice is refused")


def scenario_events() -> None:
    from documents.models import Workflow
    from papaia_bridge import events

    events.ensure("t" * 40)
    events.ensure("t" * 40)
    flows = Workflow.objects.filter(name=events.WORKFLOW_NAME)
    check(flows.count() == 1, "events: one workflow after two runs")
    action = flows.first().actions.first()
    check(action.webhook.params == {"doc_id": "{{ doc_id }}", "added": "{{ added }}"},
          "events: the webhook sends id and added")


def scenario_post_restore() -> None:
    from papaia_bridge import export
    from papaia_bridge import restore as restore_mod

    owner = account("sam", "sub-sam")
    fine = document("Fine", owner)
    broken = document("Broken", owner)
    status, done = restore_mod.post_restore()
    check(status == 0 and done.get("reindex") == "done" and done.get("classifier") == "done"
          and done.get("sanity") == "clean", "post-restore: reindex, classifier, clean check")
    (MEDIA / "documents" / "originals" / broken.filename).unlink()
    (MEDIA / "documents" / "originals" / fine.filename).write_bytes(b"changed")
    status, done = restore_mod.post_restore(environ={})
    check(status == 0 and done.get("accepted") is True
          and done.get("sanity") == "sanity_errors",
          "post-restore: by default a missing and a changed original are reported")
    status, done = restore_mod.post_restore(environ={restore_mod.SANITY_MODE_ENV: "fail"})
    check(status == 1 and done.get("sanity") == "sanity_errors",
          "post-restore: with fail they keep the add-on stopped")
    status, out = run_action(export.sanity_check_main)
    found = {row["document"]: row["problems"] for row in json.loads(out)["problems"]}
    check(status == 1 and found.get(broken.pk) == ["original_missing"]
          and found.get(fine.pk) == ["original_changed"],
          "sanity-check: lists the removed and the modified original")
    check("Broken" not in out and "Fine" not in out, "sanity-check: no titles")


SCENARIOS = (scenario_export_transfer_erase, scenario_replay_chain,
             scenario_replay_chain_to_c, scenario_replay_spares_a_later_account,
             scenario_replay_fallback_never_an_erased_admin,
             scenario_replay_journal_states,
             scenario_retention, scenario_events, scenario_post_restore)


def main() -> int:
    setup()
    snapshot("empty")
    for scenario in SCENARIOS:
        restore("empty")
        from papaia_bridge import journal

        journal.marker_path(DATA).unlink(missing_ok=True)
        try:
            scenario()
        except Exception:  # noqa: BLE001 - report and go on with the next scenario
            FAILURES.append(f"{scenario.__name__}: {traceback.format_exc()[-1500:]}")
    print(json.dumps({"failures": FAILURES, "passed": PASSED, "fixtures": FIXTURES}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
