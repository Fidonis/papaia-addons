"""The signing event relay: `python -m espocrm_bridge.relay`, service espocrm-bridge.

EspoCRM's webhooks carry record data and a signature of their own; papaia's receivers
want one CloudEvent per catalog event, with ids only, signed with the secret the core
provisions for the pair (contract generation 23, `events.send`). This relay sits between:

    EspoCRM --(webhook, Signature)--> espocrm-bridge --(CloudEvent, HMAC)--> receiver

Inbound, on the add-on's internal network only:

- `POST /espocrm/webhook/<EspoCRM event>` from EspoCRM's webhook queue, for the events
  that the action events-setup subscribes (Account.create, Case.create,
  Opportunity.create, Opportunity.fieldUpdate.stage, Opportunity.fieldUpdate.account).
  The header `Signature` is base64 of `<webhook id>:<hex HMAC-SHA256 of the body>`,
  keyed with ESPOCRM_WEBHOOK_SECRET (EspoCRM 10, `Espo\\Core\\Webhook\\Sender`; the
  add-on sets that secret on each of its webhooks). The body is a JSON array of records.
  The answer is 200 once every event is queued, 401 for a bad signature, 400 for a body
  that is not such an array, 413 above MAX_INBOUND.
- `POST /espocrm/seed` from events-setup, signed the same way, with
  `{"opportunities": {"<id>": "<account id>", ...}}`: the account of every opportunity.
  EspoCRM's stage change carries only the stage, but `opportunity.won` names the
  account, so the relay keeps that map in its state volume and updates it from the
  create and account-change webhooks.

What becomes an event (declared in the manifest, `exposes[espocrm.crm].events`):

| EspoCRM | Event | Data |
|---|---|---|
| Account.create | account.created | account_id |
| Case.create | case.created | case_id, account_id when set |
| Opportunity.create with the won stage, Opportunity.fieldUpdate.stage to it | opportunity.won | opportunity_id, account_id |

An opportunity whose account the relay does not know produces no `opportunity.won`; it
is counted as `unresolved` and logged with its id.

Outbound: `POST <ESPOCRM_EVENTS_TARGET_URL>/<event>`; the core renders the address, which
ends in `/links/<link>/events`. The body is a structured CloudEvent with ids only:

    {"specversion": "1.0", "id": "<record id>:<event>", "source": "urn:papaia:addon:<link>",
     "type": "<event>", "subject": "<record id>", "time": ..., "datacontenttype":
     "application/json", "data": {...}}

The id is stable, so a webhook EspoCRM repeats is removed by the receiver; an
opportunity won a second time after being reopened is therefore not reported again.
Headers: `webhook-id` (one per event, kept on retries), `webhook-timestamp` and
`webhook-signature: v1,<base64 HMAC-SHA256>` over `<webhook-id>.<timestamp>.<link>/<event>`,
a line feed and the body, keyed with the base64-decoded ESPOCRM_EVENTS_SECRET (papaia
Flow's form, docs/events.md of the core). While the core has rendered no receiver
(ESPOCRM_EVENTS_TARGET_URL empty) the relay sends nothing and counts the events as
`no_target`.

Delivery: 2xx is done; 429, 5xx and network errors are retried with backoff (and
`Retry-After`) for up to MAX_AGE; any other answer drops the event as refused. The queue
lives in memory. `GET /health`: 200 while deliveries succeed, 503 with
`"status": "failing"` once none succeeded for ESPOCRM_EVENTS_UNHEALTHY_AFTER seconds.

Logs carry event names, record ids, counts and status codes, never a secret or record
content.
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
import tempfile
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

COMPONENT = "espocrm-bridge"
WEBHOOK_PREFIX = "/espocrm/webhook/"
SEED_PATH = "/espocrm/seed"
MAX_INBOUND = 2 * 1024 * 1024
MAX_QUEUE = 10000
MAX_AGE = 24 * 3600
MAX_MAP = 1_000_000
TIMEOUT = 10
BACKOFF = (5, 15, 60, 300, 900)
UNHEALTHY_AFTER = 900
STATE_FILE = "opportunity-accounts.json"
# The receiver's address as the core renders it: .../links/<link>/events.
_TARGET_PATH = re.compile(r"/links/(?P<link>[a-z][a-z0-9-]{0,62})/events\Z")
_RECORD_ID = re.compile(r"\A[0-9a-f]{17}\Z")
_EVENTS = frozenset({"account.created", "case.created", "opportunity.won"})
_WEBHOOKS = frozenset({
    "Account.create",
    "Case.create",
    "Opportunity.create",
    "Opportunity.fieldUpdate.stage",
    "Opportunity.fieldUpdate.account",
})


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    webhook_secret: bytes
    target: urllib.parse.SplitResult | None = None
    link: str = ""
    key: bytes = b""
    won_stage: str = "Closed Won"
    state_dir: Path | None = None
    ca_file: str | None = None
    listen_port: int = 8080
    unhealthy_after: int = UNHEALTHY_AFTER

    @property
    def source(self) -> str:
        return f"urn:papaia:addon:{self.link}"


def _placeholder(value: str) -> bool:
    return not value or value.startswith(("GENERATE_", "CHANGE_ME", "REPLACE_WITH_"))


def _secret(value: str) -> bytes:
    try:
        key = base64.b64decode(value.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise ConfigError("ESPOCRM_EVENTS_SECRET is not base64") from None
    if len(key) < 32:
        raise ConfigError("ESPOCRM_EVENTS_SECRET must decode to at least 32 bytes")
    return key


def load_config(environ: dict | None = None) -> Config:
    """The relay's settings; ConfigError names the first one missing or malformed."""
    env = os.environ if environ is None else environ
    webhook_secret = env.get("ESPOCRM_WEBHOOK_SECRET", "")
    if _placeholder(webhook_secret) or len(webhook_secret) < 32:
        raise ConfigError("ESPOCRM_WEBHOOK_SECRET must be set, at least 32 characters")
    raw = env.get("ESPOCRM_EVENTS_UNHEALTHY_AFTER", "").strip()
    if raw and (not raw.isdigit() or not 60 <= int(raw) <= 7 * 24 * 3600):
        raise ConfigError("ESPOCRM_EVENTS_UNHEALTHY_AFTER: whole seconds from 60 to 604800")
    stage = env.get("ESPOCRM_EVENTS_WON_STAGE", "").strip() or "Closed Won"
    if len(stage) > 100:
        raise ConfigError("ESPOCRM_EVENTS_WON_STAGE: at most 100 characters")
    state = env.get("ESPOCRM_BRIDGE_STATE_DIR", "").strip()
    common = {
        "webhook_secret": webhook_secret.encode(),
        "won_stage": stage,
        "state_dir": Path(state) if state else None,
        "ca_file": env.get("ESPOCRM_EVENTS_CA_FILE") or None,
        "unhealthy_after": int(raw) if raw else UNHEALTHY_AFTER,
    }
    url = env.get("ESPOCRM_EVENTS_TARGET_URL", "").strip()
    if not url:
        return Config(**common)
    target = urllib.parse.urlsplit(url)
    if target.scheme not in ("http", "https") or not target.hostname:
        raise ConfigError("ESPOCRM_EVENTS_TARGET_URL must be an http or https address")
    if target.username or target.password or target.query or target.fragment:
        raise ConfigError("ESPOCRM_EVENTS_TARGET_URL takes no user, query or fragment")
    found = _TARGET_PATH.search(target.path)
    if not found:
        raise ConfigError("ESPOCRM_EVENTS_TARGET_URL must end in /links/<link>/events")
    secret = env.get("ESPOCRM_EVENTS_SECRET", "")
    if _placeholder(secret):
        raise ConfigError("ESPOCRM_EVENTS_SECRET is not set")
    return Config(target=target, link=found["link"], key=_secret(secret), **common)


