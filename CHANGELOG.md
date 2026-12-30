# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Release notes are generated automatically by [release-drafter](https://github.com/release-drafter/release-drafter)
based on merged pull requests; this file mirrors the published releases.

## [Unreleased]

## [1.8.0] - 2026-12-30

The add-ons follow papaia 1.16.0: they address the model gateway by its neutral
name, the vector search runs qdrant-mcp-rbac 0.8.0, and `qdrant-ingest` moves to
qdrant-ingest 1.5.0 without a web interface. The changed add-ons need papaia
1.16.0; a host on papaia 1.15.0 keeps papaia-addons 1.7.0. Add-on versions:
`espocrm` 0.2.0, `mediawiki` 1.3.0, `paperless` 3.3.0, `paperless-connect` 2.4.0,
`qdrant` 4.0.0, `qdrant-connect` 4.0.0, `qdrant-ingest` 3.0.0; `n8n` 1.0.0 is
unchanged.

### Removed
- **BREAKING, `qdrant-ingest` 3.0.0: the operator web interface**, with its Keycloak
  client, its proxy template and its settings. Jobs, connections and source
  credentials are files; runs are started over REST or from the chat.

### Added
- **`qdrant` 4.0.0 and `qdrant-connect` 4.0.0:** the tools of qdrant-mcp-rbac 0.8.0,
  among them searching all own collections, keyword and hybrid search, reading,
  outlining and quoting a document, and personal documents.
- **`qdrant-ingest` 3.0.0:** SharePoint, OneDrive and IMAP sources, ZIP archives,
  rights per document, hybrid search and encrypted source credentials.
- **`mediawiki` 1.3.0:** the workplace template *Record knowledge*, which fills the
  wiki through interviews.

### Changed
- **BREAKING, `qdrant` 4.0.0 and `qdrant-connect` 4.0.0:** qdrant-mcp-rbac
  0.5.3 -> 0.8.0. A client other than the chat only reads until a pairing or a
  setting releases more, and a collection above the class of the models behind a
  request is refused.
- **BREAKING, `qdrant-ingest` 3.0.0:** qdrant-ingest 0.3.4 -> 1.5.0. Its state
  database moves from schema 1 to 7 and has no way back.
