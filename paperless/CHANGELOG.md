# Changelog

All notable changes to the `paperless` add-on are documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

## [3.3.0] - 2026-12-30

### Changed
- **The model gateway is addressed as `model-gateway`** (contract generation 32,
  Fidonis/papaia#1009). The isolated network attaches `model-gateway`, and the
  language-model features call `PAPAIA_MODEL_GATEWAY_URL` plus `/v1`
  (`http://model-gateway:4000/v1`).
- Requires papaia 1.16.0 or later (contract generation 32).
- **One four-eyes rule.** The README, the answer of `person-export` (`review.note`) and
  the schema no longer say that a second person must review an export, release single
  documents, confirm a request or approve a pairing or a service account. These follow
  the installation's setting `approvals.four_eyes` (Fidonis/papaia#808): a second person
  while it is on (always in the profile `kritis`). While it is off, a request, a pairing
  or a service account is approved by the requester alone, audited as `selbstfreigabe`.
  The review of an export and the release of documents are a rule for the organisation,
  which neither the add-on nor the core checks.
- The knowledge-map entry `paperless.docs` carries German synonyms, example questions and
  delimitations next to the English ones, so that questions asked in German find the
  source. The manifest key and its shape are unchanged.
- PostgreSQL 18.7 and Valkey 9.2.2 run on the rebuilt images of 2026-12 with current packages
  of their base system. They are pinned as `18.7` and `9.2.2-alpine3.25`, because 3.2.0 pinned
  `18.7-trixie` and `9.2.2-alpine` with other digests and the core's bill of materials keeps
  one digest per tag. The server versions and the data directory are unchanged.
- Paperless-ngx 3.6.1 -> 3.6.3, two patch releases.

### Security
- The relay image `papaia-paperless-bridge` 0.2.1 -> 0.2.2 raises BusyBox to the release that
  fixes CVE-2026-124747.
- Known issue, unchanged: Gotenberg 8.40.0 and libxml2 (README, Document converters).

### Upgrade notes
- **Upgrade the core to 1.16.0 first.** An older core refuses this version before it
  changes anything (`missing generation 32`); the installed version keeps running there.
- **A host that still runs `paperless` 3.1.0 or older moves to 3.2.0 first**, on papaia 1.15.0.
  3.1.0 pinned `postgres:18.7` with an earlier digest, which the bill of materials of papaia
  1.16.0 cannot list next to the one of this version, so the upgrade of the core refuses it.
- An `.env` that sets `PAPERLESS_AI_LLM_ENDPOINT` or
  `PAPERLESS_AI_LLM_EMBEDDING_ENDPOINT` keeps its value. Remove a line that holds
  `http://litellm:4000/v1` to follow the gateway: agentgateway answers there as well while
  LiteLLM is off, but the name leads to LiteLLM itself while both run.
- Values saved on Paperless' settings page take precedence over the environment. Change an
  `http://litellm:4000/v1` saved there, for the chat endpoint or the embedding endpoint, to
  `http://model-gateway:4000/v1`.

## [3.2.0] - 2026-12-17

### Added
- **Typed answers.** Every operation of the catalog entry `paperless.documents` names
  the fields of its answer (`output_schema`), so papaia Flow and the assistant can use
  them without guessing.
- **Module roles `paperless-user` and `paperless-admin`.** Their holders, and only they,
  are on the gate's name list and reach Paperless through the MCP server. The tools also
  look for one of the roles in the person's token, so they refuse a person from the next
  token on after the role is withdrawn (README, Withdraw access). With an external identity
  provider the name list alone decides.
- **A tile in the module switcher** (`paperless.web`) for holders of these roles, at
  `PAPERLESS_PUBLIC_URL` or, when set, at `DOCUMENTS_HOST`.
- **Audit rows of the MCP server** in the core's audit store `papaia-audit`, as the
  source `mcp-paperless` (README, Audit).
- **Mein Bereich**: the rights of a person in the archive and, under "My data", counts
  and an export of what the person owns there (README, Personal area).
- **New operations** of the MCP server (paperless-mcp-rbac 0.3.1): `add_tags`,
  `remove_tags` and `list_custom_fields`; `search_documents` also filters by
  correspondent, document type, tags, time added and inbox.
- **Service accounts at the gate, read only.** A module's service account that two host
  accounts approved for Paperless passes the gate with `GET` and `HEAD`; every other method
  is refused and audited (README, Service accounts).
- **Retention guard**: `delete_document` refuses while a document's retention date lies
  ahead (README, Retention dates).
- **The sign-in client `paperless` comes from the core**: with the bundled Keycloak a new
  installation needs no import and no copied secret.

### Security
- Paperless-ngx 3.5.1 -> 3.6.1 (index `sha256:8e9c6b70…`), the newest release. It leaves
  195 of 405 CRITICAL and HIGH findings with a fix and adds none; 10 of the 14 CRITICAL
  ones are gone (Django, nltk and the MariaDB client).
- paperless-mcp-rbac 0.2.2 -> 0.3.1 (index `sha256:76fddfe7…`), which raises
  fastmcp, python-multipart, opentelemetry-api, joserfc and pydantic-settings to their
  first fixed versions.
- nginx 1.31.10-alpine-slim -> 1.31.11-alpine-slim (index `sha256:16e1ee26…`) for
  `paperless-gate`, and Valkey 9.2.1-alpine -> 9.2.2-alpine (index `sha256:ae04a502…`) for
  `paperless-broker`, both security releases.
- PostgreSQL 18.7 on the rebuilt image, now named `18.7-trixie` (index `sha256:768da55b…`);
  the server version and the data directory are unchanged.
- Known issue: Gotenberg 8.40.0 contains a Chromium and a libxml2 with published
  vulnerabilities (among them CVE-2026-6653, CRITICAL) and no fixed Gotenberg 8 exists yet.
  This was so in 3.1.0 as well. Keep mails and Office documents from strangers out of the
  archive until a fixed image is pinned (README, Document converters, with what
  `PAPERLESS_TIKA_ENABLED=0` does and does not switch off).
- The relay image `papaia-paperless-bridge` 0.2.1 no longer contains SQLite, which the relay
  never used (CVE-2026-119586, HIGH).
- Known issue: paperless-mcp-rbac 0.3.1, like 0.2.2, ships python-jose 3.5.0 with CVE-2026-85394
  (CRITICAL), for which no fixed version exists (Fidonis/paperless-mcp-rbac#38).

### Changed
- **OCR templates.** Paperless-ngx 3.6 fills fields from fixed regions of a page. Nobody but
  a superuser sees the feature until a group gets its permissions (*OCR template*).
  `transfer-ownership` hands a person's templates to the new owner, and `person-erase`
  refuses while the person owns one.
- `person-export` also names the values of the two new interface settings
  `tags.show_hierarchy` and `whats_new.last_seen_version`.
- **"What's new".** Paperless shows a dialog with its release notes after an update. It
  fetches them from `api.github.com` only for a person who has switched update checking on
  (README, Outbound traffic).
- **Document events need no settings of their own.** The core writes the receiver's
  address and the signing secret while papaia Flow is installed; the relay
  (`paperless-bridge` 0.2.1) always runs and sends nothing without a receiver. The
  Compose profile `events` is gone. Its image is
  `ghcr.io/fidonis/papaia-paperless-bridge:0.2.1` (index `sha256:e19a9fab…`,
  linux/amd64 and linux/arm64).
- `PAPERLESS_HTTP_PROTOCOL` is `https` by default, the scheme the platform's proxy serves.
- The sign-in client of a new installation admits one redirect address,
  `/accounts/oidc/keycloak/login/callback/` under `PAPERLESS_PUBLIC_URL`, not `*`.
- Requires papaia 1.14.0 or later (contract generation 24).

### Fixed
- The proxy reference (`integration/infra/nginx/paperless.conf`) and the manual secret steps
  set the gate headers with `proxy_set_header`. The headers-more directives used before
  crashed the proxy's workers next to the core's start gate (Fidonis/papaia#630).

### Upgrade notes
- **Move the documents out of the add-on's folder first.** By default they lie in
  `data/` of the installed version. An upgrade switches to the folder of the new version,
  where Paperless finds none of them: every download answers `404`. Before the upgrade,
  stop the add-on, move `data/media`, `data/export` and `data/consume` to a fixed place
  outside it and set `MEDIA_DIRECTORY`, `EXPORT_DIRECTORY` and `CONSUME_DIRECTORY` to
  absolute paths. papaia 1.14.0 refuses the upgrade until then.
- **Documents missing since an earlier upgrade**, for example from papaia-addons 1.5.0 to
  1.6.0, still lie in the folder of the older version. Do not delete that folder; the
  README has the steps to bring them back without overwriting newer ones (README, Where the
  documents are stored).
- **The first start rebuilds the search index.** Paperless-ngx 3.6 has a new index format;
  the start does this by itself, and the web interface answers only afterwards. Measured on
  an SSD with documents of two to three pages: 13 seconds for 10 000 documents, 42 seconds
  for 40 000, so about one minute for every 50 000. Longer documents and slower disks take a
  multiple of that. An archive that needs more than 15 minutes outlasts the health check's
  start period: `papaia-ctl` then reports Paperless as unhealthy while the rebuild goes on.
  Wait until `docker compose logs paperless` shows `[init-complete]` and start the add-on
  again.
- **Back up first.** The first start also changes the database (the tables of the OCR
  templates). Going back to Paperless-ngx 3.5.1 means restoring that backup.
- Tested on the same volumes from 3.5.1 to 3.6.1 (`tools/test_paperless_upgrade_live.py`):
  documents with their files, notes, custom fields and tags, search, users, groups and
  permissions are unchanged; so are the sign-in, the gate, every operation of the MCP
  server, the document events, the retention date at filing and the bridge jobs.
- **Upgrade the core to 1.14.0 first.** Core 1.13.0 refuses this version before it
  changes anything (`missing generation 24`); `paperless` 3.1.0 from papaia-addons 1.6.0
  keeps running there. With a checkout that already stands on the new release, go back
  with `git checkout v1.6.0` until the core is upgraded.
- **Give people a role.** Everyone who uses the archive through the chat, the workplace or
  Mein Bereich needs the realm role `paperless-user` or `paperless-admin`; run
  `papaia-ctl realm sync` after assigning them. Run it after withdrawing one, too: the
  tools refuse the person by themselves, Mein Bereich follows with the sync. Signing in to Paperless in the browser is
  not affected.
- **Check the sign-in client.** A client `paperless` made from the file of an earlier
  release has the redirect URI `*`. The realm hardening of the core removes that entry, and
  then nobody can sign in to Paperless in the browser. Set the exact addresses in Keycloak:
  the root URL, the redirect URI `/accounts/oidc/keycloak/login/callback/` and the post
  logout redirect URI (README, Register Keycloak clients). One with the redirect URI
  `<PAPERLESS_PUBLIC_URL>/*` keeps working.
- **Check `PAPERLESS_HTTP_PROTOCOL`.** An existing `.env` keeps its value. When it says
  `http` and `PAPERLESS_PUBLIC_URL` starts with `https://`, set it to `https`; otherwise
  Keycloak refuses the sign-in with `invalid_redirect_uri`.
- **Document events.** Remove `COMPOSE_PROFILES=events` from the add-on's `.env`. Without
  papaia Flow, empty `PAPERLESS_EVENTS_TARGET_URL` and `PAPERLESS_EVENTS_SECRET` as well.
- **Own proxy file.** If you copied the proxy reference or wrote the gate secret by hand,
  replace the headers-more directives in the Paperless location with the `proxy_set_header`
  lines of the new reference.
- **Approve the pairing for Mein Bereich**, when that profile is used: `papaia-ctl pairing
  approve --client papaia-me --audience mcp-paperless --effects r`.

## [3.1.0] - 2026-12-12

### Added
- **Health checks for every service.** `paperless` (the sign-in page, without
  following the redirect to the identity provider), `paperless-gate` (a
  loopback-only route `/__gate/health`), `paperless-broker`, `paperless-db`,
  `paperless-tika`, the relay and the bridge jobs; Paperless starts once its
  database and broker are healthy (README, Health).
- **Bridge jobs** (`paperless-bridge-jobs`, the add-on's package
  `papaia_bridge` in the Paperless image): create the groups of
  `PAPERLESS_BOOTSTRAP_GROUPS` that are missing; export the archive with
  Paperless' own exporter on a schedule (`PAPERLESS_EXPORT_INTERVAL_HOURS`,
  off by default) with checksums and a version file; run Paperless' sanity
  check on a schedule (`PAPERLESS_SANITY_INTERVAL_HOURS`, off by default).
- **Retention dates.** The date custom field "Retain until" is created at
  start; the operator's table `retention.yaml` (document type id: years, the
  format of paperless-mcp-rbac's `PAPERLESS_RETENTION_TABLE`) fills it when a
  document is filed and in a daily repair pass. A date is never changed or
  lowered, nothing is deleted. The same table and field are passed to the MCP
  server for its deletion check; paperless-mcp-rbac reads them from a release
  after 0.2.2 on, and 0.2.2, the release the add-on pins, ignores both.
- **Event `document.added`** on the catalog entry `paperless.documents`,
  delivered signed to papaia Flow by the relay `paperless-bridge` (profile
  `events`, off by default) after the action `events-setup`. The relay runs
  the add-on's own image `ghcr.io/fidonis/papaia-paperless-bridge:0.1.0`
  (index `sha256:f8a729a6…`, linux/amd64 and linux/arm64), signed with the
  release key and with a CycloneDX SBOM per platform as a signed
  attestation.
- **Requests of a person** (contract generation 15): `person-export` (what
  Paperless keeps about the person, and every document linked to her as a
  reference without title, content or original, for a second person's
  review; single documents in full only with a release file for one
  request of the core, claimed once, valid for at most 7 days; interface
  settings by an allow-list),
  `transfer-ownership` and `person-erase` with an erasure journal and
  receipt.
- **Restore** (contract generation 14): `erasure-replay` applies the erasure
  journal again in order; `post-restore` rebuilds the search index,
  retrains the classifier and runs the sanity check; errors it finds are
  reported (`PAPERLESS_POST_RESTORE_SANITY=fail` keeps the add-on stopped
  on them, opt-in).
- Action `sanity-check`: the sanity check's counts and, per document, its id
  and problem codes.
- **Language-model features** of Paperless reach the core's model gateway
  (`papaia-chat`, `papaia-embed`) on their own network, off by default.
- Records of processing for accounts, documents, notes, settings and
  history; OCR languages `deu+eng` for new installations; optional file name
  format settings.
- README: outgoing mail, outbound traffic and how to limit it, an external
  reverse proxy and identity provider, backup scope, platform integration.

### Changed
- The bridge services get named settings only, never the administrator's
  password or a client secret.
- With `AUTH_PROVIDER=external_oidc` the gate stays healthy while no name
  list exists.
- Paperless runs the add-on's post-consume script
  (`/opt/papaia-bridge/post-consume`) unless the `.env` sets
  `PAPERLESS_POST_CONSUME_SCRIPT`; without a retention table that lists a
  document type it does nothing.
- The bridge services get the web service's settings for the search
  index, classifier, file names and history from the same `.env`.

### Fixed
- The gate's nginx workers reach their temp files again (`/tmp` of
  `paperless-gate` is `0711`, not `0700`): the PDF viewer loads, and
  previews and downloads larger than the proxy buffers are no longer cut
  off.
- Gotenberg's Chromium gets a writable home, so HTML and mail conversion
  work with a read-only root file system.
- The Keycloak client `paperless` accepts the sign-out redirect to
  Paperless (`post.logout.redirect.uris: +`).

### Security
- Valkey 9.2.0-alpine -> 9.2.1-alpine for `paperless-broker` (index
  `sha256:89a978da…`, linux/amd64 and linux/arm64). Its libcrypto3, libssl3
  and openssl 3.5.10-r0 fix CVE-2026-107494 and CVE-2026-124709 (HIGH).
  CVE-2026-140044 in busybox, busybox-binsh and ssl_client 1.37.0-r31
  remains, as no Valkey 9.2 Alpine build ships 1.37.0-r32 yet; its entries
  in `security/exceptions.yaml` are countersigned by the security officer.
- paperless-mcp-rbac 0.2.1 -> 0.2.2 (index `sha256:61895240…`), a security
  release whose image raises `libc6` and `libc-bin` to exactly
  2.41-12+deb13u6 (CVE-2026-136270, HIGH), the fixed glibc of Debian 13, and
  `login.defs` and `passwd` to 1:4.17.4-2+deb13u1 (CVE-2026-135901, LOW).
  The server, its dependencies and the configuration stay as in 0.2.1. The
  add-on `paperless-connect` pins the same reference.
- Known issue: paperless-mcp-rbac 0.2.2, like 0.2.1, ships python-jose 3.5.0
  with CVE-2026-85394 (CRITICAL), for which Trivy names no fixed version.
  Replacing python-jose is tracked in Fidonis/paperless-mcp-rbac#38.

### Upgrade notes
- **Needs papaia 1.12.0.** papaia 1.11.0 lists Valkey 9.2.0-alpine and
  paperless-mcp-rbac 0.2.1 in its suite bill of materials and refuses another
  tag of a listed repository at `addon install` and at `start`, so a host on
  papaia 1.11.0 stays on 3.0.0. Upgrade the core first: on papaia 1.11.x,
  `papaia-ctl addon upgrade paperless` switches the configuration to 3.1.0
  before the image check refuses the new images, rolls nothing back and leaves
  the 3.0.0 containers unhealthy; such a host returns through the restore
  point that `addon upgrade` created. The contract generation stays 21.
- **Sign-out (existing installations).** The client file is imported on
  install only. Add `+` under *Clients → paperless → Settings → Logout
  settings → Valid post logout redirect URIs*, or run
  `kcadm.sh update clients/<id> -r papaia -s 'attributes."post.logout.redirect.uris"=+'`.
  Without it, sign-out ends on Keycloak's error page as before.
- **Nothing new runs by default.** The scheduled export, the scheduled
  sanity check and the relay stay off until their settings are set; the
  bridge jobs only create missing groups and the empty retention field, and
  the post-consume script does nothing without a retention table.
- **Own post-consume script.** If the `.env` sets
  `PAPERLESS_POST_CONSUME_SCRIPT`, it keeps running instead of the add-on's;
  call `/opt/papaia-bridge/post-consume` from it to fill retention dates on
  filing.
- **Retention table.** Keep it outside the add-on directory (an update
  replaces the shipped `retention.yaml`) and set
  `PAPERLESS_RETENTION_TABLE_FILE`.
- **Events.** After `COMPOSE_PROFILES=events` and the settings, run
  `papaia-ctl addon run paperless events-setup`; run it again after an
  upgrade, so the workflow sends `added` and event ids stay unique across
  restores.
- **Restore.** `post-restore` reindexes and retrains after a restore and
  reports the sanity check's errors without stopping the add-on (default
  `report`); set `PAPERLESS_POST_RESTORE_SANITY=fail` to keep it stopped on
  them. For a large archive raise `PAPERLESS_LIFECYCLE_MEM_LIMIT` (default
  `2g`), the memory the index rebuild and the classifier get there.
