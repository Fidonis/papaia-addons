"""Live test of the paperless bridge against Paperless' own models (Django ORM).

Runs the scenarios of tools/paperless_orm_scenarios.py inside the pinned Paperless-ngx
image (the compose default of `paperless`), on SQLite in a scratch directory, with the
add-on's broker image as Paperless' cache on an internal network of this run (no way
out): person-export, transfer-ownership, person-erase, erasure-replay (also the
transfer chains and the journal states), the retention field and dates, events-setup's
workflow, post-restore and sanity-check. Each scenario starts from a freshly migrated
database.

Runs only when PAPERLESS_ORM_LIVE=1 is set and Docker is available (CI does not run
it, like the other live tests; the E2E plan does):

    PAPERLESS_ORM_LIVE=1 python -m unittest tools/test_paperless_bridge_orm_live.py

With PAPERLESS_ORM_LIVE_FIXTURES=1 it also writes the answers of the reserved actions to
tools/fixtures/paperless-actions/, which tools/test_paperless_core_contract.py feeds into
the core's readers. Containers and network carry a name of this run and are removed by
that name.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "paperless-actions"
LIVE = os.environ.get("PAPERLESS_ORM_LIVE") == "1"


def compose_image(variable: str) -> str:
    text = (ADDON / "docker-compose.yml").read_text(encoding="utf-8")
    return re.search(r"\$\{" + variable + r":-([^}]+)\}", text).group(1)


def docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


@unittest.skipUnless(LIVE and docker_available(), "set PAPERLESS_ORM_LIVE=1 (needs Docker)")
class BridgeAgainstPaperless(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        work = Path(tempfile.mkdtemp(prefix="paperless-orm-"))
        os.chmod(work, 0o777)
        name = "paperless-orm-" + secrets.token_hex(4)
        broker = name + "-broker"
        subprocess.run(["docker", "network", "create", "--internal", name], check=True,
                       capture_output=True)
        try:
            subprocess.run(["docker", "run", "-d", "--rm", "--name", broker, "--network", name,
                            "--network-alias", "paperless-broker",
                            compose_image("PAPERLESS_REDIS_IMAGE")], check=True,
                           capture_output=True)
            run = subprocess.run(
                ["docker", "run", "--rm", "--name", name, "--network", name,
                 "--user", "1000:1000", "--cap-drop", "ALL",
                 "--security-opt", "no-new-privileges:true",
                 "--entrypoint", "python3", "-w", "/usr/src/paperless/src",
                 "-e", "SCENARIO_WORK=/work", "-e", "HOME=/tmp",
                 "-e", "PAPERLESS_DATA_DIR=/work/data",
                 "-e", "PAPERLESS_MEDIA_ROOT=/work/media",
                 "-e", "PAPERLESS_SECRET_KEY=" + secrets.token_hex(24),
                 "-e", "PAPERLESS_APPS=allauth.socialaccount.providers.openid_connect",
                 "-e", "PAPERLESS_AUDIT_LOG_ENABLED=true",
                 "-e", "PAPERLESS_REDIS=redis://paperless-broker:6379",
                 "-e", "PYTHONPATH=/opt/papaia-bridge",
                 "-e", "PYTHONDONTWRITEBYTECODE=1",
                 "-v", f"{work}:/work",
                 "-v", f"{ADDON / 'bridge'}:/opt/papaia-bridge:ro",
                 "-v", (f"{Path(__file__).parent / 'paperless_orm_scenarios.py'}"
                        ":/opt/scenarios/scenarios.py:ro"),
                 compose_image("PAPERLESS_IMAGE"), "/opt/scenarios/scenarios.py"],
                capture_output=True, text=True, timeout=1800, check=False)
        finally:
            subprocess.run(["docker", "rm", "-f", broker], capture_output=True, check=False)
            subprocess.run(["docker", "network", "rm", name], capture_output=True, check=False)
            shutil.rmtree(work, ignore_errors=True)
        lines = [line for line in run.stdout.splitlines() if line.startswith('{"failures"')]
        if run.returncode != 0 or not lines:
            raise AssertionError(f"scenarios did not finish ({run.returncode}):\n"
                                 f"{run.stderr[-4000:]}")
        cls.result = json.loads(lines[-1])
        if os.environ.get("PAPERLESS_ORM_LIVE_FIXTURES") == "1":
            for file_name, text in cls.result["fixtures"].items():
                (FIXTURES / file_name).write_text(text.rstrip("\n") + "\n", encoding="utf-8")

    def test_every_check_passed(self) -> None:
        self.assertEqual(self.result["failures"], [])
        self.assertGreater(len(self.result["passed"]), 50)

    def test_the_fixture_answers_were_produced(self) -> None:
        self.assertEqual(set(self.result["fixtures"]), {
            "person-export.json", "person-export-released.json",
            "person-export-not-found.json", "transfer-ownership.json",
            "person-erase.json", "person-erase-repeat.json", "paperless.jsonl",
            "erasure-replay.out"})


if __name__ == "__main__":
    unittest.main()
