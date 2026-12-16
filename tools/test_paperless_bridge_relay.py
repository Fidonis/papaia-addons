"""Unit tests of the signing event relay (paperless/bridge/papaia_bridge/relay.py).

Run with `python -m unittest discover -s tools`, and inside the built image with

    docker run --rm -v "$PWD/tools/test_paperless_bridge_relay.py:/t/test_relay.py:ro" \\
      --entrypoint python3 papaia-paperless-bridge:<tag> -m unittest discover -s /t

Standard library only, like the relay, so the same file runs in both places. The
receiver below checks a delivery the way papaia Flow's link receiver does
(docs/providers/links.md of papaia-flow, "Receive events").
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import http.client
import io
import json
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "paperless" / "bridge"))

from papaia_bridge import relay

SECRET = base64.b64encode(bytes(range(32))).decode()
TOKEN = "t" * 40
# The address as the core renders it (events.send): the relay appends /document.added.
TARGET = "http://127.0.0.1:{port}/links/paperless-documents/events"
# An address set by hand before contract generation 23, naming the event itself.
FULL_TARGET = "http://127.0.0.1:{port}/links/paperless-documents/events/document.added"


def env(**changes: str) -> dict:
    base = {
        "PAPERLESS_EVENTS_TARGET_URL": TARGET.format(port=9),
        "PAPERLESS_EVENTS_SECRET": SECRET,
        "PAPERLESS_EVENTS_TOKEN": TOKEN,
    }
    base.update(changes)
    return base


def flow_verifies(key: bytes, link: str, event: str, head: dict, body: bytes,
                  now: float | None = None) -> bool:
    """Flow's check: id, timestamp within five minutes, signature over the bound content."""
    msg_id = head["webhook-id"]
    timestamp = head["webhook-timestamp"]
    if not timestamp.isdigit() or abs(int(timestamp) - (now or time.time())) > 300:
        return False
    signed = f"{msg_id}.{timestamp}.{link}/{event}\n".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    scheme, _, given = head["webhook-signature"].partition(",")
    return scheme == "v1" and hmac.compare_digest(given, expected)


class Config(unittest.TestCase):
    def test_link_comes_from_the_path_and_the_event_is_appended(self) -> None:
        config = relay.load_config(env())
        self.assertEqual((config.link, config.event), ("paperless-documents", "document.added"))
        self.assertEqual(config.path, "/links/paperless-documents/events/document.added")
        self.assertEqual(config.source, "urn:papaia:addon:paperless-documents")
        self.assertEqual(config.key, bytes(range(32)))

    def test_an_address_naming_the_event_is_taken_as_it_is(self) -> None:
        config = relay.load_config(env(PAPERLESS_EVENTS_TARGET_URL=FULL_TARGET.format(port=9)))
        self.assertEqual((config.link, config.event), ("paperless-documents", "document.added"))
        self.assertEqual(config.path, "/links/paperless-documents/events/document.added")

    def test_without_a_receiver_the_relay_runs_without_a_secret(self) -> None:
        # The core empties both keys while no receiver is installed.
        config = relay.load_config(env(PAPERLESS_EVENTS_TARGET_URL="", PAPERLESS_EVENTS_SECRET=""))
        self.assertIsNone(config.target)
        self.assertEqual(config.event, "document.added")

    def test_refusals(self) -> None:
        cases = {
            "other path": env(PAPERLESS_EVENTS_TARGET_URL="https://flow.example/hooks/x"),
            "ftp": env(PAPERLESS_EVENTS_TARGET_URL="ftp://flow.example/links/a/events/b.c"),
            "query": env(PAPERLESS_EVENTS_TARGET_URL=TARGET.format(port=1) + "?x=1"),
            "user": env(PAPERLESS_EVENTS_TARGET_URL="https://u:p@flow.example/links/a/events/b.c"),
            "events without link": env(PAPERLESS_EVENTS_TARGET_URL="https://flow.example/events"),
            "no secret": env(PAPERLESS_EVENTS_SECRET=""),
            "no token without a receiver": env(PAPERLESS_EVENTS_TARGET_URL="",
                                               PAPERLESS_EVENTS_TOKEN=""),
            "short secret": env(PAPERLESS_EVENTS_SECRET=base64.b64encode(b"x" * 31).decode()),
            "not base64": env(PAPERLESS_EVENTS_SECRET="not base64!"),
            "placeholder secret": env(PAPERLESS_EVENTS_SECRET="GENERATE_EVENTS_SECRET"),
            "short token": env(PAPERLESS_EVENTS_TOKEN="x" * 31),
            "placeholder token": env(PAPERLESS_EVENTS_TOKEN="GENERATE_" + "x" * 40),
        }
        for name, values in cases.items():
            with self.subTest(name), self.assertRaises(relay.ConfigError):
                relay.load_config(values)

    def test_a_generated_hex_secret_is_valid_base64_of_enough_bytes(self) -> None:
        # The core generates secrets as 48 hex digits (secrets.token_hex(24)).
        config = relay.load_config(env(PAPERLESS_EVENTS_SECRET="ab" * 24))
        self.assertEqual(len(config.key), 36)


