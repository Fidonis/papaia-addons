#!/usr/bin/env python3
"""Create what the espocrm add-on needs in a realm the core does not manage.

With `AUTH_PROVIDER=external_oidc` the core imports no client and runs no realm sync. This
script creates, in the operator's Keycloak, what the core would otherwise create (README,
"External identity provider"):

- the realm roles `espocrm-user` and `espocrm-admin`;
- the sign-in client `espocrm` from integration/infra/keycloak/espocrm.json, with the root
  URL `CRM_HOST` and the secret `KC_ESPOCRM_CLIENT_SECRET` of the add-on's `.env`;
- the resource server `mcp-espocrm` (bearer only: no flow, no service account);
- the client scope `aud-mcp-espocrm`: the audience `mcp-espocrm`, the flat claim `roles`
  of the token scope, and the two module roles as its role scope;
- on each exchange client (default `papaia-me`, `papaia-work`): standard token exchange,
  `aud-mcp-espocrm` as an optional scope, and the client mapper `person_id` (the Keycloak
  user id) the core gives every client that issues tokens for persons;
- on each service client named with `--service-client` (for example `flow-engine`):
  `aud-mcp-espocrm` as an optional scope only, never `person_id`.

It is idempotent and only adds or corrects: it never deletes a client, role, scope or a
mapper other than one of the names it manages whose configuration differs. `--check`
prints what would change and exits 1 when something would. Exchange or service clients
that do not exist are reported, never created: they belong to the platform.

Credentials of a realm administrator are read from a file (`username=` and `password=`
for the admin realm's `admin-cli`, or `client_id=` and `client_secret=` for a client with
the realm-management roles manage-clients and manage-realm), which must not be readable
by group or others. Neither they nor any client secret are ever printed. Standard library
only; Python 3.11 or later.
"""

from __future__ import annotations

import argparse
import json
import ssl
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ADDON = Path(__file__).resolve().parent.parent
CLIENT_FILE = ADDON / "integration" / "infra" / "keycloak" / "espocrm.json"
AUDIENCE = "mcp-espocrm"
SCOPE = f"aud-{AUDIENCE}"
ROLES = {
    "espocrm-user": "Use the CRM (EspoCRM add-on)",
    "espocrm-admin": "Manage the CRM; EspoCRM administrator (EspoCRM add-on)",
}
EXCHANGE_CLIENTS = ("papaia-me", "papaia-work")
TOKEN_EXCHANGE = "standard.token.exchange.enabled"
PLACEHOLDER_PREFIXES = ("CHANGE_ME", "GENERATE_", "REPLACE_WITH_")

# The client fields of espocrm.json this script holds to the file; everything else of an
# existing client (description, consent, other attributes) is left alone.
CLIENT_FIELDS = (
    "enabled", "clientAuthenticatorType", "baseUrl", "redirectUris", "webOrigins",
    "standardFlowEnabled", "implicitFlowEnabled", "directAccessGrantsEnabled",
    "serviceAccountsEnabled", "publicClient", "bearerOnly", "protocol", "fullScopeAllowed",
)
RESOURCE_SERVER = {
    "clientId": AUDIENCE,
    "name": "EspoCRM tool server",
    "protocol": "openid-connect",
    "enabled": True,
    "bearerOnly": True,
    "publicClient": False,
    "standardFlowEnabled": False,
    "implicitFlowEnabled": False,
    "directAccessGrantsEnabled": False,
    "serviceAccountsEnabled": False,
    "fullScopeAllowed": False,
}

# The same mappers and scope settings as the core's realm sync (tools/lib/realm_sync.py of
# Fidonis/papaia: _audience_mapper, the `roles` entry of PERSON_MAPPERS, PERSON_ID_MAPPER,
# _SCOPE_ATTRIBUTES without the core's own marker), so a realm set up here and one the core
# manages issue the same tokens.
_IN_TOKENS = {
    "access.token.claim": "true",
    "id.token.claim": "true",
    "introspection.token.claim": "true",
    "userinfo.token.claim": "true",
}
AUDIENCE_MAPPER = {
    "name": "audience",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-audience-mapper",
    "config": {
        "included.client.audience": AUDIENCE,
        "access.token.claim": "true",
        "id.token.claim": "false",
        "introspection.token.claim": "true",
    },
}
ROLES_MAPPER = {
    "name": "roles",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-usermodel-realm-role-mapper",
    "config": {**_IN_TOKENS, "claim.name": "roles", "multivalued": "true", "jsonType.label": "String"},
}
PERSON_ID_MAPPER = {
    "name": "person_id",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-usermodel-property-mapper",
    "config": {
        "user.attribute": "id",
        "claim.name": "person_id",
        "jsonType.label": "String",
        "access.token.claim": "true",
        "introspection.token.claim": "true",
        "id.token.claim": "false",
        "userinfo.token.claim": "false",
    },
}
SCOPE_ATTRIBUTES = {"include.in.token.scope": "true", "display.on.consent.screen": "false"}


