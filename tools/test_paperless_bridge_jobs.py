"""Unit tests of the bridge's jobs (paperless/bridge); run with
`python -m unittest discover -s tools`.

The parts that need Paperless' Django run in the live test
(`tools/test_paperless_bridge_live.py`); here the pure parts: the group list, the task
loop and the state the health check reads.
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
sys.path.insert(0, str(ADDON / "bridge"))

from papaia_bridge import groups, jobs, state


class GroupList(unittest.TestCase):
    def test_empty_values_name_no_group(self) -> None:
        for value in (None, "", "   "):
            self.assertEqual(groups.parse(value), [])

    def test_names_are_trimmed_and_repeats_dropped(self) -> None:
        self.assertEqual(groups.parse(" admin, accounting ,admin,Team A"),
                         ["admin", "accounting", "Team A"])

    def test_a_bad_item_refuses_the_whole_list(self) -> None:
        for value in ("admin,,accounting", "admin;drop", "-lead", "a" * 151, "admin,\x00"):
            with self.subTest(value=value), self.assertRaises(groups.GroupListError):
                groups.parse(value)

    def test_the_message_names_the_position_not_the_value(self) -> None:
        with self.assertRaises(groups.GroupListError) as caught:
            groups.parse("admin,bad;name")
        self.assertIn("item 2", str(caught.exception))
        self.assertNotIn("bad;name", str(caught.exception))

    def test_at_most_a_hundred_groups(self) -> None:
        groups.parse(",".join(f"g{i}" for i in range(100)))
        with self.assertRaises(groups.GroupListError):
            groups.parse(",".join(f"g{i}" for i in range(101)))

    def test_the_manifest_pattern_accepts_what_the_parser_accepts(self) -> None:
        import re

        manifest = yaml.safe_load((ADDON / "papaia-app.yaml").read_text(encoding="utf-8"))
        pattern = re.compile(manifest["env_prompts"][groups.ENV]["pattern"])
        for value in ("", "admin", "admin,accounting", "admin, Team A"):
            self.assertTrue(pattern.fullmatch(value), value)
        for value in ("admin,,x", "admin;x", ",admin"):
            self.assertFalse(pattern.fullmatch(value), value)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class TaskLoop(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        self.old = state.STATE_FILE
        state.STATE_FILE = self.tmp / "state.json"
        self.addCleanup(setattr, state, "STATE_FILE", self.old)

    def test_a_start_task_runs_once_when_it_succeeds(self) -> None:
        calls = []
        task = jobs.Task("groups", lambda: calls.append(1) or {"created": 1})
        clock = Clock()
        current = jobs.loop([task], clock=clock, sleep=clock.sleep, rounds=20)
        self.assertEqual(len(calls), 1)
        self.assertEqual(current["tasks"]["groups"]["created"], 1)
        self.assertEqual(state.problems(current, now=clock.now), [])

    def test_a_failed_start_task_is_retried_later_and_marks_the_jobs_unhealthy(self) -> None:
        outcomes = [ValueError("PAPERLESS_BOOTSTRAP_GROUPS: item 1 is empty"), None]

        def run() -> dict:
            outcome = outcomes.pop(0)
            if outcome:
                raise outcome
            return {"created": 0}

        task = jobs.Task("groups", run)
        clock = Clock()
        with contextlib.redirect_stderr(io.StringIO()):
            current = jobs.loop([task], clock=clock, sleep=clock.sleep, rounds=1)
        self.assertFalse(current["tasks"]["groups"]["ok"])
        self.assertTrue(state.problems(current, now=clock.now))
        # Not before RETRY_SECONDS.
        jobs.loop([task], clock=clock, sleep=clock.sleep, rounds=2, current=current)
        self.assertEqual(len(outcomes), 1)
        clock.now += jobs.RETRY_SECONDS
        jobs.loop([task], clock=clock, sleep=clock.sleep, rounds=1, current=current)
        self.assertTrue(current["tasks"]["groups"]["ok"])
        self.assertEqual(state.problems(current, now=clock.now), [])

    def test_a_periodic_task_runs_when_due(self) -> None:
        calls = []
        task = jobs.Task("tick", lambda: calls.append(1) or {},
                         due=lambda last, now: last is None or now - last >= 3600)
        clock = Clock()
        jobs.loop([task], clock=clock, sleep=clock.sleep, rounds=200)  # 100 minutes
        self.assertEqual(len(calls), 2)

    def test_the_state_file_is_written_whole(self) -> None:
        clock = Clock()
        jobs.loop([], clock=clock, sleep=clock.sleep, rounds=1)
        self.assertEqual(state.load()["heartbeat"], int(clock.now))
        self.assertFalse((self.tmp / "state.json.new").exists())

    def test_an_old_heartbeat_is_unhealthy(self) -> None:
        self.assertEqual(state.problems({}), ["no heartbeat yet"])
        self.assertTrue(state.problems({"heartbeat": 0}, now=state.STALE_SECONDS + 1))

    def test_a_long_task_keeps_the_jobs_healthy_up_to_a_limit(self) -> None:
        running = {"heartbeat": 0, "running": {"task": "export", "since": 0}}
        self.assertEqual(state.problems(running, now=3 * 3600), [])
        self.assertTrue(state.problems(running, now=state.LONGEST_RUN_SECONDS + 1))

    def test_a_finished_task_leaves_no_running_mark(self) -> None:
        clock = Clock()
        current = jobs.loop([jobs.Task("groups", dict)], clock=clock, sleep=clock.sleep, rounds=1)
        self.assertNotIn("running", current)

    def test_the_tasks_of_this_release(self) -> None:
        self.assertEqual([t.name for t in jobs.tasks()][:1], ["groups"])


class Service(unittest.TestCase):
    def setUp(self) -> None:
        compose = yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))
        self.services = compose["services"]
        self.jobs = self.services["paperless-bridge-jobs"]

    def test_runs_in_the_paperless_image_with_its_settings(self) -> None:
        self.assertEqual(self.jobs["image"], self.services["paperless"]["image"])
        environment = self.jobs["environment"]
        web = self.services["paperless"]["environment"]
        for key in ("PAPERLESS_SECRET_KEY", "PAPERLESS_REDIS", "PAPERLESS_DBENGINE",
                    "PAPERLESS_DBHOST", "PAPERLESS_URL", "PAPERLESS_TIME_ZONE", "PAPERLESS_APPS"):
            self.assertEqual(environment[key], web[key], key)
        self.assertEqual(environment["PYTHONPATH"], "/opt/papaia-bridge")

    def test_the_bridge_services_get_named_settings_only(self) -> None:
        """No env_file: never the administrator's password or a client secret; the
        database settings the way the database service is set up."""
        common = {"PAPERLESS_SECRET_KEY", "PAPERLESS_REDIS", "PAPERLESS_DBENGINE",
                  "PAPERLESS_DBHOST", "PAPERLESS_DBNAME", "PAPERLESS_DBUSER",
                  "PAPERLESS_DBPASS", "PAPERLESS_URL", "PAPERLESS_TIME_ZONE",
                  "PAPERLESS_APPS", "PAPERLESS_OCR_LANGUAGE", "PAPERLESS_RETENTION_FIELD",
                  "PAPERLESS_RETENTION_TABLE", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "HOME"}
        own = {
            "paperless-bridge-jobs": {"PAPERLESS_BOOTSTRAP_GROUPS",
                                      "PAPERLESS_EXPORT_INTERVAL_HOURS",
                                      "PAPERLESS_EXPORT_PASSPHRASE",
                                      "PAPERLESS_SANITY_INTERVAL_HOURS"},
            "paperless-bridge-actions": {"PAPERLESS_EVENTS_TOKEN"},
            "paperless-bridge-lifecycle": {"USERMAP_UID", "USERMAP_GID",
                                           "PAPERLESS_ADMIN_USER",
                                           "PAPERLESS_PERSON_EXPORT_MATCH_NAMES",
                                           "PAPERLESS_PERSON_EXPORT_INCLUDE_CONTENT",
                                           "PAPERLESS_POST_RESTORE_SANITY"},
        }
        db = self.services["paperless-db"]["environment"]
        for name, extra in own.items():
            with self.subTest(service=name):
                service = self.services[name]
                self.assertNotIn("env_file", service)
                self.assertEqual(set(service["environment"]), common | extra)
                env = service["environment"]
                self.assertEqual(env["PAPERLESS_DBNAME"], db["POSTGRES_DB"])
                self.assertEqual(env["PAPERLESS_DBUSER"], db["POSTGRES_USER"])
                text = yaml.safe_dump(service)
                for secret in ("ADMIN_PASSWORD", "CLIENT_SECRET", "EVENTS_SECRET"):
                    self.assertNotIn(secret, text)

    def test_least_privilege(self) -> None:
        self.assertIs(self.jobs["read_only"], True)
        self.assertEqual(self.jobs["cap_drop"], ["ALL"])
        self.assertNotIn("cap_add", self.jobs)
        self.assertIn("no-new-privileges:true", self.jobs["security_opt"])
        self.assertEqual(self.jobs["user"], "${USERMAP_UID:-1000}:${USERMAP_GID:-1000}")
        self.assertNotIn("ports", self.jobs)

    def test_the_bridge_code_is_mounted_read_only(self) -> None:
        mounts = [m for m in self.jobs["volumes"] if isinstance(m, dict)]
        bridge = [m for m in mounts if m["target"] == "/opt/papaia-bridge"]
        self.assertEqual(len(bridge), 1)
        self.assertEqual(bridge[0]["source"], "./bridge")
        self.assertIs(bridge[0]["read_only"], True)

    def test_starts_after_paperless_has_migrated(self) -> None:
        self.assertEqual(self.jobs["depends_on"]["paperless"]["condition"], "service_healthy")


if __name__ == "__main__":
    unittest.main()
