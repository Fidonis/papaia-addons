"""Checks of the jobs that pull from Docker Hub; run with
`python -m unittest discover -s tools`.

The hosted runners come signed in to Docker Hub. While Docker Hub refuses that account, every
pull fails, so each job that pulls from there runs check-docker-hub-sign-in.sh before its first
pull: it signs the job out when, and only when, the account is refused.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
SCRIPT = REPO_ROOT / ".github" / "scripts" / "check-docker-hub-sign-in.sh"
# Steps that pull from Docker Hub: containers, QEMU and BuildKit, builds, and Trivy on an image.
PULL = re.compile(r"docker run|tests/(?:run|image_contents)\.sh|docker/(?:setup|build)-|image-ref")


def steps(job: dict) -> list[str]:
    return [" ".join((step.get("uses", ""), step.get("run", ""), *step.get("with", {})))
            for step in job.get("steps", [])]


class Workflows(unittest.TestCase):
    def test_the_sign_in_is_checked_before_the_first_pull(self) -> None:
        checked = set()
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
                with self.subTest(workflow=path.name, job=name):
                    # Service containers are pulled before any step runs.
                    self.assertNotIn("services", job)
                    self.assertNotIn("container", job)
                    pulls = [i for i, step in enumerate(steps(job)) if PULL.search(step)]
                    if not pulls:
                        continue
                    check = [i for i, step in enumerate(steps(job)) if SCRIPT.name in step]
                    self.assertEqual(len(check), 1)
                    self.assertLess(check[0], pulls[0])
                    checked.add(f"{path.stem}/{name}")
        images = ("espocrm", "espocrm-bridge", "mediawiki", "paperless-bridge")
        self.assertEqual(checked, {"ci/lint-dockerfile", "ci/vulnerability"}
                         | {f"{image}-image/{job}" for image in images
                            for job in ("test", "publish")})


@unittest.skipIf(os.name == "nt", "needs a POSIX shell")
class Script(unittest.TestCase):
    def signs_out(self, answer: str) -> bool:
        with tempfile.TemporaryDirectory() as folder:
            for name, body in {
                "docker": 'echo "$*" >> "$CALLS"\n[ "$1" = logout ] && exit 0\n'
                          '[ -z "$ANSWER" ] || { echo "$ANSWER" >&2; exit 1; }\n',
                "sleep": ":\n",
            }.items():
                (Path(folder) / name).write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
                (Path(folder) / name).chmod(0o755)
            calls = Path(folder) / "calls"
            subprocess.run(["bash", str(SCRIPT)], check=True, capture_output=True,
                           env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}",
                                "ANSWER": answer, "CALLS": str(calls)})
            return "logout" in calls.read_text(encoding="utf-8").splitlines()

    def test_a_refused_account_is_signed_out(self) -> None:
        token = "unexpected status from GET request to https://auth.docker.io/token?scope=x"
        self.assertTrue(self.signs_out(f"{token}: 401 Unauthorized: incorrect username"))
        self.assertTrue(self.signs_out(f"{token}: 429 Too Many Requests"))

    def test_any_other_answer_keeps_the_sign_in(self) -> None:
        token = "unexpected status from GET request to https://auth.docker.io/token?scope=x"
        self.assertFalse(self.signs_out(""))
        self.assertFalse(self.signs_out(f"{token}: 503 Service Unavailable"))
        self.assertFalse(self.signs_out("dial tcp: lookup registry-1.docker.io: no such host"))


if __name__ == "__main__":
    unittest.main()