- **Person export.** By default no title, content or original of any
  document is exported (a document's owner in Paperless is whoever filed
  it); see README, Requests of a person, for assembling the copy after
  review.
- **Accounts made from the gate's header** (a person who uses Paperless only
  through the MCP server) have no sign-in link; `person export|erase` does not
  find them with the core of release 1.12. Delete such an account in
  Paperless by hand (README, Known limitations).

## [3.0.0] - 2026-12-06

### Added
- **papaia-work.** `attach` names the workplace's backend `papaia-work-bff`.
  `papaia-ctl` attaches it, like `librechat`, to
  `<project>-paperless-front`, whose only add-on member is `paperless-mcp`,
  never to `papaia-paperless-net`. papaia-work reaches the MCP server
  (`mcp-paperless`) by token exchange once a pairing is confirmed, for reading
  for example with `papaia-ctl pairing approve --client papaia-work --audience
  mcp-paperless --effects r` (README).

### Changed
- **Breaking:** the add-on and its catalog entry `paperless.documents` declare
  contract generation 21 (`requires.addon_api: [21]`, `papaia_compat:
  ">=1.11.0"`); the add-on needs papaia 1.11.0 or newer.

### Upgrade notes
- Needs papaia 1.11.0 or newer; suite 1.11.0 admits `paperless`
  `>=3.0.0,<4.0.0`. Suite 1.10.1 keeps `>=2.0.0,<3.0.0`, so a host on papaia
  1.10.1 stays on 2.2.1 until the core is upgraded.
