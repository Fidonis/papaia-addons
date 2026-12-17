"""The start script of the EspoCRM image forwards the identity provider's port (section 1b).

Runs that section alone in bash, with stand-ins for `socat` and for the lookup in /etc/hosts,
and compares what it would forward: the port in the issuer's address on the loopback address
to the same port of the Docker host, where the core publishes its proxy. A sign-in through
the forwarding is in tools/test_espocrm_signin_live.py.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "espocrm" / "image" / "papaia-start.sh"
BASH = shutil.which("bash")
STAND_INS = """set -euo pipefail
log() { echo "log $*"; }
socat() { echo "socat $*"; }
awk() { echo "$HOSTS_ENTRY"; }
"""


@unittest.skipUnless(BASH, "needs bash")
class ForwardsTheProvidersPort(unittest.TestCase):
    def forward(self, issuer: str | None, entry: str = "172.17.0.1") -> list[str]:
        text = SCRIPT.read_text(encoding="utf-8")
        section = text[text.index("# ── 1b."):text.index("# ── 2. Modules")]
        env = {k: v for k, v in os.environ.items() if k != "ESPOCRM_CONFIG_OIDC_BEARER_ISSUER"}
        env["HOSTS_ENTRY"] = entry
        if issuer is not None:
            env["ESPOCRM_CONFIG_OIDC_BEARER_ISSUER"] = issuer
        done = subprocess.run([BASH, "-s"], input=f"{STAND_INS}{section}wait\n".encode(), env=env,
                              capture_output=True, check=True, timeout=30)
        self.assertEqual(done.stderr, b"")
        return sorted(done.stdout.decode().splitlines())

    def test_the_port_of_the_address_is_forwarded(self) -> None:
        for address, port in (("auth.papaia.localhost", 443), ("auth.papaia.localhost:443", 443),
                              ("auth.itest.papaia.localhost:57443", 57443)):
            with self.subTest(address=address):
                self.assertEqual(self.forward(f"https://{address}/realms/papaia"), [
                    f"log local identity provider: 127.0.0.1:{port} forwarded to the proxy",
                    f"socat TCP-LISTEN:{port},bind=127.0.0.1,fork,reuseaddr TCP:172.17.0.1:{port}",
                ])

    def test_other_providers_are_left_alone(self) -> None:
        for issuer in (None, "", "https://auth.example.com/realms/papaia", "https://auth.example.com:8443/realms/papaia",
                       "https://host.docker.internal:8443/realms/papaia"):
            with self.subTest(issuer=issuer):
                self.assertEqual(self.forward(issuer), [])

    def test_a_missing_host_entry_is_named(self) -> None:
        [line] = self.forward("https://auth.papaia.localhost:57443/realms/papaia", entry="")
        self.assertIn("WARNING: auth.papaia.localhost has no IPv4 entry", line)


if __name__ == "__main__":
    unittest.main()
