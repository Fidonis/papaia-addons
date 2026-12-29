# papaia-addon-qdrant-connect

Connects an existing standalone [Qdrant](https://qdrant.tech/) instance to
[papaia](https://github.com/Fidonis/papaia).

Adds an OIDC/RBAC-secured MCP server ([qdrant-mcp-rbac](https://github.com/Fidonis/qdrant-mcp-rbac))
for AI-assisted vector search via LibreChat and the matching Keycloak client registration —
without touching the existing Qdrant installation.

Use the full [`qdrant`](https://github.com/Fidonis/papaia-addon-qdrant) add-on if you want papaia
to manage the Qdrant vector database itself.

**Requires papaia ≥ 1.16.0** (`addon_api` 32). On an older core the add-on stays on its installed
version: the core refuses the upgrade before it changes anything.

---

## Services

| Service | Port | Description |
|---|---|---|
| `qdrant-mcp` | internal | OIDC/RBAC-secured MCP server for LibreChat and papaia-work |

All services run on the add-on's own isolated Docker bridge network,
`${PAPAIA_PROJECT:-papaia}-qdrant-connect-net` — `papaia-qdrant-connect-net` on a default
single-stack host, or `papaia-<env>-qdrant-connect-net` when several papAIa deployments
share a host. `papaia-ctl` resolves the same value when it generates the Seam-1 override.

## Components

The images this add-on runs. Each version is the default of its image variable; set the
variable in `<papaia-config>/addons/qdrant-connect/.env` to run another one.

<!-- components:start -->
| Component | Version | Role | Image variable |
|---|---|---|---|
| [qdrant-mcp-rbac](https://github.com/Fidonis/qdrant-mcp-rbac) | `0.8.0` | primary | `QDRANT_MCP_IMAGE` |
<!-- components:end -->

The add-on `qdrant` pins the same `qdrant-mcp-rbac` reference, so one scan and one upgrade
cover both.

The server rejects a bearer token without an `exp` or an `aud` claim (Keycloak sets both; check
an external identity provider) and warns when `QDRANT_MCP_QDRANT_JWT_SECRET` is shorter than
32 bytes. A person whose roles carry no grant is admitted with an empty access list, and input
outside the declared schemas (numbers sent as strings, oversized input) is refused with
`invalid_input: <field>: <rule>`. What to check before moving from 0.5.3 is listed in
[`CHANGELOG.md`](CHANGELOG.md).

---

## How access control works

`qdrant-mcp` never hands a Qdrant credential to the caller. For every request it

1. validates the Keycloak Bearer token (signature, expiry, issuer, audience),
2. resolves the caller's roles, groups and subject against the ACL collection stored *inside*
   Qdrant (`_rbac_acl`), and
3. derives a short-lived Qdrant JWT scoped to exactly the collections — and, where a grant
   carries a `doc_policy`, the individual documents — those grants allow.

Grants are data, not configuration: an operator holding the break-glass role manages them at
runtime through the `grant_access` / `revoke_access` / `list_acl` MCP tools.

A grant names a role, a group (`group:/finance`, compared with the `groups` claim, which the
identity provider has to put into the token) or one person (`user:<sub>`). Realm roles and
client roles of the token count; `QDRANT_MCP_OIDC_ROLE_SOURCE=realm` leaves client roles out,
so that a client role of another application cannot match a grant made for a realm role of the
same name.

On the collections named in `QDRANT_MCP_RBAC_IDENTITY_COLLECTIONS` (none by default) a caller
without global manage reads only the points that name them in `acl_users` or one of their
groups in `acl_groups`, and cannot write them. Run `grant_access` again for grants that existed
before a collection was named there, so that they carry the marker of the filter.

---

## Prerequisites

Your existing Qdrant instance must accept JWTs and use the same signing secret as its API key:

```yaml
# qdrant config.yaml
service:
  api_key: <same value as QDRANT_MCP_QDRANT_JWT_SECRET>
  jwt_rbac: true
```

The equivalent as environment variables:

```
QDRANT__SERVICE__API_KEY=<same value as QDRANT_MCP_QDRANT_JWT_SECRET>
QDRANT__SERVICE__JWT_RBAC=true
```

> **Exposure warning.** `QDRANT_MCP_QDRANT_JWT_SECRET` is the master api-key of your Qdrant
> instance — anyone holding it has unrestricted access, bypassing the RBAC layer entirely. Keep
> the instance off the public internet, or restrict it to the MCP server's source address. The
> per-user enforcement this add-on provides only holds for traffic that actually goes through
> `qdrant-mcp`.

Hybrid search needs Qdrant 1.15.2 or later, phrase search 1.15 or later. The server changes the
instance in the places its tools name: grants, collection metadata, the indexes it needs
(among them the full-text index of a keyword search) and personal collections. An ingest that
stores its text in another payload field than `text`, for example `page_content`, needs
`QDRANT_MCP_SEARCH_TEXT_FIELD`.

Text search (`search_collection_by_text`) additionally requires an OpenAI-compatible embeddings
endpoint and a populated `_collection_meta` collection — see
[Ingesting documents](#ingesting-documents).

---

## TLS trust for the MCP server

`qdrant-mcp` runs on an isolated network with no route to the papaia core's
internal `keycloak:8443`, so it always reaches Keycloak over the public
`OIDC_ISSUER` URL for OIDC discovery and JWKS. Its HTTP client **replaces** its
trust store with `QDRANT_MCP_SSL_CERT_FILE` when that variable is set — it does
not add to the system trust store. The same file governs the connections to
`QDRANT_MCP_QDRANT_URL` and the embeddings endpoint.

| `QDRANT_MCP_SSL_CERT_FILE` | When |
|---|---|
| *empty* (default) | The Keycloak issuer URL and `QDRANT_MCP_QDRANT_URL` use publicly-trusted (e.g. Let's Encrypt) certificates. The normal case for a connect add-on, including a bundled papaia Keycloak published through a reverse proxy. |
| `/certs/local-ca.crt` | Local-dev core only: Keycloak is served at `host.docker.internal` with the bundled self-signed CA. |

With `AUTH_PROVIDER=external_oidc`, `papaia-ctl` additionally forces this
variable empty via a generated override.

> If the MCP server logs `Unexpected error during OIDC validation` with an
> `ssl.SSLCertVerificationError` and clients see `auth_internal_error`, this
> variable is pointed at a CA that does not sign the Keycloak certificate.

---

## Search and reading

| Tools | What they do |
|---|---|
| `search_collection_by_text`, `search_my_collections` | a text query against one collection, or against every collection the person may read |
| `search_collection_by_keyword` | the words of the query as they stand in the payload field `text` |
| `read_document`, `outline_document` | the pieces of one document in order, and its headings |
| `check_quotes` | whether quotations stand in a document word for word |
| `upsert_documents` | writes documents as text, embedded by the server (needs `rw`) |

- **Hybrid search** is on by default and applies to collections that carry the sparse vector
  `text-sparse` next to the dense one. Every other collection is searched by its dense vector as
  before; nothing has to be re-indexed. `mode` (`hybrid` or `dense`) chooses per call for one
  collection, and `max_per_document` limits the hits of one document.
- **Reranking** is off. Set `QDRANT_MCP_RERANK_MODEL` to a reranking model that the embeddings
  endpoint serves under `/rerank`; the text of the candidates is sent there, with the same key.
- **Keyword search** matches every word of the query where the collection has a full-text index
  on `text` (`QDRANT_MCP_SEARCH_TEXT_FIELD`), and the exact substring where it has none. The
  first keyword search of a caller with global manage creates the index. `phrase: true` finds
  the words side by side; it needs an index made for phrases (Qdrant 1.15 or later). An existing
  index is left as it is: drop it, and the next phrase search of a caller with global manage
  creates it again.
- **Documents** are found by the payload fields `source` and `chunk_index`. Headings come from
  `section` and page numbers from `page_start` and `page_end`; where an ingest does not write
  them, an outline is a single entry and hits carry no pages.
- **Returned text is fenced.** The text fields of every hit (`QDRANT_MCP_RBAC_FENCE_FIELDS`)
  are wrapped in a marker that changes with each request, named in the answer as `fence`, and
  chat template control tokens are removed from returned strings. A client that compares stored
  text byte for byte needs `QDRANT_MCP_RBAC_FENCE_RESULTS=false`.

---

## Data classes

Every collection has a data class, from least to most sensitive: `public`, `internal`,
`partner_contact`, `personal`, `employee`, `confidential`, `special`, `professional_secret`.
It is the field `data_class` of the collection's entry in `_collection_meta`. Without the field
a collection is `internal`; `set_collection_class` (global manage) sets it. Whatever else
writes that entry has to keep the field.

A request carries a route class, the class of the model its answer goes to, in the header
`X-Papaia-Route-Class`. Without the header `QDRANT_MCP_RBAC_DEFAULT_ROUTE_CLASS` applies
(`internal`). A collection above the class of a request is refused with `class_exceeded`, for
global manage too. Raising the default applies to every client that sends no header: do it only
when every model behind those clients may read that class.

For the chat, `papaia-ctl` sets the header on this add-on's entry: the lowest route class among
the models the chat offers, computed as for the search server of the core's `rag` profile. It is
`public` as well when the chat has an endpoint that does not lead to the model gateway, or the
gateway has no route. One model of a lower class lowers it for the whole chat, so a chat that
offers a hosted model at `public` reads `public` collections only. An entry written by hand has
to set the header itself (see
[Add the MCP server to LibreChat](#4-add-the-mcp-server-to-librechat-seam-3)).

Embedding requests name the class of the collection in `x-papaia-data-class`. With a model
gateway key other than the master key, the gateway of papaia refuses to embed for a collection
above the class of the embedding route.

---

## Client effects

The server applies the effects of a confirmed pairing itself: the client a token was issued to
(claim `azp`) may use only the effects released for it, whatever the person holds.

| Calling client | Effects at the server |
|---|---|
| the chat (`librechat`) | all, administration included |
| a client with a confirmed pairing with `mcp-qdrant` | those of the pairing: `r` reads, `w` writes, `d` deletes |
| any other client, and a token without `azp` | reads only |

- **A pairing never releases administration:** `grant_access`, `revoke_access`, `list_acl`,
  `refresh_acl`, `set_collection_class`, `export_personal_data` and `erase_personal_data`. A
  person holding `qdrant-admin` uses them in the chat, or through a client named in
  `QDRANT_MCP_RBAC_CLIENT_EFFECTS`.
- `QDRANT_MCP_RBAC_CLIENT_EFFECTS` names clients with their effects, as `client=letters`,
  comma-separated (`r`, `w`, `d`, and `m` for administration). The default is `librechat=rwdm`
  and a value replaces it, so keep the chat in it. A client named there is not governed by its
  pairing. With an external identity provider whose chat client has another id, name that id.
- papaia-ctl writes the pairings to `security/addon-azp/mcp-qdrant/` in the configuration
  directory. The server reads the list on each call, so a changed pairing needs no restart.
  While the list is empty, missing or invalid, no pairing releases anything: those clients read
  only.
- The server looks up its own audience in the list. With another `QDRANT_MCP_OIDC_AUDIENCE` no
  pairing matches.
- A refused call answers `forbidden: the calling client '<client>' is not released for effect`,
  followed by the effect and the operation.

---

## Personal documents

Every person can keep documents that only they read, in a collection of their own that no grant
opens. `QDRANT_MCP_PERSONAL_EMBEDDING_MODEL` names the embedding model such a collection is
created with; while it is empty, none is created. The tools are `add_personal_document`,
`list_personal_documents`, `search_personal_documents`, `export_personal_documents` and
`delete_personal_document`. A document is given as text: this add-on sets up no extraction of
files.

A personal collection has the class `personal`. To set it up:

1. Give the embedding model the class `personal` or higher, only if it may receive such data.
2. With agentgateway, name the model in the add-on's entry in `keys.yaml` and set the entry's
   `class` to `personal` or higher ([Model gateway key](#model-gateway-key)). With a lower
   class of either, adding and searching documents fails with `class_exceeded`.
3. Set `QDRANT_MCP_PERSONAL_EMBEDDING_MODEL` in `<papaia-config>/addons/qdrant-connect/.env` to the
   name of the model. Do not use the alias `papaia-embed`: a collection keeps the name it was
   created with, and the alias can lead to another model later.
4. Run `papaia-ctl start`, then `papaia-ctl addon start qdrant-connect`.

`export_personal_data` and `erase_personal_data` (global manage) export and erase the
collection of one person, by `sub`. `papaia-ctl person export|erase` does not reach the
collections of this add-on.

These collections have the class `personal`, so listing, searching and exporting them, also
with `export_personal_data`, needs a route class of at least `personal` (see
[Data classes](#data-classes)). A request of a lower class, such as the default `internal`, can
still add and delete personal documents. The chat has that class only when every model it
offers may read `personal` data.

---

## Model gateway key

`QDRANT_MCP_EMBEDDING_API_KEY` is the key the add-on embeds with. With the model gateway of papaia,
`PAPAIA_MODEL_GATEWAY` in `<papaia-config>/.env` decides which one it is:

| `PAPAIA_MODEL_GATEWAY` | Key |
|---|---|
| `agentgateway`, the default of a new installation since papaia 1.16.0, without LiteLLM | a key of your own, made in the steps below |
| `litellm` or empty | `LITELLM_MASTER_KEY` from `<papaia-config>/ai/litellm/.env`; LiteLLM does not know the keys of the steps below |

1. Add an entry to the list `keys` in
   `<papaia-config>/overlay/ai/model-gateway/keys.yaml`; create the file if it is missing.
   Keep the entries it has: removing one revokes its key.

   ```yaml
   keys:
     - name: qdrant-connect
       models: [nomic-embed-text]  # every model the add-on uses
       class: internal             # the highest data class to embed
   ```

2. Run `papaia-ctl start`. It writes the key to
   `<papaia-config>/ai/agentgateway/secrets/operator/qdrant-connect`.
3. Enter the content of that file as `QDRANT_MCP_EMBEDDING_API_KEY` in
   `<papaia-config>/addons/qdrant-connect/.env` and run `papaia-ctl addon start qdrant-connect`.

`models` names every embedding model your collections record in `_collection_meta`, the
model of `QDRANT_MCP_PERSONAL_EMBEDDING_MODEL` and that of `QDRANT_MCP_RERANK_MODEL`, where
set. The key reaches no other model.

**Class.** Each request names the [data class](#data-classes) of its collection.
The gateway refuses a request with `403 class_exceeded` when that class is above the `class` of
the key, and also when it is above the class of the model, which is `internal` unless you raised
it. For data of a higher class raise both, the model's only if it may receive such data, and run
`papaia-ctl start`. The class of a model is part of its entry in
`<papaia-config>/overlay/ai/model-gateway/models.yaml`, here for a model of the bundled LocalAI:

```yaml
models:
  - name: nomic-embed-text
    url: http://localai:8080/v1
    key: LOCALAI_API_KEY
    type: embedding
    class: personal
```

A model declared in `overlay/ai/litellm/config.yaml` takes it from
`model_info.papaia_max_class` there. `docs/model-gateway.md` of papaia describes these files.

agentgateway also accepts `LITELLM_MASTER_KEY` while the `.env` of an active add-on holds it, for
embeddings and reranking only. That is a transition for existing installations: such requests are
not checked against a data class, and `papaia-ctl doctor` names the add-on.

---

## Installation via papaia-ctl

```bash
# 1. Clone this addon into your workspace
git clone https://github.com/Fidonis/papaia-addon-qdrant-connect addons/qdrant-connect

# 2. Install — seeds .env in the config bundle, registers in deployment.yaml, renders config
papaia-ctl addon install qdrant-connect --path=addons/qdrant-connect

# 3. Follow the Keycloak checklist printed by install (see below)

# 4. Edit CHANGE_ME values in <papaia-config>/addons/qdrant-connect/.env
#    (QDRANT_MCP_EMBEDDING_API_KEY: see Model gateway key, above)

# 5. Start the addon
papaia-ctl addon start qdrant-connect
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
| `PAPAIA_CONFIG_DIR` | Path to the directory created by `papaia-ctl setup` |
| `QDRANT_MCP_QDRANT_URL` | URL of the existing Qdrant instance as reachable from the MCP container — `http://host.docker.internal:6333` when it runs on the same host |
| `QDRANT_MCP_QDRANT_JWT_SECRET` | The existing instance's `service.api_key` |
| `QDRANT_MCP_EMBEDDING_API_KEY` | The key for the embeddings endpoint, see [Model gateway key](#model-gateway-key) |
| `QDRANT_MCP_SSL_CERT_FILE` | Leave empty unless the Keycloak / Qdrant certificates are signed by a private CA — see [TLS trust for the MCP server](#tls-trust-for-the-mcp-server) |

`mcp-qdrant` needs no client secret: it is a Bearer-token resource server that verifies incoming
tokens against Keycloak's public JWKS endpoint and never authenticates itself to Keycloak.

### 2. Register Keycloak objects

In the Keycloak admin UI, in the `papaia` realm:

**Client `mcp-qdrant`** (bearer-only resource server, no flows):
- Client ID: `mcp-qdrant`
- Client authentication on, no redirect URIs
- Standard flow, implicit flow, direct access grants and service accounts off
- Full scope allowed off

With the bundled Keycloak, `papaia-ctl` creates this client itself from the
manifest's `exposes:` entry (realm sync on every start); create it by hand only
with an external identity provider.

**Audience mapper on the `librechat` client:**
Add a protocol mapper of type *Audience* to the existing `librechat` client:
- Name: `mcp-qdrant-audience`
- Included Client Audience: `mcp-qdrant`
- Add to ID token: no; add to access token: yes; add to token introspection: yes

With the bundled Keycloak, `papaia-ctl` adds this mapper itself; with an external
identity provider, `papaia-ctl addon install` names the audience to map by hand.
`qdrant-mcp` rejects every token whose audience does not match
`QDRANT_MCP_OIDC_AUDIENCE`, so without the mapper every call from the chat fails
with `401 invalid_token`. Verify it with **Clients → librechat → Client scopes →
Evaluate**: the access token must list `mcp-qdrant` in `aud`.

**Realm role `qdrant-admin` — mandatory, manual:**
Realm roles are outside the add-on integration contract, so neither `papaia-ctl` nor the papaia
manager creates them.

- **Realm roles → Create role** → name `qdrant-admin`
  (see `integration/infra/keycloak/qdrant-admin-role.json`)
- Assign it to the operator who will bootstrap the ACL — **Users → *user* → Role mapping**.

The role name must match `QDRANT_MCP_RBAC_ADMIN_ROLE`. It reaches the MCP server through
`realm_access.roles`, which the `librechat` client already emits.

### 3. Wire the network (Seam 1)

`papaia-ctl` writes this override for you (`papaia-ctl addon install qdrant-connect`),
resolving the network name from `PAPAIA_PROJECT` in the core `.env`. To wire it by hand,
attach `librechat`, the model gateway and `papaia-work-bff` to the same network the add-on creates:

```yaml
# papaia-config/overrides/docker-compose.qdrant-connect.override.yml
services:
  librechat:
    networks: [qdrant-connect]
  agentgateway:  # or litellm, see below
    networks:
      qdrant-connect:
        aliases: [model-gateway]
  papaia-work-bff:
    networks: [qdrant-connect]
networks:
  qdrant-connect:
    name: ${PAPAIA_PROJECT:-papaia}-qdrant-connect-net
    external: true
```

The service of the model gateway is `agentgateway` where `PAPAIA_MODEL_GATEWAY` in
`<papaia-config>/.env` says so, and `litellm` where it says `litellm` or is empty. Name
that one: `model-gateway` is its alias on the network, not a service Compose knows. Where
both run, only the one the setting names gets the alias.

The model gateway is attached so the MCP server can reach the embeddings endpoint at
`http://model-gateway:4000`. Drop it if
`QDRANT_MCP_EMBEDDING_API_URL` points somewhere else. `papaia-work-bff` is the backend of
the workplace (papaia-work); it calls the MCP server with a token for the audience
`mcp-qdrant` (see [Catalog entry](#catalog-entry-exposes)).

Start the addon network first (creates the Docker network):

```bash
docker compose -f addons/qdrant-connect/docker-compose.yml up -d
```

Then restart the core stack to pick up the override:

```bash
docker compose -f papaia/src/docker-compose.yml \
  -f papaia-config/overrides/agentgateway.compose.yml \
  -f papaia-config/overrides/docker-compose.qdrant-connect.override.yml \
  up -d
```

`agentgateway.compose.yml` holds the keys and the names of agentgateway; leave the line out
with LiteLLM. Compose applies only the files named here, so add every other override of
`papaia-config/overrides/` your installation uses, or run `papaia-ctl start` instead, which
loads them all, this one included.

### 4. Add the MCP server to LibreChat (Seam 3)

`papaia-ctl` renders this entry from the manifest's `exposes:` entry; the add-on
ships no LibreChat fragment. Without `papaia-ctl`, add the following to your
effective `librechat.yaml` (or to `papaia-config/overlay/ai/librechat/librechat.yaml`):

```yaml
mcpServers:
  mcp-qdrant:
    title: 'Vector collections'
    description: 'Search, read and maintain collections and points of a Qdrant instance with the rights of the person from the grant list of the server.'
    type: streamable-http
    url: http://qdrant-mcp:8000/mcp
    headers:
      Authorization: "Bearer {{LIBRECHAT_OPENID_ACCESS_TOKEN}}"
      # Set the lowest route class among the models the chat offers, "public" when
      # in doubt (see "Data classes").
      X-Papaia-Route-Class: "public"
    startup: false
```

Also add `qdrant-mcp:8000` to `mcpSettings.allowedDomains`:

```yaml
mcpSettings:
  allowedDomains:
    - "http://qdrant-mcp:8000"
    # ... keep any existing entries
```

---

## Catalog entry (`exposes:`)

The manifest describes the MCP server once, in `exposes:` (contract generation 7,
schema `exposes.v1` of papaia-kit). The core renders the platform catalog from it,
and every module that talks to the vector store reads the catalog instead of
keeping its own description of the server.

| Field | Value |
|---|---|
| `id` | `qdrant.collections` |
| Address | `qdrant-mcp:8000/mcp` (internal) |
| Audience | `mcp-qdrant` |
| Identity | the person |
| Operations | every tool of `qdrant-mcp-rbac` 0.8.0, with effect (`read`, `write`, `delete`, `check`), input schema and highest data class |
| Standard operations | `describe_access`, `check_access` |

The entry is the one the core's `rag` profile declares for the same server, with the
same id, audience and operations; the [`qdrant`](https://github.com/Fidonis/papaia-addon-qdrant) add-on declares it as well. The core refuses this
add-on next to that profile or next to `qdrant`, so an installation has one of
them.

The core generates from this entry what the add-on used to ship: the
resource-server client `mcp-qdrant`, the audience mapper `mcp-qdrant-audience` on
the `librechat` client and the LibreChat entry `mcp-qdrant`. Only the role export
`qdrant-admin-role.json` stays under `integration/`, for the manual step above.

A module that calls the server with a token of its own, such as papaia-work,
exchanges the person's token for one that carries the single audience
`mcp-qdrant`. The realm sync allows that exchange only for a confirmed pairing.

The suite offers papaia-work the reading pairing (effect `r`) at setup, for the
operator to confirm. Without the suite's offer, or to confirm it later:

```bash
papaia-ctl pairing approve --client papaia-work --audience mcp-qdrant --effects r
```

The suite never offers the writing and deleting tools. They need the effects `w`
and `d`, approved with the same command (`--effects rwd`). While
`approvals.four_eyes` is on (always in the profile `kritis`) such a pairing waits until a
second host account confirms it; while it is off (the default) the requester confirms it,
audited as `selbstfreigabe`. Approving alone needs papaia 1.14.0 or later; an older core
always asks for the second host account.

The server holds a paired client to these effects, see [Client effects](#client-effects).

---

## Bootstrapping access

The ACL collection starts empty, so a plain user sees nothing. As the user holding the
`qdrant-admin` realm role, provision the first grants from LibreChat:

```jsonc
{ "tool": "grant_access", "args": { "role": "finance", "collection": "finance", "access": "r" } }
```

`role` is a role name, `group:<path>` or `user:<sub>`. `access` is `r` (read), `rw`
(read/write) or `m` (global manage, granted for the collection `*` only). A grant may carry
a `doc_policy` restricting which individual documents inside the collection the holder can see;
see the [qdrant-mcp-rbac README](https://github.com/Fidonis/qdrant-mcp-rbac#document-level-access-control-doc_policy)
for the schema. `list_acl` shows the current state, `revoke_access` removes a grant.

---

## Ingesting documents

This add-on ships no ingestion pipeline — it reads whatever is already in your Qdrant instance.
For `search_collection_by_text` to work, each searchable collection needs an entry in
`_collection_meta` recording the embedding model its vectors were produced with; the ingest job
writes it. The reference implementation is `demo/bootstrap/vectorize.py` in the
[qdrant-mcp-rbac repository](https://github.com/Fidonis/qdrant-mcp-rbac).

Collections without such an entry remain usable through `search_collection` (vector in,
results out), `search_collection_by_keyword`, `scroll_collection`, `list_documents` and
`read_document`.

---

## Stopping and removing

```bash
# Stop containers (leave config bundle intact)
papaia-ctl addon stop qdrant-connect

# Stop and remove containers
papaia-ctl addon stop qdrant-connect --clean-up

# Remove integration only (config bundle kept, containers untouched)
papaia-ctl addon remove qdrant-connect

# Uninstall (deployment entry + containers + networks; the settings are kept)
papaia-ctl addon uninstall qdrant-connect
```

Or manually:

```bash
docker compose -f addons/qdrant-connect/docker-compose.yml down
# Remove the compose override and re-render papaia config
```

Your Qdrant data is untouched by any of these — this add-on does not own the instance. Its one
volume, `qdrant-mcp-audit`, is the folder of the server's audit outbox: it is empty, not part
of a backup, and removed only by `papaia-ctl addon uninstall qdrant-connect --clean-up` or
`docker compose ... down -v`.

---

## Security notes

- **Network isolation:** `qdrant-mcp` runs on the add-on's own bridge
  (`papaia-qdrant-connect-net`, or `papaia-<env>-qdrant-connect-net` — one per deployment on
  a shared host), isolated from the papaia core network. Only `librechat`, the model gateway and
  `papaia-work-bff` are attached to it via the generated compose override.
- **OIDC at the data boundary:** every incoming Bearer token is validated against Keycloak
  before any Qdrant request is made.
- **Least privilege per request:** the derived Qdrant JWT is scoped to the caller's grants and
  expires after `QDRANT_MCP_QDRANT_JWT_TTL` seconds. The master api-key never leaves the MCP
  container.
- **Break-glass role:** anyone holding `qdrant-admin` has global manage access to the whole
  instance. Assign it deliberately and to as few accounts as possible.

---

## Known limitations

- **Mutually exclusive with the `qdrant` add-on.** Both register the same Keycloak client
  (`mcp-qdrant`), the same catalog entry (`qdrant.collections`) and the same `qdrant-mcp` service name. Run one
  or the other, not both.
- **External identity provider:** the client `mcp-qdrant` and the audience mapper are created
  only in the bundled Keycloak; see step 2 above.
- **Realm roles** are outside the integration contract — `qdrant-admin` is always a manual step.
- **No audit rows.** The server's audit outbox is not set up, so it writes no `papaia.audit/1`
  rows.
- **No file extraction:** personal documents are taken as text only.
