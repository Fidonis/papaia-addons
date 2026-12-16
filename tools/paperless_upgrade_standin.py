"""Stand-in for the services around the paperless add-on in tools/test_paperless_upgrade_live.py.

One plain HTTP server on the test's own network, started in the MCP server's image (for
its python-jose):

- an OpenID provider with discovery, PKCE, RS256 and JWKS, whose authorization endpoint
  signs in the person set before with `PUT /person`, without asking;
- `POST /mint`: an access token with the given claims, signed with the same key;
- the receiver of the add-on's event relay: it checks the signature of every event and
  lists what it took at `GET /events`.

For this test only: it authenticates nobody.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwk, jwt

ISSUER = os.environ["STANDIN_ISSUER"].rstrip("/")
BASE = urllib.parse.urlsplit(ISSUER).path
EVENT_KEY = base64.b64decode(os.environ["STANDIN_EVENT_SECRET"])
KID = "standin"

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PRIVATE = _key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()
PUBLIC = {**jwk.construct(_key.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode(),
    "RS256").to_dict(), "kid": KID, "use": "sig", "alg": "RS256"}

person: dict = {}
codes: dict[str, dict] = {}
tokens: dict[str, dict] = {}
events: list[dict] = []


def sign(claims: dict) -> str:
    now = int(time.time())
    return jwt.encode({"iss": ISSUER, "iat": now, "exp": now + 600, **claims}, PRIVATE,
                      algorithm="RS256", headers={"kid": KID})


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args) -> None:
        """Nothing: a request line may hold a code."""

    def answer(self, status: int, body: object = None, location: str | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_GET(self) -> None:
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if url.path == f"{BASE}/.well-known/openid-configuration":
            self.answer(200, {
                "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token", "userinfo_endpoint": f"{ISSUER}/userinfo",
                "jwks_uri": f"{ISSUER}/jwks", "response_types_supported": ["code"],
                "id_token_signing_alg_values_supported": ["RS256"],
                "code_challenge_methods_supported": ["S256"]})
        elif url.path == f"{BASE}/jwks":
            self.answer(200, {"keys": [PUBLIC]})
        elif url.path == f"{BASE}/authorize":
            if query.get("code_challenge_method") != "S256":
                self.answer(400, {"error": "invalid_request"})
                return
            code = secrets.token_urlsafe(16)
            codes[code] = {"query": query, "person": dict(person)}
            back = urllib.parse.urlencode({"code": code, "state": query.get("state", "")})
            self.answer(302, None, f"{query['redirect_uri']}?{back}")
        elif url.path == f"{BASE}/userinfo":
            token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            found = tokens.get(token)
            self.answer(200 if found else 401, found)
        elif url.path == "/events":
            self.answer(200, events)
        else:
            self.answer(404)

    def do_POST(self) -> None:
        raw = self.body()
        path = urllib.parse.urlsplit(self.path).path
        if path == f"{BASE}/token":
            form = dict(urllib.parse.parse_qsl(raw.decode()))
            code = codes.pop(form.get("code", ""), None)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(
                form.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
            if (code is None or challenge != code["query"].get("code_challenge")
                    or form.get("redirect_uri") != code["query"].get("redirect_uri")):
                self.answer(400, {"error": "invalid_grant"})
                return
            claims = code["person"]
            access = secrets.token_urlsafe(24)
            tokens[access] = claims
            client = code["query"]["client_id"]
            nonce = code["query"].get("nonce")
            self.answer(200, {"access_token": access, "token_type": "Bearer", "expires_in": 600,
                              "id_token": sign({**claims, "aud": client, "azp": client,
                                                **({"nonce": nonce} if nonce else {})})})
        elif path == "/mint":
            self.answer(200, {"token": sign(json.loads(raw))})
        elif path.startswith("/links/"):
            _, _, link, _, event = path.split("/", 4)
            msg_id = self.headers.get("webhook-id", "")
            stamp = self.headers.get("webhook-timestamp", "")
            signed = f"{msg_id}.{stamp}.{link}/{event}\n".encode() + raw
            mac = "v1," + base64.b64encode(
                hmac.new(EVENT_KEY, signed, hashlib.sha256).digest()).decode()
            valid = hmac.compare_digest(mac, self.headers.get("webhook-signature", ""))
            events.append({"valid": valid, "event": json.loads(raw)})
            self.answer(202 if valid else 401)
        else:
            self.answer(404)

    def do_PUT(self) -> None:
        raw = self.body()
        if self.path != "/person":
            self.answer(404)
            return
        person.clear()
        person.update(json.loads(raw))
        self.answer(200)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
