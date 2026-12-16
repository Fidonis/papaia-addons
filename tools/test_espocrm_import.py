"""Unit tests of espocrm/operator/import_instance.py: the checks before anything is changed.

No Docker: the source checks run on a folder written per test, and the target checks
run against a stub `docker` on PATH that answers `ps` and `volume ls` and logs every
call, so a refusal can be shown to come before any write. The whole import runs in
tools/test_espocrm_import_live.py.
"""

from __future__ import annotations

import contextlib
import gzip
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "espocrm" / "operator"))

import import_instance as imp

TARGET = (10, 0, 13)
STUB = """#!/bin/sh
echo "$*" >> "$STUB_LOG"
case "$1 $2" in
  "ps --filter") printf '%s' "$STUB_PS" ;;
  "volume ls") printf '%s' "$STUB_VOLUMES" ;;
esac
exit 0
"""


def write_source(root: Path, version: str = "9.3.6", dump: bytes = b"CREATE TABLE `account` (id int);\n",
                 keys: tuple[str, ...] = ("cryptKey", "hashSecretKey"), gz: bool = False) -> Path:
    (root / "data").mkdir(parents=True)
    (root / "custom" / "Espo" / "Custom" / "Resources" / "metadata" / "scopes").mkdir(parents=True)
    (root / "data" / "config.php").write_text("<?php return ['siteUrl' => 'https://crm.old'];\n")
    (root / "data" / "state.php").write_text(f"<?php return [\n  'version' => '{version}',\n];\n")
    body = "".join(f"  '{k}' => 'v',\n" for k in keys)
    (root / "data" / "config-internal.php").write_text(f"<?php return [\n{body}];\n")
    if gz:
        (root / "espocrm.sql.gz").write_bytes(gzip.compress(dump))
    else:
        (root / "espocrm.sql").write_bytes(dump)
    scopes = root / "custom" / "Espo" / "Custom" / "Resources" / "metadata" / "scopes"
    (scopes / "CPlattformEreignis.json").write_text(json.dumps({"entity": True, "isCustom": True}))
    (scopes / "Account.json").write_text(json.dumps({"tab": True}))
    return root