class Envelope(unittest.TestCase):
    def setUp(self) -> None:
        self.config = relay.load_config(env())

    def test_cloud_event_carries_ids_only(self) -> None:
        body = json.loads(relay.cloud_event(self.config, 42, 1_800_000_000))
        self.assertEqual(body["specversion"], "1.0")
        self.assertEqual(body["id"], "42:added")
        self.assertEqual(body["type"], "document.added")
        self.assertEqual(body["source"], "urn:papaia:addon:paperless-documents")
        self.assertEqual(body["subject"], "42")
        self.assertEqual(body["data"], {"document_id": 42})
        self.assertTrue(body["time"].endswith("Z"))

    def test_the_id_changes_with_added_so_a_reused_document_id_is_no_repeat(self) -> None:
        """Flow drops repeats by the CloudEvent id; after a restore Paperless may hand out
        a document id again, with another `added`."""
        first = json.loads(relay.cloud_event(self.config, 42, added="2026-12-01T10:00:00+01:00"))
        again = json.loads(relay.cloud_event(self.config, 42, added="2026-12-01T10:00:00+01:00"))
        later = json.loads(relay.cloud_event(self.config, 42, added="2026-12-09T08:00:00+01:00"))
        self.assertEqual(first["id"], again["id"])
        self.assertNotEqual(first["id"], later["id"])
        self.assertRegex(first["id"], r"^42:added:[0-9a-f]{16}$")
        self.assertEqual(json.loads(relay.cloud_event(self.config, 42))["id"], "42:added")

    def test_signature_matches_flows_check_and_binds_link_and_event(self) -> None:
        body = relay.cloud_event(self.config, 7)
        head = relay.headers(self.config, "m-1", body, int(time.time()))
        self.assertTrue(flow_verifies(self.config.key, "paperless-documents", "document.added",
                                      head, body))
        self.assertFalse(flow_verifies(self.config.key, "paperless-documents", "document.updated",
                                       head, body))
        self.assertFalse(flow_verifies(self.config.key, "paperless-documents", "document.added",
                                       head, body + b" "))

    def test_inbound_body(self) -> None:
        self.assertEqual(relay.parse_inbound(b'{"doc_id": "12"}'), (12, None))
        self.assertEqual(relay.parse_inbound(b'{"doc_id": 12}'), (12, None))
        added = "2026-12-10T15:04:05.123456+01:00"
        self.assertEqual(relay.parse_inbound(
            json.dumps({"doc_id": "12", "added": added}).encode()), (12, added))
        for raw in (b'{"doc_id": "0"}', b'{"doc_id": "1 OR 1"}', b'{"doc_id": true}',
                    b"[]", b'{"id": 1}', b'{"doc_id": "' + b"9" * 19 + b'"}',
                    b'{"doc_id": "1", "added": 5}', b'{"doc_id": "1", "added": "<x>"}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                relay.parse_inbound(raw)


class Delivery(unittest.TestCase):
    def setUp(self) -> None:
        self.config = relay.load_config(env())
        self.now = 1_800_000_000.0
        self.answers: list[tuple[int | None, float | None]] = []
        self.sent: list[tuple[bytes, dict]] = []

        def send(_config, body, head):
            self.sent.append((body, head))
            return self.answers.pop(0)

        self.relay = relay.Relay(self.config, send=send, clock=lambda: self.now)
        self.quiet = contextlib.redirect_stderr(io.StringIO())
        self.quiet.__enter__()
        self.addCleanup(self.quiet.__exit__, None, None, None)

    def step(self) -> None:
        item = self.relay.due()
        self.assertIsNotNone(item)
        self.relay.deliver(item)

    def test_accepted_is_delivered(self) -> None:
        self.answers = [(202, None)]
        self.relay.accept(5)
        self.step()
        self.assertEqual(self.relay.health()["delivered"], 1)
        self.assertEqual(self.relay.health()["queued"], 0)

    def test_retry_keeps_the_id_and_waits(self) -> None:
        self.answers = [(503, None), (429, 120.0), (None, None), (202, None)]
        self.relay.accept(5)
        self.step()
        self.assertIsNone(self.relay.due())  # not before the backoff
        self.now += 5
        self.step()
        self.now += 60
        self.assertIsNone(self.relay.due())  # Retry-After 120 s
        self.now += 60
        self.step()
        self.now += 60
        self.step()
        ids = {head["webhook-id"] for _body, head in self.sent}
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.relay.health()["retried"], 3)
        self.assertEqual(self.relay.health()["delivered"], 1)

    def test_refused_answers_drop_the_event(self) -> None:
        for status in (400, 401, 403, 404, 410, 413):
            with self.subTest(status=status):
                self.answers = [(status, None)]
                self.relay.accept(9)
                self.step()
                self.assertEqual(self.relay.health()["queued"], 0)
        self.assertEqual(self.relay.health()["refused"], 6)

    def test_an_old_event_expires(self) -> None:
        self.answers = [(503, None)]
        self.relay.accept(5)
        self.now += relay.MAX_AGE
        self.step()
        self.assertEqual(self.relay.health()["expired"], 1)
        self.assertEqual(self.relay.health()["queued"], 0)

    def test_health_fails_after_failing_deliveries_for_the_set_period(self) -> None:
        self.answers = [(400, None)]
        self.relay.accept(5)
        self.step()
        self.assertEqual(self.relay.health()["status"], "ok")
        self.now += relay.UNHEALTHY_AFTER
        self.assertEqual(self.relay.health()["status"], "failing")
        self.answers = [(202, None)]
        self.relay.accept(6)
        self.step()
        found = self.relay.health()
        self.assertEqual(found["status"], "ok")
        self.assertNotIn("failing_seconds", found)

    def test_retries_count_as_failing_too(self) -> None:
        self.answers = [(503, None)]
        self.relay.accept(5)
        self.step()
        self.now += relay.UNHEALTHY_AFTER + 1
        self.assertEqual(self.relay.health()["status"], "failing")

    def test_the_period_is_a_setting(self) -> None:
        self.assertEqual(relay.load_config(env(PAPERLESS_EVENTS_UNHEALTHY_AFTER="120"))
                         .unhealthy_after, 120)
        for bad in ("10", "x", "700000"):
            with self.assertRaises(relay.ConfigError):
                relay.load_config(env(PAPERLESS_EVENTS_UNHEALTHY_AFTER=bad))

    def test_without_a_receiver_nothing_is_sent(self) -> None:
        self.relay.config = relay.load_config(env(PAPERLESS_EVENTS_TARGET_URL=""))
        self.relay.accept(5)
        self.step()
        self.assertEqual(self.sent, [])
        found = self.relay.health()
        self.assertEqual((found["no_target"], found["delivered"], found["queued"]), (1, 0, 0))
        self.assertEqual(found["status"], "ok")

    def test_a_full_queue_refuses(self) -> None:
        original = relay.MAX_QUEUE
        relay.MAX_QUEUE = 2
        self.addCleanup(setattr, relay, "MAX_QUEUE", original)
        self.assertTrue(self.relay.accept(1))
        self.assertTrue(self.relay.accept(2))
        self.assertFalse(self.relay.accept(3))
        self.assertEqual(self.relay.health()["dropped_full"], 1)


