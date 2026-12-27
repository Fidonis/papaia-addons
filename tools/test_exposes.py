"""Tests for tools/exposes.py; run with `python -m unittest discover -s tools`."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import components
import exposes

REPO_ROOT = Path(__file__).resolve().parent.parent

# The generation table of the core's ADDON_API file (papaia 1.14.0), rows 6 to 8,
# 11 to 16 and 21 to 24.
CORE_ADDON_API = """\
# Generations (all additive, so `min` stays 1). Binding meaning; the same table
# is ADDON_API_GENERATIONS in tools/lib/compat.py and in the contract snapshot.
#   6  `knowledge:` (ADR 0014)
#   7  `exposes:` (also `exposes.yaml` of core profiles), rendering of `services.json` and
#      `groups.json`, declared roles, exchange scopes `aud-<addon>`, service accounts,
#      `models.needs`; `keycloak`, `litellm`, `papaia-audit`, `papaia-egress` attachable
#      (ADR 0017, 0018)
#   8  `personal_settings:`; `me-web` and `prefs` attachable (ADR 0020)
#   11  `pki:`, internal TLS under the `kritis` security profile (ADR 0019, 0022)
#   12  add-on ingress `integration.nginx` (ADR 0023)
#   13  `volumes[]` with `backup: include|exclude` and a reason, read by `backup`
#   14  reserved `actions` `erasure-replay` and `post-restore`, run by `restore` before the
#      add-on starts
#   15  reserved `actions` `person-export`, `person-erase` and `transfer-ownership`, run by
#      `papaia-ctl person export|erase`
#   16  `networks.isolated`: internal add-on networks only `litellm` joins (ADR 0026)
#   21  soft docking onto the chat: an add-on that attaches a service of the profile
#      `librechat` stays compatible while the profile is off, without a warning; what
#      it brings for the chat (its network, tool server entry, chat content and
#      audience mappers) lies unused until the profile is switched on; `papaia-work-bff`
#      (profile `work`, the workplace) attachable
#   22  optional docking: `networks.join_addons[].optional` joins the network an add-on
#      offers only while that add-on is installed, active and offering it; the target
#      needs no `requires.addons` entry, and its absence is no warning
#   23  event signing secrets: `events.send` and `events.receive`; the core keeps one
#      secret per provider entry and receiver (`security/events/<entry>/<consumer>/`)
#      and renders it with the receiver's address into both bundles
#   24  module roles of the papaia-kit 0.4.0 register: an add-on may declare
#      `espocrm-user`, `espocrm-admin`, `paperless-user` and `paperless-admin` in
#      `exposes[].roles`, and the realm sync creates them; the tool server client
#      `mcp-espocrm` and its exchange scope `aud-mcp-espocrm` come from the same register;
#      every exchange scope carries the flat `roles` claim, so a tool server can check the
#      module role of an exchanged token; every `mcp-*` audience of the register is an
#      audit source
#   32  `model-gateway`, the neutral name of the model gateway: `networks.attach` and
#      `networks.isolated` may name it, `http://model-gateway:4000` answers on every network
#      the gateway joins, and `PAPAIA_MODEL_GATEWAY_URL` carries its address (ADR 0026
#      addendum, docs/model-gateway.md)
current=24
min=1
"""

COMPOSE = """\
services:
  app:
    image: ${DEMO_IMAGE:-docker.io/example/demo:1.2.3}
    volumes:
      - demo-data:/data
  app-mcp:
    image: ${DEMO_MCP_IMAGE:-docker.io/example/demo-mcp:0.1.0}
  queue:
    image: ${DEMO_QUEUE_IMAGE:-docker.io/example/queue:2.0.0}
    volumes:
      - demo-queue:/queue
volumes:
  demo-data:
  demo-queue:
"""

MANIFEST = """\
name: demo
version: 1.0.0
requires:
  # Generations, as in the core's table:
  #   7  `exposes:` (also `exposes.yaml` of core profiles), rendering of `services.json` and
  #      `groups.json`, declared roles, exchange scopes `aud-<addon>`, service accounts,
  #      `models.needs`; `keycloak`, `litellm`, `papaia-audit`, `papaia-egress` attachable
  #      (ADR 0017, 0018)
  #   12  add-on ingress `integration.nginx` (ADR 0023)
  addon_api: [12]
integration:
  keycloak:
    clients:
      - integration/demo.json
components:
  - id: demo
    name: Demo
    role: primary
    kind: upstream
    image_var: DEMO_IMAGE
    version: "1.2.3"
    source: https://example.com/demo
  - id: demo-mcp
    name: Demo MCP
    role: primary
    kind: fidonis
    image_var: DEMO_MCP_IMAGE
    version: "0.1.0"
    source: https://example.com/demo-mcp
  - id: queue
    name: Queue
    role: sidecar
    kind: upstream
    image_var: DEMO_QUEUE_IMAGE
    version: "2.0.0"
    source: https://example.com/queue
