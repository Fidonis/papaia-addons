"""The add-on `.env` as Compose reads it; run with `python -m unittest discover -s tools`.

The core's minimum is Compose 2.20.0, which reads `env_file` only in the short form
(`- ./.env`); the long form with `path`/`required` needs Compose 2.24. `papaia-ctl addon
install` lists the images before the first start with a stand-in `.env` filled from the
`.env.example` keys. A service that must not run without its values names one that
Compose interpolation requires (`${KEY:?message}`).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

# Add-on -> keys whose `${KEY:?...}` stops `up` without the materialized `.env`.
REQUIRED_AT_START = {
    "paperless": {"PAPERLESS_SECRET_KEY"},
}


def compose_files() -> list[Path]:
    return sorted(REPO_ROOT.glob("*/docker-compose.yml"))


def env_file_entries(service: dict) -> list:
    entries = service.get("env_file")
    if entries is None:
        return []
    return entries if isinstance(entries, list) else [entries]


# Add-ons that used the long form before this rule (Compose 2.24 or newer); not changed.
LONG_FORM_BEFORE = {"qdrant-ingest"}


class EnvFileForCompose220(unittest.TestCase):
    def test_every_env_file_entry_is_the_short_form(self) -> None:
        checked = 0
        for path in compose_files():
            if path.parent.name in LONG_FORM_BEFORE:
                continue
            services = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("services") or {}
            for name, body in services.items():
                for entry in env_file_entries(body or {}):
                    where = f"{path.parent.name}/{name}"
                    with self.subTest(service=where):
                        self.assertIsInstance(
                            entry, str,
                            f"{where}: env_file entry {entry!r} needs Compose 2.24; the core's "
                            "minimum is 2.20.0, use `- ./.env`",
                        )
                        checked += 1
        self.assertGreater(checked, 0, "no env_file entry found; the test reads nothing")

    def test_a_start_without_the_env_fails_loudly(self) -> None:
        for addon, keys in REQUIRED_AT_START.items():
            text = (REPO_ROOT / addon / "docker-compose.yml").read_text(encoding="utf-8")
            for key in keys:
                with self.subTest(addon=addon, key=key):
                    self.assertRegex(text, r"\$\{" + re.escape(key) + r":\?[^}]+\}")


if __name__ == "__main__":
    unittest.main()