- `paperless`, `qdrant`, `qdrant-connect` and `qdrant-ingest` address the model
  gateway as `model-gateway` (contract generation 32, #215).
- `paperless`, `paperless-connect`, `qdrant` and `qdrant-connect` follow the
  installation's setting `approvals.four_eyes` in every approval.
- The knowledge-map entries carry German synonyms and example questions.
- `paperless` 3.3.0 runs Paperless-ngx 3.6.3, `mediawiki` 1.3.0 the MediaWiki MCP
  Server 0.27.0.
- The module catalogue lists papaia Studio 0.3.0 for the first time and pins papaia
  Flow 0.3.0 and papaia Assist 0.2.0. The three need papaia 1.16.0; papaia Data
  stays at 0.1.0.
- The CI tool set runs papaia-kit 0.6.0.

### Fixed
- `mediawiki` 1.3.0: signing in works with an identity provider whose name ends
  in `.localhost` (#197).
- `paperless` 3.3.0 names the rebuilt PostgreSQL and Valkey `18.7` and
  `9.2.2-alpine3.25`, so that the bill of materials of papaia 1.16.0 can also list
  the images of `paperless` 3.2.0 and accept a host that still runs it.

### Security
- `mediawiki` 1.3.0 moves the wiki from MediaWiki 1.43.13 to 1.43.15, which includes
  the security release 1.43.14.
- The event relays of `espocrm` (0.1.2) and `paperless` (0.2.2) carry the fixed
  BusyBox (CVE-2026-124747), and PostgreSQL and Valkey of `paperless` run on
  rebuilt images.
- The scan exceptions of the third-party images are rebuilt from new scans and
  expire on 2027-01-10.
- Twelve scan exceptions cover CVE-2026-101679, CVE-2026-101775 and CVE-2026-101796
  in the MariaDB client packages of the Paperless-ngx image, which has no rebuild
  yet. The add-on runs Paperless-ngx on PostgreSQL and does not use these packages.

### Upgrade notes
- **Upgrade the core to papaia 1.16.0 before these add-ons.**
- **`paperless` 3.1.0 or older moves to 3.2.0 (papaia-addons 1.7.0) before the
  upgrade of the core**, which refuses its PostgreSQL image otherwise.
- **`qdrant-ingest`: back up the volume `qi-state` and delete the `QI_UI_…` lines
  from the add-on's `.env` before the upgrade**, and delete the Keycloak client
  `qdrant-ingest-ui` by hand afterwards.
- **`qdrant` and `qdrant-connect`: check the stored grants before the upgrade** and
  name every client that has to write in `QDRANT_MCP_RBAC_CLIENT_EFFECTS`.
- `mediawiki`: signing in with a local password takes about 0.1 seconds more computing
  time, because MediaWiki 1.43.15 raises the cost of its password hashing.
- Every step is in the `CHANGELOG.md` of the add-on.

## [1.7.0] - 2026-12-17

The CRM joins the catalog: the new add-on `espocrm` runs EspoCRM with the
rights of the calling person. `paperless` gets module roles, a tile, its
part of Mein Bereich and typed answers, and delivers its audit rows to the
core. The changed add-ons need papaia 1.14.0, whose suite bill of materials
lists their images; a host on papaia 1.13.0 keeps papaia-addons 1.6.0. Add-on
versions: `espocrm` 0.1.1 (new), `paperless` 3.2.0, `paperless-connect` 2.3.0,
`mediawiki` 1.2.2, `qdrant` 3.0.2, `qdrant-connect` 3.0.2, `qdrant-ingest`
2.1.4; `n8n` 1.0.0 is unchanged.

### Added
- **New add-on `espocrm` 0.1.1:** EspoCRM 10.0.13 with sign-in through the
  platform's Keycloak and the roles `espocrm-user` and `espocrm-admin`.
  - Its tool server espocrm-mcp-rbac 0.1.1 acts in EspoCRM as the calling
    person; what EspoCRM hides from a person, the tools hide as well.
  - A tile in the module switcher, the open CRM tasks and the person's data in
    Mein Bereich, system mail through the platform's relay, and signed events
    for papaia Flow.
  - Two own images, `ghcr.io/fidonis/papaia-espocrm:10.0.13-0.1.1` and
    `ghcr.io/fidonis/papaia-espocrm-bridge:0.1.1` (linux/amd64 and
    linux/arm64), signed with the release key and with a CycloneDX SBOM per
    platform as a signed attestation. The EspoCRM image is a modified version
    under the AGPL; the CRM offers its source to everyone signed in.
  - An operator script imports an existing EspoCRM instance.
  - Known limits: the tools refuse people with the role `espocrm-admin`, and
    their CRM tasks are probably missing in Mein Bereich for the same reason. A
    session has no fixed end; a changed role counts from the next sign-in on
    (#193).
- **`paperless` 3.2.0:**
  - The module roles `paperless-user` and `paperless-admin`, a tile for their
    holders, and the rights and data of a person in Mein Bereich. The tools look
    for one of the roles in the person's token.
  - Audit rows of the MCP server in the core's audit store.
  - Approved service accounts of other modules pass the gate, read only.
  - A new installation gets its sign-in client from the core.
- **`paperless` 3.2.0 and `paperless-connect` 2.3.0:** typed answers of every
  operation, the operations `add_tags`, `remove_tags` and
  `list_custom_fields`, and more filters in `search_documents`.

### Changed
- `paperless` 3.2.0: document events need no settings of their own; the core
  writes them while papaia Flow is installed. The relay runs
  `ghcr.io/fidonis/papaia-paperless-bridge:0.2.1` (index `sha256:e19a9fab…`)
  and the Compose profile `events` is gone.
- `paperless` 3.2.0 and `paperless-connect` 2.3.0: `delete_document` refuses
  while the retention date of a document lies ahead.
- **`paperless` 3.2.0 runs Paperless-ngx 3.6.1** (before: 3.5.1). Its new OCR
  templates belong to a person like a tag does: `transfer-ownership` hands them
  over, and `person-erase` refuses while the person owns one.
- The CI tool set uses papaia-kit 0.4.0, and every scan loads the current
  vulnerability database instead of the first one of the day.

### Fixed
- `paperless` 3.2.0: the proxy reference sets the gate headers with
  `proxy_set_header`; headers-more crashed the proxy's workers next to the
  core's start gate. `PAPERLESS_HTTP_PROTOCOL` is `https` by default.
- `mediawiki` 1.2.2: signing in works with a wiki in another language than
  English, in the browser and through the MCP server. With `MW_LANG=de`
  Keycloak refused the wiki's callback address (#194).

### Security
- paperless-mcp-rbac 0.2.2 -> 0.3.1 (`sha256:76fddfe7…`) in `paperless` and
  `paperless-connect` raises fastmcp, python-multipart, opentelemetry-api,
  joserfc and pydantic-settings to their first fixed versions.
- **CVE-2026-150246 (HIGH) in Debian's `passwd` and `login.defs`:** the own
  images take the fixed version 1:4.17.5-0+deb13u1. `mediawiki` runs the new
  image `ghcr.io/fidonis/papaia-mediawiki:1.43.13-1.2.2`, `qdrant` and
  `qdrant-connect` run qdrant-mcp-rbac 0.5.3 (`sha256:c98a5188…`), and
  `qdrant-ingest` runs qdrant-ingest 0.3.4 (`sha256:22d630c2…`), whose rclone
  1.76.1 is also built with fixed Go libraries. Google Drive was not tested with
  this rclone.
- **CVE-2026-145924 (CRITICAL) and 14 HIGH findings in Debian's `linux-libc-dev`:**
  the EspoCRM image and the wiki image take the fixed kernel headers 6.12.122-1.
- **CVE-2026-119586 (HIGH) in SQLite:** the relay images of `paperless` 0.2.1 and
  `espocrm` 0.1.1 no longer contain SQLite, which neither relay uses.
- **Newest builds of six third-party images:** Paperless-ngx 3.6.1, nginx
  1.31.11-alpine-slim, Valkey 9.2.2-alpine and the rebuilt PostgreSQL 18.7
  (now named `18.7-trixie`) in `paperless`, Qdrant v1.20.4 in `qdrant`, and the
  rebuilt MariaDB 11.8.10 (now named `11.8.10-noble`) in `mediawiki` and
  `espocrm`. They remove 237 findings with a fix, 210 of them and 10 CRITICAL
  ones through Paperless-ngx 3.6.1.
- **Scan exceptions reviewed against a fresh scan of 2026-12-16.** 980
  entries of unchanged pins are renewed, 278 move to the new builds and 30
  cover findings published since, all until 2026-12-30. Every CRITICAL entry states whether its finding affects
  this catalog; none does. The security officer countersigned every entry.
- **Known issue: document converters of `paperless`.** Gotenberg 8.40.0
  contains a Chromium and a libxml2 with published vulnerabilities (among them
  CVE-2026-6653, CRITICAL), and no fixed Gotenberg 8 exists yet. 1.6.0 has the
  same image. Keep mails and Office documents from strangers out of the archive
  until a fixed image is pinned; `paperless/README.md`, section Document
  converters, says how. The wiki image of `mediawiki` contains the same
  libxml2; only people who are signed in can upload files there.
- Three Chromium findings the scanner no longer reports in Gotenberg 8.40.0
  lose their six scan exceptions.
- **Scan exceptions for the Gotenberg findings of 2026-12-15.** A newer
  vulnerability database finds 85 more HIGH findings with a fix (43 CVEs) in
  Gotenberg 8.40.0: Chromium 156.0.8078.129 and 156.0.8078.149 and the
  GStreamer base plugins. The tag is not rebuilt with the fixes and 8.40.0 is
  still the newest Gotenberg 8 release. 85 new entries cover these findings
  until 2026-12-29; the security officer countersigned every one of them.
- **Scan exceptions for two later findings.** CVE-2026-148088 (HIGH) in
  `chromium` and `chromium-common` 156.0.8078.79 of Gotenberg 8.40.0 (fixed in
  156.0.8078.149), and CVE-2026-97050 (HIGH) in the Go standard library
  1.27.3 of Gotenberg 8.40.0 and Apache Tika 3.4.0.0 (fixed in 1.27.5); no
  build of either image in its major version has the fixes yet. Four entries
  cover them until 2026-12-30; the security officer countersigned all four.
- **Known issue: python-jose in paperless-mcp-rbac.** 0.3.1, like 0.2.2, ships
  python-jose 3.5.0 with CVE-2026-85394 (CRITICAL), for which no fixed
  version exists (Fidonis/paperless-mcp-rbac#38).

### Upgrade notes
- **Upgrade the core to papaia 1.14.0 before these add-ons.** With a checkout
  that already stands on this release, go back with `git checkout v1.6.0`
  until the core is upgraded.
- **`paperless`: move the documents out of the add-on's folder before the
  upgrade.** By default they lie in `data/` of the installed version, and the
  upgrade switches to the folder of the new one, where every download answers
  `404`. papaia 1.14.0 refuses the upgrade until then. Documents missing since
  an earlier upgrade, for example from 1.5.0 to 1.6.0, still lie in the older
  version's folder: do not delete it. The README has both ways (Where the
  documents are stored).
- `paperless`: a Keycloak client `paperless` made from the file of an earlier
  release has the redirect URI `*`. The core removes it, and nobody can sign in
  in the browser until the exact address is set (README, Register Keycloak
  clients).
- `paperless`: the first start rebuilds the search index by itself (42 seconds
  for 40 000 documents in a test). Back up first; there is no way back to
  Paperless-ngx 3.5.1 without the backup.
- `paperless`: people who use the archive through the chat, the workplace or
  Mein Bereich need one of the two module roles. Run
  `papaia-ctl realm sync` after assigning a role and after withdrawing one; the
  tools themselves refuse a person whose role was withdrawn from the next access
  token on. The add-on's changelog lists
  every step, also for the sign-in client, the events and an own proxy file.
- `espocrm`: a new installation follows the add-on's README.

## [1.6.0] - 2026-12-12

`paperless` joins the lifecycle of the platform: health checks, bridge jobs,
retention dates, the event `document.added` for papaia Flow, and the requests
of a person and the restore steps of the core. The other add-ons take security
releases of their components. The changed add-ons need papaia 1.12.0, whose
suite bill of materials lists the images of this release; papaia 1.11.0
refuses another tag of a listed repository, so a host on papaia 1.11.0 keeps
papaia-addons 1.5.0. Add-on versions: `mediawiki` 1.2.1, `paperless` 3.1.0,
`paperless-connect` 2.2.2, `qdrant` 3.0.1, `qdrant-connect` 3.0.1,
`qdrant-ingest` 2.1.3; `n8n` stays 1.0.0.

### Added
- **Lifecycle, events and records of processing in `paperless` 3.1.0.**
  - Health checks for every service; Paperless starts once its database and
    broker are healthy.
  - Bridge jobs create missing groups and, off by default, export the archive
    with Paperless' own exporter and run its sanity check on a schedule.
  - Retention dates: the custom field "Retain until", filled from the
    operator's table `retention.yaml` when a document is filed. A date is
    never lowered, and nothing is deleted.
  - The event `document.added` on the catalog entry `paperless.documents`,
    delivered signed to papaia Flow by the relay `paperless-bridge` (profile
    `events`, off by default). The relay runs the add-on's own image
    `ghcr.io/fidonis/papaia-paperless-bridge:0.1.0` (index
    `sha256:f8a729a6…`, linux/amd64 and linux/arm64), signed with the release
    key and with a CycloneDX SBOM per platform as a signed attestation.
  - The core's requests of a person (`person-export`, `transfer-ownership`,
    `person-erase`) and restore steps (`erasure-replay`, `post-restore`), and
    the action `sanity-check`.
  - Language-model features of Paperless on the core's model gateway, off by
    default; records of processing; README sections on outgoing mail,
    outbound traffic, an external reverse proxy and identity provider, and
    the backup scope.

### Changed
- `mediawiki` 1.2.1: MediaWiki MCP Server 0.21.0 -> 0.25.0 (index
  `sha256:90b45cbc…`). A caller whose sign-in lacks the rights of a write
  tool is no longer offered that tool. The breaking changes of 0.22.0 concern
  the NeoWiki tools, which the add-on's wiki does not offer.
- `mediawiki` 1.2.1: MariaDB 11.8.9 -> 11.8.10 (index `sha256:f9c8e149…`), a
  patch release of the same line.

### Fixed
- `paperless` 3.1.0: the PDF viewer loads, and previews and downloads larger
  than the proxy buffers are no longer cut off; HTML and mail conversion work
  with a read-only root file system; sign-out returns to Paperless (existing
  installations add the redirect by hand, see the add-on's upgrade notes).

### Security
- **Wiki image on MediaWiki 1.43.13 in `mediawiki` 1.2.1.** The default of
  `MEDIAWIKI_IMAGE` is `ghcr.io/fidonis/papaia-mediawiki:1.43.13-1.2.1`
  (index `sha256:cebb028f…`, linux/amd64 and linux/arm64), signed with the
  release key and with a CycloneDX SBOM per platform as a signed
  attestation. It raises glibc to 2.41-12+deb13u6 (CVE-2026-136270, HIGH),
  `linux-libc-dev` to 6.12.121-1 (CVE-2026-139281, CRITICAL, and 163 HIGH
  kernel CVEs) and Apache to 2.4.72-1~deb13u1 (CVE-2026-137827, CRITICAL,
  and four HIGH), and its build stage uses Composer 2.11.3.
- **Valkey 9.2.1-alpine in `paperless`.** The Valkey image of
  `paperless-broker` moves from 9.2.0-alpine to 9.2.1-alpine
  (`sha256:89a978da…`, linux/amd64 and linux/arm64). Its libcrypto3, libssl3
  and openssl 3.5.10-r0 fix CVE-2026-107494 and CVE-2026-124709 (HIGH).
  CVE-2026-140044 in busybox, busybox-binsh and ssl_client 1.37.0-r31 remains,
  because no Valkey 9.2 Alpine build ships 1.37.0-r32 yet; its three entries
  in `security/exceptions.yaml` are countersigned by the security officer.
  Configuration and environment are unchanged.
  - **Needs a papaia core whose suite bill of materials lists
    `docker.io/valkey/valkey:9.2.1-alpine@sha256:89a978da…`.** papaia 1.11.0
    lists 9.2.0-alpine and refuses another tag of a listed repository at
    `addon install` and at `start`, so a host on papaia 1.11.0 keeps
    papaia-addons 1.5.0.
- **MCP server releases with the fixed glibc.** The three MCP servers the
  add-ons bundle are published as security releases on glibc
  2.41-12+deb13u6, the fixed glibc of Debian 13 (CVE-2026-136270, HIGH):
  - paperless-mcp-rbac 0.2.1 -> 0.2.2 (`sha256:61895240…`) in `paperless`
    and `paperless-connect`
  - qdrant-mcp-rbac 0.5.1 -> 0.5.2 (`sha256:8d193b5e…`) in `qdrant` and
    `qdrant-connect`
  - qdrant-ingest 0.3.2 -> 0.3.3 (`sha256:9b911992…`) in `qdrant-ingest`

  Each is pinned by the digest of its image index (linux/amd64 and
  linux/arm64). Configuration and environment are unchanged. papaia 1.11.0
  lists the previous releases in its suite bill of materials and refuses
  another tag of a listed repository, so these pins need a papaia core whose
  bill lists the new ones.
- **Scan exceptions renewed after a fresh scan.** Every pinned image was
  scanned again on 2026-12-07 on linux/amd64 and linux/arm64. No upstream tag
  was rebuilt since its pin, and every finding of an entry was still there, so
  all 1226 entries are renewed until 2026-12-21, each with the date of its
  check. The newer MariaDB 11.8.10 now points to a rebuilt index with the same
  findings, which the MariaDB reasons name. The security officer countersigned
  every entry.
- **Scan exceptions for the findings of 2026-12-12.** The scan of 2026-12-12
  finds new HIGH findings with a fix in the pinned third-party images: glibc
  (CVE-2026-136270) in Apache Tika, Gotenberg, MariaDB, PostgreSQL, Qdrant and
  Paperless-ngx; Chromium 156.0.8078.129 and 156.0.8078.149 and dbus
  (CVE-2026-143951) in Gotenberg; FFmpeg (CVE-2026-145314) and libdbus in
  Paperless-ngx; node-tar 8.0.0 (CVE-2026-140118, CVE-2026-140119) in Qdrant
  and the MediaWiki MCP Server. No pinned tag is rebuilt with the fixes, and
  no newer tag of the same line ships them; only the minor release
  Paperless-ngx 3.6.0 ships the glibc fix. 239 new entries cover these
  findings until 2026-12-26; the security officer countersigned every one of
  them. The gate accepts an exception list of up to 3 MiB instead of 2 MiB,
  which keeps room for one entry per finding.

- **Exceptions follow the new MariaDB and MCP server digests.** The 28
  entries of MariaDB 11.8.9 and the 35 of the MediaWiki MCP Server 0.21.0 move
  to the digests of 11.8.10 and 0.25.0 after a review against the scans of
  the new images; the security officer countersigned them.
- **Scan exceptions for the later findings of 2026-12-12.** A later scan on
  2026-12-12 finds 38 more findings with a fix in two pinned third-party
  images, Gotenberg 8.40.0 and Paperless-ngx 3.5.1. Neither tag is rebuilt
  with the fixes, and no newer tag of the same line ships them: Gotenberg
  8.40.0 is the newest Gotenberg 8 release, and Paperless-ngx 3.6.0 still
  ships the affected version. 38 new entries cover these findings until
  2026-12-26; the security officer countersigned every one of them.
- **Known issue: python-jose in paperless-mcp-rbac.** paperless-mcp-rbac 0.2.2
  in `paperless` and `paperless-connect` ships python-jose 3.5.0, as 0.2.1
  did, with CVE-2026-85394 (CRITICAL). Trivy names no fixed version, so the
  scan gate counts it among the findings without a fix. Replacing python-jose
  is tracked in Fidonis/paperless-mcp-rbac#38.

## [1.5.0] - 2026-12-06

The add-ons with an MCP server dock onto papaia-work, the workplace of papaia
1.11.0 (add-on API 21). `qdrant`, `qdrant-connect` and `paperless` attach its
backend `papaia-work-bff` and need papaia 1.11.0; `mediawiki` allows its OAuth
callback. Add-on versions: `mediawiki` 1.2.0, `paperless` 3.0.0,
`paperless-connect` 2.2.1, `qdrant` 3.0.0, `qdrant-connect` 3.0.0,
`qdrant-ingest` 2.1.2; `n8n` stays 1.0.0.

### Added
- **papaia-work as a client of the MCP servers.**
  - `qdrant` and `qdrant-connect` attach `papaia-work-bff` to their network
    next to LibreChat and LiteLLM.
  - `paperless` attaches it to `<project>-paperless-front`, whose only add-on
    member is the MCP server, never to the Paperless network.
  - papaia-work reaches `mcp-qdrant` and `mcp-paperless` by token exchange
    once a pairing is confirmed (READMEs).
  - `mediawiki` 1.2.0: the MCP server of the wiki allows papaia-work's callback
    `<WORK_PUBLIC_URL>/api/v1/mcp/oauth/callback`; `papaia-ctl` passes the
    core's `WORK_PUBLIC_URL`, and each person signs in to the wiki and consents
    once, as in LibreChat.
- **Catalog entry `qdrant.collections`.** `qdrant` and `qdrant-connect` declare
  their MCP server in `exposes:` (audience `mcp-qdrant`), the entry of the
  core's `rag` profile. papaia 1.11.0 generates the client `mcp-qdrant`, the
  audience mapper on `librechat` and the LibreChat entry `mcp-qdrant` from it.
  `qdrant` lists its volume `qdrant-storage` for the backup.

### Changed
- **Breaking:** `qdrant`, `qdrant-connect` and `paperless` declare contract
  generation 21 and need papaia 1.11.0 or newer. Suite 1.11.0 admits
  `>=3.0.0,<4.0.0` for each of them; suite 1.10.1 keeps `paperless` 2.x.
- **Breaking:** the LibreChat entry of the Qdrant server is named `mcp-qdrant`
  instead of `Qdrant`.
- `mediawiki` 1.2.0: the wiki image tag follows the add-on version. The image
  `ghcr.io/fidonis/papaia-mediawiki:1.43.11-1.2.0`, built from the same
  sources as `1.43.11-1.1.2` for linux/amd64 and linux/arm64, is the default
  of `MEDIAWIKI_IMAGE`.

### Removed
- `qdrant` and `qdrant-connect` no longer ship a LibreChat fragment, an
  audience mapper or the export of the client `mcp-qdrant`; the core generates
  them. The role export for the manual admin step stays.

### Security
- **Scan exceptions for new upstream findings.** CVE-2026-140229 (tar 7.5.22,
  fixed in 8.0.0) in Qdrant v1.20.3 and mediawiki-mcp-server 0.21.0, and 46
  FFmpeg CVEs (CVE-2026-135736 as CRITICAL) in libavcodec61, libavformat61,
  libavutil59 and libswresample5 of Paperless-ngx 3.5.1 (fixed in
  7:7.1.6-0+deb13u1). No upstream build ships the fixes yet: Qdrant v1.20.3
  and Paperless-ngx 3.5.1 are the newest releases, and mediawiki-mcp-server
  0.24.0 still ships tar 7.5.22. The 186 entries in `security/exceptions.yaml`
  run until 2026-12-16 and are countersigned by the security officer.

## [1.4.1] - 2026-12-05

The module entries of the catalogue need papaia 1.10.1 (add-on API 20); the
add-ons of this repository keep their minimum core. Add-on versions:
`mediawiki` 1.1.2, `paperless` 2.2.1, `paperless-connect` 2.2.1, `qdrant`
2.2.1, `qdrant-connect` 2.1.2, `qdrant-ingest` 2.1.2; `n8n` stays 1.0.0.

### Added
- **Module entries in the catalogue**: `catalogue.yaml` pins papaia-flow
  0.1.0, papaia-assist 0.1.0 and papaia-data 0.1.0, each by version, full
  release commit and bundle digest, with the requirements of the bundle's
  manifest: add-on API 20 for all three, and papaia-assist names papaia-flow
  as an optional add-on.

### Changed
- **CI tool set on the published papaia-kit 0.1.0.** The vendored wheel is
  now the build that was published as tag v0.1.0 (kit commit `b0d9d81`, with
  its own `SOURCE_DATE_EPOCH`); `kit.lock`, `tools/ci/uv.lock` and
  `tools/test_kit_lock.py` name its release record and count the earlier
  build of kit commit `849e344` among the superseded ones. License text and
  declared dependencies are the same, and the checks pass with the published
  build.
- **Gotenberg stays on 8.40.0**, the newest release of its line.
  Paperless-ngx 3.5.1 uses the PDF merge route and the PDF/A option that
  Gotenberg 9 drops or renames, so `paperless` moves to Gotenberg 9 together
  with a Paperless-ngx release that supports it.

### Security
- **OpenSSL 3.5.10-1~deb13u1 in the own images** (CVE-2026-107494 and
  CVE-2026-124709, HIGH; DSA-6682-1). Their base images still carry
  3.5.9-1~deb13u1, so each image raises libssl3t64, openssl and
  openssl-provider-legacy to the fixed version itself:
  - `mediawiki` 1.1.2: the wiki image
    `ghcr.io/fidonis/papaia-mediawiki:1.43.11-1.1.2`, built from this release
    line for linux/amd64 and linux/arm64.
  - the bundled MCP servers as security releases: paperless-mcp-rbac 0.2.1
    in `paperless` and `paperless-connect`, qdrant-mcp-rbac 0.5.1 in `qdrant`
    and `qdrant-connect`, qdrant-ingest 0.3.2 in `qdrant-ingest`.

  Each image is pinned by the digest of its image index (linux/amd64 and
  linux/arm64), signed with the release key and carries a CycloneDX SBOM as
  a signed attestation. Configuration and environment are unchanged.
- **Third-party images re-pinned**: the re-published index of PostgreSQL
  18.7 in `paperless` (the linux/amd64 and linux/arm64 manifests are the
  same as before), and Qdrant v1.20.3 in `qdrant`, which no longer has the
  zlib1g finding of v1.20.2.
- **Scan exceptions renewed after a fresh scan.** Every pinned image was
  scanned again on 2026-12-02 on linux/amd64 and linux/arm64; no upstream tag
  was rebuilt since its pin and every finding of an entry was still there,
  so the entries are renewed until 2026-12-16, each with the tag and digest
  checked on that day. New entries, each with the reason why the finding
  does not reach the add-on:
  - CVE-2026-107494 in the Alpine OpenSSL of nginx, Valkey and the MediaWiki
    MCP Server: none of these services uses QUIC.
  - CVE-2026-139998 in the Qdrant web dashboard: the route matching runs in
    the visitor's browser.
  - CVE-2026-140044 in BusyBox of nginx, Valkey and the MediaWiki MCP
    Server: none of these images has busybox-extras or OpenRC, and their
    busybox has no httpd applet.
  - node-tar 7.5.22 findings in Qdrant and the MediaWiki MCP Server
    (CVE-2026-140230, CVE-2026-140231 and CVE-2026-140234 to
    CVE-2026-140252): in Qdrant the package is named only in the bill of
    materials of the web dashboard and the image has no Node.js runtime; in
    the MediaWiki MCP Server it is the copy bundled with npm, which the
    add-on never runs.

  The security officer countersigned every entry. The own images have no
  entry: they take each fix in the image.
- **OpenSSL findings in four Debian-based third-party images**
  (CVE-2026-107494 and CVE-2026-124709 in libssl3t64, openssl and
  openssl-provider-legacy): PostgreSQL 18.7 and Qdrant v1.20.3 still carry
  3.5.9-1~deb13u1, Gotenberg 8.40.0 and Paperless-ngx 3.5.1 carry
  3.5.7-1~deb13u3, and no rebuilt upstream image exists yet. Each finding
  gets an entry bound to the pinned digest until 2026-12-16, countersigned
  by the security officer, because none of the four reaches the QUIC stack
  of OpenSSL: PostgreSQL uses OpenSSL only for TLS over TCP and publishes no
  port; Qdrant uses rustls and quinn instead of OpenSSL; Gotenberg serves
  plain HTTP on an internal network, and its libcurl speaks HTTP/3 only
  through ngtcp2 and only when a caller asks for it; Paperless-ngx uses
  OpenSSL only for TLS over TCP, and nothing in the add-on asks its libcurl
  for HTTP/3.

## [1.4.0] - 2026-12-01

Needs papaia 1.10.0 for `paperless` and `paperless-connect` (add-on API 12);
the other add-ons keep their minimum core.

### Added
- **Module catalogue** (`catalogue.yaml`, schema `papaia.addon-catalogue/1`):
  the list of add-ons that keep their bundle in their own repository, each
  pinned by version, full commit and SHA-256 bundle digest.
  `tools/catalogue.py` checks, lists, pins, verifies and fetches the entries
  and compares them with the core's compatibility matrix;
  `components.py check` runs its check. This release ships the catalogue
  without entries: the module entries (Studio, Data, Flow and the assistant)
  follow with the module wave.
- **`exposes:` for `paperless` and `paperless-connect`** (add-on API 7): the
  MCP server of both add-ons described once as the catalog entry
  `paperless.documents`, with every operation, its effect, input schema and
  data class, and for `paperless` the backup items, personal data
  categories and exit export. The core renders the platform catalog from it
  and creates the client `mcp-paperless`, its audience mapper and the chat
  entry `mcp-paperless`. `tools/exposes.py` holds the section to the add-on
  directory and compares the generation comments with the core.
- **`paperless` behind a gate**: Paperless listens on its container's
  loopback and publishes no port; `paperless-gate` lets only the proxy and
  the MCP server through, each with its own secret, and the MCP server only
  for the user names of the realm.
- **Chat access of `paperless-connect` by operator opt-in**: the add-on stays
  outside the suite (`trust: addon`); the chat reaches it only after
  `papaia-ctl addon chat allow paperless-connect`, through the core's chat
  relay.
- **CI** (`ci.yml`, `mediawiki-image.yml`): every image default pinned by tag
  and digest (`tools/image_refs.py`), manifest conformance and licenses
  through papaia-kit, denied terms in added lines (`tools/word_check.py`) and
  commit metadata, a secret scan over the whole history, the vulnerability
  scan with its gate (`tools/scan_gate.py`) and self test, and for the wiki
  image a build and scan per platform, a CycloneDX SBOM per platform as a
  signed attestation and a signature of the image with the release key.

### Changed
- **Breaking:** `paperless` (2.2.0) and `paperless-connect` (2.2.0) require
  papaia 1.10.0 (`requires.addon_api: [12]`). Their LibreChat entry,
  audience mapper and `mcp-paperless` client are no longer shipped: the core
  generates them from `exposes:`, and the chat entry is named
  `mcp-paperless`. `paperless` drops its host port (`PAPERLESS_EXT_PORT`)
  and `KC_MCP_PAPERLESS_CLIENT_SECRET`. The knowledge source
  `paperless.docs` reaches the archive over `mcp-paperless`.
- The contributor documentation moved to `docs/development.md`; besides
  `README.md` and `CHANGELOG.md` the repository root keeps only a short
  contributor guide that points there (`tools/root_markdown.py`).
- The `requires:` comments of every delivered manifest name their
  generations in the wording of the core's `ADDON_API` table.
- **CI tool set on the final papaia-kit 0.1.0**, the kit's first release
  (MIT license). `vendor/papaia-kit/0.1.0/` holds the release wheel and its
  `LICENSE`; `kit.lock` names the release record (version, kit commit
  `849e344`, `source_date_epoch`, wheel sha256). An earlier build carried the
  same version number, so only commit and checksum tell them apart;
  `tools/test_kit_lock.py` pins them. The checks and the manifest contract are
  unchanged; the mediawiki image label `de.fidonis.platform-kit` reads `0.1.0`.
- **Start boundary of the commit metadata check.** `commit-boundary.toml`
  names `e0de06f` by its full SHA with the reason for the boundary;
  `papaia-kit repo commits` leaves that commit and its ancestors out and
  checks every later commit for author, committer, sign-off and wording.

### Security
- **Every scan exception is bound to a digest and runs at most 14 days.**
  Each entry of `security/exceptions.yaml` names the digest of the build it
  was reviewed for (the pinned image index, or the sha256 of
  `tools/ci/uv.lock` for the CI tool set) and waives nothing for another
  build; the gate refuses an entry without a digest or for a digest that is no
  longer pinned. The 90-day form for own images and the CI tool set is gone:
  every entry expires at most 14 days after it was added, and an own-image
  entry that matches a finding with a fix is refused whatever its term and
  signature (own images fix, they do not except). Entries before and after:
  own images 0 and 0, CI tool set 0 and 0, third-party images 741 and 741
  (already in this form).
- **Scan rule: block on fixable findings, report the rest.** A CRITICAL or
  HIGH finding with a fix fails every image scan unless an approved entry of
  `security/exceptions.yaml` covers it; one without a fix never fails and
  needs no entry. Each scan keeps its JSON report and `no-fix.txt` (one line
  per CRITICAL or HIGH finding without a fix) as an artifact for 90 days and
  writes the counts per image to the step summary; the findings without a
  fix are reviewed monthly (`docs/development.md`, "Vulnerability scan").
  An entry for a third-party image names the pinned digest and runs at most
  14 days; the gate refuses it otherwise, or once the digest is no longer
  pinned. The 741 third-party entries for findings with a fix are converted
  to this form (expiry 2026-12-09) and the 972 entries for findings without a
  fix are removed (1714 entries before, 742 after). `tools/release_line.py`
  refuses a release while any entry is pending the security officer's
  countersignature, on `main`, on pull requests into it and when a release is
  published. A CI self test runs seeded reports through the gate on every
  pull request.
- **Third-party images re-pinned on the scan of 2026-11-25** (both
  platforms): Paperless-ngx 3.5.1 (`paperless` 2.2.0, adds
  `PAPERLESS_ALLOWED_HOSTS`), Apache Tika 3.4.0.0 (`paperless` 2.2.0,
  `qdrant-ingest` 2.1.1; no CRITICAL or HIGH finding left), the current
  digest of PostgreSQL 18.7, and MediaWiki MCP Server 0.21.0 by its digest
  (`mediawiki` 1.1.1). Gotenberg 8.40.0 and MariaDB 11.8.9 stay on the newest
  release of their line, Qdrant on v1.20.2: v1.20.3 of 2026-12-01 fixes none
  of its React Router findings. `security/exceptions.yaml` is rewritten
  for these pins: one entry per remaining finding, none for a finding that is
  gone; the security officer countersigned the entries of the third-party
  images on 2026-11-25. Nine entries of 2026-12-01, countersigned the same
  day, list CVE-2026-124709 in the OpenSSL of nginx, Valkey and MediaWiki MCP
  Server (a denial of service of the QUIC server, which none of them runs)
  and two React Router findings of the Qdrant dashboard that need server
  rendering; no upstream build ships these fixes yet.
  `tools/test_scan_gate.py` checks that every entry
  names the pinned tag it was reviewed for and that no id, package and image
  appears twice. The gate of `paperless` runs nginx 1.31.10-alpine-slim,
  without the libxml2 findings of the alpine variant.
- **Wiki image `1.43.11-1.1.1`** (`mediawiki` 1.1.1): rebuilt on the current
  digest of MediaWiki 1.43.11 with `libzstd1` raised to the Debian security
  version (CVE-2026-124851); no CRITICAL or HIGH Debian finding with a fix is
  left in the image. `tools/test_mediawiki_image.py` holds the image's Debian
  security pins to exact `--only-upgrade` versions, each named next to its
  advisory. The image also raises `symfony/yaml` in the vendor directory of
  MediaWiki core to exactly 5.4.57 (CVE-2026-109413, HIGH), installed from the
  committed `mediawiki/image/core-vendor.lock` with its archive checksum; no
  other vendor package changes. The exception entry for this finding is removed, so
  no entry waives a finding of an own image that has a fix. The image test
  job checks the built contents on both platforms
  (`mediawiki/tests/image_contents.sh`). The image is published, signed and
  attested as `ghcr.io/fidonis/papaia-mediawiki:1.43.11-1.1.1` (index
  `sha256:93fbd24a…`) and is the default of `MEDIAWIKI_IMAGE`.
- **Document converters of `paperless` without outbound requests**
  (`paperless` 2.2.0). A document sent to Gotenberg's Office
  route could make LibreOffice fetch a resource it names, from any address
  the converter reached. Gotenberg 8.40.0 (image and digest unchanged) now
  starts with anchored allow lists `^file:///tmp/.*` for Chromium and
  LibreOffice, private and public addresses denied for both, JavaScript off,
  and webhook and `downloadFrom` off. Gotenberg and Tika each move from
  `papaia-paperless-net` to their own `internal: true` network shared only
  with Paperless (no egress, no path to the database, Valkey or each other),
  and run as the image's unprivileged user with no capabilities,
  `no-new-privileges`, a read-only root file system with a tmpfs `/tmp`, and
  process and memory limits. `tools/test_paperless_gotenberg.py` checks the
  settings; `tools/test_paperless_conversion_live.py` proves them with probe
  servers in the add-on network, on a public address and on
  `169.254.169.254`, and shows that `.docx`, `.xlsx`, `.odt` and `.eml` (HTML
  body and attachment) still pass through Paperless. `security/exceptions.yaml`
  is unchanged.
- **Own images on fixed builds**, each published and pinned by tag and
  digest: paperless-mcp-rbac 0.1.1 → 0.2.0 (`paperless` and
  `paperless-connect`, one reference), qdrant-mcp-rbac 0.3.0 → 0.5.0
  (`qdrant`, `qdrant-connect`, one reference) and qdrant-ingest 0.3.0 → 0.3.1
  (`qdrant-ingest`, a security release of the 0.3 line), each on a fixed base
  image and dependency set. paperless-mcp-rbac 0.2.0 refuses input outside
  the declared schemas (for example `page_size` above 100) and fixes
  `get_notes`, `add_note`, `upload_document` and `download_document`;
  qdrant-mcp-rbac 0.4 rejects tokens without `exp` or `aud`, and 0.5 serves
  `describe_access` and `check_access`, admits a person without grants with
  an empty access list instead of HTTP 403 `no_mapped_roles` and refuses
  input outside the declared schemas (`invalid_input: <field>: <rule>`).

### Add-on versions

| Add-on | Version | Components |
|---|---|---|
| mediawiki | 1.1.0 → 1.1.1 | MediaWiki 1.43.11-1.1.0 → 1.43.11-1.1.1; MediaWiki MCP Server 0.21.0; MariaDB 11.8.9 |
| n8n | 1.0.0 | n8n 2.36.6; oauth2-proxy v7.15.3; nginx 1.31-alpine; PostgreSQL 18 |
| paperless | 2.1.0 → 2.2.0 | Paperless-ngx 3.0.5 → 3.5.1; paperless-mcp-rbac 0.1.1 → 0.2.0; nginx 1.31.10-alpine-slim (new, `paperless-gate`); Valkey 9-alpine → 9.2.0-alpine; PostgreSQL 18 → 18.7; Gotenberg 8.34 → 8.40.0; Apache Tika 3.2.3.0 → 3.4.0.0 |
| paperless-connect | 2.1.0 → 2.2.0 | paperless-mcp-rbac 0.1.1 → 0.2.0 |
| qdrant | 2.1.0 → 2.2.0 | Qdrant v1.19.0 → v1.20.2; qdrant-mcp-rbac 0.3.0 → 0.5.0 |
| qdrant-connect | 2.1.0 → 2.1.1 | qdrant-mcp-rbac 0.3.0 → 0.5.0 |
| qdrant-ingest | 2.0.0 → 2.1.1 | qdrant-ingest 0.3.0 → 0.3.1; Apache Tika 3.2.3.0 → 3.4.0.0 |

## [1.3.0] - 2026-11-28

### Added
- **mediawiki service account** (`MW_SERVICE_LOGIN`, `MW_SERVICE_PASSWORD`):
  one wiki account that other add-ons use over the API, kept by the entrypoint
  on every start and exported to add-ons that require `mediawiki` (add-on API 4,
  papaia ≥ 1.9.0).
- **mediawiki Keycloak client created by the core**: the manifest names the
  client under `integration.keycloak.client_secrets`, so a core serving add-on
  API 4 sets it up on `addon start` and `start`, and
  `KC_MEDIAWIKI_CLIENT_SECRET` is generated on install. Older cores keep the
  manual import.
- **Knowledge sources** for the core's knowledge-map profile (`knowledge:`,
  add-on API 6, papaia ≥ 1.9.0): `mediawiki.wiki`, `paperless.docs` (in
  `paperless` and `paperless-connect`) and `qdrant.search` (in `qdrant` and
  `qdrant-connect`). The manifests declare `requires.addon_api: [2, 6]`, so
  they stay installable on papaia ≥ 1.3.0, which ignores the key.
- **Per-add-on changelogs** (`<addon>/CHANGELOG.md`) and further manifest
  checks in `tools/components.py`: `name`, `env_prompts`, `integration` paths,
  `networks.app_network`, the variables Compose substitutes, `client_secrets`
  and a changelog section for each version. `release-check` also fails when a
  version moved without a changelog section. `AGENTS.md` documents the
  manifest fields of add-on API 4 and 6 and `install_notes`.

### Changed
- MediaWiki MCP Server 0.19.0 → 0.21.0. The wiki image is published as
  `1.43.11-1.1.0`, with the same content as `1.43.11-1.0.0`.
- The READMEs of `paperless`/`paperless-connect` state that the two add-ons are
  mutually exclusive, like `qdrant`/`qdrant-connect` already did.
- `AGENTS.md`: `requires.addons` needs papaia ≥ 1.9.0, the first core serving
  add-on API 4 (it said 1.8.0).

### Fixed
- **mediawiki:** the MCP server trusts the papaia local CA and resolves
  `host.docker.internal` on Linux hosts, so `get-file-data` gets past the
  certificate of the wiki's https port. The download itself still ends in
  HTTP 403 (README, "Known limitations").
- **mediawiki:** a certificate of the https port that fails verification only
  on the name constraints of a local CA from papaia ≥ 1.9.0 is kept instead of
  being reissued on every start; the entrypoint warns and names the host names
  that CA signs for.

### Add-on versions

| Add-on | Version | Components |
|---|---|---|
| mediawiki | 1.0.0 → 1.1.0 | MediaWiki 1.43.11-1.0.0 → 1.43.11-1.1.0; MediaWiki MCP Server 0.19.0 → 0.21.0; MariaDB 11.8.9 |
| n8n | 1.0.0 | n8n 2.36.6; oauth2-proxy v7.15.3; nginx 1.31-alpine; PostgreSQL 18 |
| paperless | 2.0.0 → 2.1.0 | Paperless-ngx 3.0.5; paperless-mcp-rbac 0.1.1; Valkey 9-alpine; PostgreSQL 18; Gotenberg 8.34; Apache Tika 3.2.3.0 |
| paperless-connect | 2.0.0 → 2.1.0 | paperless-mcp-rbac 0.1.1 |
| qdrant | 2.0.0 → 2.1.0 | Qdrant v1.19.0; qdrant-mcp-rbac 0.3.0 |
| qdrant-connect | 2.0.0 → 2.1.0 | qdrant-mcp-rbac 0.3.0 |
| qdrant-ingest | 2.0.0 | qdrant-ingest 0.3.0; Apache Tika 3.2.3.0 |

## [1.2.0] - 2026-10-24

### Added
- **mediawiki add-on** (`1.0.0`): a MediaWiki 1.43 knowledge base with Keycloak
  login and group sync, namespace-level access tiers, and the MediaWiki MCP
  Server, through which LibreChat works in the wiki as the signed-in user
  within the same tiers. Tier content, including uploaded files, stays out of
  search, listings, feeds and watchlist mails for everyone outside the tier,
  which the add-on's own `tests/run.sh` checks. The wiki image is published as
  `ghcr.io/fidonis/papaia-mediawiki:<MediaWiki version>-<add-on version>` by
  the `mediawiki-image` workflow. Requires papaia ≥ 1.3.0.
- **n8n add-on** (`1.0.0`): n8n workflow automation behind an oauth2-proxy
  Keycloak SSO gate. The engine is never published; only the webhook paths
  bypass the gate. The add-on ships no MCP server. Requires papaia ≥ 1.3.0.
- **`components` list in every add-on manifest**, naming the software an
  add-on bundles next to its own `version`. `tools/components.py` keeps the
  list equal to the image tags in `docker-compose.yml`, mirrors it into the
  commented image lines of `.env.example` and a generated table in each
  add-on README, and prints the add-on and component matrix and the
  version-bump check used at release-cut time. CI runs its check and tests.
  `AGENTS.md` documents the manifest key, the per-add-on version bump rules
  and the pin policy.
- **qdrant-ingest** prompts for `QI_EXT_PORT`, the published host port.

### Changed
- **Breaking, existing add-ons:** `paperless`, `paperless-connect`, `qdrant`,
  `qdrant-connect` and `qdrant-ingest` (all now `2.0.0`) scope their Docker
  bridge to the deployment, `${PAPAIA_PROJECT:-papaia}-<add-on>-net`, so two
  papAIa deployments on one host no longer share it. They declare
  `requires.addon_api: 2` and need papaia ≥ 1.3.0, the first core serving
  that generation (`papaia_compat` and each README now say so). A default
  single-stack host keeps the name `papaia-<add-on>-net`, so nothing has to
  be migrated there. The new `mediawiki` and `n8n` add-ons are built the same
  way.
- **qdrant-ingest** publishes its control-plane port by default, like the
  other add-ons: `HOST_IP:QI_EXT_PORT:8300` (`QI_EXT_PORT` defaults to `8300`,
  the host falls back to loopback when `HOST_IP` is unset). REST, MCP and the
  web interface share the port, and `QI_UI_PUBLIC_URL` may name it directly
  instead of a proxy host. Existing installs need no `.env` change; where
  `HOST_IP` is `0.0.0.0` the port is now reachable from the network, so keep
  it on a trusted interface or behind a firewall.

### Fixed
- The `qdrant-ingest` README no longer claims that `nomic-embed-text` is
  defined in the core LiteLLM configuration. The core ships no models, so an
  embedding model has to be added in the LiteLLM Admin UI first.
- The image lines of `paperless-connect/.env.example` and
  `qdrant-ingest/.env.example` named older images than Compose runs
  (`paperless-mcp-rbac` `0.1.0`, `qdrant-ingest` `0.1.1`).

### Add-on versions

| Add-on | Version | Components |
|---|---|---|
| mediawiki | 1.0.0 (new) | MediaWiki 1.43.11-1.0.0; MediaWiki MCP Server 0.19.0; MariaDB 11.8.9 |
| n8n | 1.0.0 (new) | n8n 2.36.6; oauth2-proxy v7.15.3; nginx 1.31-alpine; PostgreSQL 18 |
| paperless | 1.1.0 → 2.0.0 | Paperless-ngx 3.0.5; paperless-mcp-rbac 0.1.1; Valkey 9-alpine; PostgreSQL 18; Gotenberg 8.34; Apache Tika 3.2.3.0 |
| paperless-connect | 1.1.0 → 2.0.0 | paperless-mcp-rbac 0.1.1 |
| qdrant | 1.1.0 → 2.0.0 | Qdrant v1.19.0; qdrant-mcp-rbac 0.3.0 |
| qdrant-connect | 1.1.0 → 2.0.0 | qdrant-mcp-rbac 0.3.0 |
| qdrant-ingest | 1.1.0 → 2.0.0 | qdrant-ingest 0.3.0; Apache Tika 3.2.3.0 |

## [1.1.0] - 2026-09-04

### Added
- **qdrant-ingest add-on**, raised to image `0.3.0`, replacing the single
  hard-wired Qdrant instance and default embedding model with named
  connections (`connections.yaml`, API keys encrypted at rest) and a required
  `target.connection` per job. In-place upgrades need manual migration: set
  `QI_CONNECTIONS_SECRET`, drop the old `QI_QDRANT_*`/`QI_EMBEDDING_MODEL`
  variables, create `connections.yaml`, and add `target.connection` to every
  job (breaking change).

### Fixed
- **paperless-connect and qdrant-connect add-ons** no longer hardcode their
  MCP server's `SSL_CERT_FILE` to the local CA, which broke OIDC token
  verification behind a publicly-trusted Keycloak certificate. The cert path
  is now configurable via `PAPERLESS_MCP_SSL_CERT_FILE` /
  `QDRANT_MCP_SSL_CERT_FILE` (default empty).

## [1.0.0] - 2026-08-18

### Added
- **paperless add-on**, raised to Paperless-ngx 3.0.5, with Keycloak OIDC
  integration, local-CA certificate support for the add-on's OIDC calls,
  installer hints for the Keycloak client secret, and generated `addon_api`
  contract metadata.
- **paperless-connect add-on**, wiring an existing standalone Paperless-ngx
  instance into papaia instead of running a bundled one.
- **qdrant and qdrant-connect add-ons**, adding a self-hosted Qdrant vector
  database and a connector for an existing standalone instance, each with an
  OIDC/RBAC-secured MCP server for LibreChat.
- **qdrant-ingest add-on**, scheduled multi-source document ingestion into an
  existing Qdrant, including its operator web interface for managing ingest
  jobs.
- Add-on manifests declare a variable's type and whether it is a secret, so
  consuming tooling can render the right input control.

### Changed
- Renamed the "extension" concept to "add-on" across manifests, docs and
  directory names (breaking change).
- Dropped the homepage integration seam from add-on manifests.
