"""Checks of the person and restore actions and the erasure journal of the paperless
add-on (paperless/bridge: person.py, restore.py, journal.py, privileges.py); run with
`python -m unittest discover -s tools`.

The parts that need Paperless' Django (export, transfer, erase against a database) run
in the live test of the E2E plan; here the journal file, the receipt, the plan of an
erase, the export's size rule, the privilege switch and the wiring in manifest and
compose file. Journal lines are read back with papaia-kit's own journal reader, so the
add-on's writer stays in the format the core checks.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
sys.path.insert(0, str(ADDON / "bridge"))

from papaia_bridge import journal, person, privileges, release, restore

KEY = bytes(range(32))
SUB = "6f1c2d4e-0000-4000-8000-000000000001"

try:
    from papaia_kit.erasure import ErasureKey, read_journal
except ImportError:  # outside the pinned tool set
    ErasureKey = read_journal = None


def manifest() -> dict:
    return yaml.safe_load((ADDON / "papaia-app.yaml").read_text(encoding="utf-8"))


def services() -> dict:
    return yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))["services"]


class JournalFile(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "paperless.jsonl"
        self.path.touch(mode=0o600)
        self.fd = os.open(self.path, os.O_RDWR | os.O_APPEND)
        self.journal = journal.Journal(self.fd)
        self.subject = journal.subject_ref(KEY, SUB)

    def tearDown(self) -> None:
        os.close(self.fd)
        self.dir.cleanup()

    def test_seq_continues_without_a_gap(self) -> None:
        first = self.journal.append([("erase_subject", "accounts", self.subject, "person_erase")])
        more = self.journal.append([("erase_subject", "notes", self.subject, "person_erase"),
                                    ("erase_subject", "history", self.subject, "person_erase")])
        self.assertEqual([e.seq for e in first + more], [1, 2, 3])
        self.assertEqual([e.seq for e in self.journal.entries()], [1, 2, 3])

    def test_a_torn_last_line_is_cut_off_before_appending(self) -> None:
        self.journal.append([("erase_subject", "accounts", self.subject, "person_erase")])
        with open(self.path, "ab") as fh:
            fh.write(b'{"id":"half')
        (entry,) = self.journal.append([("erase_subject", "notes", self.subject, "person_erase")])
        self.assertEqual(entry.seq, 2)
        self.assertEqual(len(self.path.read_bytes().splitlines()), 2)

    def test_a_gap_is_refused(self) -> None:
        self.journal.append([("erase_subject", "accounts", self.subject, "person_erase")])
        line = self.path.read_bytes().replace(b'"seq":1', b'"seq":3')
        self.path.write_bytes(line)
        with self.assertRaises(journal.JournalError):
            self.journal.entries()

    def test_a_line_of_another_module_is_refused(self) -> None:
        self.journal.append([("erase_subject", "accounts", self.subject, "person_erase")])
        self.path.write_bytes(self.path.read_bytes().replace(b'"paperless"', b'"mediawiki"'))
        with self.assertRaises(journal.JournalError):
            self.journal.entries()

    def test_malformed_entries_write_nothing(self) -> None:
        for item in (("delete", "accounts", self.subject, "person_erase"),
                     ("erase_subject", "", self.subject, "person_erase"),
                     ("erase_subject", "accounts", "ABC", "person_erase"),
                     ("erase_subject", "accounts", self.subject, "Person Erase")):
            with self.assertRaises(journal.JournalError):
                self.journal.append([item])
        self.assertEqual(self.path.read_bytes(), b"")

    def test_lines_carry_references_only(self) -> None:
        self.journal.append([("erase_subject", "accounts", self.subject, "person_erase")])
        text = self.path.read_text()
        self.assertNotIn(SUB, text)
        record = json.loads(text)
        self.assertEqual(list(record), list(journal.FIELDS))
        self.assertRegex(record["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")

    @unittest.skipIf(read_journal is None, "papaia-kit not installed")
    def test_the_kit_reads_the_lines_and_matches_the_subject(self) -> None:
        self.journal.append([("erase_subject", "accounts", self.subject, "person_erase"),
                             ("erase_subject", person.TRANSFER_PREFIX + "ab" * 32,
                              self.subject, "person_erase")])
        entries = read_journal("paperless", [Path(self.dir.name)])
        self.assertEqual([e.seq for e in entries], [1, 2])
        self.assertTrue(ErasureKey(KEY).matches(SUB, entries[0].subject_ref))


class Key(unittest.TestCase):
    def test_hex_with_one_line_break(self) -> None:
        self.assertEqual(journal.parse_key(KEY.hex().encode() + b"\n"), KEY)

    def test_short_odd_or_binary_keys_are_refused(self) -> None:
        for raw in (b"ab" * 31, b"a" * 65, KEY, KEY.hex().encode() + b"\n\n"):
            with self.assertRaises(journal.JournalError):
                journal.parse_key(raw)

    @unittest.skipIf(ErasureKey is None, "papaia-kit not installed")
    def test_subject_ref_is_the_kits(self) -> None:
        self.assertEqual(journal.subject_ref(KEY, SUB), ErasureKey(KEY).subject_ref(SUB))


class Receipt(unittest.TestCase):
    def test_every_category_once_done_or_kept(self) -> None:
        plan = person.split([(1, 10), (2, 11)], {10: _dt.date(2031, 12, 31)})
        self.assertEqual(plan["notes_delete"], [2])
        self.assertEqual(plan["documents"], [10, 11])
        entry = journal.Entry("8a1f0000-0000-4000-8000-000000000000", 7, "erase_subject",
                              "notes", "ab" * 32, "2026-12-10T00:00:00.000Z", "person_erase")
        result = person.receipt({"accounts": 1, "notes": 1, "settings": 2, "history": 1},
                                plan, [entry])
        self.assertEqual(set(result), {"categories", "journal"})
        self.assertEqual([r["id"] for r in result["categories"]], list(person.CATEGORIES))
        rows = {r["id"]: r for r in result["categories"]}
        self.assertEqual(rows["accounts"], {"id": "accounts", "state": "done", "deleted": 1})
        self.assertEqual(rows["documents"], {"id": "documents", "state": "done", "deleted": 0})
        self.assertEqual(rows["notes"], {"id": "notes", "state": "kept", "until": "2031-12-31",
                                         "reason": "legal_obligation"})
        self.assertEqual(rows["settings"], {"id": "settings", "state": "done", "deleted": 2})
        self.assertEqual(rows["history"], {"id": "history", "state": "done", "deleted": 1})
        self.assertEqual(result["journal"], [{"id": entry.id, "seq": 7}])

    def test_a_person_without_an_account_is_all_done_with_nothing(self) -> None:
        result = person.receipt({}, {}, [])
        self.assertEqual(result["journal"], [])
        self.assertTrue(all(r == {"id": r["id"], "state": "done", "deleted": 0}
                            for r in result["categories"]))

    def test_categories_are_the_manifests(self) -> None:
        declared = []
        for entry in manifest()["exposes"]:
            storage = entry.get("storage") or {}
            if storage.get("personal_data"):
                declared += [c["id"] for c in storage.get("categories", [])]
        self.assertEqual(tuple(declared), person.CATEGORIES)

    def replay_state(self, users: dict, rows: list):
        with mock.patch.object(person, "users_by_subject", return_value=dict(users)):
            return person._Replay(KEY, rows)

    def test_the_new_owner_is_followed_through_later_transfers(self) -> None:
        """A→B, then B→C: when B's account is gone at the replay, A's objects go to C;
        a target with no account and no later transfer goes to the fallback owner."""
        a, b, c, d = "a" * 64, "b" * 64, "c" * 64, "d" * 64
        rows = [journal.Entry("x", 1, "erase_subject", person.TRANSFER_PREFIX + b, a, "t", "r"),
                journal.Entry("x", 2, "erase_subject", "accounts", a, "t", "r"),
                journal.Entry("x", 3, "erase_subject", person.TRANSFER_PREFIX + c, b, "t", "r"),
                journal.Entry("x", 4, "erase_subject", "accounts", b, "t", "r")]
        carl = mock.Mock(pk=3, is_active=True)
        admin = mock.Mock(pk=9, is_active=True)
        state = self.replay_state({c: carl}, rows)
        self.assertIs(state.resolve(b, 1), carl)
        with mock.patch.object(person, "fallback_owner", return_value=admin):
            self.assertIs(state.resolve(d, 1), admin)
            # A transfer of B journaled before A's is not followed (seq order).
            self.assertIs(self.replay_state({c: carl}, rows).resolve(b, 3), admin)
        self.assertEqual(state.to_fallback, 1)

    def test_an_account_made_after_the_entry_is_left_alone(self) -> None:
        """The person signed in again after the erasure under the same sub: the restored
        account is newer than the entry and is neither erased nor handed over."""
        a = "a" * 64
        at = "2026-12-01T10:00:00.123Z"
        older = mock.Mock(pk=1, is_active=True, date_joined=_dt.datetime(
            2026, 12, 1, 10, 0, 0, 123900, tzinfo=_dt.UTC))
        newer = mock.Mock(pk=1, is_active=True, date_joined=_dt.datetime(
            2026, 12, 1, 10, 0, 0, 124000, tzinfo=_dt.UTC))
        self.assertFalse(person.joined_after(older, at))
        self.assertTrue(person.joined_after(newer, at))
        self.assertFalse(person.joined_after(newer, "not a time"))
        self.assertFalse(person.joined_after(mock.Mock(pk=1), at))
        rows = [journal.Entry("x", 1, "erase_subject", "accounts", a, at, "r")]
        state = self.replay_state({a: newer}, rows)
        self.assertEqual(state.erased_users, set())
        with mock.patch.object(person, "plan_erase") as plan, \
                mock.patch.object(person, "hand_over") as hand:
            state.transfer(a, "b" * 64, 1, at)
            state.erase(a, 1, at)
        plan.assert_not_called()
        hand.assert_not_called()
        self.assertEqual(state.erased, 0)

    def test_an_inactive_new_owner_is_skipped(self) -> None:
        b = "b" * 64
        admin = mock.Mock(pk=9, is_active=True)
        state = self.replay_state({b: mock.Mock(pk=2, is_active=False)}, [])
        with mock.patch.object(person, "fallback_owner", return_value=admin):
            self.assertIs(state.resolve(b, 0), admin)


class Export(unittest.TestCase):
    def test_draft_for_review_and_originals_by_path_when_too_large(self) -> None:
        data = {"format": person.EXPORT_FORMAT, "review": {"state": "draft"},
                "originals": [{"document": 1, "path": "documents/originals/a.pdf",
                               "sha256": "0" * 64, "bytes": 3, "content_base64": "A" * 400}],
                "originals_by_path": [],
                "counts": {"originals_inline": 1, "originals_by_path": 0}}
        text = person.render_export(data, limit=400)
        result = json.loads(text)
        self.assertEqual(result["originals"], [])
        self.assertEqual(result["originals_by_path"][0]["reason"], "budget")
        self.assertNotIn("content_base64", result["originals_by_path"][0])
        self.assertEqual(result["counts"]["originals_by_path"], 1)

    def test_refuses_when_too_large_without_originals(self) -> None:
        with self.assertRaises(person.Refused):
            person.render_export({"x": "y" * 500, "originals": []}, limit=100)

    def test_the_line_feed_counts_toward_the_limit(self) -> None:
        """The core reads the object with its line feed: exactly at the limit is too
        large, one byte below fits."""
        data = {"x": "y", "originals": []}
        size = len(json.dumps(data, separators=(",", ":")).encode())
        self.assertTrue(person.render_export(dict(data), limit=size + 1))
        with self.assertRaises(person.Refused):
            person.render_export(dict(data), limit=size)

    def test_originals_within_the_budget_inline(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "a.pdf").write_bytes(b"12345")
            Path(folder, "b.pdf").write_bytes(b"67890")
            docs = [mock.Mock(pk=1, filename="a.pdf"), mock.Mock(pk=2, filename="b.pdf"),
                    mock.Mock(pk=3, filename=None), mock.Mock(pk=4, filename="c.pdf")]
            inline, by_path = person.originals(docs, Path(folder), budget=6)
        self.assertEqual([r["document"] for r in inline], [1])
        self.assertEqual([(r["document"], r["reason"]) for r in by_path],
                         [(2, "budget"), (3, "missing"), (4, "missing")])

    def test_name_matching_is_off_unless_switched_on(self) -> None:
        self.assertFalse(person.match_names({}))
        self.assertFalse(person.match_names({person.MATCH_NAMES_ENV: "false"}))
        self.assertTrue(person.match_names({person.MATCH_NAMES_ENV: "true"}))

    def test_interface_settings_by_allow_list_others_by_key(self) -> None:
        leaves = dict(person._leaves({
            "dark_mode": {"enabled": True}, "language": "de-de",
            "object_list_sizes": {"tags": 50},
            "permissions": {"default_owner": 7, "default_view_users": [3, 4]},
            "custom_widget": {"note": "about someone"}}))
        allowed = {k for k in leaves if k in person.UI_SETTINGS}
        self.assertEqual(allowed, {"dark_mode.enabled", "language", "object_list_sizes"})
        self.assertEqual(set(leaves) - allowed, {"permissions.default_owner",
                                                 "permissions.default_view_users",
                                                 "custom_widget.note"})

    def test_default_fields_carry_no_text_that_may_name_others(self) -> None:
        default = {f for fields in person.EXPORT_FIELDS.values() for f in fields}
        for field in ("title", "content", "note", "subject", "input_data", "slug",
                      "password", "refresh_token"):
            self.assertNotIn(field, default)
        self.assertNotIn("documents.document", person.EXPORT_FIELDS)
        self.assertNotIn("documents.uisettings", person.EXPORT_FIELDS)

    def test_name_variants(self) -> None:
        self.assertEqual(person.name_variants("Erika", "Muster"), ["Erika Muster",
                                                                   "Muster, Erika"])
        self.assertEqual(person.name_variants("", "Li"), [])


class Privileges(unittest.TestCase):
    def test_opens_both_files_then_switches_to_the_paperless_user(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            key, bound = Path(folder, "key"), Path(folder, "journal")
            bound.mkdir()
            key.write_text(KEY.hex() + "\n")
            Path(bound, "paperless-b.jsonl").touch()
            calls = []
            with mock.patch.object(journal, "KEY_PATH", key), \
                    mock.patch.object(privileges.os, "geteuid", return_value=0):
                opened = privileges.open_then_drop(
                    {"USERMAP_UID": "1001", "USERMAP_GID": "1002"},
                    setter=lambda uid, gid: calls.append((uid, gid)), folder=bound)
            self.assertEqual(opened.key, KEY)
            self.assertIsNotNone(opened.journal_fd)
            # The module is the name of the file the core bound (`<add-on name>.jsonl`).
            self.assertEqual((opened.journal_state, opened.module), ("open", "paperless-b"))
            os.close(opened.journal_fd)
        self.assertEqual(calls, [(1001, 1002)])

    def test_missing_files_are_none_and_root_targets_refused(self) -> None:
        missing = Path("/nonexistent/papaia")
        with mock.patch.object(journal, "KEY_PATH", missing / "k"), \
                mock.patch.object(privileges.os, "geteuid", return_value=1000):
            opened = privileges.open_then_drop({}, folder=missing / "j")
            self.assertEqual((opened.key, opened.journal_fd, opened.journal_state),
                             (None, None, "no_folder"))
            with tempfile.TemporaryDirectory() as empty:
                opened = privileges.open_then_drop({}, folder=Path(empty))
                self.assertEqual(opened.journal_state, "no_file")
            with self.assertRaises(PermissionError):
                privileges.open_then_drop({"USERMAP_UID": "0"})


class Restore(unittest.TestCase):
    def test_the_replayed_row_is_what_the_core_reads(self) -> None:
        row = restore.replayed_row({"by_kind": {"erase_subject": 4}, "subjects": 1,
                                    "handed_over": 2, "journal_end": 4}, "rollback", "run-1")
        self.assertEqual(row["event"], "erasure_replayed")
        self.assertEqual(row["result"], "allowed")
        self.assertEqual(row["correlation_id"], "run-1")
        self.assertEqual(row["detail"]["by_kind"], {"erase_subject": 4})
        self.assertEqual(row["detail"]["trigger"], "rollback")

    def test_no_journal_kept_is_nothing_to_replay_but_never_silent(self) -> None:
        out = __import__("io").StringIO()
        with tempfile.TemporaryDirectory() as data, \
                mock.patch.dict(os.environ, {"PAPAIA_ERASURE_TRIGGER": "restore"}), \
                mock.patch.object(restore.log, "emit") as emit, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(restore.replay_main(None, None, "run-2", out=out,
                                                 state="no_folder", data_dir=data), 0)
        row = json.loads(out.getvalue())
        self.assertEqual((row["detail"]["by_kind"], row["detail"]["count"]), ({}, 0))
        self.assertNotIn("seq", row["detail"])
        self.assertIn("WARNING", err.getvalue())
        self.assertIn("run the restore again", err.getvalue())
        self.assertEqual(emit.call_args.kwargs["warning"], "erasures_not_replayable")

    def test_a_missing_journal_is_never_a_silent_success(self) -> None:
        """Written before but not bound now, or a folder without the file: exit 5."""
        with tempfile.TemporaryDirectory() as data, \
                mock.patch.object(restore.log, "emit"), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(restore.replay_main(None, None, "c", state="no_file",
                                                 data_dir=data), 5)
            journal.write_marker(Path(data), "paperless", 4)
            out = io.StringIO()
            self.assertEqual(restore.replay_main(None, None, "c", out=out, state="no_folder",
                                                 data_dir=data), 5)
            self.assertEqual(out.getvalue(), "")

    def test_entries_without_the_key_fail(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "paperless.jsonl")
            path.touch()
            fd = os.open(path, os.O_RDWR | os.O_APPEND)
            try:
                journal.Journal(fd).append([("erase_subject", "accounts",
                                             journal.subject_ref(KEY, SUB), "person_erase")])
                with mock.patch.object(restore.log, "emit"), \
                        contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(restore.replay_main(None, fd, "run-3"), 5)
            finally:
                os.close(fd)


class Wiring(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = manifest()
        self.services = services()
        self.service = self.services["paperless-bridge-lifecycle"]

    def test_reserved_actions_run_in_the_lifecycle_service(self) -> None:
        actions = self.manifest["actions"]
        for name in ("person-export", "person-erase", "transfer-ownership",
                     "erasure-replay", "post-restore"):
            self.assertEqual(actions[name], {"service": "paperless-bridge-lifecycle",
                                             "args": [name]})
        self.assertEqual(person.CATEGORIES[0], "accounts")

    def test_the_lifecycle_service_has_three_capabilities_and_an_action_profile(self) -> None:
        service = self.service
        self.assertEqual(service["profiles"], ["actions"])
        self.assertEqual(service["user"], "0:0")
        self.assertEqual(service["cap_drop"], ["ALL"])
        self.assertEqual(sorted(service["cap_add"]), ["DAC_OVERRIDE", "SETGID", "SETUID"])
        self.assertIn("no-new-privileges:true", service["security_opt"])
        self.assertIs(service["read_only"], True)
        self.assertNotIn("ports", service)
        self.assertEqual(service["entrypoint"], ["python3", "-m", "papaia_bridge.actions"])

    def test_same_paperless_settings_as_the_web_service(self) -> None:
        web = self.services["paperless"]["environment"]
        for key in ("PAPERLESS_SECRET_KEY", "PAPERLESS_REDIS", "PAPERLESS_DBENGINE",
                    "PAPERLESS_DBHOST", "PAPERLESS_URL", "PAPERLESS_TIME_ZONE",
                    "PAPERLESS_APPS"):
            self.assertEqual(self.service["environment"][key], web[key], key)
        self.assertEqual(self.service["image"], self.services["paperless"]["image"])

    def test_mounts_key_read_only_and_media_read_only_never_the_backup_target(self) -> None:
        mounts = {m["target"]: m for m in self.service["volumes"] if isinstance(m, dict)}
        key = mounts[str(journal.KEY_PATH)]
        self.assertEqual(key["source"], "${PAPAIA_CONFIG_DIR}/security/erasure-hmac")
        self.assertIs(key["read_only"], True)
        self.assertIs(key["bind"]["create_host_path"], False)
        self.assertIs(mounts["/usr/src/paperless/media"]["read_only"], True)
        for body in self.services.values():
            for volume in body.get("volumes") or []:
                source = volume["source"] if isinstance(volume, dict) else volume.split(":")[0]
                self.assertNotIn("PAPAIA_BACKUP_DIR", source)
                self.assertNotIn("erasure-journal", source)

    def test_operator_actions_refuse_to_run_as_root(self) -> None:
        from papaia_bridge import actions

        for name in ("events-setup", "sanity-check"):
            with self.subTest(action=name), \
                    mock.patch.object(privileges.os, "geteuid", return_value=0), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(actions.main([name]), 2)
            self.assertIn("does not run as root", err.getvalue())
        self.assertEqual(self.manifest["actions"]["sanity-check"]["service"],
                         "paperless-bridge-actions")
        self.assertNotEqual(self.services["paperless-bridge-actions"]["user"], "0:0")

    def test_the_journal_folder_is_where_the_core_binds_it(self) -> None:
        self.assertEqual(str(journal.FOLDER), "/var/lib/papaia-backup/erasure-journal")

    def test_the_module_name_comes_from_the_one_journal_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "docs.jsonl").touch()
            self.assertEqual(journal.locate(Path(folder)).module, "docs")
            Path(folder, "other.jsonl").touch()
            self.assertEqual(journal.locate(Path(folder)).state, "no_file")


class PostRestore(unittest.TestCase):
    def run_it(self, manage, sanity, environ=None):
        return restore.post_restore(manage=manage, sanity=sanity, environ=environ or {})

    def test_reindex_classifier_then_sanity_in_this_order(self) -> None:
        calls = []
        status, done = self.run_it(lambda *a: calls.append(a) or 0,
                                   lambda: {"documents": 3, "has_error": False})
        self.assertEqual(status, 0)
        self.assertEqual([c[0] for c in calls], ["document_index", "document_create_classifier"])
        self.assertEqual(calls[0][1], "reindex")
        self.assertEqual((done["reindex"], done["classifier"], done["sanity"]),
                         ("done", "done", "clean"))

    def test_a_failing_step_fails_the_restore(self) -> None:
        status, done = self.run_it(lambda *a: 1, dict)
        self.assertEqual((status, done["reindex"]), (1, "exit_1"))

        def broken(*args):
            if args[0] == "document_create_classifier":
                raise ValueError("training")
            return 0

        status, done = self.run_it(broken, dict)
        self.assertEqual((status, done["classifier"]), (1, "ValueError"))

    def test_the_audit_row_names_the_bound_module(self) -> None:
        with mock.patch.object(restore, "post_restore", return_value=(0, {"sanity": "clean"})), \
                mock.patch.object(restore.log, "emit"), \
                mock.patch.object(restore.log, "audit") as audit:
            self.assertEqual(restore.post_restore_main("c", "documents-b"), 0)
        self.assertEqual(audit.call_args.kwargs["object_ref"],
                         {"type": "module", "id": "documents-b"})

    def test_sanity_errors_are_reported_unless_the_operator_opts_into_fail(self) -> None:
        """Upgrade-safe default: errors of an old archive never keep the add-on down."""
        from papaia_bridge import export

        def errors():
            raise export.JobError("sanity_errors", "2", {"documents_with_errors": 2})

        for env in ({}, {restore.SANITY_MODE_ENV: "report"},
                    {restore.SANITY_MODE_ENV: "anything else"}):
            status, done = self.run_it(lambda *a: 0, errors, env)
            self.assertEqual((status, done["accepted"], done["documents_with_errors"]),
                             (0, True, 2), env)
        status, done = self.run_it(lambda *a: 0, errors, {restore.SANITY_MODE_ENV: "fail"})
        self.assertEqual((status, done["sanity"]), (1, "sanity_errors"))
        self.assertNotIn("accepted", done)


REQUEST = "0b9e2c55-6a8f-4d3e-9c1a-2f7b8e4d6a10"


def _claim_once(args) -> str:
    """One export's claim in its own process (test of the exclusive record)."""
    folder, data, now = args
    try:
        found = release.find("sub-a", REQUEST, Path(data), Path(folder), now)
        release.claim(found, Path(data), now)
    except release.Ignored as exc:
        return exc.reason
    return "claimed"


