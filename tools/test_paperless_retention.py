"""Checks of the retention table and date of the paperless add-on (paperless/bridge:
retention.py, the job `retention`); run with `python -m unittest discover -s tools`.

Creating the field and filling dates in Paperless' database runs in
tools/test_paperless_bridge_orm_live.py.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
sys.path.insert(0, str(ADDON / "bridge"))

from papaia_bridge import jobs, retention


class Table(unittest.TestCase):
    """The format of paperless-mcp-rbac's PAPERLESS_RETENTION_TABLE: one file for both."""

    def test_empty_tables(self) -> None:
        for text in ("", "# comments only\n", "document_types:\n", "document_types: {}\n"):
            self.assertEqual(retention.parse_table(text), {})

    def test_type_ids_and_years(self) -> None:
        self.assertEqual(retention.parse_table("document_types:\n  12: 10\n  '7': 6\n"),
                         {12: 10, 7: 6})

    def test_malformed_tables_are_refused(self) -> None:
        for text in ("document_types: [1, 2]\n", "other: {}\n", "document_types:\n  x: 3\n",
                     "document_types:\n  0: 3\n", "document_types:\n  4: 0\n",
                     "document_types:\n  4: 201\n", "document_types:\n  4: true\n",
                     "document_types:\n  4: 2.5\n", "document_types:\n  4: 3\n  4: 5\n",
                     "document_types:\n  4: 3\n  '4': 5\n", "[: not yaml"):
            with self.subTest(text=text), self.assertRaises(retention.TableError):
                retention.parse_table(text)

    def test_a_missing_file_is_an_empty_table_a_bad_one_names_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "retention.yaml")
            self.assertEqual(retention.load_table(path), {})
            path.write_text("document_types:\n  4: 300\n")
            with self.assertRaises(retention.TableError) as caught:
                retention.load_table(path)
            self.assertIn(str(path), str(caught.exception))

    def test_the_shipped_table_is_empty(self) -> None:
        self.assertEqual(retention.load_table(ADDON / "retention.yaml"), {})

    def test_the_table_is_mounted_read_only_where_both_read_it(self) -> None:
        services = yaml.safe_load((ADDON / "docker-compose.yml").read_text(
            encoding="utf-8"))["services"]
        for name in ("paperless", "paperless-bridge-jobs", "paperless-bridge-actions",
                     "paperless-bridge-lifecycle"):
            with self.subTest(service=name):
                mounts = {m["target"]: m for m in services[name]["volumes"]
                          if isinstance(m, dict)}
                table = mounts[retention.TABLE_PATH]
                self.assertEqual(table["source"],
                                 "${PAPERLESS_RETENTION_TABLE_FILE:-./retention.yaml}")
                self.assertIs(table["read_only"], True)
                self.assertEqual(services[name]["environment"][retention.TABLE_ENV],
                                 retention.TABLE_PATH)
        mcp = services["paperless-mcp"]
        self.assertEqual(mcp["environment"][retention.TABLE_ENV], retention.TABLE_PATH)
        self.assertEqual(mcp["environment"][retention.FIELD_ENV],
                         "${PAPERLESS_RETENTION_FIELD:-Retain until}")

    def test_filing_runs_the_post_consume_script(self) -> None:
        services = yaml.safe_load((ADDON / "docker-compose.yml").read_text(
            encoding="utf-8"))["services"]
        env = services["paperless"]["environment"]
        self.assertEqual(env["PAPERLESS_POST_CONSUME_SCRIPT"],
                         "${PAPERLESS_POST_CONSUME_SCRIPT:-/opt/papaia-bridge/post-consume}")
        script = ADDON / "bridge" / "post-consume"
        self.assertTrue(os.access(script, os.X_OK))
        self.assertIn("papaia_bridge.retention", script.read_text(encoding="utf-8"))

    def test_the_post_consume_script_does_nothing_without_a_listed_type(self) -> None:
        """No table, an empty one or comments only: exit 0 before Python is started (a
        `python3` on PATH that fails would show it)."""
        script = ADDON / "bridge" / "post-consume"
        with tempfile.TemporaryDirectory() as folder:
            trap = Path(folder, "bin")
            trap.mkdir()
            (trap / "python3").write_text("#!/bin/sh\necho started\nexit 7\n")
            (trap / "python3").chmod(0o755)
            table = Path(folder, "retention.yaml")
            env = {"PATH": f"{trap}:/usr/bin:/bin", "PAPERLESS_RETENTION_TABLE": str(table)}
            for text in (None, "", "# document_types:\n#   12: 10\n", "document_types:\n"):
                if text is not None:
                    table.write_text(text)
                run = subprocess.run(["sh", str(script)], env=env, capture_output=True,
                                     text=True, check=False)
                self.assertEqual((run.returncode, run.stdout), (0, ""), text)
            table.write_text("document_types:\n  12: 10  # booking records\n")
            run = subprocess.run(["sh", str(script)], env=env, capture_output=True,
                                 text=True, check=False)
            self.assertEqual((run.returncode, run.stdout.strip()), (7, "started"))

    def test_the_post_consume_script_never_fails_the_consumption(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "retention.yaml")
            path.write_text("document_types:\n  4: 300\n")
            with mock.patch.object(retention, "TABLE_PATH", str(path)), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(retention.post_consume_main({"DOCUMENT_ID": "5"}), 0)
            self.assertIn("retention_not_filed", err.getvalue())
            path.write_text("# empty\n")
            with mock.patch.object(retention, "TABLE_PATH", str(path)):
                self.assertEqual(retention.post_consume_main({}), 0)

    def test_until_is_the_end_of_the_year_plus_the_years(self) -> None:
        self.assertEqual(retention.until(_dt.date(2026, 3, 4), 10), _dt.date(2036, 12, 31))
        self.assertEqual(retention.until(_dt.date(2026, 12, 31), 6), _dt.date(2032, 12, 31))

    def test_only_dates_ahead_keep(self) -> None:
        today = _dt.date(2026, 12, 10)
        dates = {1: _dt.date(2026, 12, 10), 2: _dt.date(2026, 12, 11), 3: _dt.date(2020, 1, 1)}
        self.assertEqual(retention.future(dates, today), {2: _dt.date(2026, 12, 11)})

    def test_field_name(self) -> None:
        self.assertEqual(retention.field_name({}), "Retain until")
        self.assertEqual(retention.field_name({retention.FIELD_ENV: " Aufbewahren bis "}),
                         "Aufbewahren bis")


