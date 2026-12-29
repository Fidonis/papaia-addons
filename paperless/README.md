# papaia-addon-paperless

Paperless-ngx document management addon for [papaia](https://github.com/Fidonis/papaia).

Adds Paperless-ngx with full-text search and OCR, an OIDC-secured MCP server for
AI-assisted document access via LibreChat, and a Keycloak SSO login for Paperless users.

**Requires papaia ≥ 1.16.0** (`addon_api` 32). On an older core the add-on
stays on its installed version: the core refuses the upgrade before it changes
anything.

> **Not a certified archive.** Paperless-ngx is a document management system, not an
> archive certified for any records-management or retention regulation. The platform adds
> technical building blocks (audit rows, retention dates, erasure with a journal, sanity
> checks, exports); the procedural documentation of how records are kept, and the decision
> whether that meets your obligations, stay with the operator. Nothing here is legal
> advice.

> **`paperless-connect` is a different add-on, and neither is papaia Connect.** This
> add-on runs Paperless-ngx with its database inside the installation. The add-on
> `paperless-connect` instead attaches an existing Paperless installation elsewhere and
> brings only the MCP server, no documents. papaia Connect is the platform component that
> keeps the registry of connections and hands credentials over sealed; it is unrelated to
> either add-on.

---

## Services

| Service | Port | Description |
|---|---|---|
| `paperless` | none (loopback of its container) | Paperless-ngx web UI and API |
| `paperless-gate` | `8001`, internal (`paperless:8001`) | The only way to Paperless; passes a request only with a caller's secret, and a person only by a name the realm sync lists |
| `paperless-bridge-jobs` | none | The add-on's own tasks beside Paperless, in the Paperless image (see [Bridge jobs](#bridge-jobs)) |
| `paperless-bridge-actions` | none, one-off (profile `actions`) | The add-on's maintenance actions, such as `events-setup` |
| `paperless-bridge-lifecycle` | none, one-off (profile `actions`) | The reserved actions of `papaia-ctl person` (see [Requests of a person](#requests-of-a-person)) |
| `paperless-bridge` | none | Signs and relays `document.added` to the receiver the core renders; sends nothing without one (see [Events](#events)) |
| `paperless-mcp-audit-init` | none, one-off before `paperless-mcp` | Hands the state folder with the audit outbox and a copy of the audit client certificate to the MCP server's account (see [Audit](#audit)) |
| `paperless-mcp` | internal (`8000`; `8443` TLS for Mein Bereich) | OIDC/RBAC-secured MCP server for LibreChat and papaia-work, and the personal area of Mein Bereich (see [Personal area](#personal-area)) |
| `paperless-broker` | internal | Valkey task broker |
| `paperless-db` | internal | PostgreSQL database |
| `paperless-gotenberg` | internal | Office/email → PDF conversion |
| `paperless-tika` | internal | Text extraction |

No container of the add-on publishes a port, on any address. Paperless is reached
through the proxy in the browser and through `paperless-mcp` from LibreChat and
papaia-work; see [Paperless behind its gate](#paperless-behind-its-gate).

Paperless, its data services and the MCP server run on the add-on's own isolated
Docker bridge network, `${PAPAIA_PROJECT:-papaia}-paperless-net` —
`papaia-paperless-net` on a default single-stack host, or `papaia-<env>-paperless-net`
when several papAIa deployments share a host. `papaia-ctl` resolves the same value when
it generates the Seam-1 override. `paperless-mcp` also joins
`${PAPAIA_PROJECT:-papaia}-paperless-front`, the only network LibreChat, papaia-work's
backend, Mein Bereich (`me-web`) and the core's audit store `papaia-audit` share with
the add-on. The two document converters are not on the add-on
network: each sits alone with Paperless in its own internal network without egress,
see [Document converters](#document-converters).

## Components

The images this add-on runs. Each version is the default of its image variable; set the
variable in `<papaia-config>/addons/paperless/.env` to run another one.

<!-- components:start -->
| Component | Version | Role | Image variable |
|---|---|---|---|
| [Paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) | `3.6.3` | primary | `PAPERLESS_IMAGE` |
| [paperless-mcp-rbac](https://github.com/Fidonis/paperless-mcp-rbac) | `0.3.1` | primary | `PAPERLESS_MCP_IMAGE` |
| [nginx](https://nginx.org) | `1.31.11-alpine-slim` | sidecar | `PAPERLESS_GATE_IMAGE` |
| [Valkey](https://github.com/valkey-io/valkey) | `9.2.2-alpine3.25` | sidecar | `PAPERLESS_REDIS_IMAGE` |
| [PostgreSQL](https://www.postgresql.org) | `18.7` | sidecar | `PAPERLESS_DB_IMAGE` |
| [Gotenberg](https://github.com/gotenberg/gotenberg) | `8.40.0` | sidecar | `PAPERLESS_GOTENBERG_IMAGE` |
| [Apache Tika](https://tika.apache.org) | `3.4.0.0` | sidecar | `PAPERLESS_TIKA_IMAGE` |
| [paperless-bridge](https://github.com/Fidonis/papaia-addons/tree/main/paperless/bridge) | `0.2.2` | sidecar | `PAPERLESS_BRIDGE_IMAGE` |
<!-- components:end -->

---

## Installation via papaia-ctl

```bash
# 1. Clone the add-ons into your workspace
git clone https://github.com/Fidonis/papaia-addons addons

# 2. Install — seeds .env in the config bundle, registers in deployment.yaml, renders config
papaia-ctl addon install paperless --path=addons/paperless

# 3. Follow the Keycloak checklist printed by install (see below)

# 4. Edit <papaia-config>/addons/paperless/.env: the CHANGE_ME values, and absolute
#    paths for the documents (see "Where the documents are stored")

# 5. Start the addon
papaia-ctl addon start paperless
```

---

## Manual installation

If you are not using `papaia-ctl`, follow these steps manually.

### 1. Configure environment

Copy `.env.example` to `.env` in this directory:

```bash
cp .env.example .env
```

Edit `.env` and fill in all `CHANGE_ME` values:

| Variable | Description |
|---|---|
| `OIDC_ISSUER` | Keycloak issuer URL (same value as `AUTH_HOST` in your papaia setup) |
| `PAPERLESS_PUBLIC_URL` | Browser-facing URL of Paperless: its proxy host, a host name without a port (e.g. `https://docs.example.com`) |
| `PAPERLESS_DBPASS` | PostgreSQL password (generate randomly) |
| `PAPERLESS_SECRET_KEY` | Django secret key (generate ≥ 64 chars randomly) |
| `PAPERLESS_ADMIN_PASSWORD` | Bootstrap admin password (generate randomly) |
| `KC_PAPERLESS_CLIENT_SECRET` | Keycloak client secret for the `paperless` OIDC client |

Set `MEDIA_DIRECTORY`, `EXPORT_DIRECTORY` and `CONSUME_DIRECTORY` to absolute paths
outside this directory as well (see
[Where the documents are stored](#where-the-documents-are-stored)).

Paperless accepts requests only for the host name of `PAPERLESS_PUBLIC_URL`,
`localhost` and the names in `PAPERLESS_ALLOWED_HOSTS` (default `paperless`,
the name under which `paperless-mcp` reaches it). If you set
`PAPERLESS_ALLOWED_HOSTS` in `.env`, keep `paperless` in the list.

### 2. Register Keycloak clients

In the Keycloak admin UI, create two clients in the `papaia` realm:

**Client `paperless`** (confidential, standard flow):
- Client ID: `paperless`
- Client secret: value of `KC_PAPERLESS_CLIENT_SECRET`
- Root URL: `PAPERLESS_PUBLIC_URL`; redirect URI: `/accounts/oidc/keycloak/login/callback/`
- Valid post logout redirect URIs: `/*` (every address under the root URL). Paperless
  signs out with `post_logout_redirect_uri=<PAPERLESS_PUBLIC_URL>`. `+`, the same as the
  redirect URIs, does not cover it, since the only redirect URI is the sign-in callback:
  Keycloak then answers `Invalid redirect uri` and sign-out ends on an error page.
- Protocol mapper: realm roles → `groups` claim (see `integration/infra/keycloak/paperless.json`)

With the bundled Keycloak, `papaia-ctl addon start` creates this client itself when the
realm lacks it, with a secret it generates into `KC_PAPERLESS_CLIENT_SECRET` and the root
URL of `PAPERLESS_PUBLIC_URL` (`integration.keycloak.client_secrets`); import it by hand
only with an external identity provider. An installation that already has the client keeps
it: the core only aligns its secret with `KC_PAPERLESS_CLIENT_SECRET` and changes neither
its root URL nor its addresses. A client with the redirect URI
`<PAPERLESS_PUBLIC_URL>/*` and the post logout redirect URI `+` keeps working; one with
only `*` does not, since the core's realm hardening removes that entry. Set it as listed
above under *Clients → paperless → Settings* in the Keycloak admin console, or with the
admin CLI:

```bash
kcadm.sh update clients/<id> -r papaia -s 'rootUrl=<PAPERLESS_PUBLIC_URL>' \
  -s 'redirectUris=["/accounts/oidc/keycloak/login/callback/"]' \
  -s 'attributes."post.logout.redirect.uris"=/*'
```

**Client `mcp-paperless`** (bearer-only resource server, no flows):
- Client ID: `mcp-paperless`
- Client authentication on, no redirect URIs
- Standard flow, implicit flow, direct access grants and service accounts off
- Full scope allowed off

With the bundled Keycloak, `papaia-ctl` creates this client itself from the
manifest's `exposes:` entry (realm sync on every start); create it by hand only
with an external identity provider.

**Role → group mapping:**
The `groups` protocol mapper puts the user's realm roles into the token, and
Paperless assigns the user to the identically named Paperless groups on every
login. Paperless only matches groups that **already exist** — it never creates
them, and a missing group fails silently (the person signs in with fewer rights).
List the groups you want to drive from Keycloak in `PAPERLESS_BOOTSTRAP_GROUPS`
(comma separated, e.g. `admin,accounting`): `paperless-bridge-jobs` creates the
missing ones on every start, without permissions, and leaves existing groups, their
permissions and members untouched; it never removes a group. Then give each group,
under *Paperless → Admin → Groups*, the permissions the corresponding realm role
should carry. Paperless has no setting that grants
superuser status from a claim; break-glass superuser access stays
`PAPERLESS_ADMIN_USER` / `PAPERLESS_ADMIN_PASSWORD`.

**Audience mapper on the `librechat` client:**
Add a protocol mapper of type *Audience* to the existing `librechat` client:
- Name: `mcp-paperless-audience`
- Included Client Audience: `mcp-paperless`
- Add to ID token: no; add to access token: yes; add to token introspection: yes

With the bundled Keycloak, `papaia-ctl` adds this mapper itself; with an external
identity provider, `papaia-ctl addon install` names the audience to map by hand.

### 3. Wire the network (Seam 1)

`papaia-ctl` writes this override for you (`papaia-ctl addon install paperless`),
resolving the network names from `PAPAIA_PROJECT` in the core `.env`. To wire it by
hand, attach the proxy to the add-on network and LibreChat, papaia-work's backend
(`papaia-work-bff`), Mein Bereich (`me-web`) and the audit store (`papaia-audit`) to the
front network only:

```yaml
# papaia-config/overrides/docker-compose.paperless.override.yml
services:
  librechat:
    networks:
      - ${PAPAIA_PROJECT:-papaia}-paperless-front
  papaia-work-bff:
    networks:
      - ${PAPAIA_PROJECT:-papaia}-paperless-front
  me-web:
    networks:
      - ${PAPAIA_PROJECT:-papaia}-paperless-front
  papaia-audit:
    networks:
      - ${PAPAIA_PROJECT:-papaia}-paperless-front
  nginx-proxy-manager:
    networks:
      - ${PAPAIA_PROJECT:-papaia}-paperless-net
    volumes:
      # The proxy's gate secret, see "Paperless behind its gate".
      - ${PAPAIA_CONFIG_DIR}/secrets/paperless-gate/proxy:/run/papaia/paperless-gate:ro
networks:
  ${PAPAIA_PROJECT:-papaia}-paperless-net:
    external: true
  ${PAPAIA_PROJECT:-papaia}-paperless-front:
    external: true
```

Never attach LibreChat or any other service to `papaia-paperless-net`: every member
of that network can reach the gate, and only Paperless, its data services, the MCP
server and the proxy belong there.

The gate needs the proxy's secret before it starts:
`$PAPAIA_CONFIG_DIR/secrets/paperless-gate/proxy/secret` (one line, 32 to 512
characters of `A-Z a-z 0-9 . _ ~ + / = -`, directory `0700`, file `0600`) and, beside
it, `nginx.conf` with `proxy_set_header X-Papaia-Gate "<the same value>";`.
`papaia-ctl setup` writes both. By hand:

```bash
dir="$PAPAIA_CONFIG_DIR/secrets/paperless-gate/proxy"
mkdir -p "$dir" && chmod 0700 "$dir"
umask 077
secret="$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n')"
printf '%s\n' "$secret" > "$dir/secret"
printf 'proxy_set_header X-Papaia-Gate "%s";\n' "$secret" > "$dir/nginx.conf"
unset secret
```

It also needs the directory of the name list,
`$PAPAIA_CONFIG_DIR/security/paperless-gate`, which `papaia-ctl realm sync` writes;
by hand see "Name list" in [Paperless behind its gate](#paperless-behind-its-gate).

Start the addon network first (creates the Docker network):

```bash
docker compose -f addons/paperless/docker-compose.yml up -d
```

Then restart the core stack to pick up the override:

```bash
docker compose -f papaia/src/docker-compose.yml \
  -f papaia-config/overrides/docker-compose.paperless.override.yml \
  up -d
```

### 4. Add the MCP server to LibreChat (Seam 3)

`papaia-ctl` renders this entry from the manifest's `exposes:` entry; the add-on
ships no LibreChat fragment. Without `papaia-ctl`, add the following to your
effective `librechat.yaml` (or to `papaia-config/overlay/ai/librechat/librechat.yaml`):

```yaml
mcpServers:
  mcp-paperless:
    title: 'Document archive'
    description: 'Search, read, file and annotate documents in Paperless with the rights of the person.'
    type: streamable-http
    url: http://paperless-mcp:8000/mcp
    headers:
      Authorization: "Bearer {{LIBRECHAT_OPENID_ACCESS_TOKEN}}"
    startup: false
```

Also add `paperless-mcp:8000` to `mcpSettings.allowedDomains`:

```yaml
mcpSettings:
  allowedDomains:
    - "http://paperless-mcp:8000"
    # ... keep any existing entries
```

### 5. Configure the reverse proxy (Seam 5)

The proxy is the only browser path to Paperless. `papaia-ctl` creates the proxy
host while the add-on is active. By hand, see `integration/infra/nginx/paperless.conf`:
a proxy host for the host name of `PAPERLESS_PUBLIC_URL`, forwarding to
`paperless:8001` (the gate) on the add-on network, that clears
`X-Papaia-Remote-User` and `X-Papaia-Gate` and includes
`/run/papaia/paperless-gate/nginx.conf`. Without that include every request ends
with `403`.

Behind a reverse proxy, Paperless needs to know which hop carries the real
client IP — it uses that for login rate limiting, and gets it wrong by
default, which surfaces as `403 Forbidden` on the login POST. Uncomment
`PAPERLESS_TRUSTED_PROXIES` and `PAPERLESS_ALLAUTH_TRUSTED_PROXY_COUNT` in
`.env` if you hit this. The count is the number of proxy hops in
`X-Forwarded-For`, which is not necessarily the number of listed IPs. Leave
both commented out when unused: an empty value is not the same as an unset
one and aborts startup.

---

## External reverse proxy and identity provider

### A reverse proxy on another host

With `REVERSE_PROXY_PROVIDER=external_proxy` (for example Caddy on another host) the core
creates no proxy host, and no container of the add-on publishes a port. The external proxy
then needs the gate (port 8001 in Paperless' network namespace):

1. **Publish the gate on one address.** Put an operator override next to the generated
   ones; `addon start` picks it up by its name:

   ```yaml
   # $PAPAIA_CONFIG_DIR/overrides/addons/docker-compose.paperless-ports.override.yml
   services:
     paperless:            # the gate shares Paperless' network namespace
       ports:
         - "10.0.0.5:8001:8001"   # an address only the proxy reaches
   ```

   Never publish on `0.0.0.0`, and let the host firewall admit only the proxy's address.
   The gate speaks plain HTTP: carry the hop between the hosts over a private network or
   a tunnel (VPN, WireGuard), since the gate secret travels in every request.
2. **Set the gate header and clear the identity headers.** For every request the proxy
   removes `X-Papaia-Remote-User` and `X-Papaia-Gate` from the client request, then sets
   `X-Papaia-Gate` to the content of `$PAPAIA_CONFIG_DIR/secrets/paperless-gate/proxy/secret`,
   and nothing after it may remove that header again. Caddy, with the secret handed in as
   the environment variable `PAPERLESS_GATE_SECRET`:

   ```caddyfile
   docs.example.com {
       request_body {
           max_size 100MB
       }
       reverse_proxy 10.0.0.5:8001 {
           header_up -X-Papaia-Remote-User
           header_up X-Papaia-Gate {$PAPERLESS_GATE_SECRET}
       }
   }
   ```

   `header_up X-Papaia-Gate` replaces whatever a client sent under that name. Keep the
   secret out of the proxy's configuration repository; it is a credential.
3. **Tell Paperless which hop to trust.** Set `PAPERLESS_TRUSTED_PROXIES` to the address
   the requests arrive from: the proxy's address, or the gateway of `papaia-paperless-net`
   when Docker's userland proxy forwards the published port (see
   [Configure the reverse proxy](#5-configure-the-reverse-proxy-seam-5)).

**After a rotation** (`papaia-ctl secrets rotate paperless-gate/proxy`) set the new value
in the external proxy and reload it, then restart the gate
(`docker compose exec paperless-gate sh /gate/gate.sh reload`, or
`papaia-ctl addon start paperless`). Until both carry the same value, browser requests
end with `403`; the MCP server's own secret is not affected.

### An external identity provider

With `AUTH_PROVIDER=external_oidc` the core manages no realm: it neither imports the
client file nor runs the realm sync. Create by hand in the identity provider what
[Register Keycloak clients](#2-register-keycloak-clients) describes:

| What | Settings |
|---|---|
| Client `paperless` | confidential, authorization code flow; secret = `KC_PAPERLESS_CLIENT_SECRET` in the add-on's `.env`; root URL `PAPERLESS_PUBLIC_URL`, redirect URI `/accounts/oidc/keycloak/login/callback/`; post-logout redirect URI `<PAPERLESS_PUBLIC_URL>` (Paperless signs out with `post_logout_redirect_uri=<PAPERLESS_PUBLIC_URL>`) |
| Claim `groups` on the `paperless` client | the person's roles under the names of the Paperless groups (`PAPERLESS_BOOTSTRAP_GROUPS`) |
| Client `mcp-paperless` | resource server only: no flow, no redirect URI, no service account |
| Audience on the chat's client (`librechat`) | `mcp-paperless` in the access token, not in the ID token |

`OIDC_ISSUER` of the core is used for the sign-in, and the core clears the add-on's CA
variables (`local_ca_env`), so Paperless and the MCP server trust the system's
certificate authorities. It also clears `OIDC_REQUIRED_ROLES`: the MCP server does not look
for the module roles in a token, and the gate's name list alone decides who may use the
tools. Without the realm sync the gate's name list
(`$PAPAIA_CONFIG_DIR/security/paperless-gate/users.json`) is not written: until you
maintain it (by hand as under [Paperless behind its gate](#paperless-behind-its-gate),
or with your own job), the gate refuses every call of the MCP server, and only the browser
path works; the gate stays healthy meanwhile (see [Health](#health)).

---

## Paperless behind its gate

Paperless takes the person of a request from the header `X-Papaia-Remote-User`.
Whoever can send that header to Paperless acts as anyone, and Paperless creates
an account for a name it does not know. The add-on therefore lets no one but its
two callers reach Paperless:

| Layer | What it does |
|---|---|
| Loopback | `PAPERLESS_BIND_ADDR=127.0.0.1`: Paperless listens only inside its container. A container in the host network, a foreign Compose network or a stranger on the add-on network gets no connection on port 8000. |
| No published port | No container of the add-on publishes a port, also not on `127.0.0.1`. |
| `paperless-gate` | Stock nginx in Paperless' network namespace (`network_mode: service:paperless`), port 8001. A request passes only when `X-Papaia-Gate` carries the secret of a caller; any other request is answered with `403` before Paperless. The gate removes `X-Papaia-Gate` and header names with underscores, and forwards `X-Papaia-Remote-User` only for the MCP server (a name of letters, digits and `._@+-`, at most 150 characters, else `400`). |
| Callers | `proxy`: the secret papaia-ctl writes (mounted read-only from `$PAPAIA_CONFIG_DIR/secrets/paperless-gate/proxy`). `mcp`: generated by the gate on its first start into the volume `paperless-gate-mcp`, mounted read-only into `paperless-mcp`. Each caller has its own secret; the gate refuses to start with a missing, malformed or shared one. A caller is known by its secret only: the proxy's secret never carries a person, whatever header comes with it. |
| Known names | The MCP server's `X-Papaia-Remote-User` passes only for a name on the list the realm sync writes (see below), compared byte for byte (`Anna` is not `anna`). Any other name is answered with `403` and `{"error":"paperless_unknown_user"}` before Paperless, so Paperless creates no account for it, and the gate prints one `papaia.audit/1` row (event `paperless_unknown_user`, the request's `X-Papaia-Correlation-Id` or a request id, never the name). |
| Browser path | The proxy clears both headers on every request and sets only its secret, so a browser request never carries an identity: the person signs in to Paperless with Keycloak. |
| Networks | `papaia-paperless-net`: Paperless, its data services, the MCP server and the proxy. LibreChat, `papaia-work-bff`, `me-web` and `papaia-audit` are only on `papaia-paperless-front` with the MCP server. Gotenberg and Tika are each only on their own internal network with Paperless. |
| Service accounts | A module's service account approved for Paperless (by a second host account while `approvals.four_eyes` is on) passes by the name its tokens carry, `service-account-<account>`, when the realm sync lists it in `services.json` (see below), compared byte for byte, and only with `GET` or `HEAD`. Any other method (also `OPTIONS` and the `POST` bulk endpoints) is answered with `403` and `{"error":"paperless_service_read_only"}` before Paperless, with one `papaia.audit/1` row (the gate's refusal event `paperless_unknown_user` with error `paperless_service_read_only`, `identity_kind` `service` and the account, never the path). A name on both lists is refused as unknown. |
| Log | One JSON line per request with the caller (`proxy`, `mcp` or empty) and the status; no path, query, header value or secret. Messages about the name list give the number of names, never a name; those about the service list the number of accounts. |

**Name list.** `papaia-ctl realm sync` (also run on every `start`) writes
`$PAPAIA_CONFIG_DIR/security/paperless-gate/users.json`: the user names of the active
accounts of the realm that hold a role of the Paperless module, in this form:

```json
{
  "format": "papaia.paperless-users/1",
  "users": ["anna", "ben"]
}
```

The gate mounts the **directory** read-only at `/run/paperless-gate/users` (the sync
renames a new list into place; a mount of the single file would keep the old one) and
checks it every 5 seconds: a changed list is loaded without a restart, so an account
removed from the realm is refused after the next sync. The gate reads the list
strictly: exactly the members `format` and `users`, each name a letter or digit
followed by letters, digits and `._@+-` (at most 255 characters), no repeated name and
no two names that differ only in case. A list that is missing, a symbolic link, larger
than 1 MiB or malformed admits no name; the browser path through the proxy, which
carries no identity, keeps working. If the gate cannot load a changed list (for
example because a caller's secret broke meanwhile), it stops rather than keep the old
names admitted. Without the directory the gate does not start. By hand (directory
`0755`, file `0644`, written beside the old list and renamed into place):

```bash
dir="$PAPAIA_CONFIG_DIR/security/paperless-gate"
mkdir -p "$dir" && chmod 0755 "$dir"
printf '{"format": "papaia.paperless-users/1", "users": ["anna"]}\n' > "$dir/.users.json.new"
chmod 0644 "$dir/.users.json.new" && mv -f "$dir/.users.json.new" "$dir/users.json"
```

A listed person still needs permissions in Paperless (groups synced from realm roles,
see `PAPERLESS_SOCIAL_ACCOUNT_SYNC_GROUPS`); the list only decides who may be named.

**Withdraw access.** After `paperless-user` and `paperless-admin` are withdrawn, the tools
refuse the person with `role_missing` from the next access token on, at most four minutes
later with the bundled Keycloak: the MCP server reads the roles in the token
(`OIDC_REQUIRED_ROLES`). The name list, and with it the archive in Mein Bereich, follows
with `papaia-ctl realm sync` or the next `start`. Signing in to Paperless in the browser
does not depend on these roles: to block it, clear *Active* for the user in Paperless
(*Users & Groups*), which also ends running sessions and refuses the tools at once.

**Service accounts.** A module's service account with the audience `mcp-paperless` (for
example a Flow job that reads documents) is not admitted by its declaration. A host
account approves it, read only, with the core's `papaia-ctl paperless-gate approve
--account=<id>`. While `approvals.four_eyes` is on (always in the profile `kritis`) the
first account records the request and a second one approves it; while it is off (the
default) the first one admits the account alone, audited as `selbstfreigabe`, for as long as
the setting stays off. The realm sync then writes
`$PAPAIA_CONFIG_DIR/security/paperless-gate/services.json` beside the name list:

```json
{
  "format": "papaia.paperless-services/1",
  "services": [
    {"name": "service-account-svc-flow-events", "account": "svc-flow-events", "effects": ["read"]}
  ]
}
```

- `name` is the user name of the account's service-account user in Keycloak, the
  `preferred_username` of its tokens; the MCP server forwards it like a person's name.
- The gate reads the file from the same directory, strictly: exactly the members
  `format` and `services`, at most 200 services, each with exactly `name`, `account`
  (`svc-<module>-<purpose>`) and `effects`, the name `service-account-` and the account.
  Only a service with the effect `read` is admitted, and only with `GET` and `HEAD`; this
  gate grants no other effect.
- A missing file admits no service account. A file that is a symbolic link, larger than
  64 KiB or malformed admits none either and is named in one log line (never an
  account); persons and the health route are not affected, so a broken service list never
  holds up a start or an upgrade. `papaia-ctl doctor` checks the file. A changed file is
  loaded without a restart, like the name list; a revoked account is refused after the
  next sync.
- Audit: `papaia.audit/1` has no event of its own for a refused method yet (an
  `operation` row needs the caller's subject and catalog entry, which the gate does not
  know). The row carries the gate's refusal event `paperless_unknown_user` and is told
  apart by `error_code` `paperless_service_read_only`, `identity_kind` `service` and
  `service_account`; filter on the error code, not on the event alone.
- Paperless creates the account's Paperless user on its first call, without
  permissions, as for a person. Grant it read permissions in Paperless (for example a
  group with the view permissions it needs, or the documents it may see); until then it
  finds nothing.
- With an older core, or an external identity provider, there is no `services.json` and
  nothing changes.

**Rotation.**

- MCP server: `docker compose exec paperless-gate sh /gate/gate.sh rotate mcp`. The
  gate writes a new secret and reloads; the MCP server reads the file again on its
  next call. The gate prints one `papaia.audit/1` line for the change (never the
  value), as it does when it creates the secret.
- Proxy: `papaia-ctl secrets rotate paperless-gate/proxy`, then
  `docker compose exec paperless-gate sh /gate/gate.sh reload` (or restart the add-on).
  Until the gate has reloaded, browser requests end with `403`.

**Requirements.** papaia 1.10.0 or newer (it writes the proxy's secret and the name
list and creates the proxy host) and paperless-mcp-rbac 0.2.0 or newer (it sends its gate secret;
0.1.1 sends none, and the gate refuses every call).


---

## Where the documents are stored

Paperless keeps the documents in folders of the host, not in Docker volumes:

| Variable | Default | Content |
|---|---|---|
| `MEDIA_DIRECTORY` | `./data/media` | every document: original, archive file and thumbnail |
| `EXPORT_DIRECTORY` | `./data/export` | what the exporter writes (see [Scheduled export](#scheduled-export)) |
| `CONSUME_DIRECTORY` | `./data/consume` | files Paperless has yet to take in |

**Set all three to absolute paths outside the add-on's folder, in a new installation
before the first start.** A good place is `addon-data/paperless` in the workspace, the
folder that holds the `papaia` checkout (`PAPAIA_WORKSPACE_DIR`, here `/srv/papaia`). In
`<papaia-config>/addons/paperless/.env`:

```ini
MEDIA_DIRECTORY=/srv/papaia/addon-data/paperless/media
EXPORT_DIRECTORY=/srv/papaia/addon-data/paperless/export
CONSUME_DIRECTORY=/srv/papaia/addon-data/paperless/consume
```

The defaults lie in the folder of the installed version, and `papaia-ctl addon upgrade`
switches to the folder of another one. There `data/` is empty: Paperless still lists every
document, every download answers `404`, and deleting the old folder deletes the documents.
papaia 1.14.0 and later refuses the upgrade as long as the folders in use lie in the
add-on's folder. Docker creates folders that do not exist.

Another place works too, such as a separate disk, with two limits. A backup started in the
manager leaves out folders outside the workspace, because the manager does not see them, and
names them in its output; `papaia-ctl backup` on the host takes them. Below `PAPAIA_CONFIG_DIR`,
no backup takes them with the add-on (see
[Personal data and backup](#personal-data-and-backup)).

### Move the documents out of the add-on's folder

For an installation that runs with the defaults, before its next upgrade. A folder whose
variable already names a place outside stays where it is. `papaia-ctl addon list --json`
shows the folder of the installed version (`path`).

1. Stop the add-on and move the three folders, empty ones too. `mv` keeps the owner and
   the rights of the files, which Paperless needs:

   ```bash
   CURRENT=/path/to/the/installed/version/paperless
   STORE=/srv/papaia/addon-data/paperless
   papaia-ctl addon stop paperless
   sudo mkdir -p "$STORE"
   sudo mv "$CURRENT/data/media" "$CURRENT/data/export" "$CURRENT/data/consume" "$STORE/"
   ```

2. Set the three variables as above and start the add-on again. Open a document that was
   there before, and check the archive: the second command names each document whose file
   is missing (`original_missing`) and then ends with an error. `"documents": 0` in its
   output means no document with a finding, not an empty archive.

   ```bash
   papaia-ctl addon start paperless
   papaia-ctl addon run paperless sanity-check
   ```

3. Make a new backup. One from before the move belongs to the old folder: a restore from it
   does not bring the documents to the new place.

   ```bash
   papaia-ctl backup --only=addon:paperless
   ```

Then upgrade.

### Documents left in the folder of an older version

An upgrade that ran without the move, for example from papaia-addons 1.5.0 to 1.6.0, left
the older documents in the folder of the older version: Paperless lists them but cannot
open them, while newer ones work. **Do not delete the older folder**, neither by hand nor
in the manager, and bring the files back:

1. Move the folders of the installed version as in step 1 above and set the three
   variables, but do not start the add-on yet.
2. Copy the older documents to them. `-n` overwrites nothing and `-a` keeps owner and
   rights; `cp` may print a warning about `-n`. With several older versions, repeat this
   for each, the newest first.

   ```bash
   OLDER=/path/to/the/older/version/paperless
   sudo cp -an "$OLDER/data/media/." "$STORE/media/"
   ```

3. Go on with steps 2 and 3 above. The check also names files of documents deleted since
   the upgrade (`orphaned_file`).
4. Look into `$OLDER/data/consume`: files there were never taken in. Copy them to
   `$STORE/consume` while the add-on runs. `$OLDER/data/export` can stay behind, the next
   export is written anew.

Delete the older folder only when no document is missing any more.

---

## Language and file names

Two settings suit a German-speaking archive. Neither is changed on an existing
installation: an upgrade keeps every value of the add-on's `.env`.

| Variable | Default | Meaning |
|---|---|---|
| `PAPERLESS_OCR_LANGUAGE` | `deu+eng` in a new installation's `.env` | Tesseract languages, joined by `+`. The image ships `deu` and `eng`. A change applies to documents consumed afterwards; `document_archiver --overwrite` redoes older ones. |
| `PAPERLESS_FILENAME_FORMAT` | unset: numeric file names | Where Paperless stores each file below `MEDIA_DIRECTORY`, e.g. `{{ document_type }}/{{ created_year }}/{{ created }} {{ title }}` (Paperless' file name templates). |
| `PAPERLESS_FILENAME_FORMAT_REMOVE_NONE` | `false` | `true` leaves out a part whose value is missing instead of writing `none`. |

**Why the file name format is opt-in.** Setting it on an archive that already holds
documents changes the path of every stored file. Paperless moves a file only when its
document is saved again, so the media folder mixes old and new names until the operator
runs the renamer once:

```bash
docker compose -f addons/paperless/docker-compose.yml exec -T paperless document_renamer
```

Take a backup first. The renamer touches every file, which a host backup then sees as
changed. The setup cannot offer the format as an optional question: the core asks only
for values marked `CHANGE_ME`, and such a value that nobody answers would become the
format itself. `.env.example` and the manifest's prompt list it, commented, with an
example.

---

## Mail

Paperless sends mail for workflow mail actions and password reset. The add-on sets no
`PAPERLESS_EMAIL_*` in its compose file, so the values of the add-on's `.env` reach
Paperless unchanged. Without `PAPERLESS_EMAIL_HOST` Paperless sends no mail.

| Variable | Meaning |
|---|---|
| `PAPERLESS_EMAIL_HOST`, `PAPERLESS_EMAIL_PORT` | the mail server (port default 25; most servers take 587 with STARTTLS) |
| `PAPERLESS_EMAIL_HOST_USER`, `PAPERLESS_EMAIL_HOST_PASSWORD` | its login; the password belongs in the `.env` only |
| `PAPERLESS_EMAIL_FROM` | the sender address |
| `PAPERLESS_EMAIL_USE_TLS`, `PAPERLESS_EMAIL_USE_SSL` | STARTTLS or implicit TLS |

Restart the add-on after a change (`papaia-ctl addon start paperless`).

**The core's mail relay is not wired yet.** The core offers `smtp-relay:587` (profile
`smtp`, contract generation 3), which holds the mail server's credentials once and sends
for every add-on that attaches it. For this add-on the core cannot place the relay where
Paperless is: Paperless takes the person from a request header, so the core puts every
attached core service except the proxy on `papaia-paperless-front`, where only the MCP
server sits, never on `papaia-paperless-net`. Attaching `smtp-relay` would therefore not
reach Paperless, and the add-on does not declare it. Until the core offers a way for a
header-identity add-on to reach the relay (for example an isolated network that
`smtp-relay` may join, as the model gateway does), set an external mail server as above. The
values then sit in this add-on's `.env` as well as in the relay's.

### Outbound traffic

`papaia-paperless-net` is not `internal`: Paperless and the other services on it can open
connections to any host the Docker host reaches, past the platform's exit `papaia-egress`.
What Paperless needs outside the host is small: the mail servers of its mail accounts
(IMAP, usually port 993), the mail server above (SMTP), and the sign-in service at
`OIDC_ISSUER` (token and key requests, also from `paperless-mcp`). OCR, conversion, text
extraction, the event relay's receiver and the model gateway run inside the host on
internal networks. For a person who has switched update checking on in Paperless' settings,
Paperless also asks `api.github.com` for its newest release and for the release notes of
the dialog "What's new"; both may stay without an answer.

**Why the add-on does not use `papaia-egress` yet.** The exit only tunnels HTTP
`CONNECT host:port`, and its allow lists come only from the add-on manifests (core
`docs/egress.md`, Limits). Paperless' IMAP and SMTP clients cannot use an HTTP proxy, and
mail hosts differ per installation, while the manifest's list is the same everywhere.
Making `papaia-paperless-net` internal would therefore cut off mail fetching and the
sign-in of existing installations. Two core changes are needed first: allow entries the
operator adds per installation, and a way out for IMAP and SMTP (a plain TCP tunnel to
an allowed `host:port`, or the core's mail relay reachable from Paperless, see above).

**Until then, limit it on the host.** Docker's `DOCKER-USER` chain filters what leaves a
bridge network. The rules below drop everything that leaves `papaia-paperless-net` except
answers and the listed hosts; traffic inside the network and to the host's own addresses
(the reverse proxy) is not affected. Replace the addresses with those of your mail
servers and of the sign-in service when it is not on this host, and try them on a test
host first:

```sh
BR="br-$(docker network inspect -f '{{.Id}}' papaia-paperless-net | cut -c1-12)"
iptables -I DOCKER-USER -i "$BR" ! -o "$BR" -j DROP
iptables -I DOCKER-USER -i "$BR" ! -o "$BR" -p tcp -d 203.0.113.10 --dport 993 -j ACCEPT
iptables -I DOCKER-USER -i "$BR" ! -o "$BR" -p tcp -d 203.0.113.20 --dport 587 -j ACCEPT
iptables -I DOCKER-USER -i "$BR" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
```

`-I` puts each rule first, so the last one is checked first and the `DROP` last. The rules
name the bridge of the network: when the network is recreated (after `addon remove`, for
example) its bridge gets a new name and the rules must be set again; keep them in the
host's firewall configuration, and add the matching `ip6tables` rules when the network
has IPv6. A blocked connection shows in Paperless' mail log as a timeout.

---

## Language-model features

Paperless-ngx can suggest titles, tags and correspondents, answer questions about
documents and keep an embedding index of them. The add-on wires these features to the
platform's model gateway and keeps them **off**: `PAPERLESS_AI_ENABLED=false` until the
operator sets `true` in the add-on's `.env` and restarts it.

| What | How |
|---|---|
| Needs | `exposes[].models.needs` in the manifest: `papaia-chat` (`chat`, context ≥ 8192) and `papaia-embed` (`embeddings`), each with `max_class: professional_secret` |
| Key | The core issues the add-on's module key for these needs on `papaia-ctl addon start` and writes it as `PAPAIA_MODEL_KEY` into the add-on's `.env`; compose passes it as `PAPERLESS_AI_LLM_API_KEY` and `PAPERLESS_AI_LLM_EMBEDDING_API_KEY` |
| Endpoint | `http://model-gateway:4000/v1` for chat and embeddings (the core's `PAPAIA_MODEL_GATEWAY_URL` plus `/v1`), through Paperless' backend for API-compatible servers (set by compose in `PAPERLESS_AI_LLM_BACKEND` and `PAPERLESS_AI_LLM_EMBEDDING_BACKEND`) |
| Network | `${PAPAIA_PROJECT:-papaia}-paperless-model-net`, `internal: true`, declared under `networks.isolated` as `model-gateway` (addon_api 32): only Paperless and the core's model gateway join it. Paperless reaches the gateway and nothing else there; no route leaves the host |
| Override | Each `PAPERLESS_AI_LLM_*` value can be set in `.env` (for another backend); values saved in Paperless' settings page take precedence over the environment |

**Data class.** Paperless cannot send the gateway's per-request class header, so the class
declared in the manifest applies to every call. An archive can hold every class, so both
needs declare `professional_secret`. The gateway serves such a key only on a route the
operator cleared for that class; on a route of a lower class (the default is `internal`)
every call is refused with `403 class_exceeded`, and Paperless shows the feature as failing.
Clear a route for `professional_secret` (core documentation: model gateway, route classes)
only for a model you may send such documents to, then switch the feature on.

Without the profile `litellm` the core issues no key and the features stay unusable even
when switched on. The class is declared for the key, not checked per document.

---

## Events

The catalog entry `paperless.documents` declares one event, **`document.added`**
(version 1): a document was added to the archive. Its data are the document's id only
(`{"document_id": 42}`, class `internal`); a workflow that needs the document reads it
through the entry's operations with the rights of the person it acts for. papaia Flow
derives the trigger `paperless_documents/document_added@1` from it (link
`paperless-documents`).

Paperless' own workflow webhook cannot sign what it sends, so the add-on ships a relay:

```
Paperless ──(token, doc_id)──▶ paperless-bridge ──(CloudEvent, HMAC)──▶ receiver
          paperless-bridge-net                  paperless-bridge-out
```

| Part | What it does |
|---|---|
| Paperless workflow `papaia: document.added` | trigger "document added", action "webhook" to `http://paperless-bridge:8080/paperless/document-added` with the header `X-Papaia-Bridge-Token` and the parameters `doc_id` and `added` (when Paperless added the document). Created and repaired by the action `events-setup`, removed by `events-remove`; no other workflow is touched |
| `paperless-bridge` | checks the token, answers `202`, queues the id and posts a structured CloudEvent (`id` `<doc>:added:<first 16 hex characters of SHA-256 over added>`, `source` `urn:papaia:addon:<link>`, `type` `document.added`, `subject` `<doc>`) to `PAPERLESS_EVENTS_TARGET_URL` + `/document.added`, signed with `webhook-id`, `webhook-timestamp` and `webhook-signature: v1,<base64 HMAC-SHA256>` over `<id>.<timestamp>.<link>/<event>\n<body>` (Flow's link receiver). The link is read from the path of the address (`/links/<link>/events`); an address that already ends in `/events/<event>` is posted to as it is. Without an address the relay answers Paperless all the same and counts the event as `no_target`. Redirects are not followed |
| Retries | `429`, `5xx` and network errors are tried again (5 s, 15 s, 1 min, 5 min, then every 15 min; `Retry-After` is honoured) for up to 24 hours with the same `webhook-id`; any other answer drops the event and counts it as `refused`. The queue is in memory: events queued while the relay stops are lost. The receiver drops repeats by the CloudEvent id; `added` in the id keeps a document id that Paperless hands out again after a restore from being taken for a repeat. A workflow set up by an older release sends no `added` and gets the id `<doc>:added`: run `events-setup` again after the upgrade |
| Health | `503` with `"status": "failing"` once no event was delivered for `PAPERLESS_EVENTS_UNHEALTHY_AFTER` seconds (default `900`) while events were refused, expired or waited for a retry; the next delivery makes it healthy again |
| Private CA | `PAPERLESS_EVENTS_CA_FILE` names a CA bundle for an https receiver; the core's certificate folder is mounted read-only at `/certs`, so `/certs/local-ca.crt` is the core's local CA |
| Image | its own (`paperless/bridge/Dockerfile`): Python's standard library, no Python package installed, user `10001`, read-only, no capabilities, 128 MiB. It gets its own settings only, not the add-on's `.env` |

**Address and secret come from the core** (contract generation 23, `events.send` in the
manifest). While papaia Flow is installed and receives catalog events, `papaia-ctl`
makes one signing secret for the entry `paperless.documents` and Flow
(`security/events/paperless.documents/<consumer>/secret`), and writes the receiver's
address and the secret into the add-on's `.env` (`PAPERLESS_EVENTS_TARGET_URL`,
`PAPERLESS_EVENTS_SECRET`) and the same secret into Flow's. No one types or copies
either value; `papaia-ctl events list` shows the delivery, `papaia-ctl events rotate`
replaces the secret. The relay docks onto Flow's module network
(`${PAPAIA_PROJECT:-papaia}-papaia-flow-modules`) while Flow offers it
(`networks.join_addons`, optional), so it reaches Flow's receiver there. When Flow goes,
the core empties both keys and the relay sends nothing.

**Turn it on.**

1. Install papaia Flow, then start the add-on again (`papaia-ctl addon start
   paperless`), so the add-on's bundle gets the address and the secret.
2. In Flow: approve the proposed link `paperless-documents` (`flow link show
   paperless-documents`, then `flow link approve paperless-documents --digest <digest>
   --reason ...`).
3. `papaia-ctl addon run paperless events-setup`, once: it creates the Paperless
   workflow that calls the relay.

Each new document then starts the workflows of that trigger. The relay's health answer
counts what was delivered, retried and refused, and what found no receiver.

An installation from before generation 23 set `PAPERLESS_EVENTS_TARGET_URL`,
`PAPERLESS_EVENTS_SECRET` and `COMPOSE_PROFILES=events` by hand. The relay now always
runs, so `COMPOSE_PROFILES=events` can go; while Flow receives, the core writes both keys
at every start, replacing the values set by hand. Without a receiver, empty the two keys
yourself, or the relay keeps posting to the old address. Adding the event to the entry
makes Flow propose the link again; operations approved before stay usable until the new
proposal is decided (Flow: links, "a capability that changed").

---

## Audit

The MCP server writes one `papaia.audit/1` row per tool call with the kit's audit writer
and delivers it to the core's audit store `papaia-audit` as the audit source
`mcp-paperless`, named after the audience it serves (core: docs/audit.md, "MCP servers
of add-ons"). Every row also goes to the container log as one JSON line
(`AUDIT_STDERR`).

| Part | What it does |
|---|---|
| Certificate | The core issues the client certificate of `mcp-paperless` from its ingest CA to the one active add-on that serves the audience `mcp-paperless`, into `$PAPAIA_CONFIG_DIR/infra/audit/clients/mcp-paperless/`, at `addon install`, `addon start` and `start`, and takes it back at `addon remove`. It is not a certificate of the platform PKI (`pki:`): `papaia-audit` accepts only its own ingest CA. `papaia-ctl audit cert mcp-paperless` replaces it; the server takes the new one at the next `addon start` |
| `paperless-mcp-audit-init` | Runs before `paperless-mcp` on every start, as root with only `CHOWN` and `DAC_OVERRIDE`, without a network. It mounts the folder of this one source read-only, copies `ca.crt`, `client.crt` and `client.key` for the server's account (uid 999) into the volume `paperless-mcp-audit-client`, all three or none, and hands the state folder to that account. Without a usable certificate it removes the old copy and exits 0; `paperless-mcp` then refuses to start (an unusable certificate, key, CA or outbox stops its start while `AUDIT_URL` is set) until the core issued the certificate |
| Outbox | `paperless-mcp-audit` at `/var/lib/paperless-mcp`, the server's state folder; the outbox is the SQLite file `AUDIT_OUTBOX_FILE=/var/lib/paperless-mcp/audit/outbox.sqlite3`: the rows not yet acknowledged and the source's `source_seq` counter. Included in the backup |
| Delivery | `AUDIT_URL=https://papaia-audit:8443/v1/ingest` over mutual TLS with `AUDIT_CERT_FILE`, `AUDIT_KEY_FILE` and `AUDIT_CA_FILE` in the copy at `/run/papaia/audit/client/` (`client.crt`, `client.key`, `ca.crt`), `AUDIT_WRITER=mcp-paperless`. `papaia-audit` is reached on the front network `${PAPAIA_PROJECT:-papaia}-paperless-front`, where the core attaches it (`networks.attach`); it accepts the certificate only while it is listed for `mcp-paperless` |
| Update signal | The core's folder `$PAPAIA_CONFIG_DIR/state` is mounted read-only at `PAPAIA_HALT_DIR=/run/papaia-halt`. While `papaia-ctl upgrade` runs, a row `papaia-audit` refuses stays in the outbox and is sent again; otherwise such a row is set aside and a marker row takes its place |

> **Keep the outbox volume.** `paperless-mcp-audit` must survive every update of the
> add-on and of `paperless-mcp-rbac`. Never remove or recreate it, and never restore it
> from an older backup, while `papaia-audit` holds rows of `mcp-paperless`: the writer
> would start again at `source_seq` 1 or at an older number, and `papaia-audit` takes a
> `source_seq` it already stored as a repeated delivery, so the new rows would be
> acknowledged and lost. Never delete rows from the outbox by hand either; the ingest
> refuses the gap.

Check what arrived with `papaia-ctl audit verify --source=mcp-paperless`.

---

## Requests of a person

The add-on declares the reserved actions of contract generation 15. `papaia-ctl person
export|erase` runs them for a person whose request was confirmed (by a second person while
`approvals.four_eyes` is on); they are not offered by `addon run`. The person is the
Paperless account linked to the sign-in service under the person's `sub` (accounts made
by the first SSO login); only when no account is linked to the `sub` and the core passes
a user name in `PAPAIA_PERSON_USERNAME`
(the core of release 1.12 does not), the account of that user name is taken, provided it
is linked to no other `sub` and was made by a sign-in (a sign-in link, or no local
password: made from the gate's header); never a local-only account, never by mail
address. The actions run
in `paperless-bridge-lifecycle`, which opens the installation key `security/erasure-hmac`
and the add-on's erasure journal as root with only `DAC_OVERRIDE`, `SETUID` and
`SETGID`, then becomes `USERMAP_UID:USERMAP_GID` before Paperless is loaded.

| Action | What it does |
|---|---|
| `person-export` | One JSON object (`papaia.paperless-person-export/1`, at most 100 MiB) as the core reads it. In Paperless the owner of a document is whoever filed it (a clerk, the owner of a mail rule), not the person it is about, so **by default the answer holds no title, no content and no original of any document**. Its `manifest` holds what Paperless keeps about the person, as rows of Paperless' own exporter (`{model, pk, fields}`, the item shape of the exit export): the account and groups, interface settings (the keys Paperless' web app writes with their values; others, such as the default owner and viewers of new documents, by key name only), saved views, share links (without their address), mail accounts (without password and tokens), mail rules, processed mails (without subjects), tasks (without inputs), her notes (without text) and the history she caused (fields, not values). `needs_review` lists **every document linked to her** as a reference: id, date, document type id, the correspondent id only when it carries her name, the names (not values) of the custom fields of a document filed under her, and why (`owner`: filed under her account; `changed`; `note`; with `PAPERLESS_PERSON_EXPORT_MATCH_NAMES=true` also `candidate`: the correspondent carries her name). Single documents come in full only when the reviewer released them for this request (below). `schemas/paperless-export-1.json` describes both the exit export and this answer; the core puts it into the archive next to the answer. |
| `transfer-ownership` | Hands what the person owns and others work with to the new owner, who must have signed in to Paperless once: documents, tags, correspondents, document types, storage paths, OCR templates, and workflows that assign new documents to her. Her mail accounts and rules hold her credentials and are not handed over: her enabled rules are switched off (`halted`) and erased with her. A mail account of hers that rules of other owners use goes to the new owner **without password and tokens**, and those rules are switched off too until the new owner enters credentials. |
| `person-erase` | Refuses (exit 3, nothing changed) while the person still owns objects others work with, a workflow assigns documents to her or a rule of another owner uses her mail account. Otherwise deletes the account with sign-in links, tokens and multi-factor devices; her settings, saved views, share links (for good: Paperless' share links are only marked deleted by default), mail accounts, mail rules and processed mails; her tasks; her notes with their history; pseudonymises the change history she caused; writes one journal entry per category, and prints the receipt. Notes on a document whose retention date lies ahead stay until that date (`kept`, `legal_obligation`). A second run changes nothing. |

**The export is a draft.** It is marked `review.state: draft`, `review.required:
four_eyes` and `review.content: excluded`. It can be handed out as it is: it discloses
nothing of a document (Art. 15(4) GDPR). The copy of the data (Art. 15(3) GDPR) is put
together by a reviewer after review. Whether the reviewer must be a second person follows
the installation's four-eyes setting (`approvals.four_eyes`, always on in the profile
`kritis`), as for every approval; `review.required: four_eyes` names that rule. For this
review it is a rule for the organisation: neither the add-on nor the core checks who
reviews.

1. Go through `needs_review`. Open each document in Paperless by its id (`/documents/<id>`)
   and decide what of it is data about the person and what would disclose others: a
   document about her is handed out (possibly redacted); one merely filed or touched by
   her usually is not, the reference says that it exists.
2. To hand out documents of `needs_review` in full, file a new export request for her
   (`papaia-ctl person export ...`, confirmed in the manager as usual) and note the request
   id it prints. Release the documents for that request, as root on the host, in
   `$PAPAIA_CONFIG_DIR/security/paperless-export-release/` (mounted read-only into
   `paperless-bridge-lifecycle`; Compose creates the directory, root-owned, 0755, at the
   first action if it is missing). The file must be a regular file readable by others
   (0644), not a symbolic link:

   ```bash
   SUB=<the person's sub, as `papaia-ctl person find` shows it>
   REQUEST=<the request id of the new export request>
   HASH=$(printf %s "$SUB" | sha256sum | cut -d' ' -f1)
   DIR="$PAPAIA_CONFIG_DIR/security/paperless-export-release"
   sudo install -d -m 0755 "$DIR"
   sudo tee "$DIR/$HASH.json" >/dev/null <<EOF
   {"format": "papaia.paperless-export-release/1", "subject_sha256": "$HASH",
    "request_id": "$REQUEST", "document_ids": [12, 31], "reviewed_by": "<reviewer>",
    "reviewed_at": "$(date -Iseconds)", "expires_at": "$(date -Iseconds -d '+2 days')"}
   EOF
   sudo chmod 0644 "$DIR/$HASH.json"
   ```

   Then run that request (`papaia-ctl person run <request>`). Only the listed documents
   that are linked to her (in her `needs_review`) come with title, content, custom field
   values, original (up to 64 MiB inline, named by `__exported_file_name__`; the rest
   under `originals_by_path` by path below `MEDIA_DIRECTORY` with SHA-256) and her note
   texts on them; nothing else changes. The answer says `review.content: released` and
   records the release under `review.release` (request id, ids, reviewer, times); it is
   part of the request's archive. The add-on's own audit row of the export (standard
   error of the action, in the container log) names them too; the core's audit row of
   the call records only the size of the answer (core 1.12.0).
3. **Delete the release file right after the export** (`sudo rm "$DIR/$HASH.json"`).
   The release is used once: the
   export claims it before it reads anything (an exclusive record in Paperless' data
   volume, `papaia-bridge/export-releases-used/`; of two exports at the same time only
   one gets it), gives the claim back if it fails before its answer is written, and
   marks it used once the answer is written. Whether the core then wrote the archive the
   add-on does not learn: if the request ends `partial`, file a new request and a new
   release. A restore of the data volume removes the records, but the release still
   names its request, which the core runs only once. A release that is not for this
   request or person, has expired (at most 7 days after `reviewed_at`), was used, is a
   symbolic link or is malformed is ignored: the export is the default one, with a
   warning on standard error and `review.release: {state: ignored, reason}`.
4. Anything else decided for handing out (an original over the size limit) is
   downloaded from Paperless and added to the answer by hand.

Nothing in the add-on records that review: the core packs the answer into the encrypted
archive of the request without a review step of its own (see
[Known limitations](#known-limitations)).

**Erasure journal.** Each entry names the person only by `HMAC-SHA256(erasure-hmac, sub)`
and the category (`accounts`, `notes`, `settings`, `history`); a transfer before the erase adds an
entry `transfer_to:<reference of the new owner>`. The entries are written and synced
before the database commits. The core binds the journal file `<add-on name>.jsonl` into
the service; the add-on takes its module name from that file, so it works under another
add-on name too. Without the key or the journal, `person-erase` refuses (exit 5). After a
first erase the add-on notes in its data volume that it keeps a journal (no reference, no
name), so a later replay can tell a missing journal from none kept.

Exit codes: 0 done, 2 the call is incomplete (no `PAPAIA_PERSON_SUB`, no or the same new
owner), 3 refused (objects still owned), 4 the new owner has no active account, 5 key or
journal missing, 6 the export exceeds 100 MiB without originals.

## Restore

The add-on declares the reserved actions of contract generation 14. `papaia-ctl restore`,
`rollback` and `recover-snapshot` run them in `paperless-bridge-lifecycle` before the
add-on starts; `addon run` does not offer them. A failed step keeps the add-on stopped and
runs again at the next start; both steps are safe to repeat.

| Action | What it does |
|---|---|
| `erasure-replay` | Applies the add-on's erasure journal again, entry by entry in `seq` order. A journaled transfer hands the restored account's objects to the new owner again: to the account the journal names if it exists and is active; else to the new owner that account's own later transfer names (A to B, then B to C: A's objects end at C), as far as the journal goes; else to the add-on's administrator (`PAPERLESS_ADMIN_USER`, which Paperless creates at its first start; else the oldest active superuser), never an account the journal erases; without such an administrator the replay refuses (exit 3, nothing changed) rather than leave objects without an owner (see "When erasure-replay refuses" below). Then the person is erased again, as by `person-erase`; objects she still owns go the same way first. An account made after the journal entry (she signed in again under the same `sub`, as with an identity provider that keeps the subject) is a new account and stays. It never stops for ownership, so the add-on starts afterwards; what went to the administrator is reassigned in Paperless. One transaction; a second run finds nothing to do. It prints one `erasure_replayed` row with the counts by kind on standard output. |
| `post-restore` | Makes the restored archive usable and checks it: `document_index reindex` (the search index in the data volume may not match the restored database), `document_create_classifier` (automatic matching retrained on the restored documents; nothing to do without automatic matching), then Paperless' sanity check (every original, archive file and thumbnail exists and matches its checksum). A failed step ends with exit 1 and the reason (counts and codes, never file names) on standard error. Errors the sanity check finds are **reported by default** (`PAPERLESS_POST_RESTORE_SANITY=report`: the add-on starts, the jobs' health lists them as reported, `sanity-check` names the documents); with `PAPERLESS_POST_RESTORE_SANITY=fail` (opt-in) they end with exit 1 too. |

**When post-restore fails** (a failed step, or sanity errors with `fail`), the add-on stays stopped. `papaia-ctl addon run paperless
sanity-check` lists the documents with problems by id and code (`original_missing`,
`original_changed`, `archive_missing`, `archive_changed`, `thumbnail_missing`,
`orphaned_file`, ...): restore the missing files from the same backup, or rebuild what
Paperless can rebuild (`document_thumbnails`, `document_archiver --overwrite`). To start
with the archive as it is, remove `PAPERLESS_POST_RESTORE_SANITY=fail` from the add-on's
`.env` (the default is `report`) and start the add-on again.

**Memory.** Both steps run in `paperless-bridge-lifecycle`, which is limited to
`PAPERLESS_LIFECYCLE_MEM_LIMIT` (default `2g`). Rebuilding the index and retraining
the classifier read the whole archive; when the step ends with exit status 137 (killed
for memory), raise the limit in the add-on's `.env` and start the add-on again.

**When erasure-replay refuses** (exit 3: no active administrator outside the journal),
the add-on stays stopped. Create one with the add-on still stopped, from the add-on's
directory with the project name `addon start` prints (`papaia-paperless` by default):

```bash
docker compose -p papaia-paperless run --rm paperless createsuperuser
```

`run` starts the services `paperless` depends on, not the add-on; the image's `createsuperuser` asks for name,
mail address and password. Then `papaia-ctl addon start paperless` runs the replay
again, which hands the objects to the new administrator.

**The journal's state.** With the journal bound in, it is applied; an empty journal is
nothing to replay. Without a journal folder, and when the add-on never wrote a journal,
the installation keeps none (lifecycle profile or backup target off; `person-erase`
refuses there), so there is nothing to replay: exit 0, the log says `no_journal_kept`,
and a warning on standard error says that no erasure was applied again. The restored
data volume may predate the add-on's note, so if persons were erased in this add-on
after the restored point while the profile was on, turn the profile on and run the
restore again.
A journal folder without the file, or no folder although the add-on wrote a journal
before, fails with exit 5 and changes nothing: bind the backup target again. A journal
with entries but without the key fails as well (exit 5).

**Operators cannot run reserved actions.** `addon run` refuses them, and it passes no
person. The administrator fallback above is why replay needs no hand-over by an operator.

## Bridge jobs

`paperless-bridge-jobs` runs the add-on's own tasks beside Paperless: the
`papaia_bridge` package of `bridge/`, mounted read-only into the Paperless image and run
with Paperless' settings and models, as Paperless' user (`USERMAP_UID`/`USERMAP_GID`,
default 1000), read-only root file system, no capabilities, no port. It starts once
Paperless is healthy, that is after the migration. Each task's last result is in its
health check; its log lines name tasks, counts and reason codes, never content.

| Task | When | What |
|---|---|---|
| `groups` | at start (again every 5 minutes until it succeeded) | creates the missing groups of `PAPERLESS_BOOTSTRAP_GROUPS` without permissions; one `papaia.audit/1` row per created group. A malformed list creates nothing and turns the service unhealthy. |
| `export` | every `PAPERLESS_EXPORT_INTERVAL_HOURS` (default `0`, off); a failed run again after an hour | Paperless' `document_exporter` into `EXPORT_DIRECTORY` (see [Scheduled export](#scheduled-export)) |
| `retention-field` | at start (again every 5 minutes until it succeeded) | creates the date field **Retain until** when it is missing, also without a table, and reads the retention table; a malformed table turns the service unhealthy with the reason (`bad_retention_table`) |
| `sanity` | every `PAPERLESS_SANITY_INTERVAL_HOURS` (default `0`, off: an upgrade starts nothing new); after errors again daily | Paperless' sanity check (checksums, missing and orphaned files), read-only; its findings are reported by the health check but never turn the service unhealthy |
| `retention` | at start and daily, only while the retention table lists document types | the repair pass: fills the retention date of documents of the listed types that have none (see [Retention dates](#retention-dates)) |

The jobs get only the settings they need (database, broker, time zone, OCR language,
retention, their own intervals), never the administrator's password or a client
secret; the same holds for `paperless-bridge-actions` and `paperless-bridge-lifecycle`.
The settings that change what they do to the search index, the classifier, file names
and the history (`PAPERLESS_SEARCH_LANGUAGE`, `PAPERLESS_AUDIT_LOG_ENABLED`,
`PAPERLESS_FILENAME_FORMAT`, `PAPERLESS_FILENAME_FORMAT_REMOVE_NONE`,
`PAPERLESS_CLASSIFIER_MATCH_THRESHOLD`) come from the same `.env` as the web service's.

### Retention dates

Each document can carry a retention date in the date custom field **Retain until**
(another name with `PAPERLESS_RETENTION_FIELD`). The bridge jobs create the field at
every start when it is missing. People see, filter and change it in Paperless like any
custom field. The person actions read it: notes on a document whose date lies ahead stay
until that date when a person is erased (receipt `kept`, `legal_obligation`).

The operator's **retention table** fills it. It is a YAML file, by default the add-on's
`retention.yaml` (commented examples only, so no date is filled), mounted read-only into
Paperless, the bridge services and the MCP server; another file with
`PAPERLESS_RETENTION_TABLE_FILE`. An add-on update replaces the shipped file, so keep
your table outside the add-on directory and point the variable at it:

```yaml
# Examples only, not legal advice: which documents a business must keep, and how long,
# depends on its country, its legal form and the content of the document. Agree the
# table with whoever advises you on tax and records (in Germany, for example, § 147 AO
# and § 257 HGB name periods of 6, 8 and 10 years).
document_types:
  12: 10   # booking records (Paperless document type id: whole years, 1 to 200)
  7: 6     # business letters
```

The keys are the ids of Paperless' document types (the number in the address of a type
in Paperless). A key given twice, a key that is not an id, a period outside 1 to 200 or
any other top-level key is refused: the start task `retention-field` fails with the
reason and no date is filled until the table is fixed.

- **On filing.** Paperless runs the add-on's post-consume script
  (`bridge/post-consume`, set as `PAPERLESS_POST_CONSUME_SCRIPT`) after it stored a new
  document, from any source (upload, consume folder, mail). Without a table that lists a
  document type it does nothing (it starts no Python and touches no database), so an
  installation without retention behaves as before. A document of a listed type
  gets 31 December of the year of its creation date plus the years. The script never
  fails the consumption; a date it could not set is set by the repair pass. An
  operator's own `PAPERLESS_POST_CONSUME_SCRIPT` in the `.env` replaces the add-on's; call
  `/opt/papaia-bridge/post-consume` from it to keep the dates.
- **Repair pass.** The bridge job `retention` fills, once after start and then daily, the
  date of every document of a listed type that has none (also one whose type was set
  later).
- **Never lowered.** A date that is set is never changed: a person's correction stays,
  and a changed table applies to documents filed afterwards. To recompute existing
  dates, clear the field on those documents in Paperless.
- **Nothing is deleted** when a date has passed: the field shows what may go, people
  decide.
- **The MCP server** reads the same file and field (`PAPERLESS_RETENTION_TABLE`,
  `PAPERLESS_RETENTION_FIELD`) and refuses `delete_document` while a document's date lies
  ahead, and a change of `custom_fields` or `document_type` that would end it earlier.
  `get_document_metadata` shows the date.

### Scheduled export

Paperless' own exporter writes the only backup that imports into a fresh instance
independent of the host. With `PAPERLESS_EXPORT_INTERVAL_HOURS` set (e.g. `24`), the jobs
run it on that schedule, the first time right after start, and lay out
`EXPORT_DIRECTORY` (default `./data/export`) like this:

| Path | Content |
|---|---|
| `paperless-export/` | the export: `manifest.json`, `metadata.json`, originals and archive files (no thumbnails, Paperless rebuilds them) |
| `paperless-export.SHA256SUMS` | a checksum per file; `cd <EXPORT_DIRECTORY> && sha256sum -c paperless-export.SHA256SUMS` |
| `paperless-export.json` | `paperless_version` (an export imports only into the same version), start and end, file count and size, `encrypted`, and `ok`/`state` (`running`, `done`, `failed`) |

- **Disk.** One copy, mirrored (`--delete`): each run updates it in place and removes what
  is no longer in the archive. It needs about the space of the documents once more, never
  a growing series. Before a run the jobs compare the free space with what the export still
  needs (plus 512 MiB); too little skips the run (`insufficient_space`) and the service
  turns unhealthy.
- **Backup.** `EXPORT_DIRECTORY` is a writable bind mount of the compose file, so the
  core's `backup` includes it like `MEDIA_DIRECTORY`: the backup holds the documents twice.
  Point `EXPORT_DIRECTORY` at another disk to keep the export away from the host's own
  failure; the core's backup still includes it. Keep the export on the schedule the
  backup runs on, so a backup never catches it half written (`paperless-export.json`
  then says `running`).
- **Sensitive fields.** `PAPERLESS_EXPORT_PASSPHRASE` (generated on install and on the
  upgrade that adds it) encrypts mail account passwords and other secrets in the export.
  Keep it with the backup keys; `document_importer` needs it:
  `document_importer --passphrase <value> ../export/paperless-export` in a Paperless of the
  version named in `paperless-export.json`.
- **Lock.** The exporter takes Paperless' media lock, so the jobs mount `MEDIA_DIRECTORY`
  writable; they write no document.

The sanity check keeps counts and, per document with problems, its id and problem codes
(in Paperless' data volume, so a finding stays visible after a restart);
`papaia-ctl addon run paperless sanity-check` runs it now and prints them. For the
messages, which name titles and files, run
`docker compose -f addons/paperless/docker-compose.yml exec -T paperless document_sanity_checker`.
Paperless' own weekly sanity task (`PAPERLESS_SANITY_TASK_CRON`) runs as before.

---

## Health

Every running service declares a Docker health check, so `docker compose ps` and the
manager show which part serves. Paperless starts only once its database and broker are
healthy. Functional checks (mail fetching, conversion errors, the archive's sanity) are
not Docker health checks.

| Service | Probe | Notes |
|---|---|---|
| `paperless` | `curl` of `/accounts/login/` on `127.0.0.1:8000` with `Host: localhost` | 200, or the 302 to the sign-in service, is healthy; the redirect is not followed, so the check does not depend on Keycloak. Start period 15 minutes for the first migration. |
| `paperless-gate` | `wget` of `http://127.0.0.1:8002/__gate/health` | A listener on the loopback of the namespace only, never passed to Paperless and without a secret: 200 with the number of names once the name list is loaded, 503 with `name_list_missing`, `_link`, `_unreadable`, `_too_large` or `_invalid` otherwise. With `AUTH_PROVIDER=external_oidc` no realm sync writes the list, so a missing list answers 200 with `"name_list": "missing"` (the MCP server's calls stay refused until the list is maintained); a list that is there but broken still fails. Port 8001 keeps its rule: no route on it passes without a caller's secret. |
| `paperless-mcp` | `GET /health` of the MCP server | unchanged |
| `paperless-broker` | `valkey-cli ping` | |
| `paperless-db` | `pg_isready` with the container's user and database | |
| `paperless-gotenberg` | `GET /health` on `127.0.0.1:3000` | unchanged |
| `paperless-tika` | `GET /tika` on `127.0.0.1:9998` through bash's `/dev/tcp` | the image has no HTTP client |
| `paperless-bridge` | `python3 -m papaia_bridge.relay health`: `GET /health` on `127.0.0.1:8080` | the answer carries the queue's counts (`queued`, `delivered`, `retried`, `refused`, `expired`, `no_target`); unhealthy (`"status": "failing"`) once deliveries failed for `PAPERLESS_EVENTS_UNHEALTHY_AFTER` seconds without one succeeding |
| `paperless-bridge-jobs` | `python3 -m papaia_bridge.state` | unhealthy when its loop has not beaten for 5 minutes or a task's last run failed (a failed export, a malformed setting or retention table); the reason, e.g. `export: insufficient_space`, is the check's output (`docker inspect`). Findings of the sanity check are printed as `reported: sanity: sanity_errors` and keep it healthy |

---

## Document converters

`paperless-gotenberg` (Office and mail to PDF) and `paperless-tika` (text extraction)
read the documents that arrive by upload and mail, so their content is untrusted. A
document must not make either of them send a request anywhere: not to the add-on
network, not to a metadata address such as `169.254.169.254` and not to the internet.
Three layers hold this, each on its own.

**Start flags of Gotenberg 8.40.0.** Taken from the Gotenberg 8.x documentation; each
flag exists in 8.40.0, proven by a clean start of the pinned digest with the full
command (an unknown flag makes the start fail).

| Flag | Why |
|---|---|
| `--chromium-disable-javascript=true` | A script in a mail body or HTML file does not run. |
| `--chromium-allow-list=^file:///tmp/.*` | Chromium loads only the files Gotenberg writes below `/tmp`. Anchored, so a URL that only contains the text does not match; a match skips the address checks below, so only `file:` URLs may match. |
| `--chromium-deny-private-ips=true` | Second line: no loopback, RFC 1918, link-local or unique-local address. |
| `--chromium-deny-public-ips=true` | Second line: no public address either. |
| `--libreoffice-allow-list=^file:///tmp/.*` | The same for LibreOffice (Office route): style sheets and images that a document links are not fetched. Without it, 8.40.0 fetched them. |
| `--libreoffice-deny-private-ips=true` | As for Chromium. |
| `--libreoffice-deny-public-ips=true` | As for Chromium. |
| `--webhook-disable=true` | Paperless does not use the webhook. With it off, `Gotenberg-Webhook-*` headers are ignored: the conversion answers itself instead of accepting a job (`204`), and nothing is sent to the named URL. |
| `--api-disable-download-from=true` | Paperless does not use `downloadFrom`. The field is ignored, a request that relies on it is answered with `400`, and nothing is fetched. |

Not set: `--chromium-deny-list` keeps its default (`^file:(?!//\/tmp/).*`, every
`file:` URL outside `/tmp`). `--libreoffice-deny-list` adds nothing beyond the anchored
allow list, which already admits no URL but `file:///tmp/…`. Image and digest are
unchanged.

**Files from strangers.** Gotenberg 8.40.0, the newest Gotenberg 8 release, contains a
Chromium and a libxml2 with published vulnerabilities, for which no fixed Gotenberg 8
exists yet (`security/exceptions.yaml` in this repository lists the ones with a fix
elsewhere; CVE-2026-6653 in libxml2 has no fix in Debian 13). Paperless converts mails
and Office documents with them. A crafted file can crash a converter, and code execution
in its container cannot be ruled out. The limits below keep such code away from the
database, the secrets and other networks, but not from documents that are converted at
the same time. Until a fixed image is pinned:

- Set up no mail rules for mailboxes that receive mail from strangers.
- Upload no mails (`.eml`) and no Office documents from sources you do not trust; ask for
  a PDF instead. PDF files and images do not go through Gotenberg.
- If you need no Office documents at all, set `PAPERLESS_TIKA_ENABLED=0` in the add-on's
  `.env` and restart it. Paperless then refuses Office documents, also the ones that
  arrive by mail. Mails themselves are still converted, so this setting does not replace
  the first two points.

**Own internal networks.** Each converter sits alone with Paperless in its own network
with `internal: true`: `${PAPAIA_PROJECT:-papaia}-paperless-gotenberg-net` and
`${PAPAIA_PROJECT:-papaia}-paperless-tika-net`. Neither is on `papaia-paperless-net`.
So they have no route out of the host and no path to the database, Valkey or each
other, even if a flag were ineffective. Paperless joins both and calls them by service
name; no port is published. `docker compose up` creates the two networks.

**Containers.** Both converters run with:

| Setting | `paperless-gotenberg` | `paperless-tika` |
|---|---|---|
| User | `1001:1001` (`gotenberg`, the image's own) | `35002:35002` (the image's own) |
| Capabilities | `cap_drop: [ALL]` | `cap_drop: [ALL]` |
| `security_opt` | `no-new-privileges:true` | `no-new-privileges:true` |
| Root file system | `read_only: true`, tmpfs `/tmp` (512 MiB) and `/home/gotenberg` (64 MiB, `1001:1001`, `0700`, Chromium's crash handler needs a writable home) | `read_only: true`, tmpfs `/tmp` (256 MiB) |
| `pids_limit` | `512` | `256` |
| `mem_limit` | `2g` (the tmpfs counts against it) | `1536m` |
| Health | `GET /health` on `127.0.0.1:3000` | `GET /tika` on `127.0.0.1:9998` through bash's `/dev/tcp` (the image has no HTTP client) |

The limits come from a measured run of the live test below (cgroup peaks while it
converted every test document, through Paperless and straight to the routes):
Gotenberg 450 MiB and 202 processes, Tika 308 MiB and 50 processes. They leave room
for larger documents: Chromium and LibreOffice start a process per page and font
worker, and Tika's Java heap is sized from the memory limit. If a large document is
refused for memory, raise `mem_limit` in an override. No setting had to be left out:
both converters run read-only with only memory file systems writable (`/tmp`, and Gotenberg's home for Chromium).

**Live test.** `tools/test_paperless_conversion_live.py` starts the add-on's compose file
with Paperless, Gotenberg and Tika and three probe servers: one in the add-on network,
one on an address Gotenberg counts as public, and one on `169.254.169.254`. It sends
HTML, `.docx`, `.odt` and `.eml` that reference each probe (image, style sheet, frame,
linked object, remote attachment) to the Chromium and LibreOffice routes and to Tika:
once to the shipped services, and once to copies with the same flags placed next to the
probes, so the flags alone are tested too. No probe may see a request; `webhookUrl` and
`downloadFrom` naming a probe are refused; a script writes nothing into the PDF; the
converters reach neither the database, Valkey, the other converter nor an outside
address. Paperless then consumes a `.docx`, `.xlsx`, `.odt` and an `.eml` (HTML body and
attachment), and full-text search finds each. Paperless-ngx 3.6 takes no stand-alone
`.html` file from the consume directory; HTML reaches the converters as a mail body. It needs Docker and runs
only when asked for:

```bash
PAPERLESS_CONVERSION_LIVE_PROJECT=paperless-conversion \
PAPERLESS_CONVERSION_LIVE_SUBNET=10.212.133.0/24 \
  python3 -m unittest discover -s tools -p test_paperless_conversion_live.py
```

---

## Stopping and removing

```bash
# Stop containers (leave config bundle intact)
papaia-ctl addon stop paperless

# Stop and remove containers
papaia-ctl addon stop paperless --clean-up

# Remove integration only (config bundle kept, containers untouched)
papaia-ctl addon remove paperless

# Uninstall (deployment entry + containers + networks; settings and volumes are kept)
papaia-ctl addon uninstall paperless

# Uninstall and delete the settings and volumes. Documents in MEDIA_DIRECTORY and the other
# host folders stay; delete these folders by hand
papaia-ctl addon uninstall paperless --purge-data
```

Or manually:

```bash
docker compose -f addons/paperless/docker-compose.yml down -v
# Remove the compose override and re-render papaia config
```

---

## Integration with the platform

What the platform's products see once the add-on is installed, and what is not effective
yet:

| Product | What it gets | State |
|---|---|---|
| Chat (LibreChat) | the tools of `mcp-paperless`, with the rights of the person | effective while the `librechat` profile is on |
| Workplace (`papaia-work`) | the same tools after a pairing (see [Catalog entry](#catalog-entry-exposes)) | effective after `papaia-ctl pairing approve`; writing and deleting need a second host account while `approvals.four_eyes` is on |
| Knowledge map | the source `paperless.docs` | effective while the `knowledge-map` profile is on |
| papaia Flow | the link `paperless-documents` with the event `document.added` (version 1) | address and secret rendered by the core while Flow is installed; the Paperless workflow after `events-setup` (see [Events](#events)) |
| Module switcher | the tile `paperless.web` for holders of `paperless-user` or `paperless-admin` | at the https address in `DOCUMENTS_HOST`, or at `PAPERLESS_PUBLIC_URL` while that is empty (see [Catalog entry](#catalog-entry-exposes)) |
| Model gateway | Paperless' language-model features over `paperless-model-net` | off until `PAPERLESS_AI_ENABLED=true` (see [Language-model features](#language-model-features)) |
| Manager | the health of every service (see [Health](#health)) | effective |
| Audit | `papaia.audit/1` rows of every tool call of the MCP server, delivered to `papaia-audit` as the source `mcp-paperless` (see [Audit](#audit)); the rows of the gate, the bridge jobs and the lifecycle actions | the MCP server's rows in `papaia-audit`; the others in the container logs only |
| Requests of a person | `person-export`, `transfer-ownership`, `person-erase`, `erasure-replay` | effective (see [Requests of a person](#requests-of-a-person)) |
| Personal area (Mein Bereich) | "My connections" (`describe_access`) and "My data": counts and export of what the person owns in the archive, over TLS on `paperless-mcp:8443` (see [Personal area](#personal-area)) | after the pairing `papaia-me` → `mcp-paperless` (`r`) |
| Assist | deep links into Paperless | not part of this version |
| Service accounts through the gate | a consuming module's own identity at the gate | read only, after `papaia-ctl paperless-gate approve` (see [Paperless behind its gate](#paperless-behind-its-gate)) |

## Catalog entry (`exposes:`)

The manifest describes the MCP server once, in `exposes:` (contract generation 7,
schema `exposes.v1` of papaia-kit). The core renders the platform catalog from it,
and every module that talks to Paperless reads the catalog instead of keeping its
own description of the server.

| Field | Value |
|---|---|
| `id` | `paperless.documents` |
| Address | `paperless-mcp:8000/mcp` (internal) |
| Audience | `mcp-paperless` |
| Identity | the person, or a service account a consuming module declares |
| Operations | every tool of `paperless-mcp-rbac`, with effect (`read`, `write`, `delete`), input schema and highest data class; `delete_document` is confirmed with `check_access` first |
| Standard operations | `describe_access`, `check_access` |
| Header identity | `header_identity: true`: Paperless takes the person from `X-Papaia-Remote-User`, so the core never publishes a port of the entry's service |
| Output schemas | typed for every operation: the shapes the server builds itself (text, download, deletion, task id, rights) are closed; Paperless' own answers passed through (documents, pages of results, tags, correspondents, document types, metadata, notes) name their fields and stay open for fields a later Paperless adds |
| Roles | `paperless-user` (use the archive) and `paperless-admin` (manage it). The realm sync puts every active person holding one of them on the gate's name list, so only they reach Paperless through the MCP server, and the tools look for one of the roles in the person's token; Paperless' groups and permissions decide the rest (see "Withdraw access" in [Paperless behind its gate](#paperless-behind-its-gate)) |

A second entry, `paperless.web` (kind `ui`), puts Paperless' own interface into the
module switcher: the tile "Dokumente" opens `/` on the archive's address in a new tab,
for holders of `paperless-user` or `paperless-admin`, and the target `document` opens
`/documents/<id>/details`. The core names no host for this add-on (its proxy host comes
from `PAPERLESS_PUBLIC_URL`), so the catalog reads the address from `DOCUMENTS_HOST`
(host key `documents`) in the add-on's `.env` and, while that is empty, takes
`PAPERLESS_PUBLIC_URL` itself. Set `DOCUMENTS_HOST` only when people open Paperless under
another address. While neither is an https address, the core leaves the tile out with a
warning. Which tile a person sees decides nothing about rights: Paperless checks every
request itself.

The core generates from this entry what the add-on used to ship: the
resource-server client `mcp-paperless`, the audience mapper
`mcp-paperless-audience` on the `librechat` client and the LibreChat entry
`mcp-paperless`. Only the web sign-in client `paperless` and the proxy host stay
under `integration/`.

A module that calls the server with a token of its own, such as papaia-work,
exchanges the person's token for one that carries the single audience
`mcp-paperless`. The realm sync allows that exchange only for a confirmed pairing.

The suite offers papaia-work no pairing with `mcp-paperless`. To let papaia-work
read documents with the rights of the person, approve the reading pairing
(effect `r`):

```bash
papaia-ctl pairing approve --client papaia-work --audience mcp-paperless --effects r
```

Mein Bereich ("Meine Anbindungen", "Meine Daten") asks the tool server for the
person's rights and for what the archive keeps about the person (see
[Personal area](#personal-area)) with its own exchanged token; approve its reading
pairing as well:

```bash
papaia-ctl pairing approve --client papaia-me --audience mcp-paperless --effects r
```

Without it the token exchange is refused and Mein Bereich can show neither the
person's rights nor the person's data in the archive.

The writing and deleting tools need the effects `w` and `d`, approved with the
same command (`--effects rwd`). While `approvals.four_eyes` is on (always in the
profile `kritis`) such a pairing waits until a second host account confirms it; while it
is off (the default) the requester confirms it, audited as `selbstfreigabe` (ADR 0047 of
the core).

Data classes use the eight-class scale of papaia-kit. A general archive can hold
health data (Art. 9 GDPR) and secrets entrusted to professions bound to
confidentiality (Section 203 StGB), and Paperless sets no limit on what is filed.
Every operation that carries documents, their text, titles, metadata or notes
therefore declares the highest class, `professional_secret`; correspondents are
`partner_contact`, tags and document types `internal`. A Studio app, a Flow run or
a model that is cleared only up to a lower class cannot call these operations.

### Personal data and backup

| Category | Data class | Kept until | Erasure |
|---|---|---|---|
| Accounts (created at the first SSO login) | `personal` | the person is erased | `person-erase`, with sign-in links, tokens and multi-factor devices |
| Documents (with the search index, classifier and embeddings derived from them in `paperless-data`) | `professional_secret` | the operator's retention rule | on request: `transfer-ownership` hands them to a new owner before the person is erased; they stay under the retention rule |
| Notes | `professional_secret` | as their document | `person-erase`, with their history entries; kept until the retention date of their document when it lies ahead |
| Personal settings (interface settings, saved views, share links; mail rules and accounts are owned like documents) | `personal` | the person is erased | `person-erase`, with her mail rules and accounts; `transfer-ownership` hands over none of her credentials (her rules are switched off; an account of hers that others' rules use goes over without password and tokens) |
| Change history | `personal` | the operator's retention rule (evidence of changes to records) | `person-erase` pseudonymises the entries the person caused: actor, mail and network address go, the change stays |

| Volume | Backup |
|---|---|
| `paperless-data` (search index, classifier, application data) | included |
| `paperless-pgdata` (database) | included |
| `paperless-valkeydata` (task queue of the broker) | excluded, rebuilt on start |
| `paperless-gate-mcp` (the MCP server's secret for the gate) | excluded, made again by the gate |
| `paperless-mcp-audit` (the MCP server's audit outbox and its `source_seq` counter; never restore an older state while `papaia-audit` holds rows of `mcp-paperless`, see [Audit](#audit)) | included |
| `paperless-mcp-audit-client` (copy of the audit client certificate) | excluded, copied again on every start |

The documents themselves live in the bind mounts `MEDIA_DIRECTORY`,
`EXPORT_DIRECTORY` and `CONSUME_DIRECTORY`. `papaia-ctl backup` includes them: it
takes every directory an add-on service mounts writable from the host, beside the named
volumes. A relative path such as the default `./data/media` is resolved against the
add-on's directory (the `--path` of `addon install`), so the default lands in
`<add-on directory>/data/…`, which an upgrade leaves behind (see
[Where the documents are stored](#where-the-documents-are-stored)). Left out are read-only mounts (`bridge/`), anything below
`$PAPAIA_CONFIG_DIR` (in the configuration archive), single files, and a directory that
does not exist when the backup runs. The scheduled export in `EXPORT_DIRECTORY` is a
second full copy of the archive and makes the backup about twice as large; put it on a
directory outside the add-on's mounts if a copy in the backup is not wanted.

Deleting a person in Keycloak does not delete their Paperless user: Paperless
keeps the account, and the documents it owns, until the person is erased with
`papaia-ctl person erase` (see [Requests of a person](#requests-of-a-person)).

The exit export is the directory written by Paperless-ngx's own exporter
(`docker compose exec paperless document_exporter ../export`), restored with
`document_importer` of the same Paperless-ngx version. `schemas/paperless-export-1.json`
describes its `manifest.json`.

**Upgrade test.** `tools/test_paperless_upgrade_live.py` installs the add-on with
Paperless-ngx 3.5.1, writes synthetic documents, users, groups and permissions,
switches to the add-on's default image on the same volumes, from the folder of another
version, and checks that files, tag tree, search, users, permissions and the gate are
unchanged, that the start alone rebuilt the search index, and that the sign-in, the MCP
server, the event relay and the bridge jobs work. It runs the commands of
[Where the documents are stored](#where-the-documents-are-stored), also for an upgrade that
left the documents behind. `PAPERLESS_UPGRADE_LIVE_BULK=40000` adds that many documents to measure
the rebuild. It needs Docker and runs only when asked for:

```bash
PAPERLESS_UPGRADE_LIVE_PROJECT=paperless-upgrade \
PAPERLESS_UPGRADE_LIVE_SUBNET=10.212.121.0/24 \
  python3 -m unittest discover -s tools -p test_paperless_upgrade_live.py
```

---

## Personal area

Mein Bereich (the core's profile `me`) shows the archive under "Modules" with its access
state, lists its rights under "My connections" (the MCP server's `describe_access`) and,
under "My data", what the archive keeps about the person. The manifest declares this in
`personal_settings` (personal-area contract version 1) with the endpoint
`https://paperless-mcp:8443`. The MCP server serves it on that port, behind the same
token check as its tools (details in the
[paperless-mcp-rbac README](https://github.com/Fidonis/paperless-mcp-rbac#personal-area)):

| Route | Answer |
|---|---|
| `GET /api/v1/me/settings` | the archive's settings groups: none |
| `GET /api/v1/me/data/summary` | per category the number of the person's objects, no content |
| `GET /api/v1/me/data/export` | the objects as one JSON object (`paperless.me-export/1`), metadata only, built on every call; needs a sign-in at most 300 s old |

The person's objects are the documents, tags, correspondents, document types, storage
paths and OCR templates the person owns in Paperless, and the notes the person wrote, as far as
Paperless lets the person see them. The export holds metadata only, never a file or its
text: at most 1000 objects per category and 200 notes, 8 MiB and 8 s in all. The summary
answers within 1.8 s (Mein Bereich waits 2 s) and leaves out a category it cannot count
in time. Data classes follow the catalog entry: documents and notes
`professional_secret`, correspondents `partner_contact`, tags, document types, storage
paths and OCR templates `internal`. There is no erasure here (`erasure: none`): archived documents
are business records kept under the operator's retention rule, and a person cannot have
them deleted on request. The person's account, notes and settings go with
`papaia-ctl person erase` (see [Requests of a person](#requests-of-a-person)).

**Who may call.** Mein Bereich exchanges the person's token for the audience
`mcp-paperless`, which needs the pairing `papaia-me` → `mcp-paperless` with the effect
`r` (the same pairing lets Mein Bereich call `describe_access`):

```bash
papaia-ctl pairing approve --client papaia-me --audience mcp-paperless --effects r
```

The MCP server checks the token as for a tool call; then only a person (no service
account) and only the client `papaia-me` are admitted. Paperless is read as the person
through the gate, which admits only holders of `paperless-user` or `paperless-admin`;
without such a role Mein Bereich shows "no access". The server learns the person's
Paperless account from `/api/ui_settings/`, so the groups of those roles need the
permission "UI settings: view" (as for the Paperless web interface); without it "My data"
shows the archive as unreachable, never as empty. Every request with a valid token
writes one audit row (see [Audit](#audit)).

**TLS.** The manifest requests a server certificate of the platform PKI for
`paperless-mcp` (`pki:`, for the image's uid 999); the core issues it into
`<config>/pki/paperless/paperless-mcp/` before the add-on starts and copies the CA to
`personal-settings/module-ca/paperless.pem`, which `me-web` trusts for this module
alone. The MCP server mounts the folder read-only at `/run/papaia/tls`
(`ME_TLS_DIR`, `ME_PORT=8443`), waits for the certificate at start and serves a renewed
one when the file `generation` changes. This certificate is not the audit client
certificate, which stays with the ingest CA of `papaia-audit`.

## Security notes

- **Network isolation:** Paperless, its data services and the MCP server run on the
  add-on's own bridge (`papaia-paperless-net`, or `papaia-<env>-paperless-net` — one
  per deployment on a shared host), isolated from the papaia core network. Only the
  proxy is attached to it; LibreChat, `papaia-work-bff` and `me-web` reach the MCP
  server over `papaia-paperless-front`.
- **Document converters without egress:** Gotenberg and Tika read untrusted
  documents. Each runs in its own `internal: true` network shared only with
  Paperless, as its image's unprivileged user, without capabilities, with a read-only
  root file system and process and memory limits; Gotenberg's start flags keep
  Chromium and LibreOffice from loading anything but their own files and switch off
  webhook and `downloadFrom`. Gotenberg has open vulnerabilities, so keep mails and
  Office documents from strangers out (see [Document converters](#document-converters)).
- **No way around the gate:** Paperless listens on its container's loopback and
  publishes no port; `paperless-gate` passes a request only with the proxy's or the
  MCP server's own secret, and a person only by a name on the realm's list (see
  [Paperless behind its gate](#paperless-behind-its-gate)).
- **OIDC at the data boundary:** `paperless-mcp` validates every incoming Bearer token
  against Keycloak before forwarding requests to Paperless. Paperless enforces its own
  per-user RBAC. No admin credentials are stored in the MCP layer.
- **Remote-user auth:** `PAPERLESS_ENABLE_HTTP_REMOTE_USER` allows the MCP server to
  act on behalf of the authenticated user. The `X-Papaia-Remote-User` header is cleared
  by the proxy on every request (see `integration/infra/nginx/paperless.conf`) and
  again by the gate for every caller but the MCP server.

---

## Known limitations

- **No recorded review of a person's export.** The answer is marked as a draft for
  review, but the core packs it into the archive of the request without a review
  step, and no one's decision is recorded. The add-on hands out nothing of others'
  documents for that reason (references only, see
  [Requests of a person](#requests-of-a-person)). A recorded review needs the core.
- **Accounts without a sign-in link are not found.** Paperless also makes an account from
  the gate's header, for a person who uses Paperless only through the MCP server; that
  account has no sign-in link to her `sub`. `person export|erase` finds it only by the
  user name the core passes in `PAPAIA_PERSON_USERNAME`, and the core of release 1.12
  passes none: the receipt lists every category as done with nothing deleted, and the
  account stays. Look for such an account under *Users* in Paperless and delete it there.
  An account found by its user name is not found again by `erasure-replay` (the journal
  names the `sub` only): after a restore to a point before the erasure, delete it again.

- **Outbound traffic is not limited by the add-on.** `papaia-paperless-net` keeps its
  route out of the host until the core's exit can carry IMAP and SMTP with allow entries
  per installation; limit it with host firewall rules meanwhile (see
  [Outbound traffic](#outbound-traffic)).
- **The erasure journal has no local copy.** papaia-kit's journal writer keeps entries in
  a local copy while the backup target is not mounted; the add-on writes to the file the
  core binds and refuses `person-erase` without it (the core refuses an erasure without
  the target in any case).
- **Mutually exclusive with the `paperless-connect` add-on.** Both declare the catalog entry
  `paperless.documents` with the audience `mcp-paperless`, the same `paperless-mcp` service
  name and the knowledge-map source `paperless.docs`; the core refuses an installation with
  both. Run one or the other.
- **An existing Keycloak client `paperless` keeps its addresses.** The core creates the
  client from `integration/infra/keycloak/paperless.json` only when the realm lacks it and
  aligns nothing but the secret afterwards. An installation that imported the client
  before, or changes `PAPERLESS_PUBLIC_URL` later, sets the root URL and the redirect URI
  in Keycloak by hand (see step 2 above).
