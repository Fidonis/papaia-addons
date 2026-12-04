# Changelog

All notable changes to the `qdrant-connect` add-on are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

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