- Images, configuration, the gate, the networks and the volumes are
  unchanged.

## [2.2.1] - 2026-12-02

### Security
- PostgreSQL 18.7 is pinned to the image index that upstream re-published on
  2026-11-26 (`sha256:64c8b0d3…`). That index adds only a new linux/riscv64
  build; the linux/amd64 and linux/arm64 images are the ones of 2026-11-24, so
  the scan finds the same 28 findings with a fix, and their entries in
  `security/exceptions.yaml` move to the new digest without a later expiry.
- paperless-mcp-rbac 0.2.0 -> 0.2.1, a security release whose image raises
  `libssl3t64`, `openssl` and `openssl-provider-legacy` to exactly
  3.5.10-1~deb13u1 (CVE-2026-107494 and CVE-2026-124709, HIGH; DSA-6682-1),
  the fixed OpenSSL of Debian 13. The base image, the dependencies and the
  configuration stay as in 0.2.0. The add-on `paperless-connect` pins the same
  reference.

## [2.2.0] - 2026-12-01

### Security
Every moved image was scanned on linux/amd64 and linux/arm64 (Trivy
vulnerability database of 2026-11-25); what remains is listed one by one in
`security/exceptions.yaml`. Every image default is now pinned by tag and image
index digest.
- Paperless-ngx 3.0.5 -> 3.5.1, the newest release. 3.0.5 is the newest 3.0
  release and is built on Debian 13.5 (624 findings with a fix); 3.5.1 leaves
  206 CRITICAL and HIGH findings with a fix (the Debian and Python packages of
  the upstream build), none of which a newer build ships yet.