class RealmError(Exception):
    """A refusal or an answer of Keycloak that stops the run; never carries a secret."""


# --- input --------------------------------------------------------------------------------

def read_private_file(path: Path) -> dict[str, str]:
    """`key=value` lines of a file only its owner can read."""
    try:
        info = path.stat()
    except OSError as e:
        raise RealmError(f"credentials file {path}: {e.strerror}") from None
    if not stat.S_ISREG(info.st_mode):
        raise RealmError(f"credentials file {path}: not a regular file")
    if info.st_mode & 0o077:
        raise RealmError(f"credentials file {path}: readable by group or others; chmod 600 it")
    return parse_env(path.read_text(encoding="utf-8"))


def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def has_value(value: str | None) -> bool:
    return bool(value) and not str(value).startswith(PLACEHOLDER_PREFIXES)


# --- Keycloak -----------------------------------------------------------------------------

class Keycloak:
    """The admin REST API of one realm, with a token of the admin realm."""

    def __init__(self, base: str, realm: str, context: ssl.SSLContext | None) -> None:
        self.base = base.rstrip("/")
        self.realm = realm
        self.context = context
        self.token = ""

    def login(self, admin_realm: str, credentials: dict[str, str]) -> None:
        if has_value(credentials.get("client_id")) and has_value(credentials.get("client_secret")):
            form = {"grant_type": "client_credentials", "client_id": credentials["client_id"],
                    "client_secret": credentials["client_secret"]}
        elif has_value(credentials.get("username")) and has_value(credentials.get("password")):
            form = {"grant_type": "password", "client_id": "admin-cli",
                    "username": credentials["username"], "password": credentials["password"]}
        else:
            raise RealmError("credentials file: needs username= and password=, or client_id= and client_secret=")
        url = f"{self.base}/realms/{urllib.parse.quote(admin_realm)}/protocol/openid-connect/token"
        data = urllib.parse.urlencode(form).encode()
        answer = self._send(urllib.request.Request(url, data=data, method="POST"), "sign-in")
        token = answer.get("access_token") if isinstance(answer, dict) else None
        if not isinstance(token, str):
            raise RealmError("sign-in: no access token in the answer")
        self.token = token

    def call(self, method: str, path: str, body: object = None) -> object:
        url = f"{self.base}/admin/realms/{urllib.parse.quote(self.realm)}{path}"
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        return self._send(request, f"{method} {path}")

    def get_or_none(self, path: str) -> object:
        try:
            return self.call("GET", path)
        except NotFound:
            return None

    def _send(self, request: urllib.request.Request, what: str) -> object:
        try:
            with urllib.request.urlopen(request, timeout=30, context=self.context) as answer:
                raw = answer.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(what) from None
            raise RealmError(f"{what}: Keycloak answered {e.code}") from None
        except urllib.error.URLError as e:
            raise RealmError(f"{what}: {e.reason}") from None
        return json.loads(raw) if raw.strip() else None


class NotFound(RealmError):
    pass


# --- reconcile ----------------------------------------------------------------------------