class Job(unittest.TestCase):
    def tasks(self, table: str | None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "retention.yaml")
            if table is not None:
                path.write_text(table)
            with mock.patch.object(retention, "TABLE_PATH", str(path)):
                return jobs.tasks(), path

    def test_the_field_is_a_start_task_even_without_a_table(self) -> None:
        found, _ = self.tasks(None)
        names = [task.name for task in found]
        self.assertIn("retention-field", names)
        self.assertNotIn("retention", names)

    def test_a_table_with_types_makes_a_daily_repair_pass(self) -> None:
        found, _ = self.tasks("document_types:\n  12: 10\n")
        (task,) = [t for t in found if t.name == "retention"]
        self.assertTrue(task.due(None, 0))
        self.assertFalse(task.due(0, 23 * 3600))
        self.assertTrue(task.due(0, 24 * 3600))

    def test_a_bad_table_fails_the_start_task_with_a_clear_reason(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "retention.yaml")
            path.write_text("document_types:\n  12: 0\n")
            with mock.patch.object(retention, "TABLE_PATH", str(path)):
                names = [t.name for t in jobs.tasks()]
                with self.assertRaises(retention.TableError) as caught:
                    retention.ensure_field_task({})
        self.assertNotIn("retention", names)
        self.assertEqual(caught.exception.reason, "bad_retention_table")
        self.assertIn("1 to 200", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
