"""Feed the real answers of the paperless add-on's reserved actions into the readers of
the core and of the kit.

The fixtures in tools/fixtures/paperless-actions/ are the unchanged answers of the
bridge's actions against Paperless-ngx 3.5.1, written by
tools/test_paperless_bridge_orm_live.py (PAPERLESS_ORM_LIVE=1
PAPERLESS_ORM_LIVE_FIXTURES=1): one person erased into a fresh journal, under the test key
below. The receipt and the replay row name the same positions.

Without a core checkout the answers are held to the add-on's export schema, to the kit's
journal reader and to the kit's check of an audit row as submitted. With one, the core's own readers read
them as `papaia-ctl person` and the restore gate do:

    PAPAIA_CORE_CHECKOUT=/path/to/papaia python3 -m unittest tools/test_paperless_core_contract.py

* person-export: `person._export_part` (one JSON object, at most 100 MiB, no duplicate key);
* transfer-ownership: `person._transfer`;
* person-erase: `person._receipt` against the categories of the manifest, then
  `person._journal_state` against the journal;
* erasure-replay: `module_actions.replayed_counts`;
* records of processing: `privacy_pack._add_source`, and `exposes.check` for the
  declaration of the event and the other entries.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import unittest
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from papaia_kit.audit import validate_event
from papaia_kit.erasure import read_journal

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "paperless-actions"
CORE = os.environ.get("PAPAIA_CORE_CHECKOUT", "")
TEST_KEY = bytes.fromhex("5a" * 32)
SUB = "sub-erin"
CORRELATION = "run-erasure-replay"


def kit_schema(name: str) -> dict:
    import papaia_kit

    path = Path(papaia_kit.__file__).parent / "_data" / "schemas" / name
    return json.loads(path.read_text(encoding="utf-8"))


def export_schema() -> dict:
    manifest = yaml.safe_load((ADDON / "papaia-app.yaml").read_text(encoding="utf-8"))
    entry = next(e for e in manifest["exposes"] if "export" in e)
    return json.loads((ADDON / entry["export"]["exit"]["schema"]).read_text(encoding="utf-8"))


class WithoutCore(unittest.TestCase):
    def test_person_export_matches_the_declared_export_schema(self) -> None:
        validator = Draft202012Validator(export_schema())
        for name in ("person-export.json", "person-export-reviewed.json",
                     "person-export-not-found.json"):
            with self.subTest(name=name):
                doc = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
                self.assertIsInstance(doc, dict)
                errors = [e.message for e in validator.iter_errors(doc)]
                self.assertEqual(errors, [])
                self.assertEqual(doc["review"], {**doc["review"], "state": "draft",
                                                 "required": "four_eyes"})

    def test_person_export_rows_have_the_item_shape_of_the_exit_export(self) -> None:
        schema = export_schema()
        row = Draft202012Validator({**schema["$defs"]["row"], "$defs": schema["$defs"]})
        doc = json.loads((FIXTURES / "person-export.json").read_text(encoding="utf-8"))
        self.assertTrue(doc["manifest"])
        for item in doc["manifest"]:
            self.assertEqual([e.message for e in row.iter_errors(item)], [])
        # The exit export itself (manifest.json of document_exporter) is a list of rows.
        exit_export = Draft202012Validator(schema)
        self.assertEqual([e.message for e in exit_export.iter_errors(doc["manifest"])], [])

    def test_journal_is_read_by_the_kit(self) -> None:
        entry_schema = Draft202012Validator(kit_schema("erasure-journal-entry.v1.schema.json"))
        lines = (FIXTURES / "paperless.jsonl").read_text(encoding="utf-8").splitlines()
        for line in lines:
            self.assertEqual([e.message for e in entry_schema.iter_errors(json.loads(line))], [])
        entries = read_journal("paperless", [FIXTURES])
        self.assertEqual([e.seq for e in entries], [1, 2, 3, 4, 5])

    def test_replay_row_is_a_kit_audit_row(self) -> None:
        row = json.loads((FIXTURES / "erasure-replay.out").read_text(encoding="utf-8"))
        # The row goes to standard output for the core, which reads its counts and writes
        # its own audit row; it never enters an outbox, so it has no `source_seq`. The
        # number is added here so that every other field is held to the submission form.
        validate_event({**row, "source_seq": 1}, stage="submission")
        self.assertEqual(set(row["detail"]), {"count", "seq", "trigger", "by_kind",
                                              "replayed_from", "journal_end",
                                              "journal_behind"})


# Runs in the core's tool environment (`tools/` on sys.path). Prints one JSON object.
DRIVER = r"""
import hashlib, hmac, json, sys
from pathlib import Path

tools, addon, fixtures, sub, cid = sys.argv[1:6]
sys.path.insert(0, tools)
import yaml
from lib import exposes, module_actions, person, privacy_pack

addon, fixtures = Path(addon), Path(fixtures)
manifest = yaml.safe_load((addon / "papaia-app.yaml").read_text(encoding="utf-8"))
section = manifest["exposes"]
exposes.check(section, "paperless")
personal = [e for e in section if (e.get("storage") or {}).get("personal_data") is True]
module = person._module("paperless", addon, manifest, personal)

def read(name):
    return (fixtures / name).read_bytes()