@dataclass
class Run:
    kc: Keycloak
    check: bool
    changes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def do(self, change: str, method: str, path: str, body: object = None) -> None:
        self.changes.append(change)
        if not self.check:
            self.kc.call(method, path, body)

    # clients --------------------------------------------------------------------------

    def client(self, client_id: str) -> dict | None:
        found = self.kc.call("GET", "/clients?" + urllib.parse.urlencode({"clientId": client_id}))
        for item in found or []:
            if item.get("clientId") == client_id:
                return item
        return None

    def ensure_client(self, wanted: dict, secret: str | None = None) -> dict | None:
        client_id = wanted["clientId"]
        current = self.client(client_id)
        if current is None:
            body = dict(wanted)
            if secret is not None:
                body["secret"] = secret
            self.do(f"client {client_id}: created", "POST", "/clients", body)
            return None if self.check else self.client(client_id)
        drift = [k for k in CLIENT_FIELDS + ("rootUrl",)
                 if k in wanted and current.get(k) != wanted[k]]
        attributes = dict(current.get("attributes") or {})
        wanted_attributes = wanted.get("attributes") or {}
        drift += [f"attribute {k}" for k, v in wanted_attributes.items() if attributes.get(k) != v]
        body = plain(current)
        if drift:
            body.update({k: wanted[k] for k in CLIENT_FIELDS + ("rootUrl",) if k in wanted})
            body["attributes"] = {**attributes, **wanted_attributes}
        if secret is not None:
            have = self.kc.call("GET", f"/clients/{current['id']}/client-secret") or {}
            if have.get("value") != secret:
                drift.append("secret (from KC_ESPOCRM_CLIENT_SECRET)")
                body["secret"] = secret
        # One update: a second one built from the same representation would undo the first.
        if drift:
            self.do(f"client {client_id}: {', '.join(drift)} set", "PUT",
                    f"/clients/{current['id']}", body)
        return current

    def ensure_mappers(self, owner: str, base: str, current: list[dict], wanted: list[dict]) -> None:
        """Exactly the wanted mappers under their names; other mappers stay."""
        for mapper in wanted:
            claim = mapper["config"].get("claim.name")
            same_name = [m for m in current if m.get("name") == mapper["name"]
                         or (claim is not None and (m.get("config") or {}).get("claim.name") == claim)]
            kept = False
            for have in same_name:
                if not kept and same_mapper(have, mapper):
                    kept = True
                    continue
                self.do(f"{owner}: mapper {have.get('name')} removed (differs)", "DELETE",
                        f"{base}/{have['id']}")
            if not kept:
                self.do(f"{owner}: mapper {mapper['name']} added", "POST", base, mapper)

    def ensure_client_mappers(self, client: dict | None, client_id: str, wanted: list[dict]) -> None:
        if client is None:
            if not self.check:
                raise RealmError(f"client {client_id}: not found after creating it")
            self.changes.extend(f"client {client_id}: mapper {m['name']} added" for m in wanted)
            return
        base = f"/clients/{client['id']}/protocol-mappers/models"
        current = self.kc.call("GET", base) or []
        self.ensure_mappers(f"client {client_id}", base, current, wanted)

    # roles and scope ------------------------------------------------------------------

    def ensure_roles(self) -> dict[str, dict]:
        found: dict[str, dict] = {}
        for name, description in ROLES.items():
            role = self.kc.get_or_none(f"/roles/{urllib.parse.quote(name)}")
            if role is None:
                self.do(f"realm role {name}: created", "POST", "/roles",
                        {"name": name, "description": description})
                role = None if self.check else self.kc.call("GET", f"/roles/{urllib.parse.quote(name)}")
            if role is not None:
                found[name] = role
        return found

    def scope(self) -> dict | None:
        for item in self.kc.call("GET", "/client-scopes") or []:
            if item.get("name") == SCOPE:
                return item
        return None

    def ensure_scope(self, roles: dict[str, dict]) -> dict | None:
        scope = self.scope()
        if scope is None:
            self.do(f"client scope {SCOPE}: created", "POST", "/client-scopes", {
                "name": SCOPE, "protocol": "openid-connect", "attributes": dict(SCOPE_ATTRIBUTES),
                "description": f"Audience {AUDIENCE} with the module roles (EspoCRM add-on)",
            })
            if self.check:
                self.changes.extend(f"client scope {SCOPE}: mapper {m['name']} added"
                                    for m in (AUDIENCE_MAPPER, ROLES_MAPPER))
                self.changes.extend(f"client scope {SCOPE}: role {r} mapped" for r in ROLES)
                return None
            scope = self.scope()
            if scope is None:
                raise RealmError(f"client scope {SCOPE}: not found after creating it")
        attributes = dict(scope.get("attributes") or {})
        drift = sorted(k for k, v in SCOPE_ATTRIBUTES.items() if attributes.get(k) != v)
        if scope.get("protocol") != "openid-connect":
            drift.insert(0, "protocol")
        if drift:
            self.do(f"client scope {SCOPE}: {', '.join(drift)} set", "PUT",
                    f"/client-scopes/{scope['id']}",
                    {**scope, "protocol": "openid-connect", "attributes": {**attributes, **SCOPE_ATTRIBUTES}})
        base = f"/client-scopes/{scope['id']}/protocol-mappers/models"
        self.ensure_mappers(f"client scope {SCOPE}", base,
                            self.kc.call("GET", base) or [], [AUDIENCE_MAPPER, ROLES_MAPPER])
        mapped = {r.get("name") for r in self.kc.call(
            "GET", f"/client-scopes/{scope['id']}/scope-mappings/realm") or []}
        missing = [roles[name] for name in ROLES if name in roles and name not in mapped]
        missing_names = [name for name in ROLES if name not in mapped]
        if missing_names:
            self.changes.append(f"client scope {SCOPE}: roles {', '.join(missing_names)} mapped")
            if not self.check:
                self.kc.call("POST", f"/client-scopes/{scope['id']}/scope-mappings/realm", missing)
        return scope

    def ensure_optional_scope(self, client: dict, client_id: str, scope: dict | None) -> None:
        have = {s.get("name") for s in self.kc.call(
            "GET", f"/clients/{client['id']}/optional-client-scopes") or []}
        if SCOPE in have:
            return
        if scope is None:
            self.changes.append(f"client {client_id}: optional scope {SCOPE} added")
            return
        self.do(f"client {client_id}: optional scope {SCOPE} added", "PUT",
                f"/clients/{client['id']}/optional-client-scopes/{scope['id']}")

    def ensure_exchange_client(self, client_id: str, scope: dict | None, person: bool) -> None:
        client = self.client(client_id)
        if client is None:
            self.notes.append(f"client {client_id} does not exist in the realm; nothing done for it")
            return
        if person:
            attributes = dict(client.get("attributes") or {})
            if attributes.get(TOKEN_EXCHANGE) != "true":
                attributes[TOKEN_EXCHANGE] = "true"
                self.do(f"client {client_id}: standard token exchange switched on", "PUT",
                        f"/clients/{client['id']}", {**plain(client), "attributes": attributes})
            self.ensure_client_mappers(client, client_id, [PERSON_ID_MAPPER])
        self.ensure_optional_scope(client, client_id, scope)