- Gotenberg 8.34 -> 8.40.0, the newest 8.x release; 8.34 has no patch
  release, and Chromium fixes arrive only with new Gotenberg releases.
  Gotenberg 9 is a major step and is not taken here. Its Chromium
  156.0.8078.79 has 109 further HIGH findings fixed in later Debian Chromium
  builds that no Gotenberg 8 release ships; each is listed in
  `security/exceptions.yaml` for at most 14 days, until the move to
  Gotenberg 9 in papaia-addons 1.4.1. The converter has no published
  port, sits on its own internal network without egress and loads nothing
  but `file:///tmp`.
- Apache Tika 3.2.3.0 -> 3.4.0.0, the same reference as in the add-on
  `qdrant-ingest`. 3.4.0.0 has no CRITICAL or HIGH finding (3.2.3.0: 15 with a
  fix).
- PostgreSQL 18 -> 18.7 on the current digest of that tag (rebuilt
  2026-11-24): it removes the Kerberos and zlib findings; the Go runtime of
  `gosu` and zstd remain. No newer 18.x release exists.
- Valkey 9-alpine -> 9.2.0-alpine. Its OpenSSL 3.5.9-r1 has one HIGH
  finding since 2026-12-01, CVE-2026-124709 (a denial of service of the QUIC
  server of OpenSSL), fixed in 3.5.9-r2 but in no Valkey image yet
  (9.2.1-alpine neither); it is listed in `security/exceptions.yaml` for at
  most 14 days. The broker serves neither TLS nor QUIC.
