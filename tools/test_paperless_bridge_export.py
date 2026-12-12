"""Unit tests of the scheduled export and sanity check (paperless/bridge, export.py);
run with `python -m unittest discover -s tools`.

Paperless' exporter and sanity checker are replaced by stand-ins; the live run against
Paperless-ngx is described in the README (section Scheduled export).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
sys.path.insert(0, str(ADDON / "bridge"))

from papaia_bridge import export, jobs, state


class Clock:
    def __init__(self, now: float = 1_800_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def fake_exporter(files: dict[str, bytes]):
    """Writes `files` into the target and removes what is not listed (as --delete)."""
    def run(target: Path, passphrase: str | None) -> None:
        for path in list(target.rglob("*")):
            if path.is_file() and path.relative_to(target).as_posix() not in files:
                path.unlink()
        for name, data in files.items():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_bytes(data)
        run.passphrase = passphrase
    return run


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.export_dir = self.tmp / "export"
        self.media = self.tmp / "media"
        self.data = self.tmp / "data"
        for folder in (self.export_dir, self.media / "documents" / "originals", self.data):
            folder.mkdir(parents=True)
        (self.media / "documents" / "originals" / "0000001.pdf").write_bytes(b"x" * 1000)
        self.environ = dict(os.environ)
        self.addCleanup(self._restore_env)

    def _restore_env(self) -> None:
        os.environ.clear()
        os.environ.update(self.environ)

    def export(self, exporter, **kwargs) -> dict:
        kwargs.setdefault("free_bytes", lambda _p: 10 * 2**30)
        return export.run_export(export_dir=self.export_dir, media_dir=self.media,
                                 exporter=exporter, version="3.5.1", **kwargs)


class Export(Base):
    def test_writes_the_export_its_checksums_and_version(self) -> None:
        files = {"manifest.json": b"[]", "originals/0000001.pdf": b"x" * 1000}
        numbers = self.export(fake_exporter(files), clock=Clock())
        self.assertEqual(numbers["files"], 2)
        info = json.loads((self.export_dir / export.INFO_NAME).read_text())
        self.assertEqual(info["format"], export.INFO_FORMAT)
        self.assertEqual(info["paperless_version"], "3.5.1")
        self.assertIs(info["ok"], True)
        self.assertEqual(info["state"], "done")
        sums = (self.export_dir / export.SUMS_NAME).read_text().splitlines()
        expected = hashlib.sha256(b"[]").hexdigest() + "  paperless-export/manifest.json"
        self.assertIn(expected, sums)

    def test_the_checksums_pass_sha256sum(self) -> None:
        tool = shutil.which("sha256sum") or shutil.which("shasum")
        if tool is None:
            self.skipTest("no sha256sum")
        self.export(fake_exporter({"manifest.json": b"[]", "a/b.pdf": b"pdf"}))
        command = [tool, "-c", export.SUMS_NAME] if tool.endswith("sha256sum") \
            else [tool, "-a", "256", "-c", export.SUMS_NAME]
        result = subprocess.run(command, cwd=self.export_dir, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_second_run_mirrors_instead_of_adding_a_copy(self) -> None:
        self.export(fake_exporter({"manifest.json": b"[]", "old.pdf": b"o"}))
        self.export(fake_exporter({"manifest.json": b"[1]"}))
        self.assertEqual(sorted(p.name for p in self.export_dir.iterdir()),
                         sorted([export.TARGET_NAME, export.SUMS_NAME, export.INFO_NAME]))
        self.assertFalse((self.export_dir / export.TARGET_NAME / "old.pdf").exists())
        self.assertNotIn("old.pdf", (self.export_dir / export.SUMS_NAME).read_text())

    def test_too_little_space_skips_the_run_and_writes_nothing(self) -> None:
        with self.assertRaises(export.JobError) as caught:
            self.export(fake_exporter({"manifest.json": b"[]"}), free_bytes=lambda _p: 1024)
        self.assertEqual(caught.exception.reason, "insufficient_space")
        self.assertEqual(list(self.export_dir.iterdir()), [])

    def test_a_failed_export_is_marked_and_not_counted_as_the_last(self) -> None:
        self.export(fake_exporter({"manifest.json": b"[]"}), clock=Clock(1_800_000_000))
        self.assertEqual(export.last_export(self.export_dir), 1_800_000_000)

        def broken(_target, _passphrase):
            raise OSError("disk")

        with self.assertRaises(export.JobError) as caught:
            self.export(broken)
        self.assertEqual(caught.exception.reason, "export_failed")
        info = export.read_info(self.export_dir)
        self.assertEqual((info["ok"], info["state"]), (False, "failed"))
        self.assertIsNone(export.last_export(self.export_dir))

    def test_a_failing_checksum_walk_never_leaves_running_behind(self) -> None:
        from unittest import mock

        with mock.patch.object(export, "checksums", side_effect=PermissionError("x")), \
                self.assertRaises(export.JobError) as caught:
            self.export(fake_exporter({"manifest.json": b"[]"}))
        self.assertEqual(caught.exception.reason, "checksums_failed")
        info = export.read_info(self.export_dir)
        self.assertEqual((info["ok"], info["state"]), (False, "failed"))

    def test_the_passphrase_is_used_unless_it_is_the_placeholder(self) -> None:
        run = fake_exporter({"manifest.json": b"[]"})
        os.environ[export.PASSPHRASE_ENV] = "GENERATE_EXPORT_PASSPHRASE"
        self.assertIs(self.export(run)["encrypted"], False)
        self.assertIsNone(run.passphrase)
        os.environ[export.PASSPHRASE_ENV] = "a1b2c3"
        self.assertIs(self.export(run)["encrypted"], True)
        self.assertEqual(run.passphrase, "a1b2c3")
        self.assertNotIn("a1b2c3", (self.export_dir / export.INFO_NAME).read_text())

    def test_no_export_directory(self) -> None:
        shutil.rmtree(self.export_dir)
        with self.assertRaises(export.JobError) as caught:
            self.export(fake_exporter({}))
        self.assertEqual(caught.exception.reason, "no_export_dir")


class Intervals(unittest.TestCase):
    def test_values(self) -> None:
        self.assertEqual(export.interval_hours("X", 0, {}), 0)
        self.assertEqual(export.interval_hours("X", 168, {"X": ""}), 168)
        self.assertEqual(export.interval_hours("X", 0, {"X": "24"}), 24)
        for bad in ("-1", "1.5", "daily", str(export.MAX_HOURS + 1)):
            with self.subTest(bad=bad), self.assertRaises(export.JobError):
                export.interval_hours("X", 0, {"X": bad})

    def test_every(self) -> None:
        due = export.every(24)
        self.assertTrue(due(None, 0))
        self.assertFalse(due(0, 23 * 3600))
        self.assertTrue(due(0, 24 * 3600))
        self.assertFalse(export.every(0)(None, 0))


class Messages:
    """Stands in for Paperless' SanityCheckMessages (3.5.1): counts and, per document,
    its messages with their level."""

    def __init__(self, errors: int = 0, warnings: int = 0) -> None:
        self.document_count = 5
        self.document_error_count = errors
        self.document_warning_count = warnings
        self.global_warning_count = 0
        self.has_error = bool(errors)
        self.has_warning = bool(warnings)
        self.messages = {
            doc: [{"level": 40, "message": "Checksum mismatch. Stored: a, actual: b."}]
            for doc in range(1, errors + 1)}
        if errors:
            self.messages[1].append({"level": 40, "message":
                                     "Thumbnail of document does not exist."})
            self.messages[None] = [{"level": 30, "message":
                                    "Orphaned file in media dir: /x/secret-name.pdf"}]
            self.messages[9] = [{"level": 20, "message": "Document contains no OCR data"}]

    def iter_messages(self):
        return iter(self.messages.items())


class Sanity(Base):
    def test_a_clean_archive(self) -> None:
        numbers = export.run_sanity(data_dir=self.data, checker=Messages, clock=Clock())
        self.assertFalse(numbers["has_error"])
        self.assertFalse(export.last_sanity(self.data)["has_error"])

    def test_errors_fail_the_task_and_are_kept_as_counts_only(self) -> None:
        messages = Messages(errors=2)
        with self.assertRaises(export.JobError) as caught:
            export.run_sanity(data_dir=self.data, checker=lambda: messages)
        self.assertEqual(caught.exception.reason, "sanity_errors")
        kept = export.last_sanity(self.data)
        self.assertEqual(kept["documents_with_errors"], 2)
        self.assertEqual(set(kept), {"documents", "documents_with_errors",
                                     "documents_with_warnings", "global_warnings",
                                     "has_error", "has_warning", "at", "problems"})
        self.assertEqual(caught.exception.numbers["documents_with_errors"], 2)

    def test_problems_are_ids_and_codes_never_texts(self) -> None:
        with contextlib.suppress(export.JobError):
            export.run_sanity(data_dir=self.data, checker=lambda: Messages(errors=2))
        problems = export.last_sanity(self.data)["problems"]
        self.assertEqual(problems, [
            {"document": 1, "problems": ["original_changed", "thumbnail_missing"]},
            {"document": 2, "problems": ["original_changed"]},
            {"document": None, "problems": ["orphaned_file"]},
        ])
        self.assertNotIn("secret-name", json.dumps(export.last_sanity(self.data)))

    def test_every_message_of_paperless_has_a_code(self) -> None:
        for text, code in [
            ("Original of document does not exist.", "original_missing"),
            ("Cannot read original file of document: [Errno 13]", "original_unreadable"),
            ("Checksum mismatch. Stored: a, actual: b.", "original_changed"),
            ("Archived version of document does not exist.", "archive_missing"),
            ("Checksum mismatch of archived document. Stored: a, actual: b.",
             "archive_changed"),
            ("Document has an archive file, but its checksum is missing.",
             "archive_inconsistent"),
            ("Something new", "other"),
        ]:
            self.assertEqual(export.problem_code(text), code)


class Scheduling(Base):
    def setUp(self) -> None:
        super().setUp()
        self.patch("EXPORT_DIR", self.export_dir)
        self.patch("MEDIA_DIR", self.media)
        self.patch("DATA_DIR", self.data)
        self.old_state = state.STATE_FILE
        state.STATE_FILE = self.tmp / "state.json"
        self.addCleanup(setattr, state, "STATE_FILE", self.old_state)

    def patch(self, name: str, value) -> None:
        old = getattr(export, name)
        setattr(export, name, value)
        self.addCleanup(setattr, export, name, old)

    def names(self) -> list[str]:
        return [t.name for t in jobs.tasks()]

    def test_export_and_sanity_off_by_default(self) -> None:
        # An upgrade changes nothing that runs: both are opt-in.
        os.environ.pop(export.EXPORT_ENV, None)
        os.environ.pop(export.SANITY_ENV, None)
        self.assertEqual(self.names(), ["groups", "retention-field"])
        os.environ[export.SANITY_ENV] = "168"
        sanity = next(t for t in jobs.tasks() if t.name == "sanity")
        self.assertFalse(sanity.due(0, 167 * 3600))
        self.assertTrue(sanity.due(0, 168 * 3600))

    def test_a_restart_does_not_export_again_early(self) -> None:
        os.environ[export.EXPORT_ENV] = "24"
        self.export(fake_exporter({"manifest.json": b"[]"}), clock=Clock(1_800_000_000))
        task = next(t for t in jobs.tasks() if t.name == "export")
        self.assertFalse(task.wanted(1_800_000_000 + 3600))
        self.assertTrue(task.wanted(1_800_000_000 + 24 * 3600))

    def test_a_bad_interval_fails_only_its_task(self) -> None:
        os.environ[export.EXPORT_ENV] = "daily"
        task_list = jobs.tasks()
        self.assertEqual([t.name for t in task_list], ["groups", "retention-field", "export"])
        clock = Clock()
        bad = next(t for t in task_list if t.name == "export")
        with contextlib.redirect_stderr(io.StringIO()):
            current = jobs.loop([bad], clock=clock, sleep=clock.sleep, rounds=1)
        self.assertEqual(current["tasks"]["export"]["reason"], "bad_interval")

    def test_errors_found_before_a_restart_stay_reported_and_are_checked_again(self) -> None:
        os.environ[export.SANITY_ENV] = "168"
        with contextlib.suppress(export.JobError):
            export.run_sanity(data_dir=self.data, checker=lambda: Messages(errors=1))
        current: dict = {}
        task = next(t for t in jobs.tasks(current) if t.name == "sanity")
        self.assertEqual(current["tasks"]["sanity"]["reason"], "sanity_errors")
        self.assertIsNone(task.last_success)
        # Reported, never unhealthy: old archive errors are not a fault of the jobs.
        current["heartbeat"] = 1000
        self.assertEqual(state.problems(current, now=1000), [])
        self.assertEqual(state.reported(current), ["sanity: sanity_errors"])

    def test_a_failed_export_still_turns_the_jobs_unhealthy(self) -> None:
        current = {"heartbeat": 1000}
        state.record(current, "export", False, reason="insufficient_space")
        self.assertEqual(state.problems(current, now=1000), ["export: insufficient_space"])


class Service(unittest.TestCase):
    def setUp(self) -> None:
        compose = yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))
        self.jobs = compose["services"]["paperless-bridge-jobs"]

    def test_media_and_export_are_mounted(self) -> None:
        # Media stays writable: Paperless' exporter takes media/media.lock.
        mounts = [m for m in self.jobs["volumes"] if isinstance(m, str)]
        media = [m for m in mounts if ":/usr/src/paperless/media" in m]
        self.assertEqual(media, ["${MEDIA_DIRECTORY:-./data/media}:/usr/src/paperless/media"])
        exports = [m for m in mounts if m.endswith(":/usr/src/paperless/export")]
        self.assertEqual(exports, ["${EXPORT_DIRECTORY:-./data/export}:/usr/src/paperless/export"])


if __name__ == "__main__":
    unittest.main()
