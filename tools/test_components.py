"""Tests for tools/components.py; run with `python -m unittest discover -s tools`."""

from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import components

COMPOSE = """\
networks:
  app:
    name: ${PAPAIA_PROJECT:-papaia}-demo-net
services:
  app:
    image: ${DEMO_IMAGE:-docker.io/example/demo:1.2.3}
    environment:
      DEMO_URL: ${DEMO_URL:-http://demo}
      BIND: ${HOST_IP:-127.0.0.1}
  db:
    image: ${DEMO_DB_IMAGE:-docker.io/library/postgres:18}
"""

MANIFEST = """\
name: demo
version: 1.0.0
networks:
  app_network: "${PAPAIA_PROJECT:-papaia}-demo-net"
env_prompts:
  DEMO_URL:
    label: Demo URL
env_replace_secrets:
  DEMO_SECRET:
    hint: Copy it from the Keycloak Admin UI
integration:
  keycloak:
    clients:
      - integration/client.json
    client_mappers:
      librechat:
        - integration/mapper.json
  librechat: integration/librechat.yaml
components:
  - id: demo
    name: Demo
    role: primary
    kind: upstream
    image_var: DEMO_IMAGE
    version: "1.2.3"
    source: https://example.com/demo
  - id: postgres
    name: PostgreSQL
    role: sidecar
    kind: upstream
    image_var: DEMO_DB_IMAGE
    version: "18"
    source: https://www.postgresql.org
    pinned: false
"""

ENV = """\
DEMO_URL=http://demo
# DEMO_SECRET=REPLACE_WITH_DEMO_SECRET
# DEMO_IMAGE=docker.io/example/demo:1.2.3
# DEMO_DB_IMAGE=docker.io/library/postgres:18
"""

CHANGELOG = """\
# Changelog

## [Unreleased]

## [1.0.0] - 2026-01-01

### Added
- First release.
"""

INTEGRATION_FILES = ("integration/client.json", "integration/mapper.json", "integration/librechat.yaml")


def write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def make_addon(
    root: Path, manifest: str = MANIFEST, compose: str = COMPOSE, changelog: str = CHANGELOG
) -> Path:
    addon = root / "demo"
    addon.mkdir()
    write(addon / components.MANIFEST, manifest)
    write(addon / components.COMPOSE, compose)
    write(addon / components.ENV_EXAMPLE, ENV)
    write(addon / components.CHANGELOG, changelog)
    for name in INTEGRATION_FILES:
        (addon / name).parent.mkdir(exist_ok=True)
        write(addon / name, "{}\n")
    listed = components.load_manifest(addon).get("components") or []
    write(addon / components.README, "# demo\n\n" + components.render_block(listed) + "\n")
    return addon


class TagTests(unittest.TestCase):
    def test_image_tag(self) -> None:
        self.assertEqual(components.image_tag("ghcr.io/o/n:0.3.0"), "0.3.0")
        self.assertEqual(components.image_tag("localhost:5000/n:1.0.0@sha256:abc"), "1.0.0")
        self.assertEqual(components.image_tag("localhost:5000/n"), "latest")

    def test_exact_versus_floating(self) -> None:
        for tag in ("3.0.5", "v1.19.0", "1.43.11-1.0.0", "3.2.3.0", "v7.15.3"):
            self.assertTrue(components.is_exact(tag), tag)
        for tag in ("18", "8.34", "9-alpine", "1.31-alpine", "latest"):
            self.assertFalse(components.is_exact(tag), tag)

    def test_digest_fixes_a_major_minor_tag_only_without_upstream_patch_level(self) -> None:
        digest = "@sha256:" + "a" * 64
        # PostgreSQL releases are named major.minor; with a digest `18.7` is exact.
        self.assertTrue(components.is_fixed("docker.io/library/postgres:18.7" + digest))
        self.assertFalse(components.is_fixed("docker.io/library/postgres:18.7"))
        # Gotenberg and nginx name a patch level, so their major.minor tag floats.
        for ref in (
            "docker.io/gotenberg/gotenberg:8.34",
            "docker.io/library/nginx:1.31-alpine",
            "docker.io/library/postgres:18",
            "docker.io/valkey/valkey:9-alpine",
            "postgres:18.7",
        ):
            self.assertFalse(components.is_fixed(ref + digest), ref)
        self.assertTrue(components.is_fixed("docker.io/apache/tika:3.2.3.0"))


class CheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_consistent_addon_passes(self) -> None:
        addon = make_addon(self.root)
        self.assertEqual(components.check_addon(addon), [])

    def test_compose_tag_change_is_reported_then_fixed(self) -> None:
        addon = make_addon(self.root)
        compose = addon / components.COMPOSE
        write(compose, compose.read_text(encoding="utf-8").replace("1.2.3", "1.3.0"))
        problems = components.check_addon(addon)
        self.assertTrue(any("version is `1.2.3`" in p for p in problems), problems)
        self.assertTrue(any(components.ENV_EXAMPLE in p for p in problems), problems)
        self.assertEqual(
            set(components.fix_addon(addon)),
            {components.ENV_EXAMPLE, components.MANIFEST, components.README},
        )
        self.assertEqual(components.check_addon(addon), [])
        self.assertIn('version: "1.3.0"', (addon / components.MANIFEST).read_text(encoding="utf-8"))

    def test_image_without_component_is_reported(self) -> None:
        extra = (
            COMPOSE + "  cache:\n    image: ${DEMO_CACHE_IMAGE:-docker.io/library/redis:7.4.1}\n"
        )
        addon = make_addon(self.root, compose=extra)
        self.assertTrue(
            any("DEMO_CACHE_IMAGE" in p and "no entry" in p for p in components.check_addon(addon))
        )

    def test_bare_image_is_reported(self) -> None:
        addon = make_addon(self.root, compose=COMPOSE + "  x:\n    image: redis:7\n")
        self.assertTrue(any("does not follow" in p for p in components.check_addon(addon)))

    def test_floating_tag_must_be_declared(self) -> None:
        addon = make_addon(self.root, manifest=MANIFEST.replace("    pinned: false\n", ""))
        self.assertTrue(any("floats" in p for p in components.check_addon(addon)))

    def test_primary_component_needs_an_exact_tag(self) -> None:
        compose = COMPOSE.replace("demo:1.2.3", "demo:1")
        manifest = MANIFEST.replace('version: "1.2.3"', 'version: "1"')
        addon = make_addon(self.root, manifest=manifest, compose=compose)
        problems = components.check_addon(addon)
        self.assertTrue(any("needs an exact tag" in p for p in problems), problems)

    def test_unquoted_numeric_version_is_reported(self) -> None:
        addon = make_addon(self.root, manifest=MANIFEST.replace('version: "18"', "version: 18"))
        self.assertTrue(any("quote the version" in p for p in components.check_addon(addon)))

    def test_readme_without_markers_is_reported(self) -> None:
        addon = make_addon(self.root)
        write(addon / components.README, "# demo\n")
        self.assertTrue(any("markers" in p for p in components.check_addon(addon)))

    def test_manifest_without_components_is_reported(self) -> None:
        addon = make_addon(self.root, manifest="name: demo\nversion: 1.0.0\n")
        self.assertEqual(len(components.check_addon(addon)), 1)

    def edited(self, name: str, old: str, new: str) -> Path:
        addon = make_addon(self.root)
        target = addon / name
        text = target.read_text(encoding="utf-8")
        self.assertIn(old, text)
        write(target, text.replace(old, new))
        return addon

    def assertReported(self, addon: Path, *fragments: str) -> None:
        problems = components.check_addon(addon)
        self.assertEqual(len(problems), 1, problems)
        for fragment in fragments:
            self.assertIn(fragment, problems[0])

    def test_name_must_match_the_directory(self) -> None:
        addon = self.edited(components.MANIFEST, "name: demo\n", "name: other\n")
        self.assertReported(addon, "name is `other`", "`demo`")

    def test_unknown_env_prompt_is_reported(self) -> None:
        addon = self.edited(components.MANIFEST, "  DEMO_URL:\n", "  DEMO_GONE:\n")
        self.assertReported(addon, "env_prompts.DEMO_GONE")

    def test_unknown_replace_secret_is_reported(self) -> None:
        addon = self.edited(components.MANIFEST, "  DEMO_SECRET:\n", "  DEMO_TOKEN:\n")
        self.assertReported(addon, "env_replace_secrets.DEMO_TOKEN")

    def test_missing_integration_paths_are_reported(self) -> None:
        for path in INTEGRATION_FILES:
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                addon = make_addon(Path(tmp))
                (addon / path).unlink()
                self.assertReported(addon, f"`{path}` does not exist")

    def test_missing_preset_file_is_reported(self) -> None:
        block = "work:\n  presets:\n    - id: demo.one\n      file: work/presets/one.yaml\n"
        addon = self.edited(components.MANIFEST, "name: demo\n", f"name: demo\n{block}")
        self.assertReported(addon, "work.presets file `work/presets/one.yaml` does not exist")
        (addon / "work" / "presets").mkdir(parents=True)
        write(addon / "work" / "presets" / "one.yaml", 'version: "1"\n')
        self.assertEqual(components.check_addon(addon), [])

    def test_client_secrets_must_name_a_listed_client_and_documented_keys(self) -> None:
        block = (
            "  keycloak:\n    client_secrets:\n      {path}:\n"
            "        secret_env: {var}\n"
        )
        cases = {
            "integration/client.json|DEMO_URL": None,
            "integration/other.json|DEMO_URL": "is not listed under integration.keycloak.clients",
            "integration/client.json|DEMO_GONE": "secret_env `DEMO_GONE` is not in",
        }
        for case, expected in cases.items():
            path, var = case.split("|")
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                manifest = MANIFEST.replace(
                    "  keycloak:\n", block.format(path=path, var=var), 1
                )
                addon = make_addon(Path(tmp), manifest=manifest)
                if expected is None:
                    self.assertEqual(components.check_addon(addon), [])
                else:
                    self.assertReported(addon, expected)

    def test_network_name_must_match_compose(self) -> None:
        addon = self.edited(components.COMPOSE, "-demo-net", "-demo-network")
        self.assertReported(addon, "networks.app_network", "-demo-net")

    def test_literal_network_name_is_compared_as_written(self) -> None:
        manifest = MANIFEST.replace('"${PAPAIA_PROJECT:-papaia}-demo-net"', "demo-net")
        compose = COMPOSE.replace("${PAPAIA_PROJECT:-papaia}-demo-net", "demo-net")
        self.assertEqual(components.check_addon(make_addon(self.root, manifest, compose)), [])

    def test_undocumented_compose_variable_is_reported(self) -> None:
        addon = self.edited(components.COMPOSE, "${DEMO_URL:-http://demo}", "${DEMO_NEW:-1}")
        problems = components.check_addon(addon)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("${DEMO_NEW}", problems[0])

    def test_core_variables_need_no_documentation(self) -> None:
        compose = COMPOSE.replace("BIND:", "UID: ${UID:-1000}\n      BIND:")
        self.assertEqual(components.check_addon(make_addon(self.root, compose=compose)), [])

    def test_commented_variable_counts_as_documented(self) -> None:
        addon = self.edited(components.COMPOSE, "${DEMO_URL:-http://demo}", "${DEMO_SECRET}")
        self.assertEqual(components.check_addon(addon), [])

    def test_active_image_line_in_the_env_example_is_reported(self) -> None:
        addon = self.edited(components.ENV_EXAMPLE, "# DEMO_IMAGE=", "DEMO_IMAGE=")
        self.assertEqual(
            components.check_addon(addon), [".env.example:3: DEMO_IMAGE must stay commented out"]
        )

    def test_missing_changelog_is_reported(self) -> None:
        addon = make_addon(self.root)
        (addon / components.CHANGELOG).unlink()
        self.assertReported(addon, f"{components.CHANGELOG} is missing")

    def test_malformed_changelog_heading_is_reported(self) -> None:
        for heading in ("## 1.0.0", "## [1.0.0]", "## [1.0] - 2026-01-01", "## [1.0.0] - 1.1.2026"):
            with self.subTest(heading=heading), tempfile.TemporaryDirectory() as tmp:
                changelog = CHANGELOG.replace("## [1.0.0] - 2026-01-01", heading)
                addon = make_addon(Path(tmp), changelog=changelog)
                problems = components.check_addon(addon)
                self.assertTrue(any(heading in p for p in problems), problems)

    def test_changelog_must_run_newest_first_without_repeats(self) -> None:
        for older in ("1.1.0", "1.0.0"):
            with self.subTest(older=older), tempfile.TemporaryDirectory() as tmp:
                changelog = CHANGELOG + f"\n## [{older}] - 2025-12-01\n"
                addon = make_addon(Path(tmp), changelog=changelog)
                problems = components.check_addon(addon)
                self.assertTrue(any("comes before" in p for p in problems), problems)

    def test_newest_changelog_section_must_be_the_manifest_version(self) -> None:
        manifest = MANIFEST.replace("version: 1.0.0", "version: 1.1.0")
        addon = make_addon(self.root, manifest=manifest)
        self.assertReported(addon, "newest section must be", "`1.1.0`")

    def test_subsections_are_not_version_headings(self) -> None:
        changelog = CHANGELOG + "\n### Upgrade notes\n- Run the migration first.\n"
        self.assertEqual(components.check_addon(make_addon(self.root, changelog=changelog)), [])


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


class ReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        git(self.root, "init", "-q", "-b", "main")
        self.addon = make_addon(self.root)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")
        git(self.root, "tag", "v1.0.0")

    def commit(self, message: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def bump_compose(self) -> None:
        compose = self.addon / components.COMPOSE
        write(compose, compose.read_text(encoding="utf-8").replace("1.2.3", "1.3.0"))
        components.fix_addon(self.addon)

    def bump(self, version: str, *, changelog: bool = True) -> None:
        manifest = self.addon / components.MANIFEST
        write(
            manifest,
            manifest.read_text(encoding="utf-8").replace("version: 1.0.0", f"version: {version}"),
        )
        if changelog:
            path = self.addon / components.CHANGELOG
            section = f"## [{version}] - 2026-02-01\n\n### Changed\n- Something.\n\n## [1.0.0]"
            write(path, path.read_text(encoding="utf-8").replace("## [1.0.0]", section))

    def test_untouched_addon_passes(self) -> None:
        self.assertEqual(components.release_check(self.root, "v1.0.0"), [])

    def test_change_without_bump_fails_and_bump_passes(self) -> None:
        self.bump_compose()
        self.commit("raise the demo image")
        problems = components.release_check(self.root, "v1.0.0")
        self.assertEqual(len(problems), 1, problems)
        self.bump("1.0.1")
        self.commit("bump")
        self.assertEqual(components.release_check(self.root, "v1.0.0"), [])

    def test_bump_without_change_fails(self) -> None:
        self.bump("1.1.0")
        self.commit("bump")
        self.assertEqual(len(components.release_check(self.root, "v1.0.0")), 1)

    def test_bump_without_changelog_section_fails(self) -> None:
        self.bump_compose()
        self.bump("1.0.1", changelog=False)
        self.commit("bump")
        problems = components.release_check(self.root, "v1.0.0")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("CHANGELOG.md has no section for it", problems[0])

    def test_bump_without_a_changelog_file_fails(self) -> None:
        self.bump_compose()
        self.bump("1.0.1", changelog=False)
        (self.addon / components.CHANGELOG).unlink()
        self.commit("bump")
        problems = components.release_check(self.root, "v1.0.0")
        self.assertEqual(len(problems), 1, problems)

    def pin(self, tag: str, digest: str) -> None:
        compose = self.addon / components.COMPOSE
        text = re.sub(r"demo:[^}]+}", f"demo:{tag}@sha256:{digest * 64}}}", compose.read_text(encoding="utf-8"))
        write(compose, text)
        components.fix_addon(self.addon)

    def test_a_released_tag_with_another_digest_fails(self) -> None:
        self.pin("1.2.3", "a")
        self.commit("pin")
        git(self.root, "tag", "v1.0.1")
        self.pin("1.2.3", "b")
        self.bump("1.1.0")
        self.commit("rebuilt image under the released tag")
        problems = components.release_check(self.root, "v1.0.1")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("demo:1.2.3 with another digest than v1.0.1", problems[0])

    def test_the_new_digest_under_another_tag_passes(self) -> None:
        self.pin("1.2.3", "a")
        self.commit("pin")
        git(self.root, "tag", "v1.0.1")
        self.pin("1.2.3-alpine3.25", "b")
        self.bump("1.1.0")
        self.commit("rebuilt image under a tag of its own")
        self.assertEqual(components.release_check(self.root, "v1.0.1"), [])

    def test_docs_only_change_needs_no_bump(self) -> None:
        write(self.addon / "notes.md", "more words\n")
        self.commit("docs")
        self.assertEqual(components.release_check(self.root, "v1.0.0"), [])

    def test_report_names_the_changed_component(self) -> None:
        self.bump_compose()
        self.bump("1.0.1")
        self.commit("raise the demo image")
        table = components.report(self.root, "v1.0.0", everything=False)
        self.assertIn("| demo | 1.0.0 → 1.0.1 | Demo 1.2.3 → 1.3.0; PostgreSQL 18 |", table)

    def test_report_reads_compose_for_a_ref_before_components_existed(self) -> None:
        write(self.addon / components.MANIFEST, "name: demo\nversion: 1.0.0\n")
        self.commit("strip components")
        git(self.root, "tag", "v0.9.0")
        write(self.addon / components.MANIFEST, MANIFEST)
        self.commit("add components")
        table = components.report(self.root, "v0.9.0", everything=True)
        self.assertIn("Demo 1.2.3; PostgreSQL 18", table)


if __name__ == "__main__":
    unittest.main()