- `paperless-gate` runs nginx 1.31.10-alpine-slim, which carries no libxml2:
  the alpine variant of the same release ships libxml2 2.13.9-r3 with six
  HIGH findings that have a fix (CVE-2026-11979, CVE-2026-86138,
  CVE-2026-86139, CVE-2026-86140, CVE-2026-86142, CVE-2026-86143), also in
  its current rebuild. The gate needs only the nginx core and the busybox
  tools of the image. Its OpenSSL 3.5.9-r1 has the same QUIC finding
  CVE-2026-124709, which no nginx image fixes yet; it is listed in
  `security/exceptions.yaml` for at most 14 days. The gate listens on plain
  HTTP only.
- paperless-mcp-rbac 0.1.1 -> 0.2.0, on a fixed base image and dependency set
  (Authlib, PyJWT, anyio, certifi, cryptography and others raised for known
  vulnerabilities).
- The document converters send no requests any more. An HTML document sent
  to Gotenberg's Office route made LibreOffice fetch a style sheet it named,
  from any address Gotenberg reached (the add-on network, the metadata
  address, the internet); a webhook or `downloadFrom` named in a request was
  called as well. Now:
  - Gotenberg starts with `--chromium-allow-list=^file:///tmp/.*` and
    `--libreoffice-allow-list=^file:///tmp/.*` (anchored; before: Chromium
    only, unanchored), `--chromium-deny-private-ips`,
    `--chromium-deny-public-ips`, `--libreoffice-deny-private-ips`,
    `--libreoffice-deny-public-ips`, `--webhook-disable` and
    `--api-disable-download-from` (all `true`); JavaScript stays off. Every
    flag exists in 8.40.0 (README, "Document converters").
  - `paperless-gotenberg` and `paperless-tika` each leave
    `papaia-paperless-net` for their own network with `internal: true`
    (`<project>-paperless-gotenberg-net`, `<project>-paperless-tika-net`),
    shared only with `paperless`: no egress, no path to the database,
    Valkey or the other converter.
  - Both run as the image's unprivileged user (Gotenberg `1001`, Tika
    `35002`), with `cap_drop: [ALL]`, `no-new-privileges`, a read-only root
    file system with a tmpfs `/tmp`, and limits sized from a measured
    conversion run (Gotenberg `2g` and 512 processes for a peak of 450 MiB
    and 202; Tika `1536m` and 256 for 308 MiB and 50). Gotenberg reports its
    health.
  - Tika sent no request for any test document even next to the probes;
    its network keeps it that way.
  `security/exceptions.yaml` is unchanged.

