"""The /tmp of nginx services; run with `python -m unittest discover -s tools`.

nginx' master runs as root and its workers as the unprivileged user `nginx`. A worker
writes request bodies and large upstream responses to temp paths below /tmp; when /tmp
is a tmpfs without the execute bit for others (mode 0700), the worker cannot reach them
and every response larger than the proxy buffers fails (Fidonis/papaia-addons#138).
"""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def tmpfs_mode(entry: str) -> int | None:
    """The mode of a short-syntax tmpfs entry `/tmp:mode=0711,size=16m`, None without."""
    _target, _sep, options = entry.partition(":")
    for option in options.split(","):
        key, _sep, value = option.partition("=")
        if key == "mode":
            return int(value, 8)
    return None


class NginxTmp(unittest.TestCase):
    def test_nginx_workers_can_pass_through_tmp(self) -> None:
        checked = 0
        for path in sorted(REPO_ROOT.glob("*/docker-compose.yml")):
            services = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("services") or {}
            for name, body in services.items():
                body = body or {}
                if "nginx" not in str(body.get("image", "")) or body.get("user"):
                    continue  # not nginx, or every process runs as one user
                entries = body.get("tmpfs") or []
                for entry in [entries] if isinstance(entries, str) else entries:
                    if entry.split(":")[0] != "/tmp":
                        continue
                    mode = tmpfs_mode(entry)
                    with self.subTest(service=f"{path.parent.name}/{name}"):
                        # Without a mode the tmpfs is 1777; else others need x.
                        self.assertTrue(mode is None or mode & 0o001,
                                        f"/tmp mode {mode:o}: nginx' workers cannot reach "
                                        "their temp paths")
                    checked += 1
        self.assertGreater(checked, 0, "no nginx service with a /tmp tmpfs found")

    def test_mode_parsing(self) -> None:
        self.assertEqual(tmpfs_mode("/tmp:mode=0711,size=16m"), 0o711)
        self.assertIsNone(tmpfs_mode("/tmp"))


if __name__ == "__main__":
    unittest.main()
