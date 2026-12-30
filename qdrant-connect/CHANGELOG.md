# Changelog

All notable changes to the `qdrant-connect` add-on are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

## [4.0.0] - 2026-12-29

### Changed
- **The model gateway is addressed as `model-gateway`** (contract generation 32,
  Fidonis/papaia#1009). The add-on attaches `model-gateway`, and an empty
  `QDRANT_MCP_EMBEDDING_API_URL` now means `PAPAIA_MODEL_GATEWAY_URL`
  plus `/v1` (`http://model-gateway:4000/v1`). The example `.env` leaves it empty.
- Requires papaia 1.16.0 or later (contract generation 32).
- The knowledge-map entry `qdrant.search` carries German synonyms, example questions and
  delimitations next to the English ones, so that questions asked in German find the
  source. The manifest key and its shape are unchanged.
- **BREAKING: qdrant-mcp-rbac 0.5.3 -> 0.8.0** in one step over 0.7.0 (0.6.0 was never
  released). Clients other than the chat only read until a pairing or a setting releases more,
  the chat reads up to the route class of its models, and some grants are skipped; see the
  upgrade notes and the
  [changelog of qdrant-mcp-rbac](https://github.com/Fidonis/qdrant-mcp-rbac/blob/v0.8.0/CHANGELOG.md).
- **The catalog entry and the configuration follow qdrant-mcp-rbac 0.8.0.** The
  entry `qdrant.collections` declares every tool of 0.8.0, the one the core's `rag` profile
  declares: searching all own collections, keyword search, reading, outlining and quoting a
  document, writing documents as text, personal documents, the export and erasure of a
  person's collection and `set_collection_class`. The three searches with new parameters have
  version 2.
- **The writing tools are declared for data up to the class `internal`**, as in the core's `rag`
  profile: `upsert_points`, declared up to `confidential` before, and the new
  `upsert_documents`.
- **New optional settings** for search, fenced results, the roles that count, the identity
  filter, data classes and personal documents, all `QDRANT_MCP_*` and commented out in
  `.env.example` with their defaults.
- **Returned text is fenced by default.** The text fields of every hit carry marker lines
  (`QDRANT_MCP_RBAC_FENCE_RESULTS=false` turns this off).
- **Hybrid search is on by default** for collections with the sparse vector `text-sparse`.
  Every other collection is searched as before.
- Data classes: a collection without `data_class` is `internal`, and a request without a route
  class reads up to `internal`.
- **The server applies the effects of a confirmed pairing.** A calling client may use only the
  effects released for it: the chat all of them, a client with a confirmed pairing with
  `mcp-qdrant` those of the pairing, any other client reads only. New optional variable
  `QDRANT_MCP_RBAC_CLIENT_EFFECTS`, by default `librechat=rwdm`.
- **New volume `qdrant-mcp-audit`** for the folder the image of 0.8.0 declares as a volume,
  so that no anonymous volume appears. It stays empty and is not part of a backup.

### Upgrade notes
- **Upgrade the core to 1.16.0 first.** An older core refuses this version before it
  changes anything (`missing generation 32`); the installed version keeps running there.
- An existing `.env` keeps its `QDRANT_MCP_EMBEDDING_API_URL`. Empty a value of
  `http://litellm:4000/v1` to follow the gateway: agentgateway answers there as well while
  LiteLLM is off, but the name leads to LiteLLM itself while both run. The key of the
  endpoint is unchanged; for a new installation with agentgateway, see "Model gateway key" in
  the README.
- No collection has to be migrated or re-indexed, and no variable is renamed or removed.
- **Check the grants before the upgrade.** An entry of the grant collection with a field other
  than `role`, `collection`, `access` and `doc_policy` is skipped from now on; 0.5.x ignored
  such fields. So is a grant for a role whose name starts with `group:` or `user:`, because
  these prefixes now name groups and persons. List the entries with the api-key
  (`QDRANT_MCP_QDRANT_JWT_SECRET`), adjusting the address and, where it was renamed, the
  collection:

  ```bash
  curl -s -H "api-key: $QDRANT_MCP_QDRANT_JWT_SECRET" -H 'Content-Type: application/json' \
    -d '{"limit": 1000, "with_payload": true}' \
    http://localhost:6333/collections/_rbac_acl/points/scroll
  ```

- **The chat names its route class.** `papaia-ctl` sets `X-Papaia-Route-Class` on the chat's
  entry of this add-on: the lowest route class among the models the chat offers, and `public`
  when the chat has an endpoint outside the model gateway or the gateway has no route. A
  collection above it is refused there. At `public` that includes every collection without
  `data_class`, so the chat no longer searches them: take the lower-class models and outside
  endpoints out of the chat, or set a collection that really is public to `public` with
  `set_collection_class`. An entry written by hand has to set the header itself.
- **Clients other than the chat.** From now on a client without a confirmed pairing, for
  example a script with its own audience mapper, reads only: name it in
  `QDRANT_MCP_RBAC_CLIENT_EFFECTS`, next to the chat, if it has to write or administer. A
  pairing releases no administration, so `grant_access`, `revoke_access`, `list_acl`,
  `refresh_acl`, `set_collection_class`, `export_personal_data` and `erase_personal_data` are
  refused to the workplace, also for a holder of `qdrant-admin`; they work in the chat.
- With an external identity provider, check that the tokens carry `azp` and that the chat's
  client id is the one in `QDRANT_MCP_RBAC_CLIENT_EFFECTS`.
- `grant_access` takes `access: "m"` only for the collection `*`. Stored grants of another
  collection with `m` keep working and are logged.
- Collection names with `/`, `?`, `#`, control characters or `%` followed by two hex digits,
  and the names `.` and `..`, are refused. The data tools refuse the grant and metadata
  collections for reads as well.
- A client that compares returned text byte for byte with the stored text has to turn the
  fence off.
- Embedding requests carry `x-papaia-data-class`. With a model gateway key other than the
  master key, the gateway refuses a collection above the class of the embedding route.
- The catalog entry changes, so modules that approved the server ask for a new approval.
- **Going back to 0.5.3:** grants of groups and persons and grants with the identity marker
  are skipped. Personal collections, data classes, client effects and fencing are unknown to
  it: global manage can read personal collections with the generic tools, and classified
  collections are served. Export or erase the personal collections first.

## [3.0.2] - 2026-12-17

### Security
- qdrant-mcp-rbac 0.5.2 -> 0.5.3 (index `sha256:c98a5188…`), a security
  release whose image raises `passwd` and `login.defs` to 1:4.17.5-0+deb13u1
  (CVE-2026-150246, HIGH). The server and the configuration stay as in 0.5.2.
  The add-on `qdrant` pins the same reference.

### Upgrade notes
- Configuration and environment are unchanged.
- Needs papaia 1.14.0: papaia 1.13.0 lists qdrant-mcp-rbac 0.5.2 in its suite
  bill of materials and refuses another tag of a listed repository, so a host
  on papaia 1.13.0 stays on 3.0.1.

## [3.0.1] - 2026-12-12

### Security
- qdrant-mcp-rbac 0.5.1 -> 0.5.2 (index `sha256:8d193b5e…`), a security
  release whose image raises `libc6` and `libc-bin` to exactly
  2.41-12+deb13u6 (CVE-2026-136270, HIGH), the fixed glibc of Debian 13, and
  `login.defs` and `passwd` to 1:4.17.4-2+deb13u1 (CVE-2026-135901, LOW).
  The server, its dependencies and the configuration stay as in 0.5.1. The
  add-on `qdrant` pins the same reference.

### Upgrade notes
- Configuration and environment are unchanged.
- Needs papaia 1.12.0: papaia 1.11.0 lists qdrant-mcp-rbac 0.5.1 in its suite
  bill of materials and refuses another tag of a listed repository, so a host
  on papaia 1.11.0 stays on 3.0.0.

## [3.0.0] - 2026-12-06

### Added
- **Catalog entry `qdrant.collections`.** The manifest declares the MCP server
  in `exposes:` as the catalog entry `qdrant.collections` (kind `mcp`, audience
  `mcp-qdrant`), the same entry as the add-on `qdrant`, with its operations
  from `list_collections` to `check_access`. papaia 1.11.0 generates from it
  the resource-server client `mcp-qdrant`, the audience mapper on the
  `librechat` client and the LibreChat entry `mcp-qdrant`.
- **papaia-work.** `attach` names the workplace's backend `papaia-work-bff`
  next to `librechat` and `litellm`, so `papaia-ctl` attaches it to the add-on
  network. papaia-work reaches the MCP server by token exchange once the
  reading pairing the suite offers it is confirmed (README).

### Changed
- **Breaking:** the add-on declares contract generation 21
  (`requires.addon_api: [21]`, `papaia_compat: ">=1.11.0"`) and needs papaia
  1.11.0 or newer.
- **Breaking:** the LibreChat entry is named `mcp-qdrant` instead of `Qdrant`.
- The knowledge declarations point at `mcp-qdrant` with the key tool
  `search_collection_by_text`.

### Removed
- The LibreChat fragment, the audience mapper and the export of the client
  `mcp-qdrant`; the core generates them. The role export for the manual admin
  step stays.

### Upgrade notes
- Needs papaia 1.11.0 or newer; suite 1.11.0 admits `qdrant-connect`
  `>=3.0.0,<4.0.0`.
- LibreChat lists the server as `mcp-qdrant` after the upgrade; a preset or
  tool selection that named the entry `Qdrant` has to choose `mcp-qdrant`.
- qdrant-mcp-rbac 0.5.1, the connection settings and the network are
  unchanged.

## [2.1.2] - 2026-12-04

### Security
- qdrant-mcp-rbac 0.5.0 -> 0.5.1, a security release whose image raises
  `libssl3t64`, `openssl` and `openssl-provider-legacy` to exactly
  3.5.10-1~deb13u1 (CVE-2026-107494 and CVE-2026-124709, HIGH; DSA-6682-1),
  the fixed OpenSSL of Debian 13, and pins its `python:3.12-slim` base by digest.
  The server, its dependencies and the configuration stay as in 0.5.0. The
  add-on `qdrant` pins the same reference.

### Upgrade notes
- Configuration and environment are unchanged.

## [2.1.1] - 2026-12-01

### Security
- qdrant-mcp-rbac 0.3.0 -> 0.5.0, the newest release, the same reference as
  in the add-on `qdrant`: a fixed base image (0.4.3) and dependencies (0.4.1:
  Authlib for CVE-2026-96760, certifi). The configuration is that of 0.3.0;
  0.5.0 also serves `describe_access` and `check_access`, which the core's
  catalog entry `qdrant.collections` declares, and checks every call against
  the declared input schemas.

### Upgrade notes
- Configuration and environment are unchanged.
- qdrant-mcp-rbac 0.4 rejects a bearer token without an `exp` or an `aud`
  claim (accepted by 0.3); tokens of the bundled Keycloak carry both; check
  the tokens of an external identity provider.
- It warns when `QDRANT_MCP_QDRANT_JWT_SECRET` is shorter than 32 bytes; it
  must equal the api-key of your Qdrant, so a longer value means a new key
  there too.
- qdrant-mcp-rbac 0.5 admits a person whose roles carry no grant with an
  empty access list (`list_collections` answers an empty list, every other
  tool `forbidden`) instead of refusing the request with HTTP 403
  `no_mapped_roles`.
- It checks every call against the declared input schemas: numbers and
  booleans sent as strings (for example `"limit": "10"`) and oversized input
  (a `query` above 8000 characters, more than 10000 points) are refused
  instead of converted or passed on, and refusals read
  `invalid_input: <field>: <rule>` (for example `invalid_input: limit:
  maximum`). The parameter names of the twelve tools are unchanged.

## [2.1.0] - 2026-11-28

### Added
- A knowledge source `qdrant.search` for the core's knowledge-map profile
  (add-on API 6, papaia 1.9.0 or newer). Older cores ignore it.
  It is the same source the `qdrant` add-on declares, so the map no
  longer lists the `Qdrant` MCP server as undeclared.
- `QDRANT_MCP_HOST` is documented in `.env.example`.

## [2.0.0] - 2026-10-24

### Added
- `components` in the manifest, naming the software the add-on bundles
  (qdrant-mcp-rbac 0.3.0).

### Changed
- **Breaking:** the Docker bridge is scoped to the deployment,
  `${PAPAIA_PROJECT:-papaia}-qdrant-connect-net`, so two papAIa deployments on
  one host no longer share it. The add-on declares `requires.addon_api: 2`.

### Upgrade notes
- Needs papaia 1.3.0 or newer, the first core serving add-on API 2.
- A default single-stack host keeps the network name
  `papaia-qdrant-connect-net`, so nothing has to be migrated there. Where
  `PAPAIA_PROJECT` is not `papaia`, the network is renamed; an attachment wired
  by hand has to use the new name (`papaia-ctl` writes it for you).

## [1.1.0] - 2026-09-04

### Fixed
- The MCP server's `SSL_CERT_FILE` is no longer hard-wired to the local CA,
  which broke OIDC token verification behind a publicly trusted Keycloak
  certificate. The path is set through `QDRANT_MCP_SSL_CERT_FILE`
  (default empty).

## [1.0.0] - 2026-08-18

### Added
- The MCP layer of `qdrant`, pointed at an existing standalone Qdrant instance
  instead of a bundled one.