exposes:
  - id: demo.items
    kind: mcp
    title: {de: "Demo", en: "Demo"}
    address: {service: app-mcp, port: 8000, path: /mcp}
    audience: mcp-demo
    identity: [person]
    standard_operations: [describe_access, check_access]
    operations:
      - name: get_item
        version: 1
        title: {de: "Lesen", en: "Read"}
        via: tools
        effect: read
        retry: safe
        input_schema:
          type: object
          additionalProperties: false
          required: [id]
          properties:
            id: {type: integer, minimum: 1}
        output_schema: {type: object}
        data_class_max: internal
        resource: {type: item, id_field: id}
        rights_check: server
      - name: describe_access
        version: 1
        title: {de: "Rechte", en: "Access"}
        via: tools
        effect: read
        retry: safe
        input_schema: {type: object, additionalProperties: false}
        output_schema: {type: object}
        data_class_max: internal
        rights_check: server
      - name: check_access
        version: 1
        title: {de: "Prüfen", en: "Check"}
        via: tools
        effect: check
        retry: safe
        input_schema:
          type: object
          additionalProperties: false
          required: [resources, right]
          properties:
            resources: {type: array, maxItems: 100}
            right: {enum: [read, write, delete]}
        output_schema: {type: object}
        data_class_max: internal
        resource: {type: item, id_field: resources}
        rights_check: server
    requires:
      addon_api: [12]
    volumes:
      - name: demo-data
        backup: include
      - name: demo-queue
        backup: exclude
        reason: {de: "Warteschlange", en: "Queue"}
    export:
      exit: {format: demo.export/1, schema: schemas/demo-export-1.json}
    storage:
      personal_data: true
      retention: {until: deleted_by_person}
      categories:
        - id: items
          title: {de: "Einträge", en: "Items"}
          purpose: {de: "Ablage", en: "Filing"}
          legal_basis: {de: "Art. 6 Abs. 1 lit. f DSGVO", en: "Art. 6(1)(f) GDPR"}
          retention: {until: deleted_by_person}
          data_class: internal
          erasure: person_erase
      secrets:
        - {kind: database, location: demo-data}
