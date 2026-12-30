# Changelog

All notable changes to the `mediawiki` add-on are documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

## [1.3.0] - 2026-12-29

### Added
- **Template for the workplace.** *Record knowledge* interviews a person, one question at a
  time, and writes a wiki page from the answers once the person confirms. Search hints for the
  wiki server ship in `integration/work/`.

### Changed
- The knowledge-map entry `mediawiki.wiki` carries German synonyms, example questions and
  delimitations next to the English ones, so that questions asked in German find the
  source. The manifest key and its shape are unchanged.
- MediaWiki MCP Server 0.25.0 -> 0.27.0. `get-file-data` returns the text layer of PDF and
  DjVu files page by page, and the server no longer sends a sign-in token through a redirect
  to another address.

### Fixed
- Signing in works with an identity provider whose name ends in `.localhost`, as on a local
  installation. The start script forwards the port of the issuer's address to the proxy; port
  80 cannot be forwarded (#197).

### Security
- The wiki image is built on MediaWiki 1.43.15 (base image `docker.io/library/mediawiki:1.43.15`,
  index `sha256:e4d8bd8d9ae30e39ede27f015e85e75f554b2562081db5334dfbffc9658d480d`) instead of
  1.43.13. The security release 1.43.14 on the way fixes CVE-2026-151259, CVE-2026-151261,
  CVE-2026-151274, CVE-2026-151277, CVE-2026-151278, CVE-2026-151279, CVE-2026-151280,
  CVE-2026-151288, CVE-2026-151291, CVE-2026-151292 and CVE-2026-151294 (MediaWiki's
  [release notes](https://www.mediawiki.org/wiki/Release_notes/1.43)).
- The OAuth extension moves to a newer commit of its REL1_43 branch, which fixes CVE-2026-132725
  and CVE-2026-151293. The other extensions keep their commits.
- The base image carries every Debian package the wiki image raised itself so far, in the same
  version, so the image raises none any more. The upgrade of `symfony/yaml` to 5.4.57 stays:
  MediaWiki 1.43.15 still names 5.4.56.

### Upgrade notes
- **The wiki moves to MediaWiki 1.43.15**, image tag `1.43.15-1.3.0`. The first start of the new
  container runs MediaWiki's database update, as after every image change; from 1.43.13 to 1.43.15
  the schema does not change. The wiki answers once the log says `ready`. The configuration is
  unchanged.
- **Signing in with a password kept in the wiki costs more computing time**, about 0.1 seconds per
  login: MediaWiki 1.43.15 raises the cost of its password hashing (PBKDF2 with 220,000 rounds
  instead of 30,000). This concerns the local administrator and the service account other add-ons
  use, not signing in through Keycloak. Stored passwords stay valid; nothing has to be done.
- The template *Record knowledge* needs papaia 1.16.0 and papaia-work 0.6.0. An administrator
  of the workplace sets it up once (README, Fill the wiki through interviews).
- Needs papaia 1.16.0: an earlier core lists the wiki image 1.43.13-1.2.2 and the MCP server
  0.25.0 in its suite bill of materials and refuses another tag of a listed repository, so a
  host on it stays on 1.2.2.

## [1.2.2] - 2026-12-17

### Fixed
- Signing in works with a wiki in another language than English. With `MW_LANG=de` the wiki
  named its callback `index.php/Spezial:PluggableAuthLogin`, which Keycloak refused with
  "Invalid parameter: redirect_uri". The wiki now sends the English address the client names,
  in every language; all other special pages keep their names. Signing in through the MCP
  server was affected as well (#194).

### Changed
- The access checks also run with a German wiki, and a new check signs in with and without the
  automatic redirect and through the MCP server.

### Security
- The wiki image raises `passwd` and `login.defs` to 1:4.17.5-0+deb13u1 (CVE-2026-150246,
  HIGH; DSA-6714-1), and the kernel headers `linux-libc-dev` to 6.12.122-1 (CVE-2026-145924,
  CRITICAL, and 14 HIGH). No build of the base image carries them yet. MediaWiki 1.43.13, the
  commits of the extensions and every other Debian package stay as in 1.2.1. The extensions
  name their PHP libraries by range, so the build takes two newer ones: `firebase/php-jwt`
  7.3.1 (7.3.0 before) and `composer/installers` 2.4.0 (2.3.0 before).
- MariaDB 11.8.10 on the rebuilt image, now named `11.8.10-noble` (index `sha256:2b25eed0…`),
  which carries the fixed glibc (CVE-2026-136270, HIGH). The server version and the database
  volume are unchanged.

### Upgrade notes
- Needs papaia 1.14.0: an earlier core lists the wiki image 1.43.13-1.2.1 in its suite bill of
  materials and refuses another tag of a listed repository, so a host on it stays on 1.2.1.
- Configuration, ports, networks, the user and the database volume are unchanged.
- The client `mediawiki` in Keycloak needs no change. Addresses with `Spezial:` that were added
  to it because of #194 can stay or go, as long as the English ones are there.

## [1.2.1] - 2026-12-12

### Changed
- MediaWiki MCP Server 0.21.0 -> 0.25.0 (index
  `sha256:90b45cbc7f98294a3074a79dd910a803f7accd7935b49b8d63f82ba46207f7fc`).
  A caller whose sign-in lacks the rights of a write tool is no longer offered
  that tool, and the server's instructions name the tools the caller lacks
  the rights for. The breaking changes of 0.22.0 concern the NeoWiki tools,
  which the add-on's wiki does not offer.
- MariaDB 11.8.9 -> 11.8.10 (index
  `sha256:f9c8e1499321d4fef75cd16828bfa6e64a108710ab50c27a27e27812f22afc24`),
  a patch release of the same line.

### Security
- The wiki image is built on MediaWiki 1.43.13 (base image
  `docker.io/library/mediawiki:1.43.13`, index
  `sha256:37070403ae62f77add55017a7692d9e4e1d068128f002d2ac91e278b2ffd8bd2`)
  instead of 1.43.11.
- The wiki image raises the fixed Debian 13 packages that this base digest
  does not carry yet, each to exactly the fixed version: `libc6`, `libc-bin`,
  `libc-dev-bin` and `libc6-dev` to 2.41-12+deb13u6 (CVE-2026-136270, HIGH),
  `linux-libc-dev` to 6.12.121-1 (CVE-2026-139281, CRITICAL, and 163 HIGH
  kernel CVEs), and `apache2`, `apache2-bin`, `apache2-data` and
  `apache2-utils` to 2.4.72-1~deb13u1 (CVE-2026-137827, CRITICAL;
  CVE-2026-121991, CVE-2026-130807, CVE-2026-138782 and CVE-2026-141404,
  HIGH). The upgrades of `libzstd1`, `libssl3t64`, `openssl` and
  `openssl-provider-legacy` stay, as 1.43.13 still ships the unfixed
  versions; the extensions and the vendor upgrade of `symfony/yaml`
  (MediaWiki 1.43.13 still names 5.4.56) stay as in 1.2.0. No other package
  is added or upgraded.
- The build stage uses Composer 2.11.3 (`docker.io/library/composer:2.11.3`,
  index
  `sha256:7300b1d7254fa3d1db0d6b30f006f7898fc768f28db6720607cb66e59566032f`)
  instead of 2.8.12. The vendor directory of MediaWiki 1.43.13 is written by
  Composer 2.11 (plugin API 2.11.0) and records a `published-time` per
  package. Composer 2.8 does not know that field and drops it from every
  entry of `vendor/composer/installed.json` when it installs the
  `symfony/yaml` pin, so the image contents check saw every unpinned package
  as changed. Composer only runs in the build stage and is removed before the
  image is finished.
- The image of this version is published as
  `ghcr.io/fidonis/papaia-mediawiki:1.43.13-1.2.1` (index
  `sha256:cebb028fd1a584f8fc26977b29bf3fe34f895b4c6ec9a21f546fda78ddab97e6`,
  linux/amd64 and linux/arm64), signed with the release key and with a
  CycloneDX SBOM per platform as a signed attestation, and is the default
  of `MEDIAWIKI_IMAGE`.
- The exception entries of MariaDB 11.8.9 (28) and of the MCP server 0.21.0
  (35) move to the digests of 11.8.10 and 0.25.0 after a review against
  their scans; the security officer countersigned them.

### Upgrade notes
- Needs papaia 1.12.0: papaia 1.11.0 lists the wiki image 1.43.11-1.2.0,
  MariaDB 11.8.9 and the MCP server 0.21.0 in its suite bill of materials and
  refuses another tag of a listed repository, so a host on papaia 1.11.0
  stays on 1.2.0.
- Configuration, ports, networks, the user and the database volume are
  unchanged.

## [1.2.0] - 2026-12-06

### Added
- **papaia-work as an MCP client.** The start script of the MCP server adds
  papaia-work's callback `<WORK_PUBLIC_URL>/api/v1/mcp/oauth/callback` to the
  redirects it allows (`MEDIAWIKI_MCP_ALLOWED_REDIRECTS`), so the workplace
  registers with the MCP server and each person signs in to the wiki and
  consents once, as in LibreChat. `papaia-ctl` passes the core's
  `WORK_PUBLIC_URL` to the add-on; without the core it is set in the add-on
  `.env`, and an empty value allows no papaia-work callback (README section
  "papaia-work").

### Changed
- The image tag follows the add-on version: the image of this version is
  published as `ghcr.io/fidonis/papaia-mediawiki:1.43.11-1.2.0` (index
  `sha256:d6d86876ff83eaacd000f45e686a736ae14db3166f8fdfd53b9b3c61b858ec9c`,
  linux/amd64 and linux/arm64), built from the same sources as
  `1.43.11-1.1.2` (base image, Composer, extensions, Debian security upgrades
  and the vendor upgrade of `symfony/yaml` unchanged), signed with the release
  key and with a CycloneDX SBOM per platform as a signed attestation, and is
  the default of `MEDIAWIKI_IMAGE`.

### Upgrade notes
- New optional variable `WORK_PUBLIC_URL` in the add-on `.env`. With papaia
  1.11.0, `papaia-ctl` passes the core's value, so nothing is to be done by
  hand; a changed value takes effect with the next `papaia-ctl addon start
  mediawiki`. Ports, networks, user and the database volume are unchanged.

## [1.1.2] - 2026-12-04

### Security
- The wiki image raises `libssl3t64`, `openssl` and `openssl-provider-legacy`
  to exactly 3.5.10-1~deb13u1 (CVE-2026-107494 and CVE-2026-124709, HIGH;
  DSA-6682-1), the fixed OpenSSL of Debian 13. The base digest of MediaWiki
  1.43.11 carries 3.5.9-1~deb13u1 and no rebuilt upstream image exists yet,
  so the image takes the fix itself, as for `libzstd1`. The base image,
  Composer, the extensions, the `libzstd1` upgrade and the vendor upgrade of
  `symfony/yaml` stay as in 1.1.1; no other package is added or upgraded. The
  image is published as `ghcr.io/fidonis/papaia-mediawiki:1.43.11-1.1.2` (index
  `sha256:2288727de3b45138ac40c130457360cfc0c18f3e88c0983a8d924e540bbab016`,
  linux/amd64 and linux/arm64), signed with the release key and with a
  CycloneDX SBOM per platform as a signed attestation, and is the default of
  `MEDIAWIKI_IMAGE`.

## [1.1.1] - 2026-12-01

### Security
- The wiki image is rebuilt on the current digest of MediaWiki 1.43.11, the
  newest 1.43 release (Debian 13.8, rebuilt upstream on 2026-11-24), and
  Composer 2.8.12, the newest 2.8 release, both now pinned by tag and image
  index digest. The base digest already carries the fixed Kerberos libraries,
  `zlib1g` and `linux-libc-dev`; `libzstd1` is raised to exactly
  1.5.7+dfsg-1+deb13u1 (CVE-2026-124851, HIGH), the only Debian package of the
  image with a published fix that the base digest does not carry. No other
  package is added or upgraded. The image is published as
  `ghcr.io/fidonis/papaia-mediawiki:1.43.11-1.1.1` (index
  `sha256:93fbd24a589f09f2242c479cdfce1d399f16b0feec50b102980c7a2a1fa2342c`,
  linux/amd64 and linux/arm64), signed with the release key and with a
  CycloneDX SBOM per platform as a signed attestation, and is the default of
  `MEDIAWIKI_IMAGE`.
- The image raises `symfony/yaml` in the vendor directory of MediaWiki core
  from 5.4.52 to exactly 5.4.57, the newest 5.4 release (CVE-2026-109413,
  HIGH, fixed in 5.4.54). MediaWiki 1.43.11 ships 5.4.52, so the image takes
  the fix itself instead of excepting it: `image/core-vendor.lock` holds the
  package entry with its dist reference and archive checksum, and the build
  installs it from there with Composer (no other repository, no dev packages,
  scripts or plugins; Composer is removed in the same layer). Core's
  `composer.json` names the same version, so update.php's check of the vendor
  directory passes on every start. No other vendor package changes;
  `tests/image_contents.sh` checks that against the base image on every image
  build.
- MediaWiki MCP Server 0.21.0 and MariaDB 11.8.9 stay and are now pinned by
  tag and image index digest. MariaDB 11.8.9 is the newest 11.8 release; its
  findings are in the Go runtime of `gosu`, fixed in no MariaDB 11.8 image.
  The remaining findings of the MCP server (undici, brace-expansion in the
  bundled Node.js dependencies) are fixed upstream, but no MediaWiki MCP
  Server release ships the fixes yet; they stay listed in
  `security/exceptions.yaml`. Since 2026-12-01 its OpenSSL 3.5.9-r0 also has
  CVE-2026-124709 (a denial of service of the QUIC server of OpenSSL), fixed
  in 3.5.9-r2. 0.22.0, the newest release, ships neither that nor the Node.js
  fixes, so 0.21.0 stays and the finding is listed as well; the server speaks
  plain HTTP behind the wiki's `/mcp` proxy.

### Upgrade notes
- Configuration, environment, ports, networks, user and the database volume
  are unchanged; only the images change.

## [1.1.0] - 2026-11-28

### Added
- A service account other add-ons use over the API. `MW_SERVICE_LOGIN`
  (`<user>@<app>`, default `PapaiaService@service`) names it and
  `MW_SERVICE_PASSWORD` (generated on install) is its bot password. On every
  start the entrypoint creates the account without a main password, keeps the
  bot password equal to the `.env` value and removes it when the value is
  empty. Add-ons that require `mediawiki` read both values through `exports`
  on cores serving add-on API 4 (papaia 1.9.0 or newer). See README, "Service
  account".
- `integration.keycloak.client_secrets`: a core serving add-on API 4 creates
  the wiki's Keycloak client `mediawiki` on `addon start` and `start`, with
  the secret from `KC_MEDIAWIKI_CLIENT_SECRET` and the root URL from
  `MW_SERVER`. The secret is generated on install instead of being copied from
  Keycloak.
- A knowledge source `mediawiki.wiki` for the core's knowledge-map profile
  (add-on API 6, papaia 1.9.0 or newer). Older cores ignore it.

### Changed
- MediaWiki MCP Server 0.19.0 → 0.21.0.
- The wiki image is published as `1.43.11-1.1.0`; its content is the same as
  `1.43.11-1.0.0`.

### Fixed
- The MCP server trusts the papaia local CA (`NODE_EXTRA_CA_CERTS`, cleared for
  an external identity provider like `MW_OIDC_CA_FILE`) and resolves
  `host.docker.internal` on Linux hosts, so `get-file-data` no longer stops at
  the certificate of the wiki's https port. The download itself still fails
  with HTTP 403; see "Known limitations" in the README.
- A certificate of the https port that fails verification only on the name
  constraints of a local CA from papaia 1.9.0 or later is kept instead of being
  reissued on every start. The entrypoint warns and names the host names that
  CA signs for; any other name goes through the reverse proxy. A mounted
  `local-ca.crt` without a readable `local-ca.key` is reported as such.

### Upgrade notes
- `papaia-ctl addon upgrade mediawiki` (papaia 1.9.0 or newer) generates
  `MW_SERVICE_PASSWORD`. Without a value the service account gets no bot
  password and other add-ons cannot sign in with it.
- An installation keeps its `KC_MEDIAWIKI_CLIENT_SECRET`. With a core older
  than 1.9.0 the client is not created for you: import
  `integration/infra/keycloak/mediawiki.json` by hand and copy the client's
  secret over the generated value.

## [1.0.0] - 2026-10-24

### Added
- A MediaWiki 1.43 knowledge base with Keycloak login and group sync,
  namespace-level access tiers, and the MediaWiki MCP Server, through which
  LibreChat works in the wiki as the signed-in user within the same tiers.
- Tier content, including uploaded files, stays out of search, listings, feeds
  and watchlist mails for everyone outside the tier. The add-on's own
  `tests/run.sh` checks this.
- The wiki image is published as
  `ghcr.io/fidonis/papaia-mediawiki:<MediaWiki version>-<add-on version>` by the
  `mediawiki-image` workflow.
- `components` in the manifest (MediaWiki 1.43.11-1.0.0, MediaWiki MCP Server
  0.19.0, MariaDB 11.8.9).
- Requires papaia 1.3.0 or newer.
