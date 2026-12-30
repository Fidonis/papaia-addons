# Changelog

All notable changes to the `espocrm` add-on are documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

## [0.2.0] - 2026-12-29

### Changed
- The knowledge-map entry `espocrm.crm` carries German synonyms, example questions and
  delimitations next to the English ones, so that questions asked in German find the
  source. The manifest key and its shape are unchanged.

### Security
- The relay image `papaia-espocrm-bridge` 0.1.1 -> 0.1.2 raises BusyBox to the release that
  fixes CVE-2026-124747.

### Upgrade notes
- The EspoCRM image takes the tag `10.0.13-0.2.0` of this version; its Dockerfile is the one
  of 0.1.1. Configuration and volumes are unchanged; nothing is migrated.
- Needs papaia 1.16.0: an earlier core lists the EspoCRM image 10.0.13-0.1.1 and the relay image
  0.1.1 in its suite bill of materials and refuses another tag of a listed repository, so a host on it stays on 0.1.1.

## [0.1.1] - 2026-12-17

The first version in a release of this repository; 0.1.0 exists as an image only.

### Fixed
- Signing in through Keycloak no longer fails when a role changes the person's user type or
  teams. Before, an administrator's first sign-in always ended with an error, and so did
  every sign-in after a role was given or withdrawn (module OidcBearer 0.1.1).
- On a local installation (names below `.localhost`) whose proxy has a port other than 443
  (`INGRESS_HTTPS_EXT_PORT`), EspoCRM reaches the identity provider: the image forwards the
  port of the issuer's address instead of always 443. Before, nobody could sign in there.

### Changed
- The image's workflow signs people in on every build: new users and changed roles, through
  an identity provider on a port other than 443.

### Security
- The image raises `passwd` and `login.defs` to 1:4.17.5-0+deb13u1 (CVE-2026-150246, HIGH) and
  the kernel headers `linux-libc-dev` to 6.12.122-1 (CVE-2026-145924, CRITICAL, and 14 HIGH).
  No other package changes.
- The relay image `papaia-espocrm-bridge` 0.1.1 no longer contains SQLite, which the relay
  never used (CVE-2026-119586, HIGH).

## [0.1.0] - 2026-12-13

### Added
- **EspoCRM 10.0.13** with MariaDB 11.8, daemon and websocket service (profile
  `websocket`, on by default), published through the core's ingress (host keys
  `crm` and `crm-ws`).
- **Sign-in through Keycloak** (managed client `espocrm`); the realm roles
  `espocrm-user` and `espocrm-admin` map to the teams CRM users and CRM admins
  with the roles CRM user and CRM admin.
- **Tool server espocrm-mcp-rbac 0.1.1** behind the platform's check chain,
  acting in EspoCRM with the caller's token through the module OidcBearer on an
  internal port only it reaches; the published host strips `X-Oidc-Token` in
  every spelling EspoCRM reads.
- **Catalog entry `espocrm.crm`** with roles, operations, events, backup items
  and storage declaration; knowledge source for the knowledge map.
- **Service-account users** from `ESPOCRM_SERVICE_ACCOUNTS` with the role CRM
  automation.
- **Event relay espocrm-bridge**: EspoCRM webhooks become the signed CloudEvents
  `account.created`, `opportunity.won` and `case.created` (`events.send`,
  generation 23); actions `events-setup` and `events-remove`.
- **Personal area**: the CRM in Mein Bereich (`personal_settings`, contract
  version 1). The tool server serves the summary and the export of the records
  a person is assigned to or created (accounts, contacts, opportunities, notes,
  calls, tasks) behind its check chain, on port 8443 with a server certificate
  of the platform PKI (`pki:`); no erasure there (`erasure: none`), the records
  are business records. Needs the pairing
  `papaia-me` → `mcp-espocrm` with the effect `r`.
- **Meine Aufgaben**: the catalog entry `espocrm.tasks` (kind `rest`, audience
  `mcp-espocrm`) declares the tool server's task routes `list_tasks` and
  `list_tasks_summary` (`GET /api/v1/me/tasks`, `/summary`), so the open CRM
  tasks assigned to a person appear in Mein Bereich's list of tasks; the tool
  server admits `papaia-me` (`TASK_CLIENTS`). Uses the pairing `papaia-me` →
  `mcp-espocrm` of the personal area; needs a tool server image with the task
  routes and a Mein Bereich with papaia-kit's catalog-based task sources.
- **Offer of the source code** (AGPL, section 13) to everyone signed in: a link in
  EspoCRM's footer and a section on its page "About", both to the build files at the
  commit of the running image.
- **System mail** through the platform relay `smtp-relay`.
- Reserved action `person-export` as a documented stub that fails.
