# Changelog

All notable changes to the `qdrant-connect` add-on are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [2.1.1] - 2026-11-30

### Security
- qdrant-mcp-rbac 0.3.0 -> 0.3.1, a patch release of the same line on a fixed
  base image and dependency set; it removes every CRITICAL and HIGH finding with
  a fix of 0.3.0. Pinned by tag and digest; until 0.3.1 is published, the
  default is its signed release candidate from a local test registry, the same
  reference as in the add-on `qdrant`.

### Upgrade notes
- Nothing to do: configuration, environment and behaviour are unchanged.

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