class Release(unittest.TestCase):
    NOW = _dt.datetime(2026, 12, 10, 12, 0, tzinfo=_dt.UTC)

    def raw(self, sub="sub-a", **changes) -> bytes:
        data = {"format": release.FORMAT, "subject_sha256": release.subject_hash(sub),
                "request_id": REQUEST, "document_ids": [3, 1, 3],
                "reviewed_by": "Rita Review", "reviewed_at": "2026-12-10T09:00:00+01:00",
                "expires_at": "2026-12-11T09:00:00+01:00"}
        data.update(changes)
        return json.dumps(data).encode()

    def test_a_valid_release(self) -> None:
        found = release.parse(self.raw(), "sub-a", REQUEST, self.NOW)
        self.assertEqual((found.document_ids, found.reviewed_by), ((1, 3), "Rita Review"))
        # The core's id with or without hyphens (log.correlation_id() keeps either form).
        release.parse(self.raw(), "sub-a", REQUEST.replace("-", ""), self.NOW)

    def test_ignored_with_a_reason(self) -> None:
        cases = {
            "other_subject": (self.raw(sub="sub-b"), REQUEST),
            "other_request": (self.raw(), "1b9e2c55-6a8f-4d3e-9c1a-2f7b8e4d6a10"),
            "expired": (self.raw(expires_at="2026-12-10T12:00:00+00:00"), REQUEST),
            "malformed": (self.raw(document_ids=[]), REQUEST),
        }
        for reason, (raw, request) in cases.items():
            with self.subTest(reason=reason), self.assertRaises(release.Ignored) as caught:
                release.parse(raw, "sub-a", request, self.NOW)
            self.assertEqual(caught.exception.reason, reason)
        with self.assertRaises(release.Ignored) as caught:
            release.parse(self.raw(), "sub-a", None, self.NOW)
        self.assertEqual(caught.exception.reason, "other_request")
        for bad in ({"expires_at": "2026-12-17T09:00:01+01:00"},  # longer than 7 days
                    {"reviewed_at": "2026-12-10T09:00:00"},  # no time zone
                    {"reviewed_by": " "}, {"extra": 1}, {"document_ids": [True]},
                    {"request_id": "not-a-request"}):
            with self.subTest(bad=bad), self.assertRaises(release.Ignored):
                release.parse(self.raw(**bad), "sub-a", REQUEST, self.NOW)
        with self.assertRaises(release.Ignored):
            release.parse(b"not json", "sub-a", REQUEST, self.NOW)

    def folders(self, folder: str) -> tuple[Path, Path]:
        releases, data = Path(folder, "r"), Path(folder, "d")
        releases.mkdir()
        return releases, data

    def test_never_through_a_symbolic_link(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            releases, data = self.folders(folder)
            target = Path(folder, "elsewhere.json")
            target.write_bytes(self.raw())
            (releases / f"{release.subject_hash('sub-a')}.json").symlink_to(target)
            with self.assertRaises(release.Ignored) as caught:
                release.find("sub-a", REQUEST, data, releases, self.NOW)
            self.assertEqual(caught.exception.reason, "symlink")

    def test_claimed_once_given_back_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            releases, data = self.folders(folder)
            self.assertIsNone(release.find("sub-a", REQUEST, data, releases, self.NOW))
            (releases / f"{release.subject_hash('sub-a')}.json").write_bytes(self.raw())
            found = release.find("sub-a", REQUEST, data, releases, self.NOW)
            claimed = release.claim(found, data, self.NOW)
            with self.assertRaises(release.Ignored) as caught:
                release.claim(found, data, self.NOW)
            self.assertEqual(caught.exception.reason, "used")
            release.unclaim(claimed)  # the export failed before its answer
            claimed = release.claim(found, data, self.NOW)
            release.mark_used(found, claimed, [1], self.NOW)
            with self.assertRaises(release.Ignored) as caught:
                release.find("sub-a", REQUEST, data, releases, self.NOW)
            self.assertEqual(caught.exception.reason, "used")
            record = json.loads(claimed.read_text())
            self.assertEqual((record["state"], record["document_ids"], record["reviewed_by"],
                              record["request_id"]), ("used", [1], "Rita Review", REQUEST))
            self.assertEqual(claimed.stat().st_mode & 0o777, 0o600)

    def test_two_exports_at_once_one_claim(self) -> None:
        import multiprocessing

        with tempfile.TemporaryDirectory() as folder:
            releases, data = self.folders(folder)
            (releases / f"{release.subject_hash('sub-a')}.json").write_bytes(self.raw())
            context = multiprocessing.get_context("spawn")
            with context.Pool(8) as pool:
                results = pool.map(_claim_once, [(str(releases), str(data), self.NOW)] * 8)
            self.assertEqual(results.count("claimed"), 1, results)
            self.assertEqual(set(results) - {"claimed"}, {"used"})


if __name__ == "__main__":
    unittest.main()
