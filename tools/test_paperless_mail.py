"""Outgoing mail of the paperless add-on; run with `python -m unittest discover -s tools`.

The operator sets the mail server in the add-on's .env; the compose file must not
override those values, and the README must say why the core's relay is not used.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"


class Mail(unittest.TestCase):
    def setUp(self) -> None:
        compose = yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))
        self.services = compose["services"]
        self.manifest = yaml.safe_load((ADDON / "papaia-app.yaml").read_text(encoding="utf-8"))

    def test_the_env_decides_the_mail_server(self) -> None:
        paperless = self.services["paperless"]
        self.assertFalse([k for k in paperless["environment"] if k.startswith("PAPERLESS_EMAIL_")])
        self.assertEqual(paperless["env_file"], [{"path": "./.env", "required": False}])

    def test_the_relay_is_not_attached_where_it_cannot_reach_paperless(self) -> None:
        self.assertNotIn("smtp-relay", self.manifest["networks"]["attach"])

    def test_the_readme_names_the_gap(self) -> None:
        readme = (ADDON / "README.md").read_text(encoding="utf-8")
        section = readme[readme.index("## Mail"):readme.index("## Language-model features")]
        for text in ("PAPERLESS_EMAIL_HOST", "smtp-relay", "papaia-paperless-front"):
            self.assertIn(text, section)


if __name__ == "__main__":
    unittest.main()
