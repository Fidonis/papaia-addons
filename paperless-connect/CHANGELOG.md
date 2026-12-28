# Changelog

All notable changes to the `paperless-connect` add-on are documented in this
file. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

## [2.4.0] - 2026-12-29

### Changed
- README, "Chat access (operator opt-in)": the approval of the opt-in follows the
  installation's setting `approvals.four_eyes` (Fidonis/papaia#808). While it is off (the
  default) the opt-in takes effect at once, audited as `selbstfreigabe`; while it is on
  (always in the profile `kritis`) a second host account approves it.
  A core before 1.14.0 always asks for the second host account.
- The knowledge-map entry `paperless.docs` carries German synonyms, example questions and
  delimitations next to the English ones, so that questions asked in German find the
  source. The manifest key and its shape are unchanged.

## [2.3.0] - 2026-12-17

### Added
- The fields of every answer (`output_schema`) in the catalog entry
  `paperless.documents`.
- Operations `add_tags`, `remove_tags` and `list_custom_fields`; `search_documents` also
  filters by correspondent, document type, tags, time added and inbox.

### Changed
- `delete_document` refuses while the custom field `Retain until` of a document lies in
  the future, and `update_document` refuses to end that date earlier. Without such a field
  nothing changes.

### Security
- paperless-mcp-rbac 0.2.2 -> 0.3.1 (index `sha256:76fddfe7…`), which raises
  fastmcp, python-multipart, opentelemetry-api, joserfc and pydantic-settings to their
  first fixed versions. The add-on `paperless` pins the same reference.