def plain(client: dict) -> dict:
    """A client representation for an update: mappers are changed on their own path."""
    return {k: v for k, v in client.items() if k != "protocolMappers"}


def same_mapper(have: dict, wanted: dict) -> bool:
    return (
        have.get("name") == wanted["name"]
        and have.get("protocolMapper") == wanted["protocolMapper"]
        and (have.get("config") or {}) == wanted["config"]
    )


def espocrm_client(crm_host: str) -> dict:
    wanted = json.loads(CLIENT_FILE.read_text(encoding="utf-8"))
    wanted["rootUrl"] = crm_host.rstrip("/")
    return wanted


def reconcile(run: Run, env: dict[str, str], exchange: list[str], service: list[str]) -> None:
    crm_host = env.get("CRM_HOST", "")
    secret = env.get("KC_ESPOCRM_CLIENT_SECRET", "")
    if not has_value(crm_host) or not crm_host.startswith("https://"):
        raise RealmError("CRM_HOST in the add-on's .env must be the https address of the CRM")
    if not has_value(secret) or len(secret) < 16:
        raise RealmError("KC_ESPOCRM_CLIENT_SECRET in the add-on's .env is not set")

    roles = run.ensure_roles()
    wanted = espocrm_client(crm_host)
    mappers = wanted.pop("protocolMappers", [])
    client = run.ensure_client(wanted, secret)
    run.ensure_client_mappers(client, "espocrm", mappers)
    run.ensure_client(dict(RESOURCE_SERVER))
    scope = run.ensure_scope(roles)
    for client_id in exchange:
        run.ensure_exchange_client(client_id, scope, person=True)
    for client_id in service:
        run.ensure_exchange_client(client_id, scope, person=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", required=True, help="Keycloak base URL, e.g. https://auth.example.org")
    parser.add_argument("--realm", required=True, help="the realm of the platform (OIDC_ISSUER)")
    parser.add_argument("--admin-realm", default="master", help="realm of the administrator (default master)")
    parser.add_argument("--credentials", required=True, type=Path, help="file with the administrator's credentials (mode 600)")
    parser.add_argument("--env-file", required=True, type=Path, help="the add-on's .env (CRM_HOST, KC_ESPOCRM_CLIENT_SECRET)")
    parser.add_argument("--exchange-client", action="append", default=None,
                        help="client that exchanges person tokens for mcp-espocrm (repeatable; default papaia-me, papaia-work)")
    parser.add_argument("--service-client", action="append", default=[],
                        help="client whose service account calls the tool server (repeatable)")
    parser.add_argument("--ca-file", type=Path, help="CA bundle for Keycloak's certificate")
    parser.add_argument("--check", action="store_true", help="print what would change, change nothing; exit 1 on drift")
    args = parser.parse_args(argv)

    try:
        # Plain http only to the loopback address (a tunnel, or the tests).
        if not args.url.startswith(("https://", "http://127.0.0.1:")):
            raise RealmError("--url must use https")
        credentials = read_private_file(args.credentials)
        env = parse_env(args.env_file.read_text(encoding="utf-8"))
        context = ssl.create_default_context(cafile=str(args.ca_file) if args.ca_file else None)
        kc = Keycloak(args.url, args.realm, context)
        kc.login(args.admin_realm, credentials)
        run = Run(kc, args.check)
        reconcile(run, env, args.exchange_client or list(EXCHANGE_CLIENTS), args.service_client)
    except (RealmError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    verb = "would change" if args.check else "changed"
    for change in run.changes:
        print(f"{verb}: {change}")
    for note in run.notes:
        print(f"note: {note}")
    if not run.changes:
        print(f"realm {args.realm}: nothing to change")
    return 1 if args.check and run.changes else 0


if __name__ == "__main__":
    sys.exit(main())
