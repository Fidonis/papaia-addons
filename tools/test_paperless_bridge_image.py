"""Checks of the event relay's image and its service (paperless/bridge); run with
`python -m unittest discover -s tools`.

The image holds Python's standard library and two modules, no Python package and no pip; it runs
unprivileged on a read-only root file system and is tagged with paperless/bridge/VERSION,
which the compose default, the manifest's component and the build workflow follow.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
BRIDGE = REPO_ROOT / "paperless" / "bridge"
DOCKERFILE = BRIDGE / "Dockerfile"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "paperless-bridge-image.yml"


def instructions() -> list[str]:
    lines = [line for line in DOCKERFILE.read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    return lines


class Image(unittest.TestCase):
    def test_one_pinned_base_and_nothing_installed(self) -> None:
        froms = [line for line in instructions() if line.startswith("FROM ")]
        self.assertEqual(len(froms), 1)
        self.assertRegex(
            froms[0],
            r"^FROM docker\.io/library/python:[0-9.]+-alpine[0-9.]+@sha256:[0-9a-f]{64}$",
        )
        self.assertFalse([line for line in instructions() if line.startswith("ADD ")])
        # The one RUN removes the base image's pip (and what it vendors) and SQLite, and
        # raises BusyBox to the fixed release.
        runs = [line for line in instructions() if line.startswith("RUN ")]
        self.assertEqual(runs, ["RUN rm -rf /usr/local/lib/python3*/site-packages/pip \\"])
        body = DOCKERFILE.read_text(encoding="utf-8")
        self.assertNotRegex(body, r"\b(pip|uv) install\b")
        # It regroups the libraries the base has installed, without a repository.
        self.assertEqual(re.findall(r"\bapk add \S+ \S+ \S+", body),
                         ["apk add --no-network --virtual .relay-rundeps"])
        # The only fetch at build: the named BusyBox packages, never the whole system.
        self.assertEqual(re.findall(r"\bapk upgrade [^\n\\]*", body),
                         ["apk upgrade --no-cache busybox busybox-binsh ssl_client "])

    def test_copies_only_the_relay(self) -> None:
        copies = [line for line in instructions() if line.startswith("COPY ")]
        expected = ("COPY --chmod=0555 papaia_bridge/__init__.py papaia_bridge/relay.py "
                    "/opt/papaia-bridge/papaia_bridge/")
        self.assertEqual(copies, [expected])

    def test_the_relay_imports_the_standard_library_only(self) -> None:
        text = (BRIDGE / "papaia_bridge" / "relay.py").read_text(encoding="utf-8")
        imported = set(re.findall(r"^(?:from|import) ([a-z_0-9]+)", text, re.MULTILINE))
        allowed = {"__future__", "base64", "binascii", "collections", "datetime", "hashlib",
                   "hmac", "http", "json", "os", "re", "signal", "ssl", "sys", "threading",
                   "time", "urllib", "uuid", "dataclasses"}
        self.assertLessEqual(imported, allowed)

    def test_unprivileged_with_a_health_check(self) -> None:
        self.assertIn("USER 10001:10001", instructions())
        self.assertTrue(any(line.startswith("HEALTHCHECK ") for line in instructions()))


class Pins(unittest.TestCase):
    def setUp(self) -> None:
        self.version = (BRIDGE / "VERSION").read_text(encoding="utf-8").strip()
        compose = yaml.safe_load((REPO_ROOT / "paperless" / "docker-compose.yml").read_text())
        self.service = compose["services"]["paperless-bridge"]
        self.manifest = yaml.safe_load((REPO_ROOT / "paperless" / "papaia-app.yaml").read_text())

    def test_version_is_a_release(self) -> None:
        self.assertRegex(self.version, r"^[0-9]+\.[0-9]+\.[0-9]+$")

    def default_version(self) -> str:
        """The tag of the compose default. It may stay behind VERSION only until the new tag is
        published, which the build workflow checks against the registry."""
        found = re.fullmatch(r"\$\{PAPERLESS_BRIDGE_IMAGE:-(.+)\}", self.service["image"])
        self.assertIsNotNone(found)
        tag = re.search(r"/papaia-paperless-bridge:([0-9]+\.[0-9]+\.[0-9]+)@sha256:[0-9a-f]{64}$",
                        found[1])
        self.assertIsNotNone(tag)
        return tag[1]

    def test_compose_default_names_a_release_by_digest(self) -> None:
        def key(version: str) -> tuple[int, ...]:
            return tuple(int(part) for part in version.split("."))
        self.assertLessEqual(key(self.default_version()), key(self.version))

    def test_manifest_component(self) -> None:
        (component,) = [c for c in self.manifest["components"] if c["id"] == "paperless-bridge"]
        self.assertEqual(component["version"], self.default_version())
        self.assertEqual(component["image_var"], "PAPERLESS_BRIDGE_IMAGE")
        self.assertEqual(component["kind"], "fidonis")

    def test_service_hardening(self) -> None:
        service = self.service
        # Always on: without a receiver it takes Paperless' calls and sends nothing.
        self.assertNotIn("profiles", service)
        self.assertIs(service["read_only"], True)
        self.assertEqual(service["cap_drop"], ["ALL"])
        self.assertIn("no-new-privileges:true", service["security_opt"])
        self.assertEqual(service["user"], "10001:10001")
        for key in ("ports", "env_file", "privileged", "cap_add"):
            self.assertNotIn(key, service)
        # The core's local CA only, read-only, for PAPERLESS_EVENTS_CA_FILE.
        self.assertEqual(service["volumes"], ["${PAPAIA_CONFIG_DIR}/certs:/certs:ro"])
        self.assertEqual(set(service["environment"]), {
            "PAPERLESS_EVENTS_TARGET_URL", "PAPERLESS_EVENTS_SECRET", "PAPERLESS_EVENTS_TOKEN",
            "PAPERLESS_EVENTS_UNHEALTHY_AFTER", "PAPERLESS_EVENTS_CA_FILE"})

    def test_networks(self) -> None:
        compose = yaml.safe_load((REPO_ROOT / "paperless" / "docker-compose.yml").read_text())
        self.assertEqual(self.service["networks"], ["paperless-bridge-net", "paperless-bridge-out"])
        self.assertIs(compose["networks"]["paperless-bridge-net"]["internal"], True)
        members = {name for name, body in compose["services"].items()
                   if "paperless-bridge-net" in (body.get("networks") or [])}
        self.assertEqual(members, {"paperless", "paperless-bridge"})
        out = {name for name, body in compose["services"].items()
               if "paperless-bridge-out" in (body.get("networks") or [])}
        self.assertEqual(out, {"paperless-bridge"})


class Workflow(unittest.TestCase):
    def test_builds_this_directory_and_reads_version(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("context: paperless/bridge", text)
        self.assertIn("paperless/bridge/VERSION", text)
        self.assertIn("IMAGE: ghcr.io/fidonis/papaia-paperless-bridge", text)
        self.assertIn("tools/test_paperless_bridge_relay.py", text)
        self.assertIn("cosign verify-attestation", text)

    def test_license_record_of_the_base(self) -> None:
        records = json.loads((REPO_ROOT / "license-records.json").read_text(encoding="utf-8"))
        base = next(line for line in instructions() if line.startswith("FROM "))
        version = re.search(r"python:([^@]+)@", base)[1]
        self.assertIn({"name": "docker.io/library/python", "version": version,
                       "license": "PSF-2.0", "scope": "service", "ecosystem": "oci"}, records)


if __name__ == "__main__":
    unittest.main()
