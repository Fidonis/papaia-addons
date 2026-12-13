# papaia-addon-espocrm

EspoCRM add-on for [papaia](https://github.com/Fidonis/papaia).

Adds the CRM [EspoCRM](https://www.espocrm.com) with sign-in in the browser through
Keycloak, and one checked door for the platform: the tool server `espocrm-mcp`
([espocrm-mcp-rbac](https://github.com/Fidonis/espocrm-mcp-rbac)). It runs the platform's
check chain on every request and then acts in EspoCRM with the caller's own token, so
EspoCRM's own rights decide every call of a person or a service account (ADR 0040 of the
core). EspoCRM's webhooks become signed catalog events for papaia Flow, and Mein Bereich
shows each person the CRM records they are assigned to or created, through the same door.

**Requires papaia ≥ 1.13.0** (`addon_api` 23).

---

## Services

| Service | Purpose |
|---|---|
| `espocrm` | EspoCRM 10 (Apache + PHP), image built from [`image/`](image/): the upstream image plus the module OidcBearer ([espocrm-oidc-bearer](https://github.com/Fidonis/espocrm-oidc-bearer)). Port 80 is published through the proxy (host key `crm`) and removes the header `X-Oidc-Token`; port 8080 listens only on the internal network `espocrm-api`, where the tool server is the one caller |
| `espocrm-init` | Runs [`runtime/provision.php`](runtime/provision.php) after every start: administrator password, roles and teams, service-account users, Keycloak sign-in, mail relay |
| `espocrm-actions` | The same, for `papaia-ctl addon run espocrm <action>` (profile `actions`) |
| `espocrm-daemon` | EspoCRM's scheduled jobs, among them the webhook queue |
| `espocrm-websocket` | Live updates in the browser (profile `websocket`, on by default; host key `crm-ws`) |
| `espocrm-db` | MariaDB 11.8 |
| `espocrm-mcp` | The tool server (MCP on port 8000, the personal area for Mein Bereich on port 8443 with TLS of the platform PKI): read-only root file system, all capabilities dropped, no EspoCRM credential of its own |
| `espocrm-bridge` | The signing event relay ([`bridge/`](bridge/)): EspoCRM webhook → CloudEvent |

Networks: the app network `<project>-espocrm-net` (proxy, workplace backend, Mein Bereich,
mail relay; the chat relay after `papaia-ctl addon chat allow espocrm`), and three internal ones:
`espocrm-api` (EspoCRM's API port and the tool server only), `espocrm-db` and
`espocrm-events` (webhooks to the relay). No service publishes a host port. LibreChat is
never attached; the chat reaches the tool server through the core's chat relay.

## Components

<!-- components:start -->
| Component | Version | Role | Image variable |
|---|---|---|---|
| [EspoCRM](https://github.com/Fidonis/papaia-addons/tree/main/espocrm/image) | `10.0.11-0.1.0` | primary | `ESPOCRM_IMAGE` |
| [espocrm-mcp-rbac](https://github.com/Fidonis/espocrm-mcp-rbac) | `0.1.0` | primary | `ESPOCRM_MCP_IMAGE` |
| [MariaDB](https://mariadb.org) | `11.8.10` | sidecar | `ESPOCRM_DB_IMAGE` |
| [espocrm-bridge](https://github.com/Fidonis/papaia-addons/tree/main/espocrm/bridge) | `0.1.0` | sidecar | `ESPOCRM_BRIDGE_IMAGE` |
<!-- components:end -->

## Installation via papaia-ctl

```bash
# 1. Install — seeds .env in the config bundle, registers the add-on, renders config
papaia-ctl addon install espocrm --path=addons/espocrm

# 2. Start; the core creates the Keycloak client espocrm, the resource server
#    mcp-espocrm, the roles espocrm-user and espocrm-admin and the host names
papaia-ctl addon start espocrm

# 3. Optional: the chat, the workplace, Mein Bereich, the events
papaia-ctl addon chat allow espocrm
papaia-ctl pairing approve --client papaia-work --audience mcp-espocrm --effects r
papaia-ctl pairing approve --client papaia-me --audience mcp-espocrm --effects r
papaia-ctl addon run espocrm events-setup
```

The first start installs EspoCRM into the database (a few minutes).

## Sign-in and rights

People sign in through Keycloak (client `espocrm`, authorization code with PKCE). The
realm roles of the module are sent as the claim `groups`; on every sign-in EspoCRM puts
the person into the matching team:

| Realm role | Team | EspoCRM role |
|---|---|---|
| `espocrm-user` | CRM users | CRM user: all entities on team level, own records deletable |
| `espocrm-admin` | CRM admins | CRM admin: everything, export allowed |

An EspoCRM *administrator* (user type admin) is not made by a realm role: EspoCRM's sign-in
does not map one. Make it in EspoCRM itself. The tool server cannot act as an
administrator unless `ESPOCRM_BEARER_ALLOW_ADMIN=true`.

`ESPOCRM_LOCAL_LOGIN` decides who may still sign in with a password: `admin` (default,
the break-glass account `ESPOCRM_ADMIN_USER`), `all` or `none`.

Service accounts: each name in `ESPOCRM_SERVICE_ACCOUNTS` (Keycloak's
`service-account-<client id>`) becomes an EspoCRM user with the role CRM automation: read
accounts, contacts, opportunities, cases, meetings and e-mails; create and edit its own
calls and tasks. A name removed from the list is deactivated.

## Catalog entry (`exposes:`)

The entry `espocrm.crm` (kind `mcp`, audience `mcp-espocrm`) is the file
`exposes-entry.yaml` of espocrm-mcp-rbac 0.1.0, unchanged. The add-on adds `requires`,
`volumes` and `storage`. The tool server reads the azp allow list the core writes to
`security/addon-azp/mcp-espocrm/` (mounted as a folder, read-only).

## Events

| EspoCRM | Event | Data |
|---|---|---|
| Account created | `account.created` | `account_id` |
| Case created | `case.created` | `case_id`, `account_id` when set |
| Opportunity created in, or moved to, the stage `ESPOCRM_EVENTS_WON_STAGE` | `opportunity.won` | `opportunity_id`, `account_id` |

The add-on declares `events.send` for `espocrm.crm`: while a receiver such as papaia Flow
is installed, the core renders its address into `ESPOCRM_EVENTS_TARGET_URL` and the
signing secret into `ESPOCRM_EVENTS_SECRET`, and the relay joins Flow's module network
(`networks.join_addons`, optional). Without a receiver the relay sends nothing.

`papaia-ctl addon run espocrm events-setup` creates EspoCRM's webhooks to the relay (signed
with `ESPOCRM_WEBHOOK_SECRET`) and hands the relay the account of every opportunity:
EspoCRM's stage change carries only the stage, so the relay keeps the opportunity → account
map (ids only) in the volume `espocrm-bridge-state`. `events-remove` deletes the webhooks
again. EspoCRM sends its webhook queue from the daemon, about once a minute.

The event id is `<record id>:<event>`, so a webhook EspoCRM repeats is dropped by the
receiver. An opportunity won a second time after being reopened is therefore not reported
again.

## Mail

EspoCRM sends system mail (notifications, password mails of the break-glass account)
through the platform's relay `smtp-relay` (profile `smtp` of the core), port 587, from
`ESPOCRM_MAIL_FROM`. With `ESPOCRM_SMTP_SERVER` empty, the mail settings are left to
EspoCRM's administration.

**Mail bridge (design, not built).** Group mailboxes and personal IMAP accounts of
EspoCRM are configured in EspoCRM itself; EspoCRM fetches them directly. A later version
is to carry mail through a bridge service on the platform's mail side instead, so that
EspoCRM holds no mailbox password and outbound traffic passes `papaia-egress`:

- `espocrm-mail-bridge` takes a message from the platform's mail intake, matches the
  sender against contacts through the tool server's service identity and files it as an
  EspoCRM e-mail with the parent account;
- outbound, EspoCRM keeps using `smtp-relay`;
- no mailbox credential in EspoCRM's database.

TODO: the platform's mail intake contract is not defined yet; until then EspoCRM's own
IMAP fetching is the way, with the host firewall limiting outbound traffic.

## Personal area

Mein Bereich (the core's profile `me`) shows the CRM under "Modules" with its access state,
lists its rights under "My connections" (the tool server's `describe_access`) and, under
"My data", what the CRM keeps about the person. The manifest declares this in
`personal_settings` (personal-area contract version 1) with the endpoint
`https://espocrm-mcp:8443`. The tool server serves it on that port, behind the same check
chain as its tools (ADR 0041, one checked door; details in the
[espocrm-mcp-rbac README](https://github.com/Fidonis/espocrm-mcp-rbac#personal-area)):

| Route | Answer |
|---|---|
| `GET /api/v1/me/settings` | the CRM's settings groups: none |
| `GET /api/v1/me/data/summary` | per category the number of the person's records, no content |
| `GET /api/v1/me/data/export` | the records as one JSON object (`espocrm.me-export/1`), built on every call; needs a sign-in at most 300 s old |

The person's records are those assigned to or created by them among accounts, contacts,
opportunities, calls and tasks, and the posts they wrote (notes), as far as EspoCRM lets
the person read them. The export holds at most 1000 records per category and 200 notes,
8 MiB and 8 s in all; the summary answers within 1.8 s (Mein Bereich waits 2 s). Erasure
is by request (`erasure: request`): the CRM keeps business records under the operator's
retention rule, so Mein Bereich sends the person to the installation's data protection
contact.

**Who may call.** Mein Bereich exchanges the person's token for the audience `mcp-espocrm`,
which needs the pairing `papaia-me` → `mcp-espocrm` with the effect `r` (installation,
step 3; the same pairing lets Mein Bereich call `describe_access`). The chain checks the
token as for a tool call, for a person with a module role and the effect `read`; then only
the client `papaia-me` is admitted. Every request writes one audit row. The module roles
reach the exchanged token once the realm sync maps the flat `roles` claim into the managed
`aud-*` scopes (Fidonis/papaia#705); until then Mein Bereich shows "no access".

**TLS.** The manifest requests a server certificate of the platform PKI for `espocrm-mcp`
(`pki:`); the core issues it into `<config>/pki/espocrm/espocrm-mcp/` before the add-on
starts and copies the CA to `personal-settings/module-ca/espocrm.pem`, which `me-web`
trusts for this module alone. The tool server mounts the folder read-only, waits for the
certificate at start and serves a renewed one when the file `generation` changes.

## Requests of a person

A person sees and exports their own CRM records in Mein Bereich (above). The core names a person by the subject (`sub`) of the identity provider. EspoCRM keeps
only the user name, so the reserved action `person-export` cannot find the person yet: in
0.1.0 it fails with a message, and `papaia-ctl person export` names the add-on as
missing. Information and erasure for users, contacts and leads are done by the CRM
administration in EspoCRM (export, delete). `person-erase` and `transfer-ownership` are
not declared.

## Personal data and backup

The volumes `espocrm-dbdata`, `espocrm-data` (attachments, logs, configuration with
secrets), `espocrm-custom` and `espocrm-client-custom` are backup items. The relay's map
`espocrm-bridge-state` is not; `events-setup` rebuilds it.

## Exit

The exit export (`espocrm.exit/1`, [`schemas/espocrm-exit-1.json`](schemas/espocrm-exit-1.json))
is made by hand in 0.1.0, with the add-on stopped except its database:

```bash
# In the add-on's rendered compose project (papaia-ctl addon status espocrm names it)
docker compose exec -T espocrm-db sh -c \
  'mariadb-dump --single-transaction -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"' > espocrm.sql
docker run --rm -v <project>_espocrm-data:/v:ro alpine tar -C /v -cf - . > data.tar
# the same for espocrm-custom (custom.tar) and espocrm-client-custom (client-custom.tar)
```

Then write `index.json` with EspoCRM's version and the SHA-256 and size of each file. The
dump and `data.tar` hold secrets and personal data; keep the export encrypted. A
`papaia-ctl`-driven export action is an open point.

## License and trademark

The add-on (manifest, Compose file, scripts, the relay) is MIT licensed like this
repository. It runs software under other licenses:

- **EspoCRM** is licensed under the GNU Affero General Public License, version 3 or later,
  with additional terms under section 7(b): the notice "EspoCRM" and the link to
  espocrm.com in the user interface must be kept. The add-on runs EspoCRM's official
  image unchanged and adds files next to it; it does not remove the notice. If you change
  EspoCRM's code and let people use it over a network, AGPL section 13 asks you to offer
  them its source.
- **The module OidcBearer** ([espocrm-oidc-bearer](https://github.com/Fidonis/espocrm-oidc-bearer))
  is AGPL-3.0-or-later as well; its source is that repository, and the image carries its
  license at `/opt/papaia/OidcBearer.LICENSE`.
- The derived image `papaia-espocrm` therefore is a combined work under the AGPL; its build
  recipe is [`image/`](image/).
- The provisioning script `runtime/provision.php` talks to EspoCRM through its public
  PHP API at run time and is mounted, not built in, following the MediaWiki add-on's
  runtime directory.

"EspoCRM" is a trademark of EspoCRM, Inc. This add-on is not made, endorsed or supported by
EspoCRM, Inc.; the name is used only to say which software it runs.

The license exceptions are recorded in [`license-exceptions.toml`](../license-exceptions.toml).

## Known limitations

- **Revocation list.** The tool server runs with `ESPOCRM_MCP_REVOCATIONS_DISABLED=true`:
  the core's revocation list is not mounted into add-ons yet, so a revoked session keeps
  working until its token expires (minutes).
- **Personal-area contract version 1.** The declaration uses version 1, the one whose
  inline https endpoint makes core 1.13 hand Mein Bereich the CA. Version 2 takes the
  endpoint from an `exposes` entry of kind `me`, and that kind binds its audience to
  persons: on `mcp-espocrm` it would lock out the service accounts. Erasure requests to
  the module itself (`erasure_endpoint`) and per-category deletion come with version 2.
- **Names register.** The names `mcp-espocrm`, `espocrm-user` and `espocrm-admin` must be in
  the papaia-kit names register the core's realm sync reads; until a kit release carries
  them, the realm sync refuses the entry.
- **Person requests** are manual (above).
- **Opportunity won** needs the account map: an opportunity created before `events-setup`
  ran and won before the next `events-setup` is reported only when the relay knows its
  account; otherwise it is logged as `unresolved`.
- **Images** of version 0.1.0 are not published yet. Until they are, the defaults of
  `ESPOCRM_IMAGE`, `ESPOCRM_MCP_IMAGE` and `ESPOCRM_BRIDGE_IMAGE` name release candidates
  in a local test registry (`127.0.0.1:5000/unpublished/`), pinned by digest. Without that
  registry, build the images (`image/Dockerfile`, `bridge/Dockerfile`, and the tool server
  from its repository) and set the three variables in the add-on's `.env`. The release pins
  the published images.
