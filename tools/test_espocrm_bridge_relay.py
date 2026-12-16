"""Unit tests of the espocrm event relay (espocrm/bridge/espocrm_bridge/relay.py).

Run with `python -m unittest discover -s tools`, and inside the built image with

    docker run --rm -v "$PWD/tools/test_espocrm_bridge_relay.py:/t/test_relay.py:ro" \\
      --entrypoint python3 papaia-espocrm-bridge:<tag> -m unittest discover -s /t

Standard library only, like the relay. EspoCRM's signature is built the way
EspoCRM 10 builds it (`Espo\\Core\\Webhook\\Sender`); the delivery is checked the
way papaia Flow's link receiver checks it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "espocrm" / "bridge"))

from espocrm_bridge import relay

WEBHOOK_SECRET = "w" * 48
KEY = bytes(range(32))
TARGET = "http://flow-link-in:8446/links/espocrm-crm/events"
ACC = "a" * 17
OPP = "0123456789abcdef0"
CASE = "c" * 17


def env(**changes: str) -> dict:
    base = {
        "ESPOCRM_WEBHOOK_SECRET": WEBHOOK_SECRET,
        "ESPOCRM_EVENTS_TARGET_URL": TARGET,
        "ESPOCRM_EVENTS_SECRET": base64.b64encode(KEY).decode(),
    }
    base.update(changes)
    return base


def espo_signature(secret: str, body: bytes, webhook_id: str = "w1") -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return base64.b64encode(f"{webhook_id}:{digest}".encode()).decode()


def flow_verifies(key: bytes, link: str, event: str, head: dict, body: bytes) -> bool:
    signed = f"{head['webhook-id']}.{head['webhook-timestamp']}.{link}/{event}\n".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    scheme, _, given = head["webhook-signature"].partition(",")
    return scheme == "v1" and hmac.compare_digest(given, expected)


class ConfigTest(unittest.TestCase):
    def test_full(self) -> None:
        config = relay.load_config(env())
        self.assertEqual(config.link, "espocrm-crm")
        self.assertEqual(config.key, KEY)
        self.assertEqual(config.source, "urn:papaia:addon:espocrm-crm")

    def test_no_target_is_allowed(self) -> None:
        config = relay.load_config(env(ESPOCRM_EVENTS_TARGET_URL="", ESPOCRM_EVENTS_SECRET=""))
        self.assertIsNone(config.target)

    def test_refused(self) -> None:
        cases = {
            "short webhook secret": env(ESPOCRM_WEBHOOK_SECRET="short"),
            "placeholder webhook secret": env(ESPOCRM_WEBHOOK_SECRET="GENERATE_" + "x" * 40),
            "wrong path": env(ESPOCRM_EVENTS_TARGET_URL="http://x:1/events"),
            "query": env(ESPOCRM_EVENTS_TARGET_URL=TARGET + "?a=1"),
            "no secret": env(ESPOCRM_EVENTS_SECRET=""),
            "short secret": env(ESPOCRM_EVENTS_SECRET=base64.b64encode(b"x" * 16).decode()),
            "bad unhealthy": env(ESPOCRM_EVENTS_UNHEALTHY_AFTER="5"),
        }
        for name, values in cases.items():
            with self.subTest(name), self.assertRaises(relay.ConfigError):
                relay.load_config(values)


class SignatureTest(unittest.TestCase):
    def test_espocrm_signature(self) -> None:
        body = b'[{"id":"x"}]'
        secret = WEBHOOK_SECRET.encode()
        self.assertTrue(relay.verify_webhook(secret, body, espo_signature(WEBHOOK_SECRET, body)))
        self.assertFalse(relay.verify_webhook(secret, body + b" ", espo_signature(WEBHOOK_SECRET, body)))
        self.assertFalse(relay.verify_webhook(secret, body, espo_signature("other" * 10, body)))
        self.assertFalse(relay.verify_webhook(secret, body, None))
        self.assertFalse(relay.verify_webhook(secret, body, "not base64!"))


class Recorder:
    def __init__(self, status: int = 202) -> None:
        self.status = status
        self.calls: list[tuple[str, bytes, dict]] = []

    def __call__(self, _config, event, body, head):
        self.calls.append((event, body, head))
        return self.status, None


class EventsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.config = relay.load_config(env(ESPOCRM_BRIDGE_STATE_DIR=self.dir.name))
        self.send = Recorder()
        self.relay = relay.Relay(self.config, send=self.send)

    def drain(self) -> None:
        while (item := self.relay.due()) is not None:
            self.relay.deliver(item)

    def test_account_and_case(self) -> None:
        self.relay.take("Account.create", [{"id": ACC, "name": "Not sent"}])
        self.relay.take("Case.create", [{"id": CASE, "accountId": ACC}])
        self.drain()
        events = [(e, json.loads(b)) for e, b, _ in self.send.calls]
        self.assertEqual([e for e, _ in events], ["account.created", "case.created"])
        self.assertEqual(events[0][1]["data"], {"account_id": ACC})
        self.assertEqual(events[0][1]["id"], f"{ACC}:account.created")
        self.assertNotIn("Not sent", self.send.calls[0][1].decode())
        self.assertEqual(events[1][1]["data"], {"case_id": CASE, "account_id": ACC})
        for event, body, head in self.send.calls:
            self.assertTrue(flow_verifies(KEY, "espocrm-crm", event, head, body))

    def test_won_after_stage_change_uses_map(self) -> None:
        self.relay.take("Opportunity.create", [{"id": OPP, "accountId": ACC, "stage": "Prospecting"}])
        self.relay.take("Opportunity.fieldUpdate.stage", [{"id": OPP, "stage": "Closed Won"}])
        self.drain()
        self.assertEqual(len(self.send.calls), 1)
        body = json.loads(self.send.calls[0][1])
        self.assertEqual(body["type"], "opportunity.won")
        self.assertEqual(body["data"], {"opportunity_id": OPP, "account_id": ACC})
        # The map survives a restart.
        again = relay.AccountMap(Path(self.dir.name))
        self.assertEqual(again.get(OPP), ACC)

    def test_won_unknown_account_is_unresolved(self) -> None:
        self.relay.take("Opportunity.fieldUpdate.stage", [{"id": OPP, "stage": "Closed Won"}])
        self.drain()
        self.assertEqual(self.send.calls, [])
        self.assertEqual(self.relay.counters.unresolved, 1)

    def test_seed_and_account_change(self) -> None:
        self.relay.accounts.replace({OPP: ACC, "bad": ACC})
        self.assertEqual(self.relay.accounts.items, {OPP: ACC})
        other = "b" * 17
        self.relay.take("Opportunity.fieldUpdate.account", [{"id": OPP, "accountId": other}])
        self.assertEqual(self.relay.accounts.get(OPP), other)

    def test_no_target_sends_nothing(self) -> None:
        config = relay.load_config(env(ESPOCRM_EVENTS_TARGET_URL=""))
        quiet = relay.Relay(config, send=self.send, accounts=relay.AccountMap(None))
        quiet.take("Account.create", [{"id": ACC}])
        self.assertEqual(quiet.counters.no_target, 1)
        self.assertIsNone(quiet.due())

    def test_retry_then_refused(self) -> None:
        clock = [1000.0]
        send = Recorder(503)
        retrying = relay.Relay(self.config, send=send, clock=lambda: clock[0],
                               accounts=relay.AccountMap(None))
        retrying.take("Account.create", [{"id": ACC}])
        retrying.deliver(retrying.due())
        self.assertEqual(retrying.counters.retried, 1)
        self.assertIsNone(retrying.due())
        clock[0] += 10
        send.status = 400
        retrying.deliver(retrying.due())
        self.assertEqual(retrying.counters.refused, 1)
        ids = {head["webhook-id"] for _, _, head in send.calls}
        self.assertEqual(len(ids), 1)


class HandlerTest(unittest.TestCase):
    def setUp(self) -> None:
        config = relay.load_config(env(ESPOCRM_EVENTS_TARGET_URL=""))
        self.relay = relay.Relay(config, accounts=relay.AccountMap(None))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), relay.handler_for(self.relay))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, path: str, body: bytes, signature: str | None) -> int:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        head = {"Content-Type": "application/json"}
        if signature is not None:
            head["Signature"] = signature
        conn.request("POST", path, body=body, headers=head)
        status = conn.getresponse().status
        conn.close()
        return status

    def test_webhook(self) -> None:
        body = json.dumps([{"id": ACC}]).encode()
        path = "/espocrm/webhook/Account.create"
        self.assertEqual(self.post(path, body, espo_signature(WEBHOOK_SECRET, body)), 200)
        self.assertEqual(self.post(path, body, espo_signature("x" * 40, body)), 401)
        self.assertEqual(self.post(path, body, None), 401)
        self.assertEqual(self.post("/espocrm/webhook/Lead.create", body, None), 404)
        bad = b'{"id": 1}'
        self.assertEqual(self.post(path, bad, espo_signature(WEBHOOK_SECRET, bad)), 400)
        self.assertEqual(self.relay.counters.no_target, 1)

    def test_seed(self) -> None:
        body = json.dumps({"opportunities": {OPP: ACC}}).encode()
        self.assertEqual(self.post("/espocrm/seed", body, espo_signature(WEBHOOK_SECRET, body, "seed")), 200)
        self.assertEqual(self.relay.accounts.get(OPP), ACC)

    def test_health(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        conn.request("GET", "/health")
        answer = conn.getresponse()
        self.assertEqual(answer.status, 200)
        self.assertEqual(json.loads(answer.read())["status"], "ok")
        conn.close()


class IsoTest(unittest.TestCase):
    def test_iso(self) -> None:
        self.assertEqual(relay.iso_now(0), "1970-01-01T00:00:00.000Z")


if __name__ == "__main__":
    unittest.main()