def iso_now(moment: float | None = None) -> str:
    value = _dt.datetime.fromtimestamp(time.time() if moment is None else moment, _dt.UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def verify_webhook(secret: bytes, body: bytes, header: str | None) -> bool:
    """EspoCRM's `Signature`: base64 of `<webhook id>:<hex HMAC-SHA256(body)>`."""
    if not header or len(header) > 512:
        return False
    try:
        decoded = base64.b64decode(header.strip(), validate=True).decode("ascii")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return False
    _, sep, given = decoded.rpartition(":")
    if not sep:
        return False
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(given.encode(), expected.encode())


@dataclass(frozen=True)
class Event:
    name: str
    subject: str
    data: dict

    @property
    def event_id(self) -> str:
        return f"{self.subject}:{self.name}"


def cloud_event(config: Config, event: Event, moment: float | None = None) -> bytes:
    """The body: a structured CloudEvent with ids only."""
    body = {
        "specversion": "1.0",
        "id": event.event_id,
        "source": config.source,
        "type": event.name,
        "subject": event.subject,
        "time": iso_now(moment),
        "datacontenttype": "application/json",
        "data": event.data,
    }
    return json.dumps(body, separators=(",", ":"), sort_keys=True).encode()


def signature(key: bytes, msg_id: str, timestamp: int, link: str, event: str,
              body: bytes) -> str:
    signed = f"{msg_id}.{timestamp}.{link}/{event}\n".encode() + body
    return "v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()


def headers(config: Config, msg_id: str, event: str, body: bytes,
            timestamp: int) -> dict[str, str]:
    return {
        "content-type": "application/cloudevents+json",
        "webhook-id": msg_id,
        "webhook-timestamp": str(timestamp),
        "webhook-signature": signature(config.key, msg_id, timestamp, config.link, event, body),
    }


def emit(event: str, **fields: object) -> None:
    record = {"time": iso_now(), "component": COMPONENT, "event": event, **fields}
    print(json.dumps(record, sort_keys=True), file=sys.stderr, flush=True)


def _record_id(value: object) -> str | None:
    return value if isinstance(value, str) and _RECORD_ID.match(value) else None


class AccountMap:
    """Opportunity id -> account id, kept in the state volume (ids only)."""

    def __init__(self, state_dir: Path | None) -> None:
        self.path = state_dir / STATE_FILE if state_dir else None
        self.lock = threading.Lock()
        self.items: dict[str, str] = {}
        if self.path and self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                emit("state_unreadable")
                loaded = {}
            self.items = self._valid(loaded.get("opportunities") if isinstance(loaded, dict) else None)

    @staticmethod
    def _valid(raw: object) -> dict[str, str]:
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if _record_id(k) and _record_id(v)}

    def get(self, opportunity_id: str) -> str | None:
        with self.lock:
            return self.items.get(opportunity_id)

    def set(self, opportunity_id: str, account_id: str | None) -> None:
        with self.lock:
            if account_id is None:
                if self.items.pop(opportunity_id, None) is None:
                    return
            elif self.items.get(opportunity_id) == account_id:
                return
            elif len(self.items) >= MAX_MAP:
                emit("state_full", opportunity_id=opportunity_id)
                return
            else:
                self.items[opportunity_id] = account_id
            self._save()

    def replace(self, raw: object) -> int:
        valid = self._valid(raw)
        if len(valid) > MAX_MAP:
            raise ValueError("too many opportunities")
        with self.lock:
            self.items = valid
            self._save()
            return len(valid)

    def _save(self) -> None:
        if not self.path:
            return
        data = json.dumps({"opportunities": self.items}, separators=(",", ":"), sort_keys=True)
        try:
            with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False,
                                             encoding="utf-8") as handle:
                handle.write(data)
            os.replace(handle.name, self.path)
        except OSError:
            emit("state_not_written")


