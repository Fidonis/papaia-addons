"""Install the qdrant and qdrant-connect add-ons on a core checkout and read what the core rendered.

Both add-ons declare the tool server `qdrant.collections` in `exposes:` (contract
generation 7) and are modules of the suite, so the core generates the chat entry, the
audience mapper on the `librechat` client and the resource-server client from that entry.
This test holds both add-ons to that: after `addon install` the catalog lists the entry as
`trust: platform`, the rendered LibreChat configuration lists `mcp-qdrant` from the core's
generated layer, the rendered realm maps the audience, the add-ons ship no file of the old
format, and `addon check` reports them compatible.

It needs a checkout of the core (papaia 1.16.0 or newer, with its tool environment) and
runs only when the variable names one:

    PAPAIA_CORE_CHECKOUT=/path/to/papaia python3 -m unittest discover -s tools \\
        -p test_qdrant_core_install.py

Like tools/test_paperless_core_install.py, everything happens in a temporary directory:
no container is started, no port is published, no secret is printed.
"""

from __future__ import annotations

import unittest

from test_paperless_core_install import CORE, REPO_ROOT, install_on_core

AUDIENCE = "mcp-qdrant"
SERVER_URL = "http://qdrant-mcp:8000/mcp"
DATA_CLASSES = ("public", "internal", "partner_contact", "personal", "employee",
                "confidential", "special", "professional_secret")


class _QdrantOnTheCore:
    """The checks both add-ons share; the subclasses name the add-on directory."""

    addon: str
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = install_on_core(cls, REPO_ROOT / cls.addon)

    def test_setup_install_and_check_succeed(self) -> None:
        self.assertEqual(self.result["setup"], 0)
        self.assertEqual(self.result["install"], 0)
        self.assertEqual(self.result["check"], 0)

    def test_the_catalog_lists_the_entry_as_a_module_of_the_suite(self) -> None:
        self.assertEqual(self.result["trust"], "platform")
        self.assertEqual(self.result["address"], SERVER_URL)

    def test_chat_lists_the_server_from_the_core_rendered_layer(self) -> None:
        servers = self.result["servers"]
        self.assertIn(AUDIENCE, servers)
        self.assertEqual(servers[AUDIENCE]["url"], SERVER_URL)
        self.assertEqual(servers[AUDIENCE]["type"], "streamable-http")
        headers = dict(servers[AUDIENCE]["headers"])
        # A core may name the chat's route class on this entry; which class it is depends
        # on the models of the installation.
        route_class = headers.pop("X-Papaia-Route-Class", None)
        if route_class is not None:
            self.assertIn(route_class, DATA_CLASSES)
        self.assertEqual(headers, {"Authorization": "Bearer {{LIBRECHAT_OPENID_ACCESS_TOKEN}}"})
        self.assertFalse(servers[AUDIENCE]["startup"])
        self.assertIn("http://qdrant-mcp:8000", self.result["allowed"])
        # The entry of the old fragment is gone: one server per audience, no second name.
        self.assertNotIn("Qdrant", servers)
        self.assertEqual([k for k, v in servers.items() if v.get("url") == SERVER_URL], [AUDIENCE])

    def test_the_audience_mapper_exists_on_the_librechat_client(self) -> None:
        mapper = self.result["mappers"].get(f"{AUDIENCE}-audience")
        self.assertIsNotNone(mapper)
        self.assertEqual(mapper["protocolMapper"], "oidc-audience-mapper")
        self.assertEqual(mapper["config"]["included.client.audience"], AUDIENCE)
        self.assertEqual(mapper["config"]["access.token.claim"], "true")

    def test_no_file_of_the_old_format_remains(self) -> None:
        self.assertEqual(self.result["addon_manifest_dirs"], [])
        # Only the role export of the manual step stays with the add-on.
        self.assertEqual(
            self.result["addon_integration_files"],
            ["integration/infra/keycloak/qdrant-admin-role.json"],
        )
        self.assertFalse(
            [line for line in self.result["install_out"] if "add protocol mapper" in line.lower()],
            self.result["install_out"],
        )


@unittest.skipUnless(CORE, "set PAPAIA_CORE_CHECKOUT to a core checkout to run this test")
class QdrantOnTheCoreTests(_QdrantOnTheCore, unittest.TestCase):
    addon = "qdrant"


@unittest.skipUnless(CORE, "set PAPAIA_CORE_CHECKOUT to a core checkout to run this test")
class QdrantConnectOnTheCoreTests(_QdrantOnTheCore, unittest.TestCase):
    addon = "qdrant-connect"


if __name__ == "__main__":
    unittest.main()
