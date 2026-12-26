"""The start script of the wiki forwards a local identity provider's port (section 1a).

Runs that section alone in bash, with stand-ins for `python3` and `hostname` and with its
own hosts and Apache port files. A sign-in through the forwarding is in
mediawiki/tests/run.sh.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "mediawiki" / "runtime" / "entrypoint.sh"
BASH = shutil.which("bash")
STAND_INS = """set -euo pipefail
log() { echo "log $*"; }
python3() { echo "python3 $*"; }
hostname() { echo "$ADDRESSES"; }
RUNTIME_DIR=/runtime
"""
PORTS = "Listen 80\n\n<IfModule ssl_module>\n\tListen 443\n</IfModule>\n"


@unittest.skipUnless(BASH, "needs bash")
class ForwardsTheProvidersPort(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hosts = Path(folder.name) / "hosts"
        self.ports = Path(folder.name) / "ports.conf"
        self.ports.write_bytes(PORTS.encode())

    def start(self, issuer: str, *, addresses: str = "172.20.0.3 ", entry: str = "192.168.65.254") -> list[str]:
        name = issuer.split("//")[1].split("/")[0].split(":")[0]
        self.hosts.write_bytes(f"127.0.0.1\tlocalhost\n{entry}\t{name}\n".encode() if entry else b"")
        text = SCRIPT.read_text(encoding="utf-8")
        section = text[text.index("# ── 1a."):text.index("# ── 1b.")]
        section = section.replace("/etc/hosts)", f"'{self.hosts.as_posix()}')")
        section = section.replace("=/etc/apache2/ports.conf", f"='{self.ports.as_posix()}'")
        env = {**os.environ, "OIDC_ISSUER": issuer, "ADDRESSES": addresses}
        done = subprocess.run([BASH, "-s"], input=f"{STAND_INS}{section}wait\n".encode(), env=env,
                              capture_output=True, check=True, timeout=30)
        self.assertEqual(done.stderr, b"")
        return sorted(done.stdout.decode().splitlines())

    def listens(self) -> list[str]:
        return [line.strip() for line in self.ports.read_text().splitlines() if "Listen" in line]

    def forwarded(self, port: int) -> list[str]:
        return [f"log local identity provider: 127.0.0.1:{port} forwarded to the proxy",
                f"python3 /runtime/forward_loopback.py {port} 192.168.65.254"]

    def test_another_port_leaves_apache_alone(self) -> None:
        issuer = "https://auth.itest.papaia.localhost:57443/realms/papaia"
        self.assertEqual(self.start(issuer), self.forwarded(57443))
        self.assertEqual(self.ports.read_bytes(), PORTS.encode())

    def test_the_default_port_moves_apache_off_the_loopback_address(self) -> None:
        issuer = "https://auth.papaia.localhost/realms/papaia"
        self.assertEqual(self.start(issuer, addresses="172.20.0.3 fd00::3 "), self.forwarded(443))
        self.assertEqual(self.listens(), ["Listen 80", "Listen 172.20.0.3:443", "Listen [fd00::3]:443"])

    def test_a_restart_takes_the_address_of_that_start(self) -> None:
        issuer = "https://auth.papaia.localhost/realms/papaia"
        self.start(issuer)
        self.assertEqual(self.start(issuer, addresses="172.20.0.9"), self.forwarded(443))
        self.assertEqual(self.listens(), ["Listen 80", "Listen 172.20.0.9:443"])

    def test_without_an_address_apache_keeps_the_port(self) -> None:
        [line] = self.start("https://auth.papaia.localhost/realms/papaia", addresses="")
        self.assertIn("WARNING: this container has no network address", line)
        self.assertEqual(self.ports.read_bytes(), PORTS.encode())

    def test_port_80_and_a_missing_host_entry_are_named(self) -> None:
        [line] = self.start("https://auth.papaia.localhost:80/realms/papaia")
        self.assertIn("WARNING: the port 80 of auth.papaia.localhost", line)
        [line] = self.start("https://auth.papaia.localhost/realms/papaia", entry="")
        self.assertIn("WARNING: auth.papaia.localhost has no IPv4 entry", line)
        self.assertEqual(self.ports.read_bytes(), PORTS.encode())

    def test_other_providers_are_left_alone(self) -> None:
        for issuer in ("https://auth.example.com/realms/papaia", "https://host.docker.internal:8443/realms/papaia"):
            with self.subTest(issuer=issuer):
                self.assertEqual(self.start(issuer), [])
                self.assertEqual(self.ports.read_bytes(), PORTS.encode())


if __name__ == "__main__":
    unittest.main()