def events_from(webhook: str, record: dict, won_stage: str, accounts: AccountMap,
                on_unresolved=None) -> list[Event]:
    """The catalog events of one record of a webhook; updates the account map."""
    record_id = _record_id(record.get("id"))
    if record_id is None:
        return []
    if webhook == "Account.create":
        return [Event("account.created", record_id, {"account_id": record_id})]
    if webhook == "Case.create":
        data = {"case_id": record_id}
        account = _record_id(record.get("accountId"))
        if account:
            data["account_id"] = account
        return [Event("case.created", record_id, data)]
    if webhook == "Opportunity.fieldUpdate.account":
        accounts.set(record_id, _record_id(record.get("accountId")))
        return []
    if webhook == "Opportunity.create":
        accounts.set(record_id, _record_id(record.get("accountId")))
    if webhook in ("Opportunity.create", "Opportunity.fieldUpdate.stage"):
        if record.get("stage") != won_stage:
            return []
        account = _record_id(record.get("accountId")) or accounts.get(record_id)
        if account is None:
            emit("unresolved", event_name="opportunity.won", opportunity_id=record_id)
            if on_unresolved is not None:
                on_unresolved()
            return []
        return [Event("opportunity.won", record_id,
                      {"opportunity_id": record_id, "account_id": account})]
    return []


