# Changelog

All notable changes to the `espocrm` add-on are documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the versions are the add-on's own `version` in `papaia-app.yaml`. Steps an
operator has to do by hand are listed under `### Upgrade notes`.

## [Unreleased]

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
