# Changelog

All notable changes to the `qdrant-ingest` add-on are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

## [3.0.0] - 2026-12-30

### Removed
- **BREAKING: the operator web interface.** qdrant-ingest dropped it in 1.0.0. With it go the
  Keycloak client `qdrant-ingest-ui`, the nginx-proxy-manager template, the attachment to
  `nginx-proxy-manager` and the settings `QI_UI_ENABLED`, `QI_UI_PATH`, `QI_UI_PUBLIC_URL`,
  `QI_UI_CLIENT_ID`, `QI_UI_CLIENT_SECRET`, `QI_UI_SESSION_SECRET` and `QI_UI_SESSION_TTL`.
  Jobs, connections and source credentials are files in the bundle's `catalog/` directory;
  runs are started over REST or from the chat.
- **BREAKING: the writable mount of `catalog/`.** The container only reads the catalog; the
  whole bundle directory is mounted read-only.

### Added
- `secrets.yaml` in `catalog/`: source credentials, encrypted with `QI_CONNECTIONS_SECRET`
  (`QI_SECRETS_FILE`). A new or changed one needs no restart.
- Optional settings: `QI_ARCHIVE_MAX_ENTRIES`, `QI_ARCHIVE_MAX_BYTES` and
  `QI_ARCHIVE_MAX_RATIO` (limits of ZIP archives), `QI_DOCLING_URL` and `QI_DOCLING_API_KEY`
  (a docling-serve of your own as second extractor) and `QI_OIDC_JWKS_URL`.
- The MCP tools `describe_access` and `check_access` report the caller's own rights.
- README: the whole handling without the web interface, from the first connection to pausing
  a job.