@dataclass
class Item:
    event: Event
    msg_id: str
    created: float
    attempts: int = 0
    not_before: float = 0.0


@dataclass
class Counters:
    received: int = 0
    delivered: int = 0
    retried: int = 0
    refused: int = 0
    expired: int = 0
    dropped_full: int = 0
    no_target: int = 0
    unresolved: int = 0
    last_status: int | None = None
    failing_since: float | None = None

    def snapshot(self, queued: int) -> dict:
        return {"queued": queued, "received": self.received, "delivered": self.delivered,
                "retried": self.retried, "refused": self.refused, "expired": self.expired,
                "dropped_full": self.dropped_full, "no_target": self.no_target,
                "unresolved": self.unresolved, "last_status": self.last_status}


def post(config: Config, event: str, body: bytes,
         head: dict[str, str]) -> tuple[int | None, float | None]:
    """One POST; (status, Retry-After seconds) or (None, None) on a network error."""
    target = config.target
    assert target is not None
    path = f"{target.path}/{event}"
    if target.scheme == "https":
        context = ssl.create_default_context(cafile=config.ca_file)
        conn = http.client.HTTPSConnection(target.hostname, target.port, timeout=TIMEOUT,
                                           context=context)
    else:
        conn = http.client.HTTPConnection(target.hostname, target.port, timeout=TIMEOUT)
    try:
        conn.request("POST", path, body=body, headers=head)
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

    def __init__(self, config: Config, *, send=post, clock=time.time,
                 accounts: AccountMap | None = None) -> None:
        self.config = config
        self.send = send
        self.clock = clock
        self.accounts = accounts if accounts is not None else AccountMap(config.state_dir)
        self.queue: collections.deque[Item] = collections.deque()
        self.lock = threading.Condition()
        self.counters = Counters()

    def take(self, webhook: str, records: list) -> bool:
        """Turn one webhook delivery into queued events; False when the queue is full."""
        for record in records:
            if not isinstance(record, dict):
                continue
            found = events_from(webhook, record, self.config.won_stage, self.accounts,
                                on_unresolved=self._unresolved)
            for event in found:
                if not self.accept(event):
                    return False
        return True

    def _unresolved(self) -> None:
        with self.lock:
            self.counters.unresolved += 1

    def accept(self, event: Event) -> bool:
        with self.lock:
            if self.config.target is None:
                self.counters.no_target += 1
                emit("no_target", event_name=event.name, subject=event.subject)
                return True
            if len(self.queue) >= MAX_QUEUE:
                self.counters.dropped_full += 1
                emit("queue_full", event_name=event.name, subject=event.subject)
                return False
            self.queue.append(Item(event, uuid.uuid4().hex, self.clock()))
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
        now = self.clock()
        name = item.event.name
        body = cloud_event(self.config, item.event, item.created)
        status, retry_after = self.send(self.config, name, body,
                                        headers(self.config, item.msg_id, name, body, int(now)))
        item.attempts += 1
        self.counters.last_status = status
        fields = {"event_name": name, "subject": item.event.subject, "status": status}
        if status is not None and 200 <= status < 300:
            self.counters.delivered += 1
            self.counters.failing_since = None
            emit("delivered", attempts=item.attempts, **fields)
            return
        if self.counters.failing_since is None:
            self.counters.failing_since = now
        if status is None or status == 429 or status >= 500:
            if now - item.created >= MAX_AGE:
                self.counters.expired += 1
                emit("expired", attempts=item.attempts, **fields)
                return
            wait = BACKOFF[min(item.attempts - 1, len(BACKOFF) - 1)]
            if retry_after is not None:
                wait = max(wait, min(retry_after, BACKOFF[-1]))
            item.not_before = now + wait
            self.counters.retried += 1
            emit("retry", attempts=item.attempts, wait=int(wait), **fields)
            with self.lock:
                self.queue.append(item)
            return
        self.counters.refused += 1
        emit("refused", **fields)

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
        return {"status": "failing" if failing else "ok",
                "target": self.config.target is not None, **found}


