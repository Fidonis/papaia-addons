# papaia-addon-espocrm

EspoCRM add-on for [papaia](https://github.com/Fidonis/papaia).

Adds the CRM [EspoCRM](https://www.espocrm.com) with sign-in in the browser through
Keycloak, and one checked door for the platform: the tool server `espocrm-mcp`
([espocrm-mcp-rbac](https://github.com/Fidonis/espocrm-mcp-rbac)). It runs the platform's
check chain on every request and then acts in EspoCRM with the caller's own token, so
EspoCRM's own rights decide every call of a person or a service account (ADR 0041 of the
core). EspoCRM's webhooks become signed catalog events for papaia Flow, and Mein Bereich
shows each person the CRM records they are assigned to or created, through the same door.

**Requires papaia ≥ 1.14.0** (`addon_api` 24).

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
| `espocrm-mcp-audit-init` | One-off before `espocrm-mcp`, no network: hands the state folder with the audit outbox and a copy of the audit client certificate to the tool server's account (see [Audit](#audit)) |
| `espocrm-mcp` | The tool server (MCP on port 8000, the personal area for Mein Bereich on port 8443 with TLS of the platform PKI): read-only root file system, all capabilities dropped, no EspoCRM credential of its own |
| `espocrm-bridge` | The signing event relay ([`bridge/`](bridge/)): EspoCRM webhook → CloudEvent |

Networks: the app network `<project>-espocrm-net` (proxy, workplace backend, Mein Bereich,
mail relay, the core's audit store `papaia-audit`; the chat relay after `papaia-ctl addon
chat allow espocrm`), and three internal ones:
`espocrm-api` (EspoCRM's API port and the tool server only), `espocrm-db` and
`espocrm-events` (webhooks to the relay). No service publishes a host port. LibreChat is
never attached; the chat reaches the tool server through the core's chat relay.

## Components

<!-- components:start -->
| Component | Version | Role | Image variable |
|---|---|---|---|
| [EspoCRM](https://github.com/Fidonis/papaia-addons/tree/main/espocrm/image) | `10.0.13-0.1.1` | primary | `ESPOCRM_IMAGE` |
| [espocrm-mcp-rbac](https://github.com/Fidonis/espocrm-mcp-rbac) | `0.1.1` | primary | `ESPOCRM_MCP_IMAGE` |
| [MariaDB](https://mariadb.org) | `11.8.10-noble` | sidecar | `ESPOCRM_DB_IMAGE` |
| [espocrm-bridge](https://github.com/Fidonis/papaia-addons/tree/main/espocrm/bridge) | `0.1.1` | sidecar | `ESPOCRM_BRIDGE_IMAGE` |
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
| `espocrm-user` | CRM users | CRM user: reads and edits all records, deletes own ones |
| `espocrm-admin` | CRM admins | CRM admin: everything, export allowed |

Only these two teams follow the realm roles; a team the administration gives a person in
EspoCRM stays (the module OidcBearer manages the two teams instead of EspoCRM's own team
sync, which would replace all teams of the person on every sign-in).

**Administrators follow the realm role.** On every sign-in through Keycloak the EspoCRM
user type follows `espocrm-admin`: a person with the role becomes an *administrator*
(user type admin), a person without it a regular user again. This is done by the module
OidcBearer (setting `oidcRoleAdminGroup`, which provisioning writes); its tests cover
grant, withdrawal and the cases below.

- The break-glass account `ESPOCRM_ADMIN_USER` is never changed (`oidcRoleKeepUserNames`)
  and cannot be used via single sign-on: it signs in with its password only, and a realm
  user of the same name is refused. Super-admins, API users and portal users are never
  changed either.
- A sign-in whose token carries no claim `groups` at all (the mapper is missing in the
  identity provider) changes nothing and is logged as a warning, so a configuration error
  cannot demote every administrator at once. An empty claim does withdraw the role.
- The change takes effect at the person's next sign-in, not while a session runs. A session
  has no fixed end: EspoCRM closes it after 48 hours without use. To end one at once, set it
  inactive under *Administration → Auth Tokens*.
- EspoCRM's audit log of the user does not show the change: the sign-in saves it without
  EspoCRM's save hooks, as EspoCRM's own single sign-on does. Who gave or withdrew the role
  is recorded in the identity provider.
- An instance taken over with existing administrators: give them `espocrm-admin` before
  their first sign-in, or they become regular users (see
  [Take over an existing EspoCRM](#take-over-an-existing-espocrm)).

The tool server cannot act as an administrator unless `ESPOCRM_BEARER_ALLOW_ADMIN=true`. Its
tools therefore refuse every call of a person with `espocrm-admin`, with "The content does
not exist or is not shared with you.", and the same for a person with `papaia-admin`, which
contains that role.

`ESPOCRM_LOCAL_LOGIN` decides who may still sign in with a password: `admin` (default,
the break-glass account `ESPOCRM_ADMIN_USER`), `all` or `none`.

Service accounts: each name in `ESPOCRM_SERVICE_ACCOUNTS` (Keycloak's
`service-account-<client id>`) becomes an EspoCRM user with the role CRM automation: read
accounts, contacts, opportunities, cases, meetings and e-mails; create and edit its own
calls and tasks. A name removed from the list is deactivated.

## What provisioning owns

`espocrm-init` runs `runtime/provision.php` after every start, and the EspoCRM container
applies its `ESPOCRM_CONFIG_*` variables on every start. These are the settings and
records the add-on owns and sets again each time; a change made to them in EspoCRM's
administration does not last:

| What | Set to | Source |
|---|---|---|
| Sign-in in the browser: `authenticationMethod`, `oidc*` (client, endpoints, claims, `oidcCreateUser`, `oidcSync`, `oidcAllowAdminUser`, fallback, PKCE, logout, `oidcRoleTeams`, `oidcRoleAdminGroup`, `oidcRoleKeepUserNames`; `oidcSyncTeams` off) | Keycloak, while `KC_ESPOCRM_CLIENT_SECRET` and `OIDC_ISSUER` are set; local sign-in otherwise | provision.php |
| Bearer sign-in of the tool server: `oidcJwksEndpoint`, `oidcUsernameClaim`, `oidcBearerIssuer`, `oidcBearerAudience`, `oidcBearerAllowAdmin` | from `OIDC_ISSUER`, `ESPOCRM_BEARER_ALLOW_ADMIN` | `ESPOCRM_CONFIG_*` |
| `siteUrl` | `CRM_HOST` | `ESPOCRM_CONFIG_*` |
| Websocket: `useWebSocket`, `webSocketUrl`, the ZeroMQ addresses | on with the profile `websocket` | papaia-start.sh, `ESPOCRM_CONFIG_*` |
| System mail: `smtp*`, `outboundEmail*` | the relay; nothing with `ESPOCRM_SMTP_SERVER` empty | provision.php |
| Currency list | `ESPOCRM_DEFAULT_CURRENCY`, only while the installer's single USD entry is there | papaia-currency.php, provision.php |
| Password of `ESPOCRM_ADMIN_USER` (type admin) | `ESPOCRM_ADMIN_PASSWORD` | provision.php |
| Roles "CRM user", "CRM admin", "CRM automation" | the scopes listed in provision.php and the role's permissions; **other scopes of these roles and their field rights are kept** | provision.php |
| Teams "CRM users", "CRM admins" | related to "CRM user" and "CRM admin"; **other roles related to them are kept** | provision.php |
| Users `service-account-*` named in `ESPOCRM_SERVICE_ACCOUNTS` | regular, active, with the role "CRM automation" added | provision.php |
| Webhooks to the event relay | after `events-setup` only | provision.php |
| `Task.assignedUser` not required | written to `custom/` | provision.php |
| `hashSecretKey`, the key of the opt-out links in mass e-mails | generated **once**, when there is none: EspoCRM's container sets none | provision.php |
| `aclStrictMode` | `true` **once**, on the first run of a fresh installation | provision.php |

Everything else stays as the administration leaves it. In particular provisioning never
removes or narrows roles, teams, users or API users it did not create:

- **Custom entities.** The add-on's roles name only EspoCRM's standard entities. Give
  people access to a custom entity (for example `CPlattformEreignis`) with a role of your
  own on the team "CRM users" or "CRM admins", or add the entity to the role "CRM user" in
  the administration: both survive every start.
- **Strict mode.** With `aclStrictMode` on, a scope no role of the person mentions is
  closed. It is switched on once (config marker `papaiaAclStrictModeDecided`); after that,
  and in an imported instance, the administration decides. Leaving it off means a person
  without a module role still reads every scope no role closes.
- **Service accounts.** Only users the add-on applied (their names are kept in the config
  value `papaiaServiceAccounts`) are deactivated when they leave `ESPOCRM_SERVICE_ACCOUNTS`.
  Roles you related to such a user stay.
- **API users and own roles** are not touched.

## External reverse proxy and identity provider

### A reverse proxy on another host

With `REVERSE_PROXY_PROVIDER=external_proxy` (for example Caddy on another host) the core
creates no proxy host, and no container of the add-on publishes a port. The external proxy
needs two targets: EspoCRM's published host (port 80 of `espocrm`) and, with the profile
`websocket`, the websocket service (port 8080 of `espocrm-websocket`).

1. **Host names.** `papaia-ctl proxy list` prints the two names the core gave the add-on,
   `crm.<domain>` (`CRM_HOST`) and `crm-ws.<domain>` (`CRM_WS_HOST`); `INGRESS_HOST_<KEY>`
   in the root `.env` renames them. Both need DNS and a certificate at the proxy. Without a
   second name, switch the websocket off: remove `websocket` from `COMPOSE_PROFILES` in the
   add-on's `.env`; the interface then polls.
2. **Publish the two ports on one address.** Put an operator override next to the
   generated ones; `addon start` picks it up by its name:

   ```yaml
   # $PAPAIA_CONFIG_DIR/overrides/addons/docker-compose.espocrm-ports.override.yml
   services:
     espocrm:
       ports:
         - "10.0.0.5:8081:80"      # an address only the proxy reaches
     espocrm-websocket:
       ports:
         - "10.0.0.5:8082:8080"
   ```

   Never publish on `0.0.0.0`, and let the host firewall admit only the proxy's address
   to these two ports. Never publish port 8080 of `espocrm`: that is the internal API
   port, where the header `X-Oidc-Token` signs a person in; it listens only on the
   network `espocrm-api`. Port 80 removes that header, in every
   spelling EspoCRM reads, from every request. Carry the hop
   between the hosts over a private network or a tunnel.
3. **The proxy.** Caddy, with a body limit like the bundled proxy's (50 MB); Caddy passes
   websockets on its own:

   ```caddyfile
   crm.example.org {
       request_body {
           max_size 50MB
       }
       reverse_proxy 10.0.0.5:8081 {
           header_up -X-Oidc-Token
       }
   }
   crm-ws.example.org {
       reverse_proxy 10.0.0.5:8082
   }
   ```

### An external identity provider

With `AUTH_PROVIDER=external_oidc` the core manages no realm: it neither imports the
client file nor runs the realm sync, and it clears the add-on's CA variables
(`local_ca_env`), so EspoCRM and the tool server trust the system's certificate
authorities. The core still writes the azp allow list of `mcp-espocrm` from the
pairings. Create in the identity provider what the core would otherwise create:

| What | Settings |
|---|---|
| Realm roles `espocrm-user`, `espocrm-admin` | given to the people of the CRM (see [Sign-in and rights](#sign-in-and-rights)) |
| Client `espocrm` | as [`integration/infra/keycloak/espocrm.json`](integration/infra/keycloak/espocrm.json): confidential, authorization code with PKCE S256, redirect `/oauth-callback.php`, post logout redirect `/*` (EspoCRM signs out to `CRM_HOST`; `+` would cover the callback only), root URL `CRM_HOST`, secret `KC_ESPOCRM_CLIENT_SECRET`; the mapper `groups` puts the realm roles into ID token and user info |
| Client `mcp-espocrm` | resource server only: bearer only, no flow, no service account |
| Client scope `aud-mcp-espocrm` | audience mapper `mcp-espocrm` (access token and introspection), the flat claim `roles` (realm roles of the token scope), role scope `espocrm-user` and `espocrm-admin` |
| `papaia-me`, `papaia-work` (and the chat relay's client, if the chat calls the CRM) | standard token exchange on, `aud-mcp-espocrm` as an optional scope, and the client mapper `person_id` (user property `id`, access token and introspection only), which the core gives every client that issues tokens for persons |
| Service clients that call the tool server (for example `flow-engine`) | `aud-mcp-espocrm` as an optional scope; never `person_id`: a token naming a person and a client is refused |

[`operator/realm.py`](operator/realm.py) creates and checks all of this. It reads the
administrator's credentials from a file only its owner can read and prints neither them
nor a client secret; it only adds and corrects, never deletes, and reports a missing
exchange client instead of creating it:

```bash
install -m 600 /dev/null ~/kc-admin   # then write username=... and password=... into it
                                      # (or client_id= and client_secret= of a client with
                                      # manage-clients and manage-realm)
python3 addons/espocrm/operator/realm.py --url https://auth.example.org --realm example \
  --credentials ~/kc-admin --env-file "$PAPAIA_CONFIG_DIR/addons/espocrm/.env" \
  --service-client flow-engine --check     # prints what it would change; exit 1 on drift
python3 addons/espocrm/operator/realm.py ...same arguments without --check
```

`--exchange-client` replaces the default `papaia-me` and `papaia-work` (repeatable);
`--ca-file` names the CA of a privately issued Keycloak certificate. Run it again after
rotating `KC_ESPOCRM_CLIENT_SECRET` or changing `CRM_HOST`, and with `--check` after a
core upgrade.

## Catalog entry (`exposes:`)

The entry `espocrm.crm` (kind `mcp`, audience `mcp-espocrm`) is the file
`exposes-entry.yaml` of espocrm-mcp-rbac 0.1.1, unchanged. The add-on adds `requires`,
`volumes` and `storage`. The tool server reads the azp allow list the core writes to
`security/addon-azp/mcp-espocrm/` (mounted as a folder, read-only).

The entry `espocrm.tasks` (kind `rest`, the same audience and service) declares the task
routes of the tool server for "Meine Aufgaben" (below). It lists `service` under `identity`
like `espocrm.crm`: an entry for persons alone would make the whole audience person-only
in the realm and lock out the service accounts; the routes themselves admit persons only.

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
8 MiB and 8 s in all; the summary answers within 1.8 s (Mein Bereich waits 2 s). There is
no erasure here (`erasure: none`): the records are business records of the company, kept
under the operator's retention rule, and a person cannot have them deleted on request.
Mein Bereich says so and offers correction in the CRM only. The person's account is
deactivated or deleted by the CRM administration (`data.categories`, users).

**Who may call.** Mein Bereich exchanges the person's token for the audience `mcp-espocrm`,
which needs the pairing `papaia-me` → `mcp-espocrm` with the effect `r` (installation,
step 3; the same pairing lets Mein Bereich call `describe_access`). The chain checks the
token as for a tool call, for a person with a module role and the effect `read`; then only
the client `papaia-me` is admitted. Every request writes one audit row. The module roles
reach the exchanged token as the flat claim `roles`, which the realm sync of core 1.14.0
puts into the scope `aud-mcp-espocrm`; a person without a module role sees "no access" in
Mein Bereich.

**TLS.** The manifest requests a server certificate of the platform PKI for `espocrm-mcp`
(`pki:`); the core issues it into `<config>/pki/espocrm/espocrm-mcp/` before the add-on
starts and copies the CA to `personal-settings/module-ca/espocrm.pem`, which `me-web`
trusts for this module alone. The tool server mounts the folder read-only, waits for the
certificate at start and serves a renewed one when the file `generation` changes.

## Meine Aufgaben

The open CRM tasks assigned to a person appear in "Meine Aufgaben", the list of tasks
on the overview of Mein Bereich, next to the tasks of Flow, Data and Studio. The
entry `espocrm.tasks` declares the tool server's routes `GET /api/v1/me/tasks`
(`list_tasks`) and `GET /api/v1/me/tasks/summary` (`list_tasks_summary`) on its MCP port
8000; papaia-kit's collector takes every installed entry that declares `list_tasks` as a
task source (details in the
[espocrm-mcp-rbac README](https://github.com/Fidonis/espocrm-mcp-rbac#meine-aufgaben)).

What appears:

- tasks (not calls or meetings) whose status is neither Completed nor Canceled (Not
  Started, Started and Deferred are open), assigned to the person, as far as EspoCRM lets
  the person read them;
- per task its name, the due date (`dateEnd`, or the day of an all-day task), the name of
  the record it belongs to (account, contact, ...) and the source "CRM"; nothing of its
  description;
- the count of open and overdue tasks in the overview's counter.

A task opens the CRM's start page, not the task itself: EspoCRM addresses a record only
by a URL fragment (`/#Task/view/<id>`), which the task format cannot carry. A task is
done or changed in the CRM; the list follows on the next visit.

**Who may call.** Mein Bereich reads the routes with the pairing `papaia-me` →
`mcp-espocrm` with the effect `r` (installation, step 3), the same as for its personal
area. The tool server admits the clients in its `TASK_CLIENTS` (`papaia-me` in this
add-on's compose file), persons with a module role only. As the task contract requires,
any other task client it admits (for example Studio's gateway, once Studio collects from
add-ons) reads no other route of the audience; Mein Bereich keeps its personal area and
the tool `describe_access`. A person without a module role or without an EspoCRM user
gets no tasks and the hint that the CRM cannot be reached.

## Audit

The tool server writes one `papaia.audit/1` row per request (tools and the personal area)
with the kit's audit writer and delivers it to the core's audit store `papaia-audit` as
the audit source `mcp-espocrm`, named after the audience it serves (core: docs/audit.md,
"MCP servers of add-ons"). Every row also goes to the container log as one JSON line
(`AUDIT_FILE` unset).

| Part | What it does |
|---|---|
| Certificate | The core issues the client certificate of `mcp-espocrm` from its ingest CA to the one active add-on that serves the audience `mcp-espocrm`, into `$PAPAIA_CONFIG_DIR/infra/audit/clients/mcp-espocrm/`, at `addon install`, `addon start` and `start`, and takes it back at `addon remove`. It is not the certificate of the platform PKI (`pki:`): `papaia-audit` accepts only its own ingest CA. `papaia-ctl audit cert mcp-espocrm` replaces it; the tool server takes the new one after the next `addon start`. |
| `espocrm-mcp-audit-init` | Runs before `espocrm-mcp` on every start, as root with only `CHOWN` and `DAC_OVERRIDE`, without a network. It mounts the folder of this one source read-only, copies `ca.crt`, `client.crt` and `client.key` for the tool server's account (uid 10001) into the volume `espocrm-mcp-audit-client`, all three or none, and hands the state folder to that account. Without a usable certificate it removes the old copy and exits 0 |
| Outbox | `espocrm-mcp-audit` at `/var/lib/espocrm-mcp`, the tool server's state folder; the outbox is the SQLite file `AUDIT_OUTBOX_FILE=/var/lib/espocrm-mcp/audit/outbox.sqlite3`: the rows not yet acknowledged and the source's `source_seq` counter. Included in the backup |
| Delivery | `AUDIT_INGEST_URL=https://papaia-audit:8443/v1/ingest` over mutual TLS with the copy in `AUDIT_CLIENT_DIR=/run/papaia/audit/client` (`client.crt`, `client.key`, `ca.crt`), `AUDIT_SOURCE=mcp-espocrm`, `AUDIT_WRITER=mcp-espocrm/espocrm-mcp` (`papaia-audit` takes only writers of the certificate's source). `papaia-audit` is reached on the app network `${PAPAIA_PROJECT:-papaia}-espocrm-net`, where the core attaches it (`networks.attach`); it accepts the certificate only while it is listed for `mcp-espocrm` |
| Update signal | The core's folder `$PAPAIA_CONFIG_DIR/state` is mounted read-only at `PAPAIA_HALT_DIR=/run/papaia-halt`. While `papaia-ctl upgrade` runs, a row `papaia-audit` refuses stays in the outbox and is sent again; otherwise such a row is set aside and a marker row takes its place |

The tool server loads the certificate when it sends, not at start: without one it starts
all the same, keeps the rows in the outbox and delivers them once the core issued the
certificate and the next `addon start` copied it. A missing outbox setting, an unusable
outbox or a writer of another source turns delivery off with one warning in the log; the
rows then reach the log copy only.

> **Keep the outbox volume.** `espocrm-mcp-audit` must survive every update of the add-on
> and of `espocrm-mcp-rbac`. Never remove or recreate it, and never restore it from an
> older backup, while `papaia-audit` holds rows of `mcp-espocrm`: the writer would start
> again at `source_seq` 1 or at an older number, and `papaia-audit` takes a `source_seq` it
> already stored as a repeated delivery, so the new rows would be acknowledged and lost.
> Never delete rows from the outbox by hand either; the ingest refuses the gap.

Check what arrived with `papaia-ctl audit verify --source=mcp-espocrm`.

## Take over an existing EspoCRM

[`operator/import_instance.py`](operator/import_instance.py) moves an existing EspoCRM 9.x
or 10.x (its own MariaDB or MySQL, upload files, `custom/`) into the add-on, before the
add-on's first start. EspoCRM's own `ESPOCRM_DATABASE_*` variables act only on a fresh
installation, so a copied configuration would still point at the old database; the
script rewrites exactly that and nothing else.

**1. Export the old instance.** Stop its web server and daemon (the database keeps
running), then collect into one folder:

```bash
mariadb-dump --single-transaction -u<user> -p <database> > src/espocrm.sql   # one database, no --databases
# from the old installation's directory (/var/www/html in the official image):
cp -a data   src/data            # config.php, config-internal.php, state.php, upload/
cp -a custom src/custom
cp -a client/custom src/client-custom   # if present
```

With the official image the parts are in its volumes. An old installation that mounts one
volume on `/var/www/html` (EspoCRM's "legacy" layout) holds the same folders inside it.
`data/cache` and `data/logs` are not taken over.

**2. Install, do not start.** `papaia-ctl addon install espocrm --path=addons/espocrm`, and
fill in the add-on's `.env` (`$PAPAIA_CONFIG_DIR/addons/espocrm/.env`). Keep `CRM_HOST`
the address people should use; `siteUrl` follows it at every start.

**3. Rehearse, then import.**

```bash
python3 addons/espocrm/operator/import_instance.py --source src \
  --env-file "$PAPAIA_CONFIG_DIR/addons/espocrm/.env" --dry-run
python3 addons/espocrm/operator/import_instance.py --source src \
  --env-file "$PAPAIA_CONFIG_DIR/addons/espocrm/.env"
```

`--project` names the add-on's Compose project if it is not `espocrm`. The script:

- checks the source: version 9.0 up to the add-on's EspoCRM version (an older instance
  is upgraded to 9.x first; a newer one is refused), `cryptKey` present, a dump of one
  database;
- refuses when a container of the project runs, when the volume `espocrm-data` holds a
  configuration or when the add-on's database has a table: it never overwrites an
  installation;
- loads the dump into the add-on's database (a temporary MariaDB on `espocrm-dbdata`
  with the `.env`'s credentials), copies `data/` (configuration, `state.php`, `upload/`),
  `custom/` and `client/custom/` into their volumes for the web server's user;
- rewrites only the `database` block of `data/config-internal.php` (host `espocrm-db`, the
  `.env`'s name, user and password) and checks that `cryptKey`, `passwordSalt` (only old
  installations have it) and `hashSecretKey` are unchanged, so encrypted fields, API keys
  and webhook signatures keep working;
- accepts an instance without `hashSecretKey` (installed by the EspoCRM 10 container): the
  first start sets one, and opt-out links in mass e-mails sent before then no longer work;
- marks strict mode as decided, so provisioning leaves `aclStrictMode` as it was
  ([What provisioning owns](#what-provisioning-owns));
- adds the default currency to the currency list when it is missing there, as after an
  installation by the EspoCRM 10.0 container with `ESPOCRM_DEFAULT_CURRENCY`: no rebuild
  works without it;
- runs EspoCRM's upgrade steps from the old version to the add-on's (`bin/command
  migrate`; it stops with EspoCRM's message when a customization is incompatible) and
  `rebuild`;
- prints a checklist from the imported data, names only: extensions, custom entities,
  active scheduled jobs (`espocrm-daemon` runs them), API users, administrators, webhooks
  (scheme, host and port only) and own roles, and a warning with the command to switch
  strict access mode on when the old instance had it off.

`--dry-run` does all of this on temporary volumes and removes them: the dump is really
loaded and migrated, the add-on is not changed. The database password reaches the
containers as an environment variable, never on a command line, and the script prints no
secret.

**4. Before the first start**, work through the checklist:

- give every administrator the realm role `espocrm-admin` (and the other people
  `espocrm-user`); without it the first sign-in makes an administrator a regular user
  (see [Sign-in and rights](#sign-in-and-rights)). User names must equal the identity
  provider's `preferred_username`, or EspoCRM creates a second account;
- the account `ESPOCRM_ADMIN_USER` (default `admin`) gets the password of the `.env` at
  every start;
- custom entities: give access through an own role on the team "CRM users" or by adding
  them to the role "CRM user";
- extensions: install each one again if it does not live in `custom/` alone, in a version
  for the new EspoCRM;
- webhooks and API users: their targets must be reachable from the add-on's network, the
  callers must reach the new address;
- system mail now goes through `ESPOCRM_SMTP_SERVER`; leave it empty to keep the imported
  mail settings.

Then `papaia-ctl addon start espocrm`.

**The way back.** Keep the old instance stopped, not deleted, with its final dump, until
the new one has run for a while. Before the first change in the add-on, going back is
starting the old instance again. After it, the way back is a dump of the add-on
([Exit](#exit)) — and a dump of EspoCRM 10 does not load into EspoCRM 9: upgrade the old
instance to the add-on's EspoCRM version first (with the official image that means its
volume layout of `data`, `custom` and `client/custom`), or accept losing the changes
made since the import.

## Requests of a person

A person sees and exports their own CRM records in Mein Bereich (above). The core names a person by the subject (`sub`) of the identity provider. EspoCRM keeps
only the user name, so the reserved action `person-export` cannot find the person yet: for
now it fails with a message, and `papaia-ctl person export` names the add-on as
missing. Information and erasure for users, contacts and leads are done by the CRM
administration in EspoCRM (export, delete). `person-erase` and `transfer-ownership` are
not declared.

## Personal data and backup

The volumes `espocrm-dbdata`, `espocrm-data` (attachments, logs, configuration with
secrets), `espocrm-custom` and `espocrm-client-custom` are backup items, and so is the tool
server's audit outbox `espocrm-mcp-audit` (never restore an older state of it while
`papaia-audit` holds rows of `mcp-espocrm`, see [Audit](#audit)). The relay's map
`espocrm-bridge-state` is not; `events-setup` rebuilds it. Nor is
`espocrm-mcp-audit-client`, the copy of the audit client certificate, made again on every
start.

## Exit

The exit export (`espocrm.exit/1`, [`schemas/espocrm-exit-1.json`](schemas/espocrm-exit-1.json))
is made by hand, with the add-on stopped except its database:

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
  espocrm.com in the user interface must be kept. The add-on changes no file of EspoCRM's
  own code and does not remove the notice; the image adds files next to it and raises
  Debian packages and bundled PHP libraries (MIT) with published security fixes
  (`image/Dockerfile`, `image/vendor.lock`).
- **The module OidcBearer** ([espocrm-oidc-bearer](https://github.com/Fidonis/espocrm-oidc-bearer))
  is AGPL-3.0-or-later as well. Its source is that repository at the commit the image was
  built from, for `10.0.13-0.1.1`
  [`81875c7`](https://github.com/Fidonis/espocrm-oidc-bearer/tree/81875c74d6b5be05ee7445d049dfb5b05bc9c27c)
  (release v0.1.1). The image carries the license at `/opt/papaia/OidcBearer.LICENSE`, the
  repository and commit at `/opt/papaia/OidcBearer.SOURCE` and the commit as the label
  `de.fidonis.espocrm-oidc-bearer.ref`.
- The derived image `papaia-espocrm` therefore is a combined work, a modified version of
  EspoCRM, under the AGPL. Its source is listed in [`image/README.md`](image/README.md), next
  to the build files.
- **Offer of the source (AGPL, section 13).** Everyone signed in to the CRM is offered it: a
  link "Source code" in the footer, behind EspoCRM's own line, and a section on the page
  "About" in the user menu, below EspoCRM's own text. Both link this repository's folder
  `espocrm/image` at the commit the image was built from, which answers without an account.
  The footer link is the module PapaiaSource of the image, the text is
  `custom/Espo/Custom/Resources/texts/about.md`; no file of EspoCRM is changed. An
  `about.md` of your own is left alone; the log says when it lacks the link of the running
  image, then add the text of `/opt/papaia/about-source.md`. If you change the image or the
  modules, offer your own source there.
- The provisioning script `runtime/provision.php` talks to EspoCRM through its public
  PHP API at run time and is mounted, not built in, following the MediaWiki add-on's
  runtime directory.
- The operator scripts in [`operator/`](operator/) (`realm.py`, `import_instance.py`) run
  on the host, outside EspoCRM, and use only Docker's command line and Keycloak's admin
  API; they contain no EspoCRM code. The user type and team sync on sign-in is part of
  the module OidcBearer (AGPL, its own repository), not of this add-on.

"EspoCRM" is a trademark of EspoCRM, Inc. This add-on is not made, endorsed or supported by
EspoCRM, Inc.; the name is used only to say which software it runs.

The license exceptions are recorded in [`license-exceptions.toml`](../license-exceptions.toml).

## Known limitations

- **Open EspoCRM advisories.** The add-on runs EspoCRM 10.0.13, the newest release of
  the 10.0 line. Four advisories rated medium are fixed in EspoCRM 10.1 only:
  [GHSA-h9ff-3q26-2v3h](https://github.com/espocrm/espocrm/security/advisories/GHSA-h9ff-3q26-2v3h)
  (stream filters reveal values of fields hidden by field-level rights),
  [GHSA-v6ch-8fwv-584r](https://github.com/espocrm/espocrm/security/advisories/GHSA-v6ch-8fwv-584r)
  (files attached to stream posts are open to people who may read the record but not its
  stream), [GHSA-gmhh-ff8j-mc57](https://github.com/espocrm/espocrm/security/advisories/GHSA-gmhh-ff8j-mc57)
  (the global stream skips the check of the related record) and
  [GHSA-3942-2rh3-f567](https://github.com/espocrm/espocrm/security/advisories/GHSA-3942-2rh3-f567)
  (an attachment id in a formatted text field gives read access to that attachment). All
  need a signed-in CRM user. Until the add-on moves to 10.1, keep confidential content out
  of stream posts and do not rely on field-level rights for it.
- **Revocation list.** The tool server runs with `ESPOCRM_MCP_REVOCATIONS_DISABLED=true`:
  the core's revocation list is not mounted into add-ons yet, so a revoked session keeps
  working until its token expires (minutes).
- **Personal-area contract version 1.** The declaration uses version 1, the one whose
  inline https endpoint makes the core hand Mein Bereich the CA. Version 2 takes the
  endpoint from an `exposes` entry of kind `me`, and that kind binds its audience to
  persons: on `mcp-espocrm` it would lock out the service accounts. Erasure requests to
  the module itself (`erasure_endpoint`) and per-category deletion come with version 2.
- **Person requests** are manual (above).
- **Meine Aufgaben** needs a Mein Bereich built with papaia-kit 0.4.0 or later, which takes
  the task sources from the catalog; an older one does not show the CRM's tasks. A task
  links to the CRM's start page, not to the task (above).
- **Opportunity won** needs the account map: an opportunity created before `events-setup`
  ran and won before the next `events-setup` is reported only when the relay knows its
  account; otherwise it is logged as `unresolved`.
