"""Checks of the retention table and date of the paperless add-on (paperless/bridge:
retention.py, the job `retention`); run with `python -m unittest discover -s tools`.

Filling the field in a database runs in the live test of the E2E plan.
"""

from __future__ import annotations

import datetime as _dt
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
sys.path.insert(0, str(ADDON / "bridge"))

from papaia_bridge import jobs, retention


class Rules(unittest.TestCase):
    def test_empty_is_no_rule(self) -> None:
        for text in (None, "", " ; ;"):
            self.assertEqual(retention.parse_rules(text), {})

    def test_types_and_years(self) -> None:
        self.assertEqual(retention.parse_rules(" Rechnung = 10 ;Geschäftsbrief=6;"),
                         {"Rechnung": 10, "Geschäftsbrief": 6})

    def test_malformed_rules_name_the_position_not_the_value(self) -> None:
        for text in ("Rechnung", "Rechnung=", "Rechnung=0", "Rechnung=101", "=5",
                     "Rechnung=ten", "Rechnung=1;rechnung=2", "A\x01=3"):
            with self.assertRaises(retention.RulesError) as caught:
                retention.parse_rules(text)
            self.assertNotIn("Rechnung", str(caught.exception))

    def test_at_most_a_hundred_rules(self) -> None:
        with self.assertRaises(retention.RulesError):
            retention.parse_rules(";".join(f"T{i}=1" for i in range(101)))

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
    def names(self, env: dict) -> list[str]:
        with mock.patch.dict(os.environ, env, clear=False):
            return [task.name for task in jobs.tasks()]

    def test_no_rules_no_task(self) -> None:
        self.assertNotIn("retention", self.names({retention.RULES_ENV: ""}))

    def test_rules_make_a_daily_task(self) -> None:
        with mock.patch.dict(os.environ, {retention.RULES_ENV: "Rechnung=10"}):
            (task,) = [t for t in jobs.tasks() if t.name == "retention"]
        self.assertTrue(task.due(None, 0))
        self.assertFalse(task.due(0, 23 * 3600))
        self.assertTrue(task.due(0, 24 * 3600))

    def test_bad_rules_fail_their_own_task(self) -> None:
        with mock.patch.dict(os.environ, {retention.RULES_ENV: "Rechnung"}):
            (task,) = [t for t in jobs.tasks() if t.name == "retention"]
        with self.assertRaises(Exception) as caught:
            task.run()
        self.assertEqual(caught.exception.reason, "bad_retention_rules")


if __name__ == "__main__":
    unittest.main()
