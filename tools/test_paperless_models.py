"""The paperless add-on's way to the model gateway; run with
`python -m unittest discover -s tools`.

Paperless-ngx's language-model features reach only the core's model gateway, on an internal
network the manifest declares under `networks.isolated`, with the module key the core
issues for the declared needs, and stay off unless the operator switches them on.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
MODEL_NET = "paperless-model-net"
MODEL_NET_NAME = "${PAPAIA_PROJECT:-papaia}-paperless-model-net"


def load(name: str) -> dict:
    return yaml.safe_load((ADDON / name).read_text(encoding="utf-8"))


class ModelGateway(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = load("papaia-app.yaml")
        self.compose = load("docker-compose.yml")
        self.paperless = self.compose["services"]["paperless"]

    def test_needs_name_core_aliases_with_the_highest_class(self) -> None:
        entry = self.manifest["exposes"][0]
        self.assertEqual(entry["id"], "paperless.documents")
        needs = {n["alias"]: n for n in entry["models"]["needs"]}
        self.assertEqual(set(needs), {"papaia-chat", "papaia-embed"})
        self.assertEqual(needs["papaia-chat"]["features"], ["chat"])
        self.assertEqual(needs["papaia-embed"]["features"], ["embeddings"])
        for need in needs.values():
            self.assertEqual(need["max_class"], "professional_secret")
            self.assertGreaterEqual(need["min_context"], 1024)

    def test_the_isolated_network_is_internal_and_only_the_model_gateway_is_attached(self) -> None:
        isolated = self.manifest["networks"]["isolated"]
        self.assertEqual(isolated, [{"network": MODEL_NET_NAME, "attach": ["model-gateway"]}])
        network = self.compose["networks"][MODEL_NET]
        self.assertIs(network["internal"], True)
        self.assertEqual(network["name"], MODEL_NET_NAME)

    def test_only_paperless_joins_the_model_network(self) -> None:
        members = {name for name, body in self.compose["services"].items()
                   if MODEL_NET in (body.get("networks") or [])}
        self.assertEqual(members, {"paperless"})

    def test_off_by_default_and_wired_to_the_gateway(self) -> None:
        env = self.paperless["environment"]
        self.assertEqual(env["PAPERLESS_AI_ENABLED"], "${PAPERLESS_AI_ENABLED:-false}")
        for key in ("PAPERLESS_AI_LLM_ENDPOINT", "PAPERLESS_AI_LLM_EMBEDDING_ENDPOINT"):
            self.assertIn("${PAPAIA_MODEL_GATEWAY_URL:-http://model-gateway:4000}/v1", env[key])
        for key in ("PAPERLESS_AI_LLM_API_KEY", "PAPERLESS_AI_LLM_EMBEDDING_API_KEY"):
            self.assertIn("${PAPAIA_MODEL_KEY:-}", env[key])
        self.assertIn("papaia-chat", env["PAPERLESS_AI_LLM_MODEL"])
        self.assertIn("papaia-embed", env["PAPERLESS_AI_LLM_EMBEDDING_MODEL"])

    def test_the_env_example_keeps_the_features_off_and_the_key_empty(self) -> None:
        # Only the appended lines are inspected: the keys and their values.
        text = (ADDON / ".env.example").read_text(encoding="utf-8")
        self.assertRegex(text, re.compile(r"^PAPERLESS_AI_ENABLED=false$", re.MULTILINE))
        self.assertRegex(text, re.compile(r"^PAPAIA_MODEL_KEY=$", re.MULTILINE))

    def test_the_prompt_accepts_only_true_or_false(self) -> None:
        pattern = re.compile(self.manifest["env_prompts"]["PAPERLESS_AI_ENABLED"]["pattern"])
        self.assertTrue(pattern.fullmatch("false"))
        self.assertTrue(pattern.fullmatch("true"))
        self.assertFalse(pattern.fullmatch("yes"))


if __name__ == "__main__":
    unittest.main()
