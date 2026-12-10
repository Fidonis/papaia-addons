"""The add-on `.env` as Compose reads it; run with `python -m unittest discover -s tools`.

`papaia-ctl addon install` lists an add-on's images with `docker compose config --images`
before `addon start` has copied the bundle `.env` into the add-on directory. An
`env_file: ./.env` in the short form is required by Compose, so the listing, and with it
the install, fails. Every service therefore names `./.env` in the long form with
`required: false`. A service that must not run without its `.env` then needs a value that
Compose interpolation requires (`${KEY:?message}`): the install listing fills it from the
`.env.example` keys, `up` from the materialized `.env`, so only a start without the
`.env` stops.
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


class EnvFileIsOptional(unittest.TestCase):
    def test_every_dot_env_entry_is_long_form_and_not_required(self) -> None:
        checked = 0
        for path in compose_files():
            services = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("services") or {}
            for name, body in services.items():
                for entry in env_file_entries(body or {}):
                    where = f"{path.parent.name}/{name}"
                    with self.subTest(service=where):
                        self.assertIsInstance(
                            entry, dict,
                            f"{where}: env_file entry {entry!r} is required by Compose; "
                            "use `- path: ./.env` with `required: false`",
                        )
                        if entry.get("path") in ("./.env", ".env"):
                            self.assertIs(entry.get("required"), False, where)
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