class Log:
    host_account = "host:test"
    def __init__(self):
        self.rows = []
    def append(self, row):
        self.rows.append(row)

result = {"categories": module.categories, "actions": sorted(module.actions),
          "schema": module.schema}
result["export"] = [person._export_part(person.Outcome(0, read(n)))[0::2]
                    for n in ("person-export.json", "person-export-reviewed.json",
                              "person-export-not-found.json")]
log = Log()
result["transfer"] = person._transfer(module, person.Outcome(0, read("transfer-ownership.json")),
                                      log, sub)
result["transfer_rows"] = [(r.get("event"), r.get("error_code")) for r in log.rows]
receipt = person._receipt(read("person-erase.json"), module.categories)
ref = hmac.new(bytes.fromhex(sys.argv[6]), sub.encode(), hashlib.sha256).hexdigest()
result["erase_state"] = person._journal_state(fixtures, "paperless", receipt, ref)
repeat = person._receipt(read("person-erase-repeat.json"), module.categories)
result["repeat_state"] = person._journal_state(fixtures, "paperless", repeat, ref)
log = Log()
result["erase_proof"] = person._erase_module(
    module, person.Outcome(0, read("person-erase.json")), log, sub, fixtures, ref)
result["erase_rows"] = [(r.get("event"), r.get("error_code")) for r in log.rows]
result["replayed"] = module_actions.replayed_counts(read("erasure-replay.out").decode(), cid)
pack = privacy_pack.Pack()
privacy_pack._add_source(pack, "paperless", section)
result["pack_warnings"] = pack.warnings
result["pack_text"] = "\n".join(privacy_pack.to_markdown(m.blocks)
                                for m in pack.modules.values())
print(json.dumps(result))
"""


def core_tools() -> Path | None:
    if not CORE:
        return None
    tools = Path(CORE).resolve() / "tools"
    return tools if (tools / "lib" / "person.py").is_file() else None


@unittest.skipUnless(core_tools(), "set PAPAIA_CORE_CHECKOUT to a papaia 1.12.0 checkout")
class WithCore(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        tools = core_tools()
        proc = subprocess.run(
            ["uv", "run", "--locked", "python", "-c", DRIVER, str(tools), str(ADDON),
             str(FIXTURES), SUB, CORRELATION, TEST_KEY.hex()],
            cwd=tools, capture_output=True, text=True, timeout=600, check=False,
            env={k: v for k, v in os.environ.items() if k not in ("UV_PROJECT", "VIRTUAL_ENV")},
        )
        if proc.returncode != 0:
            raise AssertionError(f"driver failed ({proc.returncode}): {proc.stderr[-2000:]}")
        cls.result = json.loads(proc.stdout.strip().splitlines()[-1])

    def test_module_declares_every_reserved_action(self) -> None:
        self.assertEqual(self.result["categories"],
                         ["accounts", "documents", "notes", "settings", "history"])
        self.assertTrue({"person-export", "transfer-ownership", "person-erase",
                         "erasure-replay", "post-restore"} <= set(self.result["actions"]))
        self.assertEqual(self.result["schema"], "schemas/paperless-export-1.json")

    def test_export_is_accepted(self) -> None:
        self.assertEqual(self.result["export"], [["ok", None]] * 3)

    def test_transfer_receipt_is_accepted(self) -> None:
        self.assertEqual(self.result["transfer"],
                         {"module": "paperless", "transferred": 2, "halted": 2})
        self.assertEqual(self.result["transfer_rows"], [["ownership_transferred", None]])

    def test_erase_receipt_names_journal_entries_of_this_person(self) -> None:
        self.assertEqual(self.result["erase_state"], ["at_target", "erase_subject", 5, None])
        self.assertEqual(self.result["repeat_state"], ["none", None, None, None])
        self.assertEqual(self.result["erase_rows"], [["operation", None]])
        states = {p["category"]: p["state"] for p in self.result["erase_proof"]}
        self.assertEqual(states, {"accounts": "done", "documents": "done", "notes": "kept",
                                  "settings": "done", "history": "done"})

    def test_replay_counts_are_read(self) -> None:
        self.assertEqual(self.result["replayed"], {"erase_subject": 5})

    def test_records_of_processing_list_every_category(self) -> None:
        self.assertEqual(self.result["pack_warnings"], [])
        manifest = yaml.safe_load((ADDON / "papaia-app.yaml").read_text(encoding="utf-8"))
        entry = next(e for e in manifest["exposes"] if "storage" in e)
        rows = [line for line in self.result["pack_text"].splitlines()
                if line.startswith("| ") and not line.startswith("| Datenkategorie")]
        self.assertEqual([row.split(" | ")[0][2:] for row in rows],
                         [c["title"]["de"] for c in entry["storage"]["categories"]])
        erased = [row for row in rows if "(person erase)" in row]
        self.assertEqual(len(erased), 4)


def subject_ref(sub: str) -> str:
    return hmac.new(TEST_KEY, sub.encode(), hashlib.sha256).hexdigest()


class Fixtures(unittest.TestCase):
    def test_journal_names_the_test_subject(self) -> None:
        lines = (FIXTURES / "paperless.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertTrue(all(json.loads(line)["subject_ref"] == subject_ref(SUB)
                            for line in lines))


if __name__ == "__main__":
    unittest.main()
