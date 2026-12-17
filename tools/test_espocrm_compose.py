"""What the Compose file of the espocrm add-on mounts for its tool server."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parent.parent / "espocrm" / "docker-compose.yml"


class UpdateSignal(unittest.TestCase):
    def test_the_audit_outbox_sees_the_state_folder_of_the_core(self) -> None:
        service = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["espocrm-mcp"]
        target = service["environment"]["PAPAIA_HALT_DIR"]
        (mount,) = [v for v in service["volumes"] if isinstance(v, dict) and v["target"] == target]
        # The folder and not a file in it, read-only, and never created by Compose.
        self.assertEqual(mount, {
            "type": "bind", "source": "${PAPAIA_CONFIG_DIR}/state", "target": "/run/papaia-halt",
            "read_only": True, "bind": {"create_host_path": False},
        })


if __name__ == "__main__":
    unittest.main()