### Changed
- **BREAKING: qdrant-ingest 0.3.4 -> 1.5.0.** New for jobs, each opt-in: SharePoint, OneDrive
  and IMAP sources, ZIP archives, rights per document, hybrid search, review before indexing.
  Chunks carry their section and, for PDF files, their pages. The state database moves from
  schema 1 to 7 at the first start. See the
  [changelog of qdrant-ingest](https://github.com/Fidonis/qdrant-ingest/blob/v1.5.0/CHANGELOG.md).
- Embedding requests name the data class of their collection in `x-papaia-data-class`.
- **The model gateway is addressed as `model-gateway`** (contract generation 32,
  Fidonis/papaia#1009). The add-on attaches `model-gateway`, and an empty
  `QI_EMBEDDING_API_URL` now means `PAPAIA_MODEL_GATEWAY_URL`
  plus `/v1` (`http://model-gateway:4000/v1`). The example `.env` leaves it empty.
- Requires papaia 1.16.0 or later (contract generation 32).

### Upgrade notes
- **Back up the volume `qi-state` first.** The first start of 1.5.0 moves its database from
  schema 1 to 7, and there is no way back: 0.3.4 refuses the migrated database. `papaia-ctl
  backup --only=addon:qdrant-ingest` saves the volumes of this add-on. To return to 0.3.4,
  restore that backup together with the former add-on version.
- **Before the upgrade, delete every `QI_UI_…` line** from
  `<papaia-config>/addons/qdrant-ingest/.env`. The upgrade keeps lines it no longer knows, and
  one that still holds `CHANGE_ME` or `REPLACE_WITH_…` stops the add-on from starting.
- **Before the upgrade, remove a proxy host** in nginx-proxy-manager that points to
  `qdrant-ingest:8300`: the two no longer share a network, and `/ui` is gone.
- **Delete the Keycloak client `qdrant-ingest-ui` by hand** (admin console, realm of papaia,
  *Clients*). Nothing removes it, and its secret stays valid until then. Keep the client
  `mcp-qdrant-ingest` and the role `qdrant-ingest-operator`.
- **Jobs, connections and credentials are managed in files now**, in
  `<papaia-config>/addons/qdrant-ingest/catalog/`; the README describes each step:
  - Jobs in `jobs.yaml`. Files the web interface wrote are read as they are.
  - Connections in `connections.yaml`. The encrypted api keys in it stay valid while
    `QI_CONNECTIONS_SECRET` stays the same. A new key is encrypted with a command in the
    running container.
  - Source credentials stay in the add-on's `.env` as `QI_SECRET_…`, or move encrypted into
    `secrets.yaml`.
- **Nothing is embedded again by the upgrade itself.** Documents indexed before keep their
  chunks without section and pages; a run in the mode `full` adds them.
- A job whose `extra_payload` sets `acl_users` or `acl_groups` no longer loads: qdrant-ingest
  writes these fields itself. Use the settings of the same name under `target`.
- **Upgrade the core to 1.16.0 first.** An older core refuses this version before it
  changes anything (`missing generation 32`); the installed version keeps running there.
- An existing `.env` keeps its `QI_EMBEDDING_API_URL`. Empty a value of
  `http://litellm:4000/v1` to follow the gateway: agentgateway answers there as well while
  LiteLLM is off, but the name leads to LiteLLM itself while both run. The key of the
  endpoint is unchanged; for a new installation with agentgateway, see "Model gateway key" in
  the README.

## [2.1.4] - 2026-12-17

### Security
- qdrant-ingest 0.3.3 -> 0.3.4 (index `sha256:22d630c2…`), a security release of the 0.3 line
  whose image raises `passwd` and `login.defs` to 1:4.17.5-0+deb13u1 (CVE-2026-150246, HIGH).
  Its rclone moves from 1.76.0 to 1.76.1 and is built from source with a fixed
  `golang.org/x/net` (CVE-2026-97044, CVE-2026-97047, CVE-2026-97048, CVE-2026-97049 and
  CVE-2026-97053, HIGH). The configuration, the job catalog and the state database stay as
  in 0.3.3.
- Not tested with this rclone: Google Drive, which needs a real account. If a Google Drive
  source fails after the upgrade, set `QI_INGEST_IMAGE` to the reference of 0.3.3 and report
  it.

### Upgrade notes
- Configuration, environment and the state database are unchanged; nothing is
  migrated.
- Needs papaia 1.14.0: papaia 1.13.0 lists qdrant-ingest 0.3.3 in its suite
  bill of materials and refuses another tag of a listed repository, so a host
  on papaia 1.13.0 stays on 2.1.3.

## [2.1.3] - 2026-12-12

### Security
- qdrant-ingest 0.3.2 -> 0.3.3 (index `sha256:9b911992…`), a security release
  of the 0.3 line whose image raises `libc6` and `libc-bin` to exactly
  2.41-12+deb13u6 (CVE-2026-136270, HIGH), the fixed glibc of Debian 13, and
  `login.defs` and `passwd` to 1:4.17.4-2+deb13u1 (CVE-2026-135901, LOW).
  The configuration, the job catalog and the state database stay as in
  0.3.2.

### Upgrade notes
- Configuration, environment and the state database are unchanged; nothing is
  migrated.
- Needs papaia 1.12.0: papaia 1.11.0 lists qdrant-ingest 0.3.2 in its suite
  bill of materials and refuses another tag of a listed repository, so a host
  on papaia 1.11.0 stays on 2.1.2.

## [2.1.2] - 2026-12-04

### Security
- qdrant-ingest 0.3.1 -> 0.3.2, a security release of the 0.3 line whose image
  raises `libssl3t64`, `openssl` and `openssl-provider-legacy` to exactly
  3.5.10-1~deb13u1 (CVE-2026-107494 and CVE-2026-124709, HIGH; DSA-6682-1),
  the fixed OpenSSL of Debian 13, and pins its `python:3.12-slim` and
  `node:20-slim` bases by digest. The configuration, the job catalog and the
  state database stay as in 0.3.1.

### Upgrade notes
- Configuration, environment and the state database are unchanged; nothing is
  migrated.

## [2.1.1] - 2026-11-25

### Security
- Apache Tika 3.3.3.1 -> 3.4.0.0, the same reference as in the add-on
  `paperless`. Scanned on linux/amd64 and linux/arm64 (Trivy vulnerability
  database of 2026-11-25), 3.4.0.0 has no CRITICAL or HIGH finding; the four
  of 3.3.3.1 (cxf-core, jetty-http, jetty-security) are gone.

### Upgrade notes
- Configuration and environment are unchanged; Tika keeps no data, so nothing
  is migrated. Image user, port and start command are the same.
- tika-server 3.4 runs on Java 17 (in the image), caps `multipart/form-data`
  uploads at 50 MB, limits embedded documents to a depth of 20 and measures
  the zip-bomb ratio (1000) across the whole document. The ingester sends
  each file as the body of `PUT /rmeta/text`, not as a multipart form, so
  `QI_MAX_FILE_BYTES` keeps its meaning; archives nested deeper than 20
  levels are no longer extracted below that depth.

## [2.1.0] - 2026-11-24

### Security
- qdrant-ingest 0.3.0 -> 0.3.1, a security release of the 0.3 line, which
  keeps the operator web interface (the 1.x releases removed it): fixed
  dependencies (Authlib, PyJWT, certifi, dnspython, mcp, joserfc, urllib3),
  rclone 1.76.0 and a fixed base image. Pinned by tag and digest.
- Apache Tika 3.2.3.0 -> 3.3.3.1, the same reference as in the add-on
  `paperless`. 3.2.3.0 is the newest 3.2 release and has 15 CRITICAL and HIGH
  findings with a fix; 3.3.3.1 leaves 4 (cxf-core, jetty-http,
  jetty-security, fixed only in other Jetty and CXF lines; see
  `security/exceptions.yaml`).

### Upgrade notes
- Configuration and environment are unchanged; Tika keeps no data, so nothing
  is migrated.

## [2.0.0] - 2026-10-24

### Added
- `components` in the manifest, naming the software the add-on bundles
  (qdrant-ingest 0.3.0, Apache Tika 3.2.3.0).
- `QI_EXT_PORT`, the published host port, is asked for on install.

### Changed
- **Breaking:** the Docker bridge is scoped to the deployment,
  `${PAPAIA_PROJECT:-papaia}-qdrant-ingest-net`, so two papAIa deployments on
  one host no longer share it. The add-on declares `requires.addon_api: 2`.
- The control-plane port is published by default, like the other add-ons:
  `HOST_IP:QI_EXT_PORT:8300` (`QI_EXT_PORT` defaults to `8300`; the host falls
  back to loopback when `HOST_IP` is unset). REST, MCP and the web interface
  share the port, and `QI_UI_PUBLIC_URL` may name it directly instead of a
  proxy host.

### Fixed
- The image line in `.env.example` named an older image than Compose runs.

### Upgrade notes
- Needs papaia 1.3.0 or newer, the first core serving add-on API 2.
- A default single-stack host keeps the network name
  `papaia-qdrant-ingest-net`, so nothing has to be migrated there. Where
  `PAPAIA_PROJECT` is not `papaia`, the network is renamed.
- Existing installs need no `.env` change. Where `HOST_IP` is `0.0.0.0` the
  port is now reachable from the network, so keep `HOST_IP` on a trusted
  interface or restrict the port with a firewall.

## [1.1.0] - 2026-09-04

### Changed
- **Breaking:** the image is raised to `0.3.0`, which replaces the single
  hard-wired Qdrant instance and default embedding model with named
  connections (`connections.yaml`, API keys encrypted at rest) and a required
  `target.connection` per job.

### Upgrade notes
- The image no longer reads `QI_QDRANT_URL`, `QI_QDRANT_API_KEY` or
  `QI_EMBEDDING_MODEL`. Before restarting: set `QI_CONNECTIONS_SECRET` in the
  bundle `.env` (generated on a fresh install), create
  `catalog/connections.yaml` with a connection named, for example, `primary`
  (set its API key from the web interface), add `target.connection: primary`
  to every job in `jobs.yaml`, and move the embedding model into
  `defaults.embedding.model` if it was only in the environment.
- A catalog without `target.connection` fails to load, and the previous one
  keeps serving until it is fixed.

## [1.0.0] - 2026-08-18

### Added
- Scheduled, multi-source document ingestion into an existing Qdrant,
  including the operator web interface for managing ingest jobs.