"""

ENV = """\
# DEMO_IMAGE=docker.io/example/demo:1.2.3
# DEMO_MCP_IMAGE=docker.io/example/demo-mcp:0.1.0
# DEMO_QUEUE_IMAGE=docker.io/example/queue:2.0.0
"""

CHANGELOG = "# Changelog\n\n## [1.0.0] - 2026-01-01\n\n### Added\n- First release.\n"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def make_addon(root: Path, manifest: str = MANIFEST, compose: str = COMPOSE) -> Path:
    addon = root / "demo"
    write(addon / components.MANIFEST, manifest)
    write(addon / components.COMPOSE, compose)
    write(addon / components.ENV_EXAMPLE, ENV)
    write(addon / components.CHANGELOG, CHANGELOG)
    # The sign-in client of the web interface; the core creates the tool server's
    # resource-server client `mcp-demo` from `exposes:`.
    write(addon / "integration/demo.json", json.dumps({"clientId": "demo"}) + "\n")
    write(addon / "schemas/demo-export-1.json", json.dumps({"type": "object"}) + "\n")
    listed = components.load_manifest(addon).get("components") or []
    write(addon / components.README, "# demo\n\n" + components.render_block(listed) + "\n")
    return addon


class FixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def problems(self, manifest: str = MANIFEST, compose: str = COMPOSE) -> list[str]:
        return components.check_addon(make_addon(self.root, manifest, compose))

    def assertReported(self, needle: str, manifest: str = MANIFEST, compose: str = COMPOSE) -> None:
        problems = self.problems(manifest, compose)
        self.assertTrue(any(needle in p for p in problems), problems)

    def test_consistent_addon_passes(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_manifest_without_exposes_is_left_to_its_own_migration(self) -> None:
        legacy = MANIFEST.split("exposes:\n", 1)[0].replace("  addon_api: [12]\n", "  addon_api: 2\n")
        self.assertEqual(self.problems(legacy), [])

    def test_undecided_marker_is_rejected_in_any_manifest(self) -> None:
        legacy = MANIFEST.split("exposes:\n", 1)[0]
        self.assertReported("@UNDECIDED@", legacy + "papaia_compat: \"@UNDECIDED@\"\n")

    def test_exposes_needs_a_list_of_generations_from_seven(self) -> None:
        self.assertReported(
            "requires.addon_api", MANIFEST.replace("  addon_api: [12]\n", "  addon_api: 2\n", 1)
        )
        self.assertReported(
            "requires.addon_api", MANIFEST.replace("  addon_api: [12]\n", "  addon_api: [6]\n", 1)
        )

    def test_entry_requires_must_equal_the_manifest_requires(self) -> None:
        self.assertReported(
            "demo.items: requires.addon_api",
            MANIFEST.replace("    requires:\n      addon_api: [12]\n", "    requires:\n      addon_api: [7]\n"),
        )

    def test_entry_without_requires_is_reported(self) -> None:
        manifest = MANIFEST.replace("    requires:\n      addon_api: [12]\n", "")
        self.assertNotEqual(manifest, MANIFEST)
        self.assertReported("demo.items: requires.addon_api", manifest)

    def test_every_declared_generation_needs_its_meaning_in_a_comment(self) -> None:
        self.assertReported(
            "generation 12",
            MANIFEST.replace("  #   12  add-on ingress `integration.nginx` (ADR 0023)\n", ""),
        )

    def test_address_service_must_be_a_compose_service(self) -> None:
        self.assertReported(
            "address.service `demo-mcp`", MANIFEST.replace("service: app-mcp", "service: demo-mcp")
        )

    def test_client_of_the_audience_is_left_to_the_core(self) -> None:
        # The core creates the resource-server client of every declared audience; a
        # shipped copy would be a second description of it.
        manifest = MANIFEST.replace("integration/demo.json", "integration/mcp-demo.json", 1)
        addon = make_addon(self.root, manifest)
        write(addon / "integration/mcp-demo.json", json.dumps({"clientId": "mcp-demo"}) + "\n")
        problems = components.check_addon(addon)
        self.assertTrue(
            any("demo.items: ships the Keycloak client `mcp-demo`" in p for p in problems), problems
        )

    def test_chat_fragment_is_left_to_the_core(self) -> None:
        manifest = MANIFEST.replace(
            "components:\n", "  librechat: integration/librechat.yaml\ncomponents:\n", 1
        )
        addon = make_addon(self.root, manifest)
        write(addon / "integration/librechat.yaml", "mcpServers: {}\n")
        problems = components.check_addon(addon)
        self.assertTrue(
            any("demo.items: ships a LibreChat fragment" in p for p in problems), problems
        )

    def test_audience_mapper_is_left_to_the_core(self) -> None:
        manifest = MANIFEST.replace(
            "components:\n",
            "    client_mappers:\n      librechat:\n        - integration/mapper.json\ncomponents:\n",
            1,
        )
        addon = make_addon(self.root, manifest)
        mapper = {
            "name": "mcp-demo-audience",
            "protocolMapper": "oidc-audience-mapper",
            "config": {"included.client.audience": "mcp-demo"},
        }
        write(addon / "integration/mapper.json", json.dumps(mapper) + "\n")
        problems = components.check_addon(addon)
        self.assertTrue(
            any("demo.items: ships the audience mapper of `mcp-demo`" in p for p in problems),
            problems,
        )

    def test_mapper_of_another_audience_stays_allowed(self) -> None:
        manifest = MANIFEST.replace(
            "components:\n",
            "    client_mappers:\n      librechat:\n        - integration/mapper.json\ncomponents:\n",
            1,
        )
        addon = make_addon(self.root, manifest)
        mapper = {"protocolMapper": "oidc-audience-mapper", "config": {"included.client.audience": "x"}}
        write(addon / "integration/mapper.json", json.dumps(mapper) + "\n")
        self.assertEqual(components.check_addon(addon), [])

    def test_operation_names_are_unique(self) -> None:
        self.assertReported(
            "operation `get_item` is declared twice", MANIFEST.replace("name: describe_access", "name: get_item")
        )

    def test_id_field_must_be_an_input_property(self) -> None:
        self.assertReported(
            "resource.id_field `item_id`", MANIFEST.replace("id_field: id}", "id_field: item_id}")
        )

    def test_every_named_volume_is_one_backup_item(self) -> None:
        missing = MANIFEST.replace(
            "      - name: demo-queue\n        backup: exclude\n        reason: {de: \"Warteschlange\", en: \"Queue\"}\n",
            "",
        )
        self.assertReported("volume `demo-queue` has no entry", missing)
        self.assertReported(
            "volumes[] names `demo-cache`", MANIFEST.replace("name: demo-queue", "name: demo-cache")
        )

    def test_secret_location_must_be_a_volume(self) -> None:
        self.assertReported(
            "storage.secrets[].location `demo-keys`",
            MANIFEST.replace("location: demo-data}", "location: demo-keys}"),
        )

    def test_exit_export_schema_must_exist(self) -> None:
        self.assertReported(
            "export.exit.schema `schemas/missing.json`",
            MANIFEST.replace("schemas/demo-export-1.json", "schemas/missing.json"),
        )

    def test_entry_ids_are_unique(self) -> None:
        entry = MANIFEST.split("exposes:\n", 1)[1]
        self.assertReported("`demo.items` is declared twice", MANIFEST + entry)


class GenerationTableTests(unittest.TestCase):
    def test_core_table_is_parsed_with_continuation_lines(self) -> None:
        table = exposes.core_generations(CORE_ADDON_API)
        self.assertEqual(sorted(table), [6, 7, 8, 11, 12, 13, 14, 15, 16, 21, 22, 23, 24, 32])
        self.assertTrue(table[7].startswith("`exposes:` (also"))
        self.assertTrue(table[7].endswith("attachable (ADR 0017, 0018)"))

    def test_manifest_comments_equal_the_core_table(self) -> None:
        self.assertEqual(exposes.compare_generations(MANIFEST, CORE_ADDON_API), [])

    def test_differing_meaning_is_reported(self) -> None:
        changed = MANIFEST.replace("add-on ingress", "ingress for add-ons")
        problems = exposes.compare_generations(changed, CORE_ADDON_API)
        self.assertTrue(any("generation 12" in p for p in problems), problems)

    def test_generation_unknown_to_the_core_is_reported(self) -> None:
        problems = exposes.compare_generations(MANIFEST, CORE_ADDON_API.replace("#   12", "#   13"))
        self.assertTrue(any("generation 12" in p for p in problems), problems)

    def test_cli_compares_against_a_core_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp) / "core"
            write(core / "ADDON_API", CORE_ADDON_API)
            addon = make_addon(Path(tmp))
            self.assertEqual(exposes.main(["--root", tmp, "generations", "--core", str(core)]), 0)
            write(core / "ADDON_API", CORE_ADDON_API.replace("(ADR 0023)", "(ADR 0099)"))
            self.assertEqual(exposes.main(["--root", tmp, "generations", "--core", str(core)]), 1)
            self.assertTrue(addon.is_dir())


class PaperlessTests(unittest.TestCase):
    """The paperless add-on is described once, in `exposes:`."""

    def setUp(self) -> None:
        self.path = REPO_ROOT / "paperless"
        self.manifest = components.load_manifest(self.path)
        self.text = (self.path / components.MANIFEST).read_text(encoding="utf-8")

    def entries(self) -> dict:
        entries = self.manifest.get("exposes")
        self.assertIsInstance(entries, list)
        return {e["id"]: e for e in entries}

    def entry(self) -> dict:
        return self.entries()["paperless.documents"]

    def test_manifest_and_files_agree(self) -> None:
        self.assertEqual(components.check_addon(self.path), [])

    def test_declares_the_tool_server_and_the_web_interface(self) -> None:
        self.assertEqual(list(self.entries()), ["paperless.documents", "paperless.web"])

    def test_requires_generation_thirty_two(self) -> None:
        self.assertEqual(self.manifest["requires"]["addon_api"], [32])
        for entry in self.entries().values():
            self.assertEqual(entry["requires"]["addon_api"], [32], entry["id"])
        self.assertEqual(self.manifest["papaia_compat"], ">=1.16.0")

    def test_generation_comments_equal_the_core_table(self) -> None:
        self.assertEqual(exposes.compare_generations(self.text, CORE_ADDON_API), [])
        self.assertEqual(
            sorted(exposes.generation_comments(self.text)), [6, 7, 8, 11, 12, 14, 15, 16, 21, 22, 23, 24, 32]
        )

    def test_every_operation_has_a_typed_output_schema(self) -> None:
        for op in self.entry()["operations"]:
            schema = op["output_schema"]
            self.assertEqual(schema["type"], "object", op["name"])
            self.assertTrue(schema.get("properties"), op["name"])
            self.assertTrue(schema.get("required"), op["name"])

    def test_shapes_the_server_builds_are_closed(self) -> None:
        # Paperless' own answers pass through and stay open for fields a later
        # Paperless adds; what the server builds itself is closed.
        ops = {op["name"]: op["output_schema"] for op in self.entry()["operations"]}
        closed = {name for name, schema in ops.items() if schema.get("additionalProperties") is False}
        self.assertEqual(closed, {
            "get_document_content", "download_document", "upload_document", "delete_document",
            "describe_access", "check_access", "list_custom_fields", "add_tags", "remove_tags",
        })
        page = ops["search_documents"]
        self.assertEqual(page["required"], ["count", "results"])
        self.assertEqual(page["properties"]["results"]["items"]["required"], ["id", "title"])

    def test_events_are_delivered_through_the_core(self) -> None:
        self.assertEqual(self.manifest["events"], {"send": [{
            "entry": "paperless.documents",
            "url_env": "PAPERLESS_EVENTS_TARGET_URL",
            "secret_env": "PAPERLESS_EVENTS_SECRET",
        }]})
        (dock,) = self.manifest["networks"]["join_addons"]
        self.assertEqual(dock, {
            "addon": "papaia-flow",
            "services": ["paperless-bridge"],
            "network": "${PAPAIA_PROJECT:-papaia}-papaia-flow-modules",
            "optional": True,
        })
        for key in ("PAPERLESS_EVENTS_TARGET_URL", "PAPERLESS_EVENTS_SECRET"):
            self.assertIs(self.manifest["env_prompts"][key].get("optional"), True, key)
        notes = " ".join(self.manifest["install_notes"])
        self.assertNotIn("COMPOSE_PROFILES=events", notes)

    def test_the_tool_server_delivers_audit_rows_to_the_core(self) -> None:
        self.assertIn("papaia-audit", self.manifest["networks"]["attach"])
        compose = exposes.compose_file(self.path)
        mcp = compose["services"]["paperless-mcp"]
        env = mcp["environment"]
        # The audit certificate comes from the core's ingest CA, never from the
        # platform PKI folder, which serves the personal area only.
        self.assertTrue(all("/run/papaia/tls" not in env[k] for k in env if k.startswith("AUDIT_")))
        # The settings of the kit's audit writer in paperless-mcp-rbac.
        self.assertEqual(env["AUDIT_WRITER"], "mcp-paperless")
        self.assertEqual(env["AUDIT_URL"], "https://papaia-audit:8443/v1/ingest")
        self.assertEqual(env["AUDIT_OUTBOX_FILE"], "/var/lib/paperless-mcp/audit/outbox.sqlite3")
        for key, name in (("AUDIT_CERT_FILE", "client.crt"), ("AUDIT_KEY_FILE", "client.key"),
                          ("AUDIT_CA_FILE", "ca.crt")):
            self.assertEqual(env[key], f"/run/papaia/audit/client/{name}", key)
        for old in ("AUDIT_SINK", "AUDIT_SOURCE", "AUDIT_OUTBOX", "AUDIT_INGEST_URL",
                    "AUDIT_CLIENT_DIR"):
            self.assertNotIn(old, env)
        # The volume holds the whole state folder the image prepares.
        self.assertIn("paperless-mcp-audit:/var/lib/paperless-mcp", mcp["volumes"])
        self.assertIn("paperless-mcp-audit-client:/run/papaia/audit:ro", mcp["volumes"])
        self.assertEqual(mcp["depends_on"]["paperless-mcp-audit-init"]["condition"],
                         "service_completed_successfully")
        init = compose["services"]["paperless-mcp-audit-init"]
        sources = [v["source"] for v in init["volumes"] if isinstance(v, dict)]
        # The folder of this one source, never the folder of every source.
        self.assertIn("${PAPAIA_CONFIG_DIR}/infra/audit/clients/mcp-paperless", sources)
        self.assertEqual(init["network_mode"], "none")
        self.assertEqual(init["cap_add"], ["CHOWN", "DAC_OVERRIDE"])
        # The copy lands where AUDIT_*_FILE point: /audit-copy/client in the
        # init step is /run/papaia/audit/client in paperless-mcp.
        self.assertIn("paperless-mcp-audit-client:/audit-copy", init["volumes"])
        self.assertEqual(init["command"][1], "/audit-copy/client")

    def test_the_tool_server_serves_the_personal_area(self) -> None:
        area = self.manifest["personal_settings"]
        self.assertEqual((area["api"], area["module"], area["groups"]), (1, "paperless", []))
        self.assertEqual(area["endpoint"], {
            "service": "paperless-mcp",
            "scheme": "https",
            "port": 8443,
            "base_path": "/api/v1/me/settings",
            "audience": "mcp-paperless",
        })
        self.assertEqual(area["data"], {
            "summary": "/api/v1/me/data/summary",
            "export": "/api/v1/me/data/export",
            "erasure": "none",
        })
        self.assertIn("me-web", self.manifest["networks"]["attach"])
        # The server certificate of the platform PKI, for the image's account.
        self.assertEqual(self.manifest["pki"], {"services": [
            {"name": "paperless-mcp", "uid": 999, "server": {"dns": ["paperless-mcp"]}},
        ]})
        mcp = exposes.compose_file(self.path)["services"]["paperless-mcp"]
        self.assertEqual(mcp["environment"]["ME_TLS_DIR"], "/run/papaia/tls")
        self.assertEqual(mcp["environment"]["ME_PORT"], "8443")
        (mount,) = [v for v in mcp["volumes"]
                    if isinstance(v, dict) and v["target"] == "/run/papaia/tls"]
        self.assertEqual(mount["source"], "${PAPAIA_CONFIG_DIR}/pki/paperless/paperless-mcp")
        self.assertIs(mount["read_only"], True)
        self.assertIs(mount["bind"]["create_host_path"], False)
        self.assertIn("paperless-front", mcp["networks"])

    def test_web_interface_entry(self) -> None:
        web = self.entries()["paperless.web"]
        self.assertEqual(web["kind"], "ui")
        self.assertEqual(web["identity"], ["person"])
        (item,) = web["ui"]
        self.assertEqual(item["host_key"], "documents")
        self.assertEqual(item["visible_for_roles"], ["paperless-user", "paperless-admin"])
        # Empty is fine: the core then takes PAPERLESS_PUBLIC_URL.
        self.assertIs(self.manifest["env_prompts"]["DOCUMENTS_HOST"].get("optional"), True)

    def test_tool_server_entry(self) -> None:
        entry = self.entry()
        self.assertEqual(entry["id"], "paperless.documents")
        self.assertEqual(entry["kind"], "mcp")
        self.assertEqual(entry["address"], {"service": "paperless-mcp", "port": 8000, "scheme": "http", "path": "/mcp"})
        self.assertEqual(entry["audience"], "mcp-paperless")
        self.assertEqual(entry["identity"], ["person", "service"])
        self.assertEqual(entry["standard_operations"], ["describe_access", "check_access"])

    def test_operations_cover_every_tool_of_the_server_with_its_effect(self) -> None:
        effects = {op["name"]: op["effect"] for op in self.entry()["operations"]}
        self.assertEqual(
            effects,
            {
                "search_documents": "read",
                "get_document": "read",
                "get_document_metadata": "read",
                "get_document_content": "read",
                "download_document": "read",
                "list_tags": "read",
                "list_correspondents": "read",
                "list_document_types": "read",
                "list_custom_fields": "read",
                "get_notes": "read",
                "upload_document": "write",
                "update_document": "write",
                "add_tags": "write",
                "remove_tags": "write",
                "delete_document": "delete",
                "add_note": "write",
                "create_tag": "write",
                "create_correspondent": "write",
                "describe_access": "read",
                "check_access": "check",
            },
        )

    def test_every_operation_declares_its_highest_data_class(self) -> None:
        for op in self.entry()["operations"]:
            self.assertIsInstance(op.get("data_class_max"), str, op["name"])
            self.assertEqual(op["input_schema"].get("additionalProperties"), False, op["name"])

    def test_content_operations_carry_the_highest_class_of_the_archive(self) -> None:
        # A general archive can hold Art. 9 GDPR data and secrets under
        # Section 203 StGB; Paperless enforces no class limit.
        ops = {op["name"]: op for op in self.entry()["operations"]}
        for name in (
            "search_documents",
            "get_document",
            "get_document_metadata",
            "get_document_content",
            "download_document",
            "get_notes",
            "upload_document",
            "update_document",
            "add_tags",
            "remove_tags",
            "add_note",
            "delete_document",
        ):
            self.assertEqual(ops[name]["data_class_max"], "professional_secret", name)
        classes = {c["id"]: c["data_class"] for c in self.entry()["storage"]["categories"]}
        self.assertEqual(classes["documents"], "professional_secret")
        self.assertEqual(classes["notes"], "professional_secret")

    def test_custom_field_items_reject_unknown_keys(self) -> None:
        ops = {op["name"]: op for op in self.entry()["operations"]}
        items = ops["update_document"]["input_schema"]["properties"]["custom_fields"]["items"]
        self.assertEqual(items.get("additionalProperties"), False)
        self.assertEqual(sorted(items.get("required", [])), ["field", "value"])
        self.assertEqual(sorted(items["properties"]), ["field", "value"])
        value = items["properties"]["value"]
        self.assertIsInstance(value.get("maxLength"), int)
        self.assertIsInstance(value.get("maxItems"), int)

    def test_ordering_is_a_field_name(self) -> None:
        ops = {op["name"]: op for op in self.entry()["operations"]}
        ordering = ops["search_documents"]["input_schema"]["properties"]["ordering"]
        self.assertEqual(ordering.get("pattern"), "^-?[a-z_]{1,40}$")

    def test_delete_is_confirmed_with_check_access(self) -> None:
        ops = {op["name"]: op for op in self.entry()["operations"]}
        self.assertEqual(ops["delete_document"]["rights_check"], "server_and_check_access")

    def test_backup_items_cover_every_named_volume(self) -> None:
        backup = {v["name"]: v["backup"] for v in self.entry()["volumes"]}
        self.assertEqual(
            backup,
            {
                "paperless-data": "include",
                "paperless-pgdata": "include",
                "paperless-valkeydata": "exclude",
                "paperless-gate-mcp": "exclude",
                "paperless-mcp-audit": "include",
                "paperless-mcp-audit-client": "exclude",
            },
        )

    def test_storage_declares_personal_data_and_an_exit_export(self) -> None:
        entry = self.entry()
        self.assertIs(entry["storage"]["personal_data"], True)
        self.assertEqual(
            {c["id"]: c["erasure"] for c in entry["storage"]["categories"]},
            {"accounts": "person_erase", "documents": "on_request", "notes": "person_erase",
             "settings": "person_erase", "history": "person_erase"},
        )
        # Documents are not erased with the person: transfer-ownership hands them
        # to a new owner, and the retention rule keeps them.
        documents = next(c for c in entry["storage"]["categories"] if c["id"] == "documents")
        self.assertEqual(documents["on_request"]["action"], "transfer-ownership")
        self.assertIn("person-erase", self.manifest["actions"])
        schema = self.path / entry["export"]["exit"]["schema"]
        self.assertTrue(schema.is_file())
        # The exit export (manifest.json of document_exporter) is a list of rows; the
        # person export is one object whose `manifest` holds rows of the same shape.
        shapes = json.loads(schema.read_text(encoding="utf-8"))["oneOf"]
        self.assertEqual([s["type"] for s in shapes], ["array", "object"])

    def test_declares_the_module_roles_and_no_service_accounts(self) -> None:
        entry = self.entry()
        self.assertEqual([r["name"] for r in entry["roles"]], ["paperless-user", "paperless-admin"])
        for key in ("service_accounts", "delegation", "downstream"):
            self.assertNotIn(key, entry)

    def test_declares_document_added_with_ids_only(self) -> None:
        (event,) = self.entry()["events"]
        self.assertEqual((event["name"], event["version"]), ("document.added", 1))
        self.assertEqual(event["data_class_max"], "internal")
        schema = event["payload_schema"]
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["properties"]), {"document_id"})
        self.assertEqual(schema["required"], ["document_id"])
        self.assertNotIn("$id", schema)

    def test_marks_the_identity_taken_from_a_header(self) -> None:
        # Paperless signs a person in from `X-Papaia-Remote-User`; the core never
        # publishes a port of a marked entry's service (exposes.v1 `header_identity`).
        entry = self.entry()
        self.assertIs(entry.get("header_identity"), True)
        self.assertIn("person", entry["identity"])

    def test_ships_no_description_the_core_generates(self) -> None:
        # Chat entry, audience mapper and the `mcp-paperless` resource-server client
        # come from `exposes:`; only the web sign-in client and the proxy host stay.
        integration = self.manifest["integration"]
        self.assertNotIn("librechat", integration)
        self.assertNotIn("client_mappers", integration["keycloak"])
        self.assertEqual(integration["keycloak"]["clients"], ["integration/infra/keycloak/paperless.json"])
        shipped = sorted(
            str(p.relative_to(self.path)) for p in (self.path / "integration").rglob("*") if p.is_file()
        )
        self.assertEqual(
            shipped,
            ["integration/infra/keycloak/paperless.json", "integration/infra/nginx/paperless.conf"],
        )

    def test_no_secret_is_asked_for_the_generated_client(self) -> None:
        # The core's resource-server client is bearer-only and has no secret.
        self.assertNotIn("KC_MCP_PAPERLESS_CLIENT_SECRET", self.manifest["env_prompts"])
        self.assertNotIn("KC_MCP_PAPERLESS_CLIENT_SECRET", self.manifest["env_replace_secrets"])
        env = (self.path / components.ENV_EXAMPLE).read_text(encoding="utf-8")
        self.assertNotIn("KC_MCP_PAPERLESS_CLIENT_SECRET", env)


class PaperlessConnectTests(unittest.TestCase):
    """paperless-connect describes the same tool server once, in `exposes:`."""

    def setUp(self) -> None:
        self.path = REPO_ROOT / "paperless-connect"
        self.manifest = components.load_manifest(self.path)
        self.text = (self.path / components.MANIFEST).read_text(encoding="utf-8")

    def entry(self) -> dict:
        entries = self.manifest.get("exposes")
        self.assertIsInstance(entries, list)
        self.assertEqual(len(entries), 1)
        return entries[0]

    def test_manifest_and_files_agree(self) -> None:
        self.assertEqual(components.check_addon(self.path), [])

    def test_requires_generation_twelve(self) -> None:
        self.assertEqual(self.manifest["requires"]["addon_api"], [12])
        self.assertEqual(self.entry()["requires"]["addon_api"], [12])
        self.assertEqual(self.manifest["papaia_compat"], ">=1.10.0")

    def test_generation_comments_equal_the_core_table(self) -> None:
        self.assertEqual(exposes.compare_generations(self.text, CORE_ADDON_API), [])
        self.assertEqual(sorted(exposes.generation_comments(self.text)), [6, 7, 12])

    def test_tool_server_entry_is_the_one_of_paperless(self) -> None:
        # The same tool server in front of another Paperless: a consumer binds to the
        # same id and audience whichever of the two add-ons is installed.
        entry = self.entry()
        self.assertEqual(entry["id"], "paperless.documents")
        self.assertEqual(entry["kind"], "mcp")
        self.assertEqual(entry["address"], {"service": "paperless-mcp", "port": 8000, "scheme": "http", "path": "/mcp"})
        self.assertEqual(entry["audience"], "mcp-paperless")
        self.assertEqual(entry["identity"], ["person", "service"])
        self.assertEqual(entry["standard_operations"], ["describe_access", "check_access"])

    def test_operations_equal_those_of_the_paperless_addon(self) -> None:
        # One tool server, one contract: the image versions may differ between the
        # two add-ons, the operations a consumer sees may not.
        self.assertEqual([c["id"] for c in self.manifest["components"]], ["paperless-mcp-rbac"])
        paperless = components.load_manifest(REPO_ROOT / "paperless")
        self.assertEqual(self.entry()["operations"], paperless["exposes"][0]["operations"])

    def test_the_tool_server_takes_no_identity_from_a_header(self) -> None:
        # paperless-mcp accepts only a verified bearer token; the header is read by the
        # existing Paperless, which this add-on does not run.
        self.assertIs(self.entry().get("header_identity"), False)

    def test_holds_no_data_of_its_own(self) -> None:
        entry = self.entry()
        self.assertEqual(entry["storage"], {"personal_data": False})
        self.assertNotIn("volumes", entry)
        self.assertNotIn("export", entry)
        compose = exposes.compose_file(self.path)
        self.assertFalse(compose.get("volumes"))

    def test_declares_no_roles_events_or_service_accounts(self) -> None:
        entry = self.entry()
        for key in ("roles", "events", "service_accounts", "delegation", "downstream"):
            self.assertNotIn(key, entry)

    def test_ships_no_description_the_core_generates(self) -> None:
        # The `mcp-paperless` resource-server client comes from `exposes:`; the add-on
        # ships no chat entry or mapper, no web sign-in client and no proxy host.
        self.assertNotIn("integration", self.manifest)
        self.assertFalse((self.path / "integration").exists())

    def test_puts_no_chat_on_its_network(self) -> None:
        # The add-on stays outside the suite: the chat reaches it only through the
        # core's chat relay after the operator opt-in, never over a network of its own
        # (the core refuses the opt-in for an add-on that attaches librechat).
        networks = self.manifest["networks"]
        self.assertEqual(networks["app_network"], "${PAPAIA_PROJECT:-papaia}-paperless-connect-net")
        self.assertNotIn("librechat", networks.get("attach") or [])
        for isolated in networks.get("isolated") or []:
            self.assertNotIn("librechat", isolated.get("attach") or [])

    def test_operator_docs_name_the_proxy_of_the_customer(self) -> None:
        readme = (self.path / "README.md").read_text(encoding="utf-8")
        # The contract is older (papaia_compat), the pinned server image needs this core.
        self.assertIn("papaia ≥ 1.14.0", readme)
        self.assertIn("not part of the acceptance", readme)
        self.assertNotIn("librechat-audience-mapper.json", readme)
        self.assertNotIn("mcp-paperless.json", readme)

    def test_operator_docs_offer_no_direct_chat_path(self) -> None:
        # No hand-made chat entry, audience mapper or network attachment: each would
        # bypass the operator opt-in of the core.
        readme = (self.path / "README.md").read_text(encoding="utf-8")
        self.assertIn("`trust: addon`", readme)
        self.assertIn("papaia-ctl addon chat allow paperless-connect", readme)
        self.assertNotIn("mcp-paperless-audience", readme)
        self.assertNotIn("mcpServers:", readme)
        self.assertNotIn("  librechat:\n    networks:", readme)
        env = (self.path / ".env.example").read_text(encoding="utf-8")
        self.assertNotIn("mcp-paperless-audience", env)
        hint = self.manifest["env_prompts"]["PAPERLESS_MCP_OIDC_AUDIENCE"]["hint"]
        self.assertNotIn("LibreChat token", hint)

    def chat_access_section(self) -> str:
        readme = (self.path / "README.md").read_text(encoding="utf-8")
        start = readme.index("### Chat access (operator opt-in)")
        end = readme.index("\n## ", start)
        return readme[start:end]

    def test_operator_docs_walk_through_the_chat_opt_in(self) -> None:
        # The steps an operator runs, what the chat then reaches and how to withdraw it.
        section = self.chat_access_section()
        for step in (
            "papaia-ctl addon chat allow paperless-connect",
            "--approve=mcp-paperless",
            "second host account",
            "papaia-ctl addon chat list",
            "papaia-ctl start",
            "papaia-ctl addon chat revoke paperless-connect",
        ):
            self.assertIn(step, section)
        self.assertIn("http://papaia-chat-relay:8080/servers/mcp-paperless/mcp", section)
        self.assertIn("`professional_secret`", section)
        self.assertIn("never receives the shared chat token", section)
        self.assertIn("aud-mcp-paperless", section)
        # Every tool the chat can call after the opt-in is named with its effect.
        for op in self.entry()["operations"]:
            if op.get("via") == "tools":
                self.assertRegex(section, rf"\| `{op['name']}` \| {op['effect']} \|", op["name"])
        # The proxy of the customer stays in the picture: the opt-in changes nothing there.
        self.assertIn("X-Papaia-Remote-User", section)
        self.assertIn("[Prerequisites](#prerequisites)", section)

    def test_changelog_names_the_chat_opt_in_walkthrough(self) -> None:
        changelog = (self.path / "CHANGELOG.md").read_text(encoding="utf-8")
        # The section of 2.2.0, the version that brought the opt-in.
        start = changelog.index("\n## [2.2.0]") + 1
        section = changelog[start:changelog.index("\n## [", start)]
        self.assertIn("papaia-ctl addon chat revoke paperless-connect", section)
        self.assertIn("second host account", section)


class EspocrmTests(unittest.TestCase):
    """The tool server of the espocrm add-on delivers its audit rows to the core."""

    def setUp(self) -> None:
        self.path = REPO_ROOT / "espocrm"
        self.manifest = components.load_manifest(self.path)

    def test_manifest_and_files_agree(self) -> None:
        self.assertEqual(components.check_addon(self.path), [])

    def test_the_tool_server_delivers_audit_rows_to_the_core(self) -> None:
        self.assertIn("papaia-audit", self.manifest["networks"]["attach"])
        compose = exposes.compose_file(self.path)
        mcp = compose["services"]["espocrm-mcp"]
        env = mcp["environment"]
        # papaia-audit takes only writers of the certificate's source.
        self.assertEqual(env["AUDIT_SOURCE"], "mcp-espocrm")
        self.assertTrue(env["AUDIT_WRITER"].startswith("mcp-espocrm/"))
        self.assertEqual(env["AUDIT_INGEST_URL"], "https://papaia-audit:8443/v1/ingest")
        self.assertEqual(env["AUDIT_OUTBOX_FILE"], "/var/lib/espocrm-mcp/audit/outbox.sqlite3")
        self.assertEqual(env["AUDIT_CLIENT_DIR"], "/run/papaia/audit/client")
        # The settings of another writer are not read by espocrm-mcp-rbac.
        for other in ("AUDIT_URL", "AUDIT_CERT_FILE", "AUDIT_KEY_FILE", "AUDIT_CA_FILE",
                      "AUDIT_STDERR", "AUDIT_FILE"):
            self.assertNotIn(other, env)
        # The volume holds the whole state folder the image prepares.
        self.assertIn("espocrm-mcp-audit:/var/lib/espocrm-mcp", mcp["volumes"])
        self.assertIn("espocrm-mcp-audit-client:/run/papaia/audit:ro", mcp["volumes"])
        self.assertEqual(mcp["depends_on"]["espocrm-mcp-audit-init"]["condition"],
                         "service_completed_successfully")
        init = compose["services"]["espocrm-mcp-audit-init"]
        sources = [v["source"] for v in init["volumes"] if isinstance(v, dict)]
        # The folder of this one source, never the folder of every source.
        self.assertIn("${PAPAIA_CONFIG_DIR}/infra/audit/clients/mcp-espocrm", sources)
        self.assertEqual(init["network_mode"], "none")
        self.assertEqual(init["cap_add"], ["CHOWN", "DAC_OVERRIDE"])
        self.assertEqual(init["image"], mcp["image"])
        # The copy lands where AUDIT_CLIENT_DIR points: /audit-copy/client in the
        # init step is /run/papaia/audit/client in espocrm-mcp, for its uid 10001.
        self.assertIn("espocrm-mcp-audit-client:/audit-copy", init["volumes"])
        self.assertIn("espocrm-mcp-audit:/audit-state", init["volumes"])
        self.assertEqual(init["command"][1:], ["/audit-copy/client", "/audit-state", "10001:10001"])

    def test_the_outbox_is_kept_and_the_copy_is_not(self) -> None:
        entry = next(e for e in self.manifest["exposes"] if e["id"] == "espocrm.crm")
        backup = {v["name"]: v["backup"] for v in entry["volumes"]}
        self.assertEqual(backup["espocrm-mcp-audit"], "include")
        self.assertEqual(backup["espocrm-mcp-audit-client"], "exclude")


# The tools of qdrant-mcp-rbac by the effect the core declares for them.
QDRANT_EFFECTS = {
    "read": (
        "list_collections", "get_collection_info", "search_collection",
        "search_collection_by_text", "search_my_collections", "search_collection_by_keyword",
        "scroll_collection", "list_documents", "read_document", "outline_document",
        "check_quotes", "list_personal_documents", "search_personal_documents",
        "export_personal_documents", "export_personal_data", "list_acl", "refresh_acl",
        "describe_access",
    ),
    "write": (
        "upsert_points", "upsert_documents", "add_personal_document", "set_collection_class",
        "grant_access",
    ),
    "delete": (
        "delete_points", "delete_personal_document", "erase_personal_data", "revoke_access",
    ),
    "check": ("check_access",),
}


class QdrantTests(unittest.TestCase):
    """The two add-ons run qdrant-mcp-rbac and declare the same tools of it."""

    def operations(self, name: str) -> list:
        manifest = components.load_manifest(REPO_ROOT / name)
        entry = next(e for e in manifest["exposes"] if e["id"] == "qdrant.collections")
        return entry["operations"]

    def test_every_tool_of_the_server_is_declared_with_its_effect(self) -> None:
        declared = {o["name"]: o["effect"] for o in self.operations("qdrant")}
        expected = {name: effect for effect, names in QDRANT_EFFECTS.items() for name in names}
        self.assertEqual(declared, expected)

    def test_both_addons_declare_the_same_operations(self) -> None:
        self.assertEqual(self.operations("qdrant-connect"), self.operations("qdrant"))

    def server(self, name: str) -> dict:
        return exposes.compose_file(REPO_ROOT / name)["services"]["qdrant-mcp"]

    def test_the_server_applies_the_effects_of_the_confirmed_pairings(self) -> None:
        for name in ("qdrant", "qdrant-connect"):
            mcp = self.server(name)
            env = mcp["environment"]
            self.assertEqual(env["RBAC_CLIENT_EFFECTS"],
                             "${QDRANT_MCP_RBAC_CLIENT_EFFECTS:-librechat=rwdm}")
            self.assertEqual(env["RBAC_CLIENT_EFFECTS_FILE"],
                             "/run/papaia/client-effects/azp-allowlist.json")
            # The folder of the audience, read-only: the file in it is replaced by rename.
            self.assertIn("${PAPAIA_CONFIG_DIR}/security/addon-azp/mcp-qdrant"
                          ":/run/papaia/client-effects:ro", mcp["volumes"])

    def test_the_folder_the_image_declares_as_a_volume_is_named(self) -> None:
        for name in ("qdrant", "qdrant-connect"):
            self.assertIn("qdrant-mcp-audit:/var/lib/qdrant-mcp-rbac",
                          self.server(name)["volumes"])
            self.assertIn("qdrant-mcp-audit", exposes.compose_file(REPO_ROOT / name)["volumes"])
            manifest = components.load_manifest(REPO_ROOT / name)
            entry = next(e for e in manifest["exposes"] if e["id"] == "qdrant.collections")
            backup = {v["name"]: v["backup"] for v in entry["volumes"]}
            self.assertEqual(backup["qdrant-mcp-audit"], "exclude")


class RepositoryTests(unittest.TestCase):
    def test_no_manifest_carries_the_undecided_marker(self) -> None:
        for path in components.addon_dirs(REPO_ROOT):
            text = (path / components.MANIFEST).read_text(encoding="utf-8")
            self.assertNotIn(exposes.UNDECIDED, text, path.name)


if __name__ == "__main__":
    unittest.main()
