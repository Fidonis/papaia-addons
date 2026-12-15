"""The signing event relay: `python -m papaia_bridge.relay`, service paperless-bridge.

Paperless' workflow action "webhook" sends fixed headers and cannot sign a body. This
relay takes Paperless' call on the add-on's internal network and forwards one CloudEvent,
signed the way papaia Flow's link receiver checks it, to one configured address:

    Paperless --(token, doc_id)--> paperless-bridge --(CloudEvent, HMAC)--> receiver

Inbound: `POST /paperless/document-added` with the header `X-Papaia-Bridge-Token` (the
token of PAPERLESS_EVENTS_TOKEN) and the JSON body `{"doc_id": "<id>", "added":
"<when Paperless added it>"}`, at most 4 KiB. The answer is 202 as soon as the event is
queued; anything else is refused without reading further.

`GET /health` answers the queue's counts: 200 while deliveries succeed, 503 with
`"status": "failing"` once no event was delivered for PAPERLESS_EVENTS_UNHEALTHY_AFTER
seconds (default 900) while events were refused, expired or waiting for a retry; the
first delivery afterwards makes it healthy again.

Outbound: `POST <PAPERLESS_EVENTS_TARGET_URL>/document.added`. The core renders the
address (contract generation 23, `events.send` of the manifest) while a receiver such as
papaia Flow is installed; its path ends in `/links/<link>/events`. An address that names
the event itself (`/links/<link>/events/<event>`, set by hand before generation 23) is
posted to as it is. The body is a structured CloudEvent (ids only):

    {"specversion": "1.0", "id": "<doc>:added:<h>", "source": "urn:papaia:addon:<link>",
     "type": "<event>", "subject": "<doc>", "time": ..., "datacontenttype":
     "application/json", "data": {"document_id": <doc>}}

`<h>` is the first 16 hex characters of SHA-256 over `added`: the receiver removes
repeats by the id, and a document id that a restore hands out a second time comes with
another `added`, so it is never taken for a repeat. A call without `added` (a workflow
set up by an older release; run events-setup again) gets the id `<doc>:added`.

The headers are `webhook-id` (one per event, kept on retries), `webhook-timestamp` and
`webhook-signature: v1,<base64 HMAC-SHA256>` over
`<webhook-id>.<timestamp>.<link>/<event>\\n<body>`, keyed with the base64-decoded
PAPERLESS_EVENTS_SECRET (at least 32 bytes after decoding; the core's generated
48 hex characters are valid base64 and decode to 36 bytes). Redirects are not
followed. PAPERLESS_EVENTS_CA_FILE names a CA bundle inside the container for an https
receiver with a private CA.

Without a receiver (PAPERLESS_EVENTS_TARGET_URL empty) the relay sends nothing: it takes
Paperless' call, answers 202 and counts the event as `no_target`; the signing secret is
not needed then.

Delivery: 2xx is done. 429, 5xx and network errors are tried again with backoff (and
`Retry-After`) for up to MAX_AGE; any other answer drops the event and is counted as
refused. The queue lives in memory: events queued when the relay stops are lost; the
receiver removes repeats by the CloudEvent id.

Standard library only. Logs carry ids, counts and status codes, never a secret.
"""

from __future__ import annotations

import base64
import binascii
import collections
import datetime as _dt
import hashlib
import hmac
import http.client
import json
import os
import re
import signal
import ssl
import sys
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

COMPONENT = "paperless-bridge"
INBOUND_PATH = "/paperless/document-added"
TOKEN_HEADER = "X-Papaia-Bridge-Token"
MAX_INBOUND = 4096
MAX_BODY = 64 * 1024
MAX_QUEUE = 10000
MAX_AGE = 24 * 3600
TIMEOUT = 10
BACKOFF = (5, 15, 60, 300, 900)
# The one event this relay sends (the catalog entry's `document.added`).
EVENT = "document.added"
# The receiver's path (Flow, docs/providers/links.md): /links/<link>/events as the core
# renders it, the relay appending /<event>; or /links/<link>/events/<event> in full.
_TARGET_PATH = re.compile(
    r"/links/(?P<link>[a-z][a-z0-9-]{0,62})/events"
    r"(?:/(?P<event>[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+))?\Z"
)
_DOC_ID = re.compile(r"\A[1-9][0-9]{0,17}\Z")
_ADDED = re.compile(r"\A[0-9][0-9T:.+\- ]{9,39}\Z")
UNHEALTHY_AFTER = 900


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    # None: no receiver; events are counted as no_target and not sent.
    target: urllib.parse.SplitResult | None
    link: str
    event: str
    key: bytes
    token: str
    # The path posted to: the target's path, with /<event> appended when it ends in /events.
    path: str = ""
    ca_file: str | None = None
    listen_port: int = 8080
    unhealthy_after: int = UNHEALTHY_AFTER

    @property
    def source(self) -> str:
        return f"urn:papaia:addon:{self.link}"


