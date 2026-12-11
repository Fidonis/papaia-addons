"""Add-on profiles never share a name with a core profile; run with
`python -m unittest discover -s tools`.

`papaia-ctl` hands the root .env to an add-on's `docker compose` as --env-file, and
`start` exports its COMPOSE_PROFILES, so the core's profiles are active for every
add-on too. An add-on service in a profile named like a core profile (the core's
`audit` is on in every installation) would start on every install.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

# Every profile a compose file of the core declares (src/**/docker-compose*.yml of
# Fidonis/papaia, releases/1.12.0, gathered from their `profiles:` keys). Add a name
# here when the core adds a profile.
CORE_PROFILES = frozenset({
    "audit", "connect", "egress", "keycloak", "knowledge-map", "librechat",
    "librechat-websearch", "lifecycle", "link-gateway", "litellm", "localai",
    "manager", "me", "nginx", "oauth2-proxy", "people", "rag", "smtp", "voice", "work",
})


class AddonProfiles(unittest.TestCase):
    def test_no_addon_profile_is_a_core_profile(self) -> None:
        paths = sorted(REPO_ROOT.glob("*/docker-compose.yml"))
        self.assertTrue(paths)
        for path in paths:
            services = yaml.safe_load(path.read_text(encoding="utf-8")).get("services") or {}
            for name, service in services.items():
                with self.subTest(addon=path.parent.name, service=name):
                    self.assertFalse(set(service.get("profiles") or []) & CORE_PROFILES)


if __name__ == "__main__":
    unittest.main()
