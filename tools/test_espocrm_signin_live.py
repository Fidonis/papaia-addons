"""Live test: people sign in to the espocrm add-on's image in the browser's way.

Runs only when both variables are set (and Docker and openssl are available); the workflow
espocrm-image.yml runs it on every build of the image:

    ESPOCRM_LIVE_PROJECT  a project name of its own, for example `espo-signin-test`
    ESPOCRM_LIVE_IMAGE    the add-on's EspoCRM image (espocrm/image), for example a local
                          build `papaia-espocrm:10.0.13-dev`

    ESPOCRM_LIVE_PROJECT=espo-signin-test ESPOCRM_LIVE_IMAGE=papaia-espocrm:10.0.13-dev \\
      python3 -m unittest discover -s tools -p test_espocrm_signin_live.py

EspoCRM and MariaDB (tools/espocrm_live.py) start empty and are provisioned as the add-on does
it. tools/oidc_provider.py stands in for the identity provider of a local installation: a name
below .localhost, mapped to the Docker host as the core does it, on a port other than 443
(ESPOCRM_LIVE_PORT, default 48443), with a certificate of a CA only the add-on's variable
names. Every sign-in is the request of EspoCRM's login page, without a signed-in user before
it: a check that calls the module's classes on the command line, as the system user, does not
see what fails there. Covered are new users and users whose roles change.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from espocrm_live import Stack, docker
from oidc_provider import Provider

PROJECT = os.environ.get("ESPOCRM_LIVE_PROJECT", "")
IMAGE = os.environ.get("ESPOCRM_LIVE_IMAGE", "")
PORT = int(os.environ.get("ESPOCRM_LIVE_PORT", "48443"))
HOST = "auth.signin-test.papaia.localhost"
API = "http://127.0.0.1/api/v1"

PERSON = r"""
$user = $em->getRDBRepository('User')->where(['userName' => %s])->findOne();
$teams = [];
foreach ($user ? $em->getRDBRepository('User')->getRelation($user, 'teams')->find() : [] as $team) {
    $teams[] = $team->get('name');
}
sort($teams);
echo json_encode($user ? [$user->get('type'), $teams] : null);
"""


def basic(user: str, password: str) -> list[str]:
    value = base64.b64encode(f"{user}:{password}".encode()).decode()
    return ["-H", f"Authorization: Basic {value}", "-H", f"Espo-Authorization: {value}"]


@unittest.skipUnless(
    PROJECT and IMAGE and shutil.which("docker") and shutil.which("openssl"), "live test: set ESPOCRM_LIVE_*")
class SignIn(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        folder = Path(tempfile.mkdtemp(prefix="espocrm-signin-"))
        cls.addClassCleanup(shutil.rmtree, folder, ignore_errors=True)
        secret = secrets.token_hex(24)
        cls.provider = Provider(HOST, PORT, "espocrm", secret, folder)
        cls.addClassCleanup(cls.provider.close)
        certs = folder / "certs"
        certs.mkdir()
        shutil.copy(cls.provider.ca_file, certs / "local-ca.crt")
        cls.stack = Stack(PROJECT, IMAGE, internal=False, crm_options=(
            "--add-host", f"{HOST}:host-gateway", "-v", f"{certs}:/certs:ro",
            "-e", f"ESPOCRM_CONFIG_OIDC_BEARER_ISSUER={cls.provider.issuer}",
            "-e", "ESPOCRM_OIDC_CA_FILE=/certs/local-ca.crt",
        ))
        cls.stack.remove()
        cls.addClassCleanup(cls.stack.remove)
        cls.stack.start_db()
        cls.stack.start_crm()
        cls.stack.provision({
            "ESPOCRM_ADMIN_USER": "admin",
            "ESPOCRM_ADMIN_PASSWORD": cls.stack.admin_password,
            "ESPOCRM_USER_ROLE": "espocrm-user",
            "ESPOCRM_ADMIN_ROLE": "espocrm-admin",
            "ESPOCRM_SMTP_SERVER": "",
            "OIDC_ISSUER": cls.provider.issuer,
            "KC_ESPOCRM_CLIENT_SECRET": secret,
        })
        # The web server rereads data/config.php after the two seconds of PHP's opcode cache.
        time.sleep(3)

    def curl(self, path: str, *args: str) -> tuple[int, str]:
        out = docker("exec", self.stack.crm, "curl", "-sS", "-b", "/tmp/jar", "-c", "/tmp/jar",
                     "-w", "\n%{http_code}", *args, f"{API}/{path}")
        body, _, status = out.rpartition("\n")
        return int(status), body

    def sign_in(self, user: str, groups: list[str] | None) -> tuple[int, str]:
        """EspoCRM's client/src/handlers/login/oidc.js, with the provider's login page left out."""
        docker("exec", self.stack.crm, "rm", "-f", "/tmp/jar")
        status, body = self.curl("Oidc/authorizationData")
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertEqual(data["endpoint"], f"{self.provider.issuer}/protocol/openid-connect/auth")
        nonce = secrets.token_hex(8)
        code = self.provider.code(user, groups, nonce, data["codeChallenge"], data["redirectUri"])
        return self.curl(
            "App/user", *basic("**oidc", code), "-H", f"X-Oidc-Authorization-Nonce: {nonce}",
            "-H", "Espo-Authorization-By-Token: false", "-H", "Espo-Authorization-Create-Token-Secret: true",
        )

    def check(self, user: str, groups: list[str], kind: str, teams: list[str], reads: dict[str, int]) -> None:
        """Signs in, then uses the session: type and teams of the user, and what it may read."""
        status, body = self.sign_in(user, groups)
        self.assertEqual(status, 200, f"{user} {groups}: {body[:300]} {self.provider.refused} {self.log()}")
        session = json.loads(body)
        self.assertEqual((session["user"]["userName"], session["user"]["type"]), (user, kind))
        self.assertEqual(self.stack.php(PERSON % f"'{user}'"), [kind, teams])
        token = basic(user, session["token"])
        for entity, expected in reads.items():
            with self.subTest(user=user, groups=groups, reads=entity):
                self.assertEqual(self.curl(entity, *token, "-H", "Espo-Authorization-By-Token: true")[0], expected)

    def log(self) -> str:
        """EspoCRM's log of errors, for the message of a failed check."""
        return docker("exec", self.stack.crm, "sh", "-c",
                      "cat data/logs/*.log 2>/dev/null | grep -E 'ERROR|CRITICAL' | tail -5 | cut -c1-600", check=False)

    def test_the_first_sign_in_of_an_administrator(self) -> None:
        self.assertIsNone(self.stack.php(PERSON % "'ada'"))
        self.check("ada", ["espocrm-admin"], "admin", ["CRM admins"], {"Account": 200, "Role": 200})
        self.check("ada", ["espocrm-admin"], "admin", ["CRM admins"], {"Role": 200})

    def test_the_first_sign_in_of_a_user_and_changes_of_the_roles(self) -> None:
        user, admin = "espocrm-user", "espocrm-admin"
        self.assertIsNone(self.stack.php(PERSON % "'uwe'"))
        self.check("uwe", [user, "other"], "regular", ["CRM users"], {"Account": 200, "Role": 403})
        self.check("uwe", [user, admin], "admin", ["CRM admins", "CRM users"], {"Account": 200, "Role": 200})
        self.check("uwe", [user], "regular", ["CRM users"], {"Account": 200, "Role": 403})
        self.check("uwe", ["other"], "regular", [], {"Account": 403, "Role": 403})
        self.check("uwe", [user], "regular", ["CRM users"], {"Account": 200})

    def test_the_local_administrator_cannot_sign_in_here(self) -> None:
        before = self.stack.php(PERSON % "'admin'")
        status, body = self.sign_in("admin", ["espocrm-admin"])
        self.assertEqual(status, 401, body[:300])
        self.assertEqual(self.stack.php(PERSON % "'admin'"), before)


if __name__ == "__main__":
    unittest.main()
