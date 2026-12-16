"""An OpenID Connect provider for live tests, with what a relying party calls from its server.

Serves the endpoints of a realm below `https://<host>:<port>/realms/papaia/protocol/openid-connect/`:
`token` (authorization code with client secret, and PKCE where the request has a challenge),
`certs` and `userinfo`, and the discovery document below the issuer. The login page is left out.
Either `code()` hands out the code a person's login would have led to, or the browser calls `auth`,
which signs in the person set in `login` without asking and, like Keycloak, answers 400 to a
callback the client does not allow (`redirect_uris`). The server certificate comes from a CA made per run (`ca_file`), tokens are signed with
RS256; `openssl` does both, so nothing but the standard library is needed. It listens on every
address, so a container reaches it through `host-gateway`, as it reaches the published port of
a reverse proxy. For tests only: it knows no passwords and forgets everything when it stops.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urlencode, urljoin


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _openssl(*args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(["openssl", *args], input=stdin, capture_output=True, check=True).stdout


class Provider:
    """One realm at `issuer`; files (keys, certificates) go to `folder`."""

    def __init__(self, host: str, port: int, client: str, secret: str, folder: Path,
                 redirect_uris: list[str] | None = None, root_url: str = "") -> None:
        self.issuer = f"https://{host}:{port}/realms/papaia"
        self.client = client
        self.secret = secret
        self.ca_file = folder / "ca.crt"
        self._signing_key = folder / "signing.key"
        self._codes: dict[str, dict] = {}
        self._access: dict[str, dict] = {}
        self.refused: list[str] = []
        self.login: tuple[str, list[str]] | None = None
        self.asked: list[str] = []  # the callback of every request to `auth`
        self._redirect_uris = [urljoin(root_url, uri) for uri in redirect_uris or []]
        cert, key = self._certificates(host, folder)
        _openssl("genrsa", "-out", str(self._signing_key), "2048")
        modulus = _openssl("rsa", "-in", str(self._signing_key), "-noout", "-modulus")
        self._jwks = {"keys": [{
            "kty": "RSA", "kid": "test", "use": "sig", "alg": "RS256", "e": "AQAB",
            "n": _b64(bytes.fromhex(modulus.decode().strip().partition("=")[2])),
        }]}
        self._server = ThreadingHTTPServer(("0.0.0.0", port), self._handler())  # nosec B104
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def allows(self, redirect_uri: str) -> bool:
        """Keycloak's rule: the exact address, or the start of one that ends in * and has no query."""
        return any(
            redirect_uri.partition("?")[0].startswith(uri[:-1]) if uri.endswith("*") and "?" not in uri
            else redirect_uri == uri
            for uri in self._redirect_uris)

    def code(self, user: str, groups: list[str] | None, nonce: str, challenge: str, redirect_uri: str) -> str:
        """The code for a login of `user`; `groups` None leaves the claim out of the token."""
        claims = {"sub": f"sub-{user}", "preferred_username": user, "name": f"{user.title()} Test", "given_name": user.title(),
                  "family_name": "Test", "email": f"{user}@example.test", "nonce": nonce}
        if groups is not None:
            claims["groups"] = groups
        code = secrets.token_hex(16)
        self._codes[code] = {"claims": claims, "challenge": challenge, "redirect_uri": redirect_uri}
        return code

    # --- internals ---------------------------------------------------------------------

    def _certificates(self, host: str, folder: Path) -> tuple[str, str]:
        ca_key, key, request, cert, ext = (
            str(folder / n) for n in ("ca.key", "server.key", "server.csr", "server.crt", "server.ext"))
        _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-keyout", ca_key,
                 "-out", str(self.ca_file), "-subj", "/CN=Test CA")
        _openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", request, "-subj", f"/CN={host}")
        Path(ext).write_text(f"subjectAltName=DNS:{host}\n", encoding="ascii")
        _openssl("x509", "-req", "-in", request, "-CA", str(self.ca_file), "-CAkey", ca_key,
                 "-set_serial", "2", "-days", "1", "-extfile", ext, "-out", cert)
        return cert, key

    def _jwt(self, claims: dict) -> str:
        head = _b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "test"}).encode())
        signed = f"{head}.{_b64(json.dumps(claims).encode())}"
        signature = _openssl("dgst", "-sha256", "-sign", str(self._signing_key), stdin=signed.encode())
        return f"{signed}.{_b64(signature)}"

    def _token(self, form: dict[str, str]) -> dict | None:
        login = self._codes.pop(form.get("code", ""), None)
        verifier = form.get("code_verifier", "")
        wrong = [name for name, ok in (
            ("grant_type", form.get("grant_type") == "authorization_code"),
            ("client", (form.get("client_id"), form.get("client_secret")) == (self.client, self.secret)),
            ("code", login is not None),
            ("redirect_uri", login is not None and form.get("redirect_uri") == login["redirect_uri"]),
            ("code_verifier", login is not None and (
                not login["challenge"] or _b64(hashlib.sha256(verifier.encode()).digest()) == login["challenge"])),
        ) if not ok]
        if wrong or login is None:
            self.refused.append(", ".join(wrong))
            return None
        now = int(time.time())
        access = secrets.token_hex(16)
        claims = {**login["claims"], "iss": self.issuer, "aud": self.client, "azp": self.client,
                  "typ": "ID", "iat": now, "exp": now + 300}
        self._access[access] = login["claims"]
        return {"id_token": self._jwt(claims), "access_token": access, "token_type": "Bearer", "expires_in": 300}

    def _discovery(self) -> dict:
        base = f"{self.issuer}/protocol/openid-connect"
        return {
            "issuer": self.issuer, "authorization_endpoint": f"{base}/auth", "token_endpoint": f"{base}/token",
            "jwks_uri": f"{base}/certs", "userinfo_endpoint": f"{base}/userinfo",
            "response_types_supported": ["code"], "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
        }

    def _authorize(self, query: dict[str, str]) -> str | None:
        """The callback with its code, or None for a request Keycloak refuses with an error page."""
        callback = query.get("redirect_uri", "")
        self.asked.append(callback)
        if query.get("client_id") != self.client or not self.allows(callback) or self.login is None:
            return None
        code = self.code(*self.login, query.get("nonce", ""), query.get("code_challenge", ""), callback)
        answer = urlencode({"state": query.get("state", ""), "iss": self.issuer, "code": code})
        return f"{callback}{'&' if '?' in callback else '?'}{answer}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                path, _, query = self.path.partition("?")
                if path.endswith("/.well-known/openid-configuration"):
                    self.answer(200, provider._discovery())
                elif path.endswith("/protocol/openid-connect/auth"):
                    callback = provider._authorize({k: v[0] for k, v in parse_qs(query).items()})
                    if callback is None:
                        self.answer(400, {"error": "Invalid parameter: redirect_uri"})
                        return
                    self.send_response(302)
                    self.send_header("Location", callback)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif path.endswith("/protocol/openid-connect/certs"):
                    self.answer(200, provider._jwks)
                elif path.endswith("/protocol/openid-connect/userinfo") and token in provider._access:
                    self.answer(200, provider._access[token])
                else:
                    self.answer(404, {"error": "not_found"})

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode()
                tokens = None
                if self.path.endswith("/protocol/openid-connect/token"):
                    form = {k: v[0] for k, v in parse_qs(body).items()}
                    kind, _, value = self.headers.get("Authorization", "").partition(" ")
                    if kind == "Basic":
                        client, _, secret = base64.b64decode(value).decode().partition(":")
                        form |= {"client_id": unquote_plus(client), "client_secret": unquote_plus(secret)}
                    tokens = provider._token(form)
                self.answer(200 if tokens else 400, tokens or {"error": "invalid_grant"})

            def answer(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: object) -> None:
                """Quiet: the test says what went wrong."""

        return Handler


def main() -> None:
    """Serves one client until the process ends; `<folder>/ready` says that it listens."""
    parser = argparse.ArgumentParser(description="Stand-in OpenID Connect provider for live tests.")
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--client-file", type=Path, required=True, help="the client as Keycloak imports it")
    parser.add_argument("--secret", required=True)
    parser.add_argument("--root-url", required=True, help="the address the client's relative callbacks belong to")
    parser.add_argument("--user", required=True)
    parser.add_argument("--groups", default="", help="comma-separated")
    args = parser.parse_args()
    client = json.loads(args.client_file.read_text(encoding="utf-8"))
    provider = Provider(args.host, args.port, client["clientId"], args.secret, args.folder,
                        client["redirectUris"], args.root_url)
    provider.login = (args.user, [group for group in args.groups.split(",") if group])
    (args.folder / "ready").touch()
    threading.Event().wait()


if __name__ == "__main__":
    main()
