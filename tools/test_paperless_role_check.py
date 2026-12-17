"""The MCP server of the paperless add-on asks for a module role, except with an external
identity provider; run with `python -m unittest discover -s tools`.

With `OIDC_REQUIRED_ROLES` a tool call needs one of the named realm roles in the person's
token. An external provider (`AUTH_PROVIDER=external_oidc`) does not issue them, so the value
must be empty there, or the server refuses every person. The core empties every variable
listed under `local_ca_env` in that case, with a Compose override it writes for the add-on.

Without a core checkout that rule is applied here as the core documents it. With one, the
core's own generator writes the override for both kinds of provider:

    PAPAIA_CORE_CHECKOUT=/path/to/papaia python3 -m unittest tools/test_paperless_role_check.py
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
CORE = os.environ.get("PAPAIA_CORE_CHECKOUT", "")
SERVICE, VARIABLE = "paperless-mcp", "OIDC_REQUIRED_ROLES"


def load(addon: str, name: str) -> dict:
    return yaml.safe_load((REPO_ROOT / addon / name).read_text(encoding="utf-8"))


def environment(addon: str) -> dict:
    return load(addon, "docker-compose.yml")["services"][SERVICE]["environment"]


class RoleCheck(unittest.TestCase):
    def test_the_tools_ask_for_the_roles_the_catalog_entry_declares(self) -> None:
        entry = next(e for e in load("paperless", "papaia-app.yaml")["exposes"] if e["kind"] == "mcp")
        # A plain value: no setting in the add-on's .env can switch the check off.
        self.assertEqual(environment("paperless")[VARIABLE].split(","), [r["name"] for r in entry["roles"]])

    def test_the_core_empties_it_with_an_external_provider(self) -> None:
        listed = load("paperless", "papaia-app.yaml")["local_ca_env"][SERVICE]
        merged = {**environment("paperless"), **dict.fromkeys(listed, "")}
        self.assertEqual((merged[VARIABLE], merged["SSL_CERT_FILE"]), ("", ""))

    def test_an_own_paperless_needs_no_role(self) -> None:
        self.assertNotIn(VARIABLE, environment("paperless-connect"))
        entry = next(e for e in load("paperless-connect", "papaia-app.yaml")["exposes"] if e["kind"] == "mcp")
        self.assertNotIn("roles", entry)


# Runs in the core's tool environment (`tools/` on sys.path); prints the override per provider.
DRIVER = r"""
import json, sys
from pathlib import Path

tools, addon, config = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, tools)
import yaml
from lib import gen_override

(config / "deployment.yaml").write_text(yaml.safe_dump(
    {"addons": [{"name": "paperless", "active": True, "path": str(addon)}]}), encoding="utf-8")
path = config / "overrides/addons/docker-compose.paperless-ssl-cert.override.yml"
path.parent.mkdir(parents=True)
written = {}
for provider in ("external_oidc", "internal_keycloak"):
    gen_override.generate_addon_ssl_cert_overrides(config, provider, Path(tools).parent)
    written[provider] = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
print(json.dumps(written))
"""


@unittest.skipUnless(CORE, "set PAPAIA_CORE_CHECKOUT to a checkout of the core")
class WithCore(unittest.TestCase):
    def test_the_core_writes_the_override_for_an_external_provider_only(self) -> None:
        tools = Path(CORE) / "tools"
        with tempfile.TemporaryDirectory() as config:
            done = subprocess.run(
                ["uv", "run", "--locked", "python", "-c", DRIVER, str(tools), str(ADDON), config],
                cwd=tools, capture_output=True, check=False, text=True, timeout=600,
                env={k: v for k, v in os.environ.items() if k not in ("UV_PROJECT", "VIRTUAL_ENV")},
            )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        written = json.loads(done.stdout)
        self.assertIsNone(written["internal_keycloak"])
        override = written["external_oidc"]["services"][SERVICE]["environment"]
        self.assertEqual(override[VARIABLE], "")


if __name__ == "__main__":
    unittest.main()