def parse_records(raw: bytes) -> list:
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, list) or len(data) > 1000:
        raise ValueError("records")
    return data


def handler_for(relay: Relay):
    secret = relay.config.webhook_secret

    class Handler(BaseHTTPRequestHandler):
        server_version = COMPONENT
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

        def read_signed(self) -> bytes | None:
            try:
                length = int(self.headers.get("Content-Length") or "-1")
            except ValueError:
                length = -1
            if length < 0 or length > MAX_INBOUND:
                self.answer(413, {"error": "size"})
                return None
            raw = self.rfile.read(length)
            if not verify_webhook(secret, raw, self.headers.get("Signature")):
                self.answer(401, {"error": "signature"})
                return None
            return raw

        def do_POST(self) -> None:
            if self.path == SEED_PATH:
                raw = self.read_signed()
                if raw is None:
                    return
                try:
                    data = json.loads(raw.decode("utf-8"))
                    count = relay.accounts.replace(
                        data.get("opportunities") if isinstance(data, dict) else None)
                except (ValueError, UnicodeDecodeError):
                    self.answer(400, {"error": "body"})
                    return
                emit("seeded", opportunities=count)
                self.answer(200, {"opportunities": count})
                return
            webhook = self.path[len(WEBHOOK_PREFIX):] if self.path.startswith(WEBHOOK_PREFIX) else ""
            if webhook not in _WEBHOOKS:
                self.answer(404, {"error": "not_found"})
                return
            raw = self.read_signed()
            if raw is None:
                return
            try:
                records = parse_records(raw)
            except (ValueError, UnicodeDecodeError):
                self.answer(400, {"error": "body"})
                return
            if not relay.take(webhook, records):
                # EspoCRM keeps the batch and sends it again later.
                self.answer(503, {"error": "queue_full"})
                return
            self.answer(200, {"status": "queued"})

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
    server = ThreadingHTTPServer(("0.0.0.0", config.listen_port), handler_for(relay))  # internal network
    stop = threading.Event()
    sender = threading.Thread(target=relay.run_sender, args=(stop,), daemon=True)
    sender.start()

    def shutdown(_signum, _frame) -> None:
        stop.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    emit("started", link=config.link or None, target=config.target is not None,
         opportunities=len(relay.accounts.items))
    server.serve_forever()
    emit("stopped", **relay.health())
    return 0


if __name__ == "__main__":
    sys.exit(main())