class Receiver(BaseHTTPRequestHandler):
    """A stand-in for Flow's receiver that verifies what arrives."""

    received: ClassVar[list] = []
    key = bytes(range(32))

    def log_message(self, *_args) -> None:
        return

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        head = {k: self.headers[k] for k in ("webhook-id", "webhook-timestamp", "webhook-signature")}
        link, event = self.path.split("/")[2], self.path.split("/")[4]
        ok = flow_verifies(self.key, link, event, head, body)
        Receiver.received.append((ok, json.loads(body)))
        self.send_response(202 if ok else 401)
        self.send_header("Content-Length", "0")
        self.end_headers()


class EndToEnd(unittest.TestCase):
    """Paperless' call -> relay -> receiver, over real sockets on the loopback."""

    def setUp(self) -> None:
        Receiver.received = []
        self.receiver = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=self.receiver.serve_forever, daemon=True).start()
        self.addCleanup(self.receiver.shutdown)
        port = self.receiver.server_address[1]
        self.relay = relay.Relay(relay.load_config(env(
            PAPERLESS_EVENTS_TARGET_URL=TARGET.format(port=port))))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), relay.handler_for(self.relay))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.stop = threading.Event()
        self.addCleanup(self.stop.set)
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        threading.Thread(target=self.relay.run_sender, args=(self.stop,), daemon=True).start()

    def call(self, path: str, body: bytes, token: str | None = TOKEN) -> int:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        head = {"Content-Type": "application/json"}
        if token is not None:
            head[relay.TOKEN_HEADER] = token
        conn.request("POST", path, body=body, headers=head)
        status = conn.getresponse().status
        conn.close()
        return status

    def test_paperless_call_reaches_the_receiver_signed(self) -> None:
        self.assertEqual(self.call(relay.INBOUND_PATH, b'{"doc_id": "31"}'), 202)
        deadline = time.time() + 5
        while not Receiver.received and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(len(Receiver.received), 1)
        ok, event = Receiver.received[0]
        self.assertTrue(ok)
        self.assertEqual(event["data"], {"document_id": 31})
        self.assertEqual(event["id"], "31:added")

    def test_inbound_refusals(self) -> None:
        self.assertEqual(self.call(relay.INBOUND_PATH, b'{"doc_id": "1"}', token=None), 401)
        self.assertEqual(self.call(relay.INBOUND_PATH, b'{"doc_id": "1"}', token="x" * 40), 401)
        self.assertEqual(self.call("/other", b'{"doc_id": "1"}'), 404)
        self.assertEqual(self.call(relay.INBOUND_PATH, b'{"doc_id": "x"}'), 400)
        self.assertEqual(self.call(relay.INBOUND_PATH, b"x" * (relay.MAX_INBOUND + 1)), 413)
        self.assertEqual(Receiver.received, [])

    def test_health(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        conn.request("GET", "/health")
        answer = conn.getresponse()
        self.assertEqual(answer.status, 200)
        self.assertEqual(json.loads(answer.read())["status"], "ok")
        conn.close()


if __name__ == "__main__":
    unittest.main()