- Known issue: 0.3.1, like 0.2.2, ships python-jose 3.5.0 with CVE-2026-85394 (CRITICAL),
  for which no fixed version exists (Fidonis/paperless-mcp-rbac#38).

### Upgrade notes
- Configuration and environment are unchanged.
- **Upgrade the core to 1.14.0 first.** Core 1.13.0 lists paperless-mcp-rbac 0.2.2 in its
  suite bill of materials and refuses another tag of a listed repository: `addon upgrade`
  stops before it changes anything, and 2.2.2 keeps running. With a checkout that already
  stands on the new release, go back with `git checkout v1.6.0` until the core is upgraded.

## [2.2.2] - 2026-12-12

### Security
- paperless-mcp-rbac 0.2.1 -> 0.2.2 (index `sha256:61895240…`), a security
  release whose image raises `libc6` and `libc-bin` to exactly
  2.41-12+deb13u6 (CVE-2026-136270, HIGH), the fixed glibc of Debian 13, and
  `login.defs` and `passwd` to 1:4.17.4-2+deb13u1 (CVE-2026-135901, LOW).
  The server, its dependencies and the configuration stay as in 0.2.1. The
  add-on `paperless` pins the same reference.
- Known issue: 0.2.2, like 0.2.1, ships python-jose 3.5.0 with
  CVE-2026-85394 (CRITICAL), for which Trivy names no fixed version.
  Replacing python-jose is tracked in Fidonis/paperless-mcp-rbac#38.

### Upgrade notes
- Configuration and environment are unchanged.
- Needs papaia 1.12.0: papaia 1.11.0 lists paperless-mcp-rbac 0.2.1 in its
  suite bill of materials and refuses another tag of a listed repository, so
  a host on papaia 1.11.0 stays on 2.2.1.

## [2.2.1] - 2026-12-04

### Security
- paperless-mcp-rbac 0.2.0 -> 0.2.1, a security release whose image raises
  `libssl3t64`, `openssl` and `openssl-provider-legacy` to exactly
  3.5.10-1~deb13u1 (CVE-2026-107494 and CVE-2026-124709, HIGH; DSA-6682-1),
  the fixed OpenSSL of Debian 13. The base image, the dependencies and the
  configuration stay as in 0.2.0. The add-on `paperless` pins the same
  reference.

### Upgrade notes
- Configuration and environment are unchanged.

## [2.2.0] - 2026-12-01

### Security
- paperless-mcp-rbac 0.1.1 -> 0.2.0, the release the add-on `paperless` runs,
  on a fixed base image and dependency set (Authlib, PyJWT, anyio, certifi,
  cryptography and others raised for known vulnerabilities). Without
  `PAPERLESS_GATE_SECRET_FILE`, which this add-on does not set, it sends no
  gate header and authenticates with the bearer token alone, as 0.1 did. It
  serves `describe_access` and `check_access`.

### Added
- `exposes:` entry `paperless.documents`: the same tool server, audience and
  operations as the `paperless` add-on, with data classes, `header_identity:
  false` and `storage: {personal_data: false}`. The core creates the
  resource-server client `mcp-paperless` from it.
- README, "Chat access (operator opt-in)": the operator's steps to let the chat
  use the archive through the core's chat relay. One host account runs
  `papaia-ctl addon chat allow paperless-connect`, a second host account
  approves it with the same command (the add-on writes and deletes), and
  `papaia-ctl start` applies it. The section names what the chat then reaches:
  the relay entry, a token for `mcp-paperless` only, every tool with its effect
  and data class, and the cap `professional_secret`. It also explains how
  `papaia-ctl addon chat revoke paperless-connect` withdraws it. The add-on
  never receives the shared chat token, and the identity header still reaches
  your Paperless only through your proxy.

### Changed
- **Breaking:** the add-on requires papaia 1.10.0 (`requires.addon_api: [12]`).
- **Breaking:** the add-on stays outside the suite (`trust: addon`). It ships no
  LibreChat entry, no `librechat` audience mapper and no Keycloak client, and no
  longer attaches `librechat` to its network. The chat reaches it only after
  the operator allows it with `papaia-ctl addon chat allow paperless-connect`.
- The knowledge source `paperless.docs` reaches the archive over the chat entry
  `mcp-paperless` (an `access` path with the key tools `search_documents` and
  `get_document`, which the core checks against `paperless.documents`). Until
  the operator's opt-in the knowledge map lists that path as not connected.

### Removed
- `integration/ai/librechat/librechat.yaml`,
  `integration/infra/keycloak/librechat-audience-mapper.json` and
  `integration/infra/keycloak/mcp-paperless.json`, and `integration:` in the
  manifest.

### Upgrade notes
- paperless-mcp-rbac 0.2.0 refuses input outside the input schemas of the
  catalog entry instead of correcting it, for example a `page_size` above 100
  (clamped before), an `ordering` that is no field name or a `created` that is
  no date. `get_notes`, `add_note` and `upload_document`, which failed on every
  call with 0.1, answer `{id, notes}` and `{task_id}`; `download_document`
  returns the file in base64 (hex before). The parameters of the tools are
  unchanged.
- After the upgrade the chat lists no Paperless tools until the operator runs
  `papaia-ctl addon chat allow paperless-connect` (README, "Chat access").
- With an external identity provider: remove the `mcp-paperless-audience`
  mapper from the `librechat` client, and the `Paperless` entry from a
  hand-maintained `librechat.yaml`, if you added them for an earlier version.

## [2.1.0] - 2026-11-28

### Added
- A knowledge source `paperless.docs` for the core's knowledge-map profile
  (add-on API 6, papaia 1.9.0 or newer). Older cores ignore it.
  It is the same source the `paperless` add-on declares, so the map no
  longer lists the `Paperless` MCP server as undeclared.
- `PAPERLESS_MCP_HOST` is documented in `.env.example`.

### Changed
- The README states that `paperless-connect` and `paperless` are mutually
  exclusive. Installed together, the knowledge-map render stops on the
  duplicate source id.

## [2.0.0] - 2026-10-24

### Added
- `components` in the manifest, naming the software the add-on bundles
  (paperless-mcp-rbac 0.1.1).

### Changed
- **Breaking:** the Docker bridge is scoped to the deployment,
  `${PAPAIA_PROJECT:-papaia}-paperless-connect-net`, so two papAIa deployments
  on one host no longer share it. The add-on declares `requires.addon_api: 2`.

### Fixed
- The image line in `.env.example` named an older image than Compose runs.

### Upgrade notes
- Needs papaia 1.3.0 or newer, the first core serving add-on API 2.
- A default single-stack host keeps the network name
  `papaia-paperless-connect-net`, so nothing has to be migrated there. Where
  `PAPAIA_PROJECT` is not `papaia`, the network is renamed; an attachment wired
  by hand has to use the new name (`papaia-ctl` writes it for you).

## [1.1.0] - 2026-09-04

### Fixed
- The MCP server's `SSL_CERT_FILE` is no longer hard-wired to the local CA,
  which broke OIDC token verification behind a publicly trusted Keycloak
  certificate. The path is set through `PAPERLESS_MCP_SSL_CERT_FILE`
  (default empty).

## [1.0.0] - 2026-08-18

### Added
- The MCP and Keycloak layer of `paperless`, pointed at an existing standalone
  Paperless-ngx instance instead of a bundled one.
