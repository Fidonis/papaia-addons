"""Unit tests of espocrm/operator/realm.py against an in-memory Keycloak admin API.

The fake serves only the routes the script uses, keeps the realm in memory and records
every write, so a test can check what was created, that `--check` writes nothing, that a
second run finds nothing to change and that no secret reaches the output.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "espocrm" / "operator"))

import realm

PASSWORD = "admin-pass-" + "p" * 20
SECRET = "client-secret-" + "s" * 24
CRM = "https://crm.example.org"


class FakeKeycloak:
    def __init__(self) -> None:
        self.roles: dict[str, dict] = {"default-roles-test": {"id": "r0", "name": "default-roles-test"}}
        self.clients: dict[str, dict] = {}
        self.secrets: dict[str, str] = {}
        self.mappers: dict[str, list[dict]] = {}
        self.optional: dict[str, set[str]] = {}
        self.scopes: dict[str, dict] = {}
        self.scope_roles: dict[str, list[str]] = {}
        self.writes: list[str] = []

    def add_client(self, client_id: str, **extra: object) -> str:
        uid = str(uuid.uuid4())
        self.clients[uid] = {"id": uid, "clientId": client_id, "attributes": {}, **extra}
        self.mappers[uid] = []
        self.optional[uid] = set()
        return uid

    def by_client_id(self, client_id: str) -> dict | None:
        return next((c for c in self.clients.values() if c["clientId"] == client_id), None)

    def handle(self, method: str, path: str, query: dict, body: object) -> tuple[int, object]:
        if method != "GET" and not path.endswith("/token"):
            self.writes.append(f"{method} {path}")
        if path == "/realms/master/protocol/openid-connect/token":
            ok = body.get("password") == [PASSWORD] and body.get("client_id") == ["admin-cli"]
            return (200, {"access_token": "tok"}) if ok else (401, {})
        prefix = "/admin/realms/test"
        if not path.startswith(prefix):
            return 404, {}
        p = path[len(prefix):]
        if m := re.fullmatch(r"/roles/([^/]+)", p):
            role = self.roles.get(urllib.parse.unquote(m[1]))
            return (200, role) if role else (404, {})
        if p == "/roles" and method == "POST":
            self.roles[body["name"]] = {"id": str(uuid.uuid4()), **body}
            return 201, None
        if p == "/clients" and method == "GET":
            wanted = query.get("clientId", [None])[0]
            return 200, [dict(c, protocolMappers=self.mappers[c["id"]])
                         for c in self.clients.values() if c["clientId"] == wanted]
        if p == "/clients" and method == "POST":
            body = dict(body)
            uid = self.add_client(body.pop("clientId"))
            self.secrets[uid] = body.pop("secret", "generated")
            mappers = body.pop("protocolMappers", [])
            self.clients[uid].update(body)
            self.mappers[uid] = [dict(m, id=str(uuid.uuid4())) for m in mappers]
            return 201, None
        if m := re.fullmatch(r"/clients/([^/]+)", p):
            assert method == "PUT" and "protocolMappers" not in body
            body = dict(body)
            if "secret" in body:
                self.secrets[m[1]] = body.pop("secret")
            self.clients[m[1]].update(body)
            return 204, None
        if m := re.fullmatch(r"/clients/([^/]+)/client-secret", p):
            return 200, {"type": "secret", "value": self.secrets.get(m[1], "")}
        if m := re.fullmatch(r"/(clients|client-scopes)/([^/]+)/protocol-mappers/models(?:/([^/]+))?", p):
            owner = m[2] if m[1] == "clients" else "scope:" + m[2]
            items = self.mappers.setdefault(owner, [])
            if method == "GET":
                return 200, items
            if method == "POST":
                items.append(dict(body, id=str(uuid.uuid4())))
                return 201, None
            self.mappers[owner] = [x for x in items if x["id"] != m[3]]
            return 204, None
        if p == "/client-scopes" and method == "GET":
            return 200, list(self.scopes.values())
        if p == "/client-scopes" and method == "POST":
            sid = str(uuid.uuid4())
            self.scopes[sid] = {"id": sid, **body}
            return 201, None
        if m := re.fullmatch(r"/client-scopes/([^/]+)", p):
            self.scopes[m[1]].update(body)
            return 204, None
        if m := re.fullmatch(r"/client-scopes/([^/]+)/scope-mappings/realm", p):
            have = self.scope_roles.setdefault(m[1], [])
            if method == "GET":
                return 200, [self.roles[n] for n in have]
            have.extend(r["name"] for r in body)
            return 204, None
        if m := re.fullmatch(r"/clients/([^/]+)/optional-client-scopes(?:/([^/]+))?", p):
            if method == "GET":
                return 200, [self.scopes[s] for s in self.optional[m[1]]]
            self.optional[m[1]].add(m[2])
            return 204, None
        return 404, {}


def serve(fake: FakeKeycloak) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _go(self) -> None:
            url = urllib.parse.urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            if self.headers.get("Content-Type") == "application/json":
                body = json.loads(raw)
            else:
                body = urllib.parse.parse_qs(raw.decode())
            if not url.path.endswith("/token") and self.headers.get("Authorization") != "Bearer tok":
                code, answer = 401, {}
            else:
                code, answer = fake.handle(self.command, url.path, urllib.parse.parse_qs(url.query), body)
            data = b"" if answer is None else json.dumps(answer).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_DELETE = _go

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class RealmScript(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = FakeKeycloak()
        self.fake.add_client("papaia-me", attributes={"other": "x"})
        self.fake.add_client("papaia-work")
        self.fake.add_client("flow-engine", serviceAccountsEnabled=True)
        self.server = serve(self.fake)
        self.addCleanup(self.server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.creds = self.dir / "kc-admin"
        self.creds.write_text(f"username=admin\npassword={PASSWORD}\n")
        self.creds.chmod(0o600)
        self.env = self.dir / ".env"
        self.env.write_text(f"CRM_HOST={CRM}\nKC_ESPOCRM_CLIENT_SECRET={SECRET}\nOTHER=1\n")

    def run_script(self, *extra: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        args = ["--url", f"http://127.0.0.1:{self.server.server_port}", "--realm", "test",
                "--credentials", str(self.creds), "--env-file", str(self.env),
                "--service-client", "flow-engine", *extra]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = realm.main(args)
        text = out.getvalue() + err.getvalue()
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn(SECRET, text)
        return code, text

    def test_check_on_an_empty_realm_writes_nothing_and_reports_drift(self) -> None:
        code, text = self.run_script("--check")
        self.assertEqual(code, 1)
        self.assertEqual(self.fake.writes, [])
        self.assertIn("would change: client espocrm: created", text)
        self.assertIn("would change: realm role espocrm-admin: created", text)

    def test_apply_creates_everything_and_a_second_run_finds_nothing(self) -> None:
        code, text = self.run_script()
        self.assertEqual(code, 0, text)
        fake = self.fake
        self.assertTrue({"espocrm-user", "espocrm-admin"} <= set(fake.roles))

        crm = fake.by_client_id("espocrm")
        self.assertEqual(crm["rootUrl"], CRM)
        self.assertEqual(fake.secrets[crm["id"]], SECRET)
        self.assertEqual(crm["attributes"]["pkce.code.challenge.method"], "S256")
        # EspoCRM signs out with post_logout_redirect_uri=<root URL>. `+` stands for the
        # redirect URIs, and the only one is the sign-in callback, so it would not cover it.
        self.assertEqual(crm["redirectUris"], ["/oauth-callback.php"])
        self.assertEqual(crm["attributes"]["post.logout.redirect.uris"], "/*")
        self.assertEqual([m["name"] for m in fake.mappers[crm["id"]]], ["groups"])

        mcp = fake.by_client_id("mcp-espocrm")
        self.assertTrue(mcp["bearerOnly"])
        self.assertFalse(mcp["serviceAccountsEnabled"])

        (scope,) = fake.scopes.values()
        self.assertEqual(scope["name"], "aud-mcp-espocrm")
        mappers = {m["name"]: m for m in fake.mappers["scope:" + scope["id"]]}
        self.assertEqual(mappers["audience"]["config"]["included.client.audience"], "mcp-espocrm")
        self.assertEqual(mappers["audience"]["config"]["id.token.claim"], "false")
        self.assertEqual(mappers["roles"]["config"]["claim.name"], "roles")
        self.assertEqual(sorted(fake.scope_roles[scope["id"]]), ["espocrm-admin", "espocrm-user"])

        for client_id in ("papaia-me", "papaia-work"):
            client = fake.by_client_id(client_id)
            self.assertEqual(client["attributes"][realm.TOKEN_EXCHANGE], "true")
            self.assertEqual(fake.optional[client["id"]], {scope["id"]})
            (mapper,) = fake.mappers[client["id"]]
            self.assertEqual(mapper["config"], realm.PERSON_ID_MAPPER["config"])
        self.assertEqual(fake.by_client_id("papaia-me")["attributes"]["other"], "x")

        flow = fake.by_client_id("flow-engine")
        self.assertEqual(fake.optional[flow["id"]], {scope["id"]})
        self.assertEqual(fake.mappers[flow["id"]], [])
        self.assertNotIn(realm.TOKEN_EXCHANGE, flow["attributes"])

        writes = len(fake.writes)
        code, text = self.run_script("--check")
        self.assertEqual((code, len(fake.writes)), (0, writes), text)
        self.assertIn("nothing to change", text)

    def test_drift_is_corrected_and_foreign_mappers_stay(self) -> None:
        self.run_script()
        me = self.fake.by_client_id("papaia-me")
        mappers = self.fake.mappers[me["id"]]
        mappers[0]["config"] = dict(mappers[0]["config"], **{"id.token.claim": "true"})
        mappers.append({"id": "own", "name": "locale", "protocolMapper": "x", "config": {"claim.name": "locale"}})
        crm = self.fake.by_client_id("espocrm")
        self.fake.secrets[crm["id"]] = "rotated-elsewhere"
        crm["rootUrl"] = "https://old.example.org"

        code, text = self.run_script("--check")
        self.assertEqual(code, 1)
        self.assertIn("client papaia-me: mapper person_id removed (differs)", text)
        self.assertIn("secret (from KC_ESPOCRM_CLIENT_SECRET)", text)
        self.assertIn("client espocrm: rootUrl, secret", text)

        self.assertEqual(self.run_script()[0], 0)
        names = sorted(m["name"] for m in self.fake.mappers[me["id"]])
        self.assertEqual(names, ["locale", "person_id"])
        self.assertEqual(self.fake.secrets[crm["id"]], SECRET)
        self.assertEqual(self.run_script("--check")[0], 0)

    def test_missing_exchange_client_is_reported_not_created(self) -> None:
        code, text = self.run_script("--exchange-client", "papaia-chat-relay")
        self.assertEqual(code, 0)
        self.assertIn("note: client papaia-chat-relay does not exist", text)
        self.assertIsNone(self.fake.by_client_id("papaia-chat-relay"))

    def test_refuses_a_readable_credentials_file(self) -> None:
        self.creds.chmod(0o644)
        code, text = self.run_script()
        self.assertEqual(code, 2)
        self.assertIn("readable by group or others", text)
        self.assertEqual(self.fake.writes, [])

    def test_refuses_placeholders_in_the_env_file(self) -> None:
        self.env.write_text(f"CRM_HOST={CRM}\nKC_ESPOCRM_CLIENT_SECRET=GENERATE_SECRET\n")
        code, text = self.run_script()
        self.assertEqual(code, 2)
        self.assertIn("KC_ESPOCRM_CLIENT_SECRET", text)

    def test_refuses_plain_http_to_another_host(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            code = realm.main(["--url", "http://auth.example.org", "--realm", "test",
                               "--credentials", str(self.creds), "--env-file", str(self.env)])
        self.assertEqual(code, 2)
        self.assertIn("https", out.getvalue())


if __name__ == "__main__":
    unittest.main()
