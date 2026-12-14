"""Docker health checks of the paperless add-on; run with `python -m unittest discover -s tools`.

Every long-running service declares a health check with a tool its image ships, so the
manager can show which part serves, and Paperless starts only once its database and
broker answer. One-shot services (`docker compose run --rm`, compose profile `actions`)
are not running services and carry none.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"

# Service -> a text the health check must contain: the probe the README names. Each
# tool exists in the pinned image (checked by running it: curl in Paperless, BusyBox
# wget in nginx alpine-slim, valkey-cli, pg_isready, bash in Tika, which has no HTTP
# client, python in the MCP server, curl in Gotenberg).
PROBES = {
    "paperless": "http://127.0.0.1:8000/accounts/login/",
    "paperless-gate": "http://127.0.0.1:8002/__gate/health",
    "paperless-broker": "valkey-cli -h 127.0.0.1 ping",
    "paperless-db": "pg_isready",
    "paperless-tika": "/dev/tcp/127.0.0.1/9998",
    "paperless-mcp": "http://localhost:8000/health",
    "paperless-gotenberg": "http://127.0.0.1:3000/health",
    "paperless-bridge-jobs": "papaia_bridge.state",
    "paperless-bridge": "papaia_bridge.relay health",
}


def compose() -> dict:
    return yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))


def one_shot(body: dict) -> bool:
    """A one-off: run by an action (profile `actions`) or once before a service starts."""
    return "actions" in (body.get("profiles") or []) or body.get("restart") == "no"


def probe_text(body: dict) -> str:
    test = (body.get("healthcheck") or {}).get("test") or []
    return " ".join(test) if isinstance(test, list) else str(test)


class HealthChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.services = compose()["services"]

    def test_every_running_service_has_a_health_check(self) -> None:
        for name, body in self.services.items():
            if one_shot(body):
                continue
            with self.subTest(service=name):
                check = body.get("healthcheck") or {}
                self.assertTrue(check.get("test"), f"{name} has no health check")
                self.assertNotIn(check["test"][0] if isinstance(check["test"], list) else "",
                                 ("NONE",))
                for key in ("interval", "timeout", "retries", "start_period"):
                    self.assertIn(key, check, f"{name}: {key}")

    def test_each_probe_is_the_documented_one(self) -> None:
        for name, probe in PROBES.items():
            with self.subTest(service=name):
                self.assertIn(probe, probe_text(self.services[name]))

    def test_paperless_waits_for_database_and_broker(self) -> None:
        depends = self.services["paperless"]["depends_on"]
        self.assertIsInstance(depends, dict)
        for service in ("paperless-db", "paperless-broker"):
            with self.subTest(service=service):
                self.assertEqual(depends[service]["condition"], "service_healthy")

    def test_paperless_has_a_long_start_period_for_the_first_migration(self) -> None:
        period = self.services["paperless"]["healthcheck"]["start_period"]
        self.assertTrue(period.endswith("m"), period)
        self.assertGreaterEqual(int(period[:-1]), 10)

    def test_the_paperless_probe_does_not_follow_the_sso_redirect(self) -> None:
        test = self.services["paperless"]["healthcheck"]["test"]
        self.assertNotIn("-L", test)
        self.assertIn("Host: localhost", test)

    def test_the_gate_probe_uses_the_loopback_health_listener(self) -> None:
        gate = (ADDON / "gate" / "nginx.conf").read_text(encoding="utf-8")
        self.assertIn("listen 127.0.0.1:8002;", gate)
        self.assertNotIn("8001", probe_text(self.services["paperless-gate"]))

    def test_readme_names_the_health_of_every_service(self) -> None:
        readme = (ADDON / "README.md").read_text(encoding="utf-8")
        section = readme[readme.index("## Health"):]
        for name, body in self.services.items():
            if one_shot(body):
                continue
            with self.subTest(service=name):
                self.assertTrue(f"`{name}`" in section, f"README section Health lacks `{name}`")


if __name__ == "__main__":
    unittest.main()