def _secret(value: str) -> bytes:
    try:
        key = base64.b64decode(value.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise ConfigError("PAPERLESS_EVENTS_SECRET is not base64") from None
    if len(key) < 32:
        raise ConfigError("PAPERLESS_EVENTS_SECRET must decode to at least 32 bytes")
    return key


def load_config(environ: dict | None = None) -> Config:
    """The relay's settings; ConfigError names the first one missing or malformed."""
    env = os.environ if environ is None else environ
    token = env.get("PAPERLESS_EVENTS_TOKEN", "")
    if len(token) < 32 or token.startswith("GENERATE_"):
        raise ConfigError("PAPERLESS_EVENTS_TOKEN must be set, at least 32 characters")
    ca_file = env.get("PAPERLESS_EVENTS_CA_FILE") or None
    raw = env.get("PAPERLESS_EVENTS_UNHEALTHY_AFTER", "").strip()
    if raw and (not raw.isdigit() or not 60 <= int(raw) <= 7 * 24 * 3600):
        raise ConfigError("PAPERLESS_EVENTS_UNHEALTHY_AFTER: whole seconds from 60 to 604800")
    common = {"token": token, "ca_file": ca_file,
              "unhealthy_after": int(raw) if raw else UNHEALTHY_AFTER}
    url = env.get("PAPERLESS_EVENTS_TARGET_URL", "").strip()
    if not url:
        return Config(target=None, link="", event=EVENT, key=b"", **common)
    target = urllib.parse.urlsplit(url)
    if target.scheme not in ("http", "https") or not target.hostname:
        raise ConfigError("PAPERLESS_EVENTS_TARGET_URL must be an http or https address")
    if target.username or target.password or target.query or target.fragment:
        raise ConfigError("PAPERLESS_EVENTS_TARGET_URL takes no user, query or fragment")
    found = _TARGET_PATH.search(target.path)
    if not found:
        raise ConfigError(
            "PAPERLESS_EVENTS_TARGET_URL must end in /links/<link>/events"
            " or /links/<link>/events/<event>"
        )
    secret = env.get("PAPERLESS_EVENTS_SECRET", "")
    if not secret or secret.startswith("GENERATE_"):
        raise ConfigError("PAPERLESS_EVENTS_SECRET is not set")
    event = found["event"] or EVENT
    path = target.path if found["event"] else f"{target.path}/{EVENT}"
    return Config(target=target, link=found["link"], event=event, key=_secret(secret),
                  path=path, **common)


def iso_now(moment: float | None = None) -> str:
    value = _dt.datetime.fromtimestamp(time.time() if moment is None else moment, _dt.UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def event_id(doc_id: int, added: str | None) -> str:
    if not added:
        return f"{doc_id}:added"
    return f"{doc_id}:added:{hashlib.sha256(added.encode()).hexdigest()[:16]}"


def cloud_event(config: Config, doc_id: int, moment: float | None = None,
                added: str | None = None) -> bytes:
    """The body: a structured CloudEvent with the document's id only."""
    event = {
        "specversion": "1.0",
        "id": event_id(doc_id, added),
        "source": config.source,
        "type": config.event,
        "subject": str(doc_id),
        "time": iso_now(moment),
        "datacontenttype": "application/json",
        "data": {"document_id": doc_id},
    }
    return json.dumps(event, separators=(",", ":"), sort_keys=True).encode()


def signature(key: bytes, msg_id: str, timestamp: int, link: str, event: str,
              body: bytes) -> str:
    signed = f"{msg_id}.{timestamp}.{link}/{event}\n".encode() + body
    return "v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()


def headers(config: Config, msg_id: str, body: bytes, timestamp: int) -> dict[str, str]:
    return {
        "content-type": "application/cloudevents+json",
        "webhook-id": msg_id,
        "webhook-timestamp": str(timestamp),
        "webhook-signature": signature(config.key, msg_id, timestamp, config.link,
                                       config.event, body),
    }


def emit(event: str, **fields: object) -> None:
    record = {"time": iso_now(), "component": COMPONENT, "event": event, **fields}
    print(json.dumps(record, sort_keys=True), file=sys.stderr, flush=True)


@dataclass
class Item:
    doc_id: int
    msg_id: str
    created: float
    attempts: int = 0
    not_before: float = 0.0
    added: str | None = None


@dataclass
class Counters:
    received: int = 0
    delivered: int = 0
    retried: int = 0
    refused: int = 0
    expired: int = 0
    dropped_full: int = 0
    no_target: int = 0
    last_status: int | None = None
    # Since when deliveries fail without one succeeding; None while they succeed.
    failing_since: float | None = None

    def snapshot(self, queued: int) -> dict:
        return {"queued": queued, "received": self.received, "delivered": self.delivered,
                "retried": self.retried, "refused": self.refused, "expired": self.expired,
                "dropped_full": self.dropped_full, "no_target": self.no_target,
                "last_status": self.last_status}

    def failing(self, now: float) -> None:
        if self.failing_since is None:
            self.failing_since = now


def post(config: Config, body: bytes, head: dict[str, str]) -> tuple[int | None, float | None]:
    """One POST; (status, Retry-After seconds) or (None, None) on a network error."""
    target = config.target
    assert target is not None  # Relay.deliver never sends without a receiver
    port = target.port
    if target.scheme == "https":
        context = ssl.create_default_context(cafile=config.ca_file)
        conn = http.client.HTTPSConnection(target.hostname, port, timeout=TIMEOUT,
                                           context=context)
    else:
        conn = http.client.HTTPConnection(target.hostname, port, timeout=TIMEOUT)
    try:
        conn.request("POST", config.path, body=body, headers=head)
        answer = conn.getresponse()
        answer.read(65536)
        retry_after = answer.getheader("Retry-After")
        delay = float(retry_after) if retry_after and retry_after.isdigit() else None
        return answer.status, delay
    except (OSError, http.client.HTTPException):
        return None, None
    finally:
        conn.close()


class Relay:
    """The queue and its sender; `send` is replaceable in tests."""

    def __init__(self, config: Config, *, send=post, clock=time.time) -> None:
        self.config = config
        self.send = send
        self.clock = clock
        self.queue: collections.deque[Item] = collections.deque()
        self.lock = threading.Condition()
        self.counters = Counters()

    def accept(self, doc_id: int, added: str | None = None) -> bool:
        with self.lock:
            if len(self.queue) >= MAX_QUEUE:
                self.counters.dropped_full += 1
                emit("queue_full", document_id=doc_id)
                return False
            self.queue.append(Item(doc_id, uuid.uuid4().hex, self.clock(), added=added))
            self.counters.received += 1
            self.lock.notify()
        return True

    def due(self) -> Item | None:
        now = self.clock()
        with self.lock:
            for item in self.queue:
                if item.not_before <= now:
                    self.queue.remove(item)
                    return item
        return None

    def deliver(self, item: Item) -> None:
        if self.config.target is None:
            self.counters.no_target += 1
            emit("no_target", document_id=item.doc_id)
            return
        now = self.clock()
        body = cloud_event(self.config, item.doc_id, item.created, item.added)
        status, retry_after = self.send(self.config, body,
                                        headers(self.config, item.msg_id, body, int(now)))
        item.attempts += 1
        self.counters.last_status = status
        if status is not None and 200 <= status < 300:
            self.counters.delivered += 1
            self.counters.failing_since = None
            emit("delivered", document_id=item.doc_id, status=status, attempts=item.attempts)
            return
        self.counters.failing(now)
        if status is None or status == 429 or status >= 500:
            if now - item.created >= MAX_AGE:
                self.counters.expired += 1
                emit("expired", document_id=item.doc_id, status=status, attempts=item.attempts)
                return
            wait = BACKOFF[min(item.attempts - 1, len(BACKOFF) - 1)]
            if retry_after is not None:
                wait = max(wait, min(retry_after, BACKOFF[-1]))
            item.not_before = now + wait
            self.counters.retried += 1
            emit("retry", document_id=item.doc_id, status=status, attempts=item.attempts,
                 wait=int(wait))
            with self.lock:
                self.queue.append(item)
            return
        self.counters.refused += 1
        emit("refused", document_id=item.doc_id, status=status)

    def run_sender(self, stop: threading.Event) -> None:
        while not stop.is_set():
            item = self.due()
            if item is None:
                with self.lock:
                    self.lock.wait(timeout=1.0)
                continue
            self.deliver(item)

    def health(self) -> dict:
        with self.lock:
            found = self.counters.snapshot(len(self.queue))
            since = self.counters.failing_since
        failing = since is not None and self.clock() - since >= self.config.unhealthy_after
        return {"status": "failing" if failing else "ok", **found,
                **({"failing_seconds": int(self.clock() - since)} if since is not None else {})}


def parse_inbound(raw: bytes) -> tuple[int, str | None]:
    """(document id, added or None) of Paperless' call; ValueError for anything else."""
    data = json.loads(raw.decode("utf-8"))
    value = data.get("doc_id") if isinstance(data, dict) else None
    text = str(value) if isinstance(value, (int, str)) and not isinstance(value, bool) else ""
    if not _DOC_ID.match(text):
        raise ValueError("doc_id")
    added = data.get("added")
    if added is not None and (not isinstance(added, str) or not _ADDED.match(added)):
        raise ValueError("added")
    return int(text), added


def handler_for(relay: Relay):
    token = relay.config.token.encode()

    class Handler(BaseHTTPRequestHandler):
        server_version = "paperless-bridge"
        sys_version = ""

        def log_message(self, *_args) -> None:  # no access log with addresses
            return

        def answer(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/health":
                found = relay.health()
                self.answer(200 if found["status"] == "ok" else 503, found)
            else:
                self.answer(404, {"error": "not_found"})

        def do_POST(self) -> None:
            if self.path != INBOUND_PATH:
                self.answer(404, {"error": "not_found"})
                return
            given = (self.headers.get(TOKEN_HEADER) or "").encode()
            if not hmac.compare_digest(given, token):
                self.answer(401, {"error": "token"})
                return
            try:
                length = int(self.headers.get("Content-Length") or "-1")
            except ValueError:
                length = -1
            if length < 0 or length > MAX_INBOUND:
                self.answer(413, {"error": "size"})
                return
            try:
                doc_id, added = parse_inbound(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError):
                self.answer(400, {"error": "body"})
                return
            if not relay.accept(doc_id, added):
                self.answer(503, {"error": "queue_full"})
                return
            self.answer(202, {"status": "queued"})

        do_PUT = do_PATCH = do_DELETE = lambda self: self.answer(405, {"error": "method"})

    return Handler


def health_main(port: int = 8080) -> int:
    """The Docker health check: the relay answers on its port with 200 (not failing)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", "/health")
        return 0 if conn.getresponse().status == 200 else 1
    except OSError:
        return 1
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["health"]:
        return health_main()
    try:
        config = load_config()
    except ConfigError as exc:
        emit("config_refused", reason=str(exc))
        return 2
    relay = Relay(config)
    server = ThreadingHTTPServer(("0.0.0.0", config.listen_port), handler_for(relay))  # the add-on's internal network
    stop = threading.Event()
    sender = threading.Thread(target=relay.run_sender, args=(stop,), daemon=True)
    sender.start()

    def shutdown(_signum, _frame) -> None:
        stop.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    emit("started", link=config.link or None, event_name=config.event,
         target=config.target is not None,
         scheme=config.target.scheme if config.target is not None else None)
    server.serve_forever()
    emit("stopped", **relay.health())
    return 0


if __name__ == "__main__":
    sys.exit(main())