### Added
- `exposes:` entry `paperless.documents` (contract generation 7): the MCP
  server described once, with its 17 operations (every tool of
  paperless-mcp-rbac plus `describe_access` and `check_access`), their
  effects, input schemas and data classes, the backup items of the add-on's
  volumes, its personal data categories and the exit export
  (`schemas/paperless-export-1.json`). The core renders the platform catalog
  from it and creates the resource-server client `mcp-paperless`, its
  audience mapper on the `librechat` client and the chat entry
  `mcp-paperless` (README, "Catalog entry").
- `paperless-gate`: stock nginx in Paperless' network namespace on port 8001.
  A request reaches Paperless only with the secret of one of its two callers
  in `X-Papaia-Gate`, the proxy (secret written by papaia-ctl) or the MCP
  server (secret generated by the gate into the new volume
  `paperless-gate-mcp`); `X-Papaia-Remote-User` passes only for the MCP
  server and only for a name on the list the core's realm sync writes, so
  Paperless creates no account for an unknown name (README, "Paperless behind
  its gate").
- `PAPERLESS_ALLOWED_HOSTS` (default `paperless`): the host names Paperless
  accepts besides the one in `PAPERLESS_PUBLIC_URL` and `localhost`.

### Changed
- **Breaking:** the add-on requires papaia 1.10.0 (`requires.addon_api:
  [12]`, `papaia_compat: ">=1.10.0"`), which writes the proxy's gate secret and
  the name list and renders the catalog entry, and paperless-mcp-rbac 0.2.0,
  which sends its gate secret.
- **Breaking:** Paperless listens on its container's loopback only and no
  service of the add-on publishes a port; `PAPERLESS_EXT_PORT` is gone. The
  browser reaches Paperless through the proxy host, the MCP server through
  the gate (`PAPERLESS_MCP_PAPERLESS_URL=http://paperless:8001`).
- LibreChat joins only the new network `<project>-paperless-front`, shared
  with the MCP server, instead of `papaia-paperless-net`.
- The knowledge source `paperless.docs` reaches the archive over the chat
  entry `mcp-paperless` (an `access` path with the key tools
  `search_documents` and `get_document`, which the core checks against
  `paperless.documents`).

### Removed
- `integration/ai/librechat/librechat.yaml`,
  `integration/infra/keycloak/librechat-audience-mapper.json` and
  `integration/infra/keycloak/mcp-paperless.json`: the core generates the chat
  entry, the audience mapper and the client from `exposes:`. The chat entry
  is now named `mcp-paperless` instead of `Paperless`.
- `KC_MCP_PAPERLESS_CLIENT_SECRET`, which the bearer-only client never used.

### Upgrade notes
- Upgrade the core to papaia 1.10.0 first; older cores refuse the add-on.
  The core writes the proxy's gate secret and the name list
  (`papaia-ctl realm sync`, also run on every `start`), and the proxy host
  now points at the gate (`paperless:8001`).
- paperless-mcp-rbac 0.2.0 refuses input outside the input schemas of the
  catalog entry instead of correcting it, for example a `page_size` above 100
  (clamped before), an `ordering` that is no field name or a `created` that is
  no date. `get_notes`, `add_note` and `upload_document`, which failed on every
  call with 0.1, answer `{id, notes}` and `{task_id}`; `download_document`
  returns the file in base64 (hex before). The parameters of the tools are
  unchanged.
- `PAPERLESS_EXT_PORT` is no longer read and can be removed from the add-on's
  `.env`; a bookmark or script that used the published port goes through the
  proxy host instead.
- With an external identity provider: create the client `mcp-paperless` and
  its audience mapper by hand as before, and rename a `Paperless` entry of a
  hand-maintained `librechat.yaml` to `mcp-paperless` (README, step 4).
- From 3.5.0 on, with `PAPERLESS_URL` set, Paperless accepts only that host
  name and `localhost`. The add-on adds `paperless`, the name under which
  `paperless-mcp` reaches it, so the MCP server keeps working. If you set
  `PAPERLESS_ALLOWED_HOSTS` in `.env`, keep `paperless` in the list; never
  use `*`.
- Paperless-ngx applies its database migrations from 3.0.5 to 3.5.1 on the
  first start (3.5.0 replaces the tag tree storage with an adjacency list);
  the existing `paperless-data` and `paperless-pgdata` volumes are used as
  they are. A downgrade to 3.0.5 afterwards is not supported, so take a
  backup (`document_exporter`) first if a rollback must stay possible.
- Tested upgrade path: 3.4.2 to 3.5.1 on the same volumes with the add-on's
  compose file (`tools/test_paperless_upgrade_live.py`). Documents with their
  original and archive files, notes, custom field values, the tag tree,
  full-text search, users, groups, object permissions and the gate came
  through unchanged. Upgrades from older releases, such as 3.0.5 of the
  previous add-on version, were not tested; the backup with
  `document_exporter` before the step stays recommended.
- Other changes of Paperless-ngx 3.5 (upstream release notes): bulk actions
  run in the background, expired sessions are cleared automatically, OCR
  arguments that Paperless sets itself are ignored in `PAPERLESS_OCR_USER_ARGS`,
  and the file name filter of scheduled workflows uses a PostgreSQL-compatible
  pattern.
- Apache Tika 3.4: tika-server runs on Java 17 (in the image), caps
  `multipart/form-data` uploads at 50 MB by default, limits embedded
  documents to a depth of 20 and measures the zip-bomb ratio (1000) across
  the whole document. Image user, port and start command are unchanged; Tika
  keeps no data.
- The document converters move to two new internal networks,
  `<project>-paperless-gotenberg-net` and `<project>-paperless-tika-net`.
  `docker compose up` (`papaia-ctl addon start paperless`) creates them and
  reconnects the containers; there is no data step. Nothing else may call
  Gotenberg or Tika: a service of your own that used them on
  `papaia-paperless-net` loses that path. Gotenberg ignores webhook headers
  and `downloadFrom` from now on.
- Gotenberg and Tika run read-only as their image's unprivileged user with
  process and memory limits (README, "Document converters"); a host that
  converts very large documents may need a higher `mem_limit` in an
  override.
- The new volume `paperless-gate-mcp` holds only the MCP server's gate
  secret; the other volumes, users and capabilities are unchanged.
- Paperless-ngx 3.2 changed the automatic matching of correspondents, storage
  paths and labels (a minimum match threshold); suggestions can differ for
  new documents.
- PostgreSQL and Valkey keep their major versions, so their volumes start
  unchanged.

## [2.1.0] - 2026-11-28

### Added
- A knowledge source `paperless.docs` for the core's knowledge-map profile
  (add-on API 6, papaia 1.9.0 or newer). Older cores ignore it.
- `TIMEZONE` and `PAPERLESS_MCP_HOST` are documented in `.env.example`.

### Changed
- The README states that `paperless` and `paperless-connect` are mutually
  exclusive: both register the same Keycloak client, LibreChat MCP entry
  and service name.

## [2.0.0] - 2026-10-24

### Added
- `components` in the manifest, naming the software the add-on bundles
  (Paperless-ngx 3.0.5, paperless-mcp-rbac 0.1.1, Valkey 9-alpine,
  PostgreSQL 18, Gotenberg 8.34, Apache Tika 3.2.3.0).

### Changed
- **Breaking:** the Docker bridge is scoped to the deployment,
  `${PAPAIA_PROJECT:-papaia}-paperless-net`, so two papAIa deployments on one
  host no longer share it. The add-on declares `requires.addon_api: 2`.

### Upgrade notes
- Needs papaia 1.3.0 or newer, the first core serving add-on API 2.
- A default single-stack host keeps the network name `papaia-paperless-net`,
  so nothing has to be migrated there. Where `PAPAIA_PROJECT` is not
  `papaia`, the network is renamed; an attachment wired by hand has to use the
  new name (`papaia-ctl` writes it for you).

## [1.1.0] - 2026-09-04

### Changed
- No change to the add-on itself; the version moved with catalog release 1.1.0.

## [1.0.0] - 2026-08-18

### Added
- Paperless-ngx 3.0.5 with Keycloak OIDC login, local-CA certificate support
  for the add-on's OIDC calls, installer hints for the Keycloak client secret
  and the OIDC/RBAC MCP server for LibreChat.
- Manifest metadata declaring each variable's type and whether it is a secret,
  so installer UIs render the right input control.

### Changed
- The homepage integration seam is gone from the manifest.
