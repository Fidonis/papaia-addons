"""Unit tests of the bridge's jobs (paperless/bridge); run with
`python -m unittest discover -s tools`.

The parts that need Paperless' Django run in the live test
(`tools/test_paperless_bridge_live.py`); here the pure parts: the group list, the task
loop and the state the health check reads.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
sys.path.insert(0, str(ADDON / "bridge"))

from papaia_bridge import groups, jobs, paperless, state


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


# Long-syntax sources without create_host_path, and who guarantees them.
GUARANTEED_BINDS = {
    # The installation key: written by the core's render for every add-on with
    # erasure writers (papaia lib/erasure_journal.py). A file: never created empty.
    "${PAPAIA_CONFIG_DIR}/security/erasure-hmac",
    # The gate's name list: papaia-ctl realm sync (lib/realm_sync.py); the gate
    # must not start without it.
    "${PAPAIA_CONFIG_DIR}/security/paperless-gate",
    # The proxy's caller key: papaia-ctl setup; the gate must not start without it.
    "${PAPAIA_CONFIG_DIR}/secrets/paperless-gate/proxy",
    # The MCP server's certificate of the platform PKI (manifest pki): issued by
    # the core before the add-on starts.
    "${PAPAIA_CONFIG_DIR}/pki/paperless/paperless-mcp",
    # The halt and the write lock of an upgrade: the folder is made by the core's
    # render (docs/halt.md), on setup, start and upgrade.
    "${PAPAIA_CONFIG_DIR}/state",
}


class BindMounts(unittest.TestCase):
    """No action may fail with "bind source path does not exist": every bind mount is
    created when missing, ships with the add-on, or is a path the core makes."""

    @staticmethod
    def shipped(source: str) -> bool:
        """A path of the add-on's directory (or the default of `${VAR:-./path}`)."""
        if source.startswith("${") and ":-" in source and source.endswith("}"):
            source = source[source.index(":-") + 2:-1]
        return source.startswith("./") and (ADDON / source).exists()

    def test_every_bind_source_exists_or_is_created(self) -> None:
        compose = yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))
        seen = set()
        for name, service in compose["services"].items():
            for mount in service.get("volumes") or []:
                if isinstance(mount, str):
                    # Short syntax: the engine creates a missing source directory.
                    continue
                if mount.get("type") != "bind":
                    continue
                source = mount["source"]
                created = (mount.get("bind") or {}).get("create_host_path") is True
                with self.subTest(service=name, source=source):
                    self.assertTrue(created or self.shipped(source)
                                    or source in GUARANTEED_BINDS,
                                    "a long-syntax bind mount needs create_host_path: true, "
                                    "a path shipped with the add-on, or a source the core "
                                    "guarantees (GUARANTEED_BINDS)")
                    if source in GUARANTEED_BINDS:
                        seen.add(source)
        self.assertEqual(seen, GUARANTEED_BINDS, "an entry of GUARANTEED_BINDS is no longer used")

    def test_the_release_folder_is_created_and_read_only(self) -> None:
        compose = yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))
        mounts = [m for m in compose["services"]["paperless-bridge-lifecycle"]["volumes"]
                  if isinstance(m, dict) and m.get("target") == "/etc/papaia/paperless-export-release"]
        self.assertEqual(len(mounts), 1)
        self.assertEqual((mounts[0]["read_only"], mounts[0]["bind"]["create_host_path"]),
                         (True, True))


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
                  "PAPERLESS_RETENTION_TABLE", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "HOME",
                  *paperless.OPTIONAL_SETTINGS}
        own = {
            "paperless-bridge-jobs": {"PAPERLESS_BOOTSTRAP_GROUPS",
                                      "PAPERLESS_EXPORT_INTERVAL_HOURS",
                                      "PAPERLESS_EXPORT_PASSPHRASE",
                                      "PAPERLESS_SANITY_INTERVAL_HOURS"},
            "paperless-bridge-actions": {"PAPERLESS_EVENTS_TOKEN"},
            "paperless-bridge-lifecycle": {"USERMAP_UID", "USERMAP_GID",
                                           "PAPERLESS_ADMIN_USER",
                                           "PAPERLESS_PERSON_EXPORT_MATCH_NAMES",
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

    # Paperless 3.5.1 settings that change what the bridge services do: the search index
    # (SEARCH_LANGUAGE, else derived from OCR_LANGUAGE), the classifier (OCR_LANGUAGE,
    # CLASSIFIER_MATCH_THRESHOLD), file names (FILENAME_FORMAT, ..._REMOVE_NONE), the
    # history (AUDIT_LOG_ENABLED: whether auditlog is installed), time zone, apps.
    INDEX_RELEVANT = ("PAPERLESS_OCR_LANGUAGE", "PAPERLESS_SEARCH_LANGUAGE",
                      "PAPERLESS_CLASSIFIER_MATCH_THRESHOLD", "PAPERLESS_FILENAME_FORMAT",
                      "PAPERLESS_FILENAME_FORMAT_REMOVE_NONE", "PAPERLESS_AUDIT_LOG_ENABLED",
                      "PAPERLESS_TIME_ZONE", "PAPERLESS_APPS")

    def test_the_helpers_index_relevant_settings_follow_the_web_service(self) -> None:
        """The web service reads them from the .env (or sets them); each helper gets the
        same value: from the same .env variable, or the web service's own value."""
        web = self.services["paperless"]["environment"]
        for name in ("paperless-bridge-jobs", "paperless-bridge-actions",
                     "paperless-bridge-lifecycle"):
            env = self.services[name]["environment"]
            for key in self.INDEX_RELEVANT:
                with self.subTest(service=name, key=key):
                    if key in web:
                        self.assertEqual(env[key], web[key])
                    else:
                        self.assertRegex(str(env[key]), r"^\$\{" + key + r":-[^}]*\}$")
        self.assertEqual(set(paperless.OPTIONAL_SETTINGS) - set(self.INDEX_RELEVANT), set())

    def test_empty_optional_settings_are_unset_before_paperless_reads_them(self) -> None:
        from unittest import mock

        env = {"PAPERLESS_SEARCH_LANGUAGE": "", "PAPERLESS_FILENAME_FORMAT": "{title}"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(paperless, "SRC_DIR", ADDON), \
                mock.patch.object(paperless, "_ready", False), \
                mock.patch.dict(sys.modules, {"django": mock.MagicMock()}), \
                mock.patch("pathlib.Path.is_file", return_value=True):
            paperless.setup()
            self.assertNotIn("PAPERLESS_SEARCH_LANGUAGE", os.environ)
            self.assertEqual(os.environ["PAPERLESS_FILENAME_FORMAT"], "{title}")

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