class SourceChecks(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "src"

    def test_a_9_3_6_source_passes_with_its_custom_entities(self) -> None:
        source = imp.check_source(write_source(self.root), TARGET)
        self.assertEqual(source.version, (9, 3, 6))
        self.assertEqual(source.custom_entities, ["CPlattformEreignis"])
        self.assertFalse(source.client_custom)

    def test_a_gzipped_dump_is_read(self) -> None:
        source = imp.check_source(write_source(self.root, gz=True), TARGET)
        self.assertEqual(source.dump.name, "espocrm.sql.gz")

    def test_versions_outside_the_window_are_refused(self) -> None:
        for version, word in (("8.4.2", "upgrade it to 9.x"), ("10.1.0", "newer")):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as tmp:
                root = write_source(Path(tmp) / "s", version=version)
                with self.assertRaisesRegex(imp.ImportError_, word):
                    imp.check_source(root, TARGET)

    def test_the_version_of_an_older_config_php_is_read(self) -> None:
        root = write_source(self.root)
        (root / "data" / "state.php").unlink()
        (root / "data" / "config.php").write_text("<?php return ['version' => '9.1.0'];\n")
        self.assertEqual(imp.check_source(root, TARGET).version, (9, 1, 0))

    def test_a_missing_key_is_refused(self) -> None:
        root = write_source(self.root, keys=("hashSecretKey",))
        with self.assertRaisesRegex(imp.ImportError_, "cryptKey"):
            imp.check_source(root, TARGET)

    def test_a_container_installation_without_hash_key_passes(self) -> None:
        # EspoCRM's container installs without hashSecretKey since 10.0.
        self.assertTrue(imp.check_source(write_source(self.root / "a"), TARGET).has_hash_key)
        root = write_source(self.root / "b", version="10.0.11", keys=("cryptKey",))
        self.assertFalse(imp.check_source(root, TARGET).has_hash_key)

    def test_a_dump_that_switches_databases_is_refused(self) -> None:
        for line in (b"CREATE DATABASE `espocrm`;\n", b"USE `espocrm`;\n"):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as tmp:
                root = write_source(Path(tmp) / "s", dump=b"-- dump\n" + line)
                with self.assertRaisesRegex(imp.ImportError_, "without --databases"):
                    imp.check_source(root, TARGET)

    def test_missing_parts_are_named(self) -> None:
        root = write_source(self.root)
        (root / "data" / "config-internal.php").unlink()
        with self.assertRaisesRegex(imp.ImportError_, "config-internal.php is missing"):
            imp.check_source(root, TARGET)


class Helpers(unittest.TestCase):
    def test_image_version_from_the_tag(self) -> None:
        self.assertEqual(imp.image_version(imp.compose_default("ESPOCRM_IMAGE")), TARGET)
        self.assertEqual(imp.image_version("papaia-espocrm:10.0.13-dev"), TARGET)

    def test_webhook_targets_are_shown_without_path(self) -> None:
        self.assertEqual(imp.origin("https://hooks.example:9102/lead?token=x"), "https://hooks.example:9102")

    def test_webhook_targets_are_shown_without_user_info(self) -> None:
        for url, want in (("https://user:pw-secret@hooks.example:9102/x?t=1", "https://hooks.example:9102"),
                          ("http://pw-secret@hooks.example/lead", "http://hooks.example"),
                          ("HTTPS://hooks.example", "https://hooks.example"),
                          ("https://u:pw-secret@[2001:db8::1]:8443/x", "https://[2001:db8::1]:8443")):
            with self.subTest(url=url):
                shown = imp.origin(url)
                self.assertEqual(shown, want)
                self.assertNotIn("pw-secret", shown)
                self.assertNotIn("@", shown)

    def test_unusable_webhook_targets_are_shown_as_unknown(self) -> None:
        for url in ("ftp://hooks.example/x", "https://hooks.example:99999/x", "not a url", ""):
            with self.subTest(url=url):
                self.assertEqual(imp.origin(url), "?")


class ErrorOutput(unittest.TestCase):
    def test_mariadb_errors_keep_the_code_but_not_the_quoted_data(self) -> None:
        stderr = (b"ERROR 1064 (42000) at line 17: You have an error in your SQL syntax; check the manual"
                  b" near 'INSERT INTO `contact` VALUES (1,'secret-row-marker')' at line 1\n"
                  b"more secret-row-marker\n")
        self.assertEqual(imp.brief(stderr), "ERROR 1064 (42000) at line 17")
        self.assertEqual(imp.brief(b"ERROR 1062 (23000): Duplicate entry 'secret-row-marker' for key"),
                         "ERROR 1062 (23000)")

    def test_other_errors_keep_the_first_line_up_to_a_quote(self) -> None:
        self.assertEqual(imp.brief(b"docker: Error response from daemon: no such image\nsecond line\n"),
                         "docker: Error response from daemon: no such image")
        shown = imp.brief(b"Error: entity 'secret-row-marker' failed\n")
        self.assertEqual(shown, "Error: entity")
        self.assertEqual(imp.brief(b""), "")
        self.assertLessEqual(len(imp.brief(b"x" * 5000)), 200)

    def test_the_database_password_is_read_inside_the_container(self) -> None:
        self.assertNotIn("database.password", imp.REWRITE)
        self.assertNotIn("$MARIADB_PASSWORD", imp.REWRITE)
        self.assertIn("getenv($name)", imp.REWRITE_DATABASE)
        self.assertIn("'password' => 'MARIADB_PASSWORD'", imp.REWRITE_DATABASE)


class StrictModeWarning(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = imp.check_source(write_source(Path(tmp.name) / "src"), TARGET)
        self.target = imp.Target("espocrm", "papaia-espocrm:10.0.13-dev", "mariadb", "espocrm", "espocrm",
                                 "db-secret-value-123", "espocrm")
        patcher = mock.patch.object(imp, "sql", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def strict_lines(self, strict: bool | None) -> list[str]:
        with mock.patch.object(imp, "acl_strict_mode", return_value=strict):
            return [line for line in imp.checklist(self.target, self.source) if "aclStrictMode" in line]

    def test_strict_mode_off_is_a_warning_with_the_command_to_switch_it_on(self) -> None:
        [line] = self.strict_lines(False)
        self.assertIn("WARNING", line)
        self.assertIn("is OFF", line)
        self.assertIn("docker exec -u www-data espocrm-espocrm-1 bin/command config:set aclStrictMode true"
                      " --type=bool", line)

    def test_strict_mode_unreadable_is_a_warning_too(self) -> None:
        [line] = self.strict_lines(None)
        self.assertIn("WARNING", line)
        self.assertIn("could not be read", line)

    def test_strict_mode_on_is_no_warning(self) -> None:
        [line] = self.strict_lines(True)
        self.assertNotIn("WARNING", line)
        self.assertIn("is on", line)


class TargetChecks(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "docker"
        stub.write_text(STUB)
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
        self.log = self.dir / "docker.log"
        self.log.touch()
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "STUB_LOG": str(self.log),
               "STUB_PS": "", "STUB_VOLUMES": ""}
        self.env = env
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Windows does not run the shell stub: without this the import would reach the
        # real Docker and create the add-on's volumes there.
        if shutil.which("docker") != str(stub):
            self.skipTest("the stub docker is not the one found on PATH")
        self.source = write_source(self.dir / "src")
        self.envfile = self.dir / "addon.env"
        self.envfile.write_text("ESPOCRM_DB_PASSWORD=db-secret-value-123\n")

    def run_import(self, *extra: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = imp.main(["--source", str(self.source), "--env-file", str(self.envfile), *extra])
        self.assertNotIn("db-secret-value-123", out.getvalue() + self.log.read_text())
        return code, out.getvalue()

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def test_a_running_add_on_is_refused_before_any_write(self) -> None:
        os.environ["STUB_PS"] = "espocrm-espocrm-db-1\n"
        code, text = self.run_import()
        self.assertEqual(code, 2)
        self.assertIn("stop the add-on first", text)
        self.assertFalse([c for c in self.calls() if c.split()[:2] in (["volume", "create"], ["run", "-d"])])

    def test_an_import_that_stops_half_way_says_how_to_start_again(self) -> None:
        failure = imp.ImportError_("loading the dump failed")
        with mock.patch.object(imp, "start_db"), mock.patch.object(imp, "stop"), \
                mock.patch.object(imp, "sql", return_value=[["0"]]), \
                mock.patch.object(imp, "load_dump", side_effect=failure):
            code, text = self.run_import()
            self.assertEqual(code, 2)
            self.assertIn("loading the dump failed", text)
            self.assertIn("docker volume rm espocrm_espocrm-dbdata espocrm_espocrm-data", text)
            code, text = self.run_import("--dry-run")
            self.assertEqual(code, 2)
            self.assertNotIn("docker volume rm", text)

    def test_placeholder_database_password_is_refused(self) -> None:
        self.envfile.write_text("ESPOCRM_DB_PASSWORD=GENERATE_SECRET\n")
        code, text = self.run_import()
        self.assertEqual(code, 2)
        self.assertIn("ESPOCRM_DB_PASSWORD", text)
        self.assertEqual(self.calls(), [])

    def test_rewriting_the_database_puts_no_password_on_a_command_line(self) -> None:
        target = imp.plan_target(mock.Mock(image="papaia-espocrm:10.0.13-dev", project="espocrm",
                                           dry_run=False),
                                 {"ESPOCRM_DB_PASSWORD": "db-secret-value-123"})
        source = imp.check_source(self.source, TARGET)
        # The stub answers no key hash, so the step ends with its key check.
        with self.assertRaisesRegex(imp.ImportError_, "changed while rewriting"):
            imp.rewrite_database(target, source)
        calls = self.calls()
        self.assertTrue([c for c in calls if "MARIADB_PASSWORD" in c])
        self.assertNotIn("db-secret-value-123", self.log.read_text())

    def test_a_bad_project_name_is_refused(self) -> None:
        code, text = self.run_import("--project", "Bad Name")
        self.assertEqual(code, 2)
        self.assertIn("--project", text)


if __name__ == "__main__":
    unittest.main()
