# papaia-addon-mediawiki

MediaWiki knowledge base add-on for [papaia](https://github.com/Fidonis/papaia).

Adds a MediaWiki wiki with Keycloak login and group sync, namespace-level
access tiers, and the [MediaWiki MCP Server](https://github.com/ProfessionalWiki/MediaWiki-MCP-Server),
through which LibreChat works in the wiki as the signed-in user -- within the
same tiers the browser enforces.

**Requires papaia ≥ 1.3.0** (`addon_api` 2).

---

## Before you start: one URL for the browser and LibreChat

The wiki and its MCP server share one URL, `MW_SERVER` (the MCP server is
`<MW_SERVER>/mcp`). The browser uses it to log in and to consent, and the
LibreChat container uses it to fetch the sign-in metadata, exchange tokens and
call the tools. MCP clients refuse a plain-http server, so it must be **https**
and reachable **from both sides**:

| Setup | `MW_SERVER` | What else |
|---|---|---|
| Single host with the bundled Keycloak (core default `https://host.docker.internal:8110`) | `https://host.docker.internal:8020` (the default) | Nothing: the wiki's port speaks https with a certificate from the papaia local CA, which LibreChat and the browsers that use the bundled Keycloak already trust, and the add-on's LibreChat fragment points there. |
| Behind a reverse proxy with a real host name | `https://wiki.example.org` | Proxy host for `mediawiki:80` ([Reverse proxy](#reverse-proxy)), LibreChat overlay with the URL ([LibreChat](#librechat)). |

A papaia local CA created by papaia 1.9.0 or later signs trusted certificates
for `host.docker.internal`, `localhost` and IP addresses only. The wiki's own
port cannot serve any other host name with it -- clients reject the
certificate -- so a real host name always goes through the reverse proxy. A CA
from an earlier papaia release has no such constraint and keeps working until
`certs/` is replaced.

Either way:

- Only the **wiki login** has a Keycloak client (`mediawiki.json`). The MCP
  server has none: users sign in to it through the wiki.
- LibreChat's sign-in callback must be allowed. The default covers LibreChat
  at `http://host.docker.internal:8000` and at `http://localhost:<any port>`;
  any other `DOMAIN_SERVER` goes into `MEDIAWIKI_MCP_ALLOWED_REDIRECTS`.
- papaia-work's sign-in callback is allowed from the core's
  `WORK_PUBLIC_URL`; see [papaia-work](#papaia-work).

If LibreChat reports *"The MCP server must be authenticated"* or *"No OAuth
metadata discovered"* when connecting, one of these does not hold; see
[LibreChat](#librechat).

---

## Services

| Service | Port | Description |
|---|---|---|
| `mediawiki` | `8020` (configurable), **https** | MediaWiki 1.43 (LTS) with PluggableAuth, OpenIDConnect, Lockdown, OAuth, VisualEditor, Cite, ParserFunctions; also serves the MCP server under `/mcp`. Plain-http port 80 serves the reverse proxy on the add-on network. |
| `mediawiki-db` | internal | MariaDB 11.8 |
| `mediawiki-mcp` | via the wiki, `/mcp` | [MediaWiki MCP Server](https://github.com/ProfessionalWiki/MediaWiki-MCP-Server) with per-user OAuth sign-in |

All services run on the add-on's own bridge network,
`${PAPAIA_PROJECT:-papaia}-mediawiki-net` — `papaia-mediawiki-net` on a default
single-stack host, or `papaia-<env>-mediawiki-net` when several papAIa
deployments share a host. Only the wiki is published on a host port. It
proxies `/mcp` and the OAuth discovery paths (`/.well-known/oauth-*`) to the
MCP server, so one host name, certificate and proxy entry serve both.

| Volume | Content |
|---|---|
| `mediawiki-dbdata` | Pages, revisions, users, groups |
| `mediawiki-images` | Uploaded files |
| `mediawiki-oauth` | Key pair that signs the wiki's OAuth access tokens |
| `mediawiki-mcp-credentials` | The MCP server's OAuth consumer key and secret, written by the wiki |
| `mediawiki-mcp-data` | The MCP server's encrypted session store (who is signed in) |
| `mediawiki-tls` | Certificate and key of the published https port |

### The image

`image/` is the build context of the wiki image: the official `mediawiki:1.43`
image plus PluggableAuth, OpenIDConnect, Lockdown and OAuth, each pinned to a
commit, and the Apache configuration. It is published as
`ghcr.io/fidonis/papaia-mediawiki:<MediaWiki version>-<add-on version>`
(the current tag is in the Components table below), the tag `docker-compose.yml` pulls by default.

The add-on logic is not baked in: `runtime/` (the environment-driven
`LocalSettings.php` with the tier hooks, the entrypoint and the OAuth
bootstrap) is mounted read-only into the container. An add-on update
therefore takes effect on the next start of an existing install, without a
new image, and a change in `image/` comes with a new add-on version and so a
new tag.

When the image cannot be pulled, Docker Compose builds it from `image/`
instead. That needs internet access and takes several minutes; if an
automatic start after install gives up during the build, start the add-on
again once the build has finished.

## Components

The images this add-on runs. Each version is the default of its image variable; set the
variable in `<papaia-config>/addons/mediawiki/.env` to run another one.

<!-- components:start -->
| Component | Version | Role | Image variable |
|---|---|---|---|
| [MediaWiki](https://github.com/Fidonis/papaia-addons/tree/main/mediawiki/image) | `1.43.15-1.3.0` | primary | `MEDIAWIKI_IMAGE` |
| [MediaWiki MCP Server](https://github.com/ProfessionalWiki/MediaWiki-MCP-Server) | `0.27.0` | primary | `MEDIAWIKI_MCP_IMAGE` |
| [MariaDB](https://mariadb.org) | `11.8.10-noble` | sidecar | `MEDIAWIKI_DB_IMAGE` |
<!-- components:end -->

---

## Installation via papaia-ctl

```bash
# 1. Clone this add-on into your workspace
git clone https://github.com/Fidonis/papaia-addons addons

# 2. Install — seeds .env in the config bundle, registers in deployment.yaml, renders config
papaia-ctl addon install mediawiki --path=addons/mediawiki

# 3. Import the Keycloak client and copy its secret (see "Keycloak" below)
#    into KC_MEDIAWIKI_CLIENT_SECRET in <papaia-config>/addons/mediawiki/.env

# 4. Not the single-host default? Set MW_SERVER (and, if LibreChat's
#    DOMAIN_SERVER differs, MEDIAWIKI_MCP_ALLOWED_REDIRECTS) in that .env,
#    and point LibreChat at <MW_SERVER>/mcp (see "LibreChat" below)

# 5. Start the add-on, then the core so nginx joins its network and
#    LibreChat picks up the MCP server
papaia-ctl addon start mediawiki
papaia-ctl start
```

Database password, wiki keys, the break-glass admin password and the MCP
server's signing key are generated on install. The wiki creates the MCP
server's OAuth consumer itself and hands it the credentials over a shared
volume, so no MCP credential has to be copied by hand.

---

## First start

The wiki container brings itself into a usable state before Apache starts
(`runtime/entrypoint.sh`), and every step is safe to repeat:

1. **TLS:** the published port gets a certificate for the host of
   `MW_SERVER`, issued by the papaia local CA (`$PAPAIA_CONFIG_DIR/certs`)
   when it is present, self-signed otherwise. It is kept on the
   `mediawiki-tls` volume and renewed when the host or the CA changes or
   expiry is less than 30 days away. When the CA's name constraints do not
   allow the host (see [Before you
   start](#before-you-start-one-url-for-the-browser-and-librechat)), the
   certificate is kept and a warning names the permitted names; such a host
   belongs behind the [reverse proxy](#reverse-proxy).
2. **Empty database:** `install.php` creates the schema and the break-glass
   admin. The add-on's own `LocalSettings.php` is used afterwards; the one
   `install.php` writes is discarded.
3. **Once per container:** `update.php` creates extension tables and migrates
   the schema after an image upgrade. A new image means a new container, so
   upgrades are covered without paying for it on every restart.
4. **Every start:** the break-glass admin gets its groups and the password
   from `MW_ADMIN_PASSWORD`; rotating it takes effect after a restart. The
   service account gets its groups and its bot password from
   `MW_SERVICE_PASSWORD` (see [Service account](#service-account)).
5. **OAuth:** the key pair that signs access tokens is generated once and kept
   on the `mediawiki-oauth` volume. The MCP server's OAuth 2.0 consumer
   (`papaia-mcp`, owned by the break-glass admin) is created and approved for
   the callback `<MCP public URL>/oauth/callback` and the grants in
   `MEDIAWIKI_MCP_GRANTS`; later starts find it again. The OAuth extension
   never changes the callback or grants of an existing consumer, so a changed
   public URL or grant list creates a new consumer and disables the old one;
   users then consent once more. Going back to an earlier configuration
   re-enables its consumer, unless an administrator disabled it. The key and
   secret go to the `mediawiki-mcp-credentials` volume; the MCP server reads
   them at start and restarts by itself when they change.

---

## Keycloak

The wiki login uses one client in the `papaia` realm,
`integration/infra/keycloak/mediawiki.json`. The MCP server needs none.

**Cores serving `addon_api` 4:** nothing to do. `addon install` generates
`KC_MEDIAWIKI_CLIENT_SECRET`, and `papaia-ctl addon start mediawiki` (as well
as every `papaia-ctl start`) creates the client from the export, with that
secret and `MW_SERVER` as its root URL. A secret changed in the `.env` is set
on the client on the next start.

**Older cores:** import the client by hand (Clients → Import client), set its
root URL to `MW_SERVER` (the redirect URIs are relative to it, the imported
value is `https://host.docker.internal:8020`), then copy its secret
(Credentials tab) over the generated `KC_MEDIAWIKI_CLIENT_SECRET`.

The `groups` protocol mapper on the client puts the user's realm roles into
the `groups` claim, the same shape as the paperless add-on. The MCP server
needs no Keycloak client: users sign in to it through the wiki, so their
Keycloak login is the wiki's.

---

## Access tiers

A tier is a MediaWiki namespace that only some groups may read and edit.
Everyone who logs in reads and edits the main namespace; anonymous visitors
see nothing but the login.

```bash
# Name:id — ids even and >= 3000; each gets a talk namespace at id+1
MW_NAMESPACES=Internal:3000,Management:3002,Operations:3004

# Name=group,group;Name=group — values of the groups claim
MW_NAMESPACE_READ_GROUPS=Internal=internal,management,papaia-admin;Management=management,papaia-admin;Operations=papaia-admin

# Members become sysop + bureaucrat + interface-admin, and can read every tier
MW_SYSOP_GROUPS=papaia-admin
```

The groups are Keycloak **realm roles**: the `groups` mapper of the
`mediawiki` client puts a user's realm roles into the claim. `papaia-admin`
comes with the realm; create every other group named here (for the defaults:
`internal`, `management`) under Realm roles → Create role in the `papaia`
realm, and assign it to the users or Keycloak groups that should read the
tier.

Every tier group named here becomes a wiki group of the same name.
PluggableAuth syncs it from the token on every login, adding and removing
membership, so tier membership is managed in Keycloak -- with the exception of
the [administrators](#administrators). A user needs to log in again to pick up
a new role -- and to lose one; see [Group changes](#group-changes). A
namespace without groups, or groups for an unlisted namespace, stops the wiki
from starting with a message naming the mistake. `papaia-ctl addon start`
then only reports the container as unhealthy; the message is in its log:
`docker logs mediawiki-mediawiki-1`.

### Files

Uploaded files all live in MediaWiki's `File:` namespace, which is not a tier.
A file belongs to a tier through its **name**: `File:Management-Plan.pdf` is in
the Management tier and readable only by its groups. Upload it as
`Management-Plan.pdf`, and embed it as `[[File:Management-Plan.pdf]]`. The
prefix is matched case-insensitively. A name typed as `Management:Plan.pdf`
lands in the same place, since MediaWiki turns the colon into a hyphen; the
upload form then asks once to confirm the changed name.

A file without a tier prefix is readable by **every logged-in user**, no
matter on which page it is embedded. A tier file embedded on a page outside
its tier is shown as a missing file there.

Users outside a tier can neither upload a file with its prefix nor overwrite,
move or delete one.

### What is protected

[Extension:Lockdown](https://www.mediawiki.org/wiki/Extension:Lockdown) refuses
every action on a tier page — view, raw, history, edit, move, diff, old
revisions — to users outside its groups, and removes the namespace from their
search. The add-on applies the same to tier files and closes the paths
Lockdown leaves open, per viewer:

| Path | Handling |
|---|---|
| Tier files: file page, history, talk page, upload, re-upload, move, delete | Refused like a tier page |
| Tier files: original, thumbnails (`img_auth.php`, `thumb.php`, `Special:FilePath`), REST file endpoints | Refused; direct `/images/` access is denied for every file |
| Full-text search, UI and API | Tier namespaces and tier files hidden; hidden namespaces are dropped from the ones a search asks for, and a search in hidden ones only is refused |
| Action API prop modules (`prop=revisions`, `imageinfo`, `info`, …) | Pages and files from hidden tiers reduced to their title, so edit summaries, upload comments, file URLs and metadata stay hidden |
| `Special:Export`, API `export` | Restricted to sysops and the `all-tiers` group |
| `Special:RecentChanges`, `Special:Watchlist`, their feeds, `Special:NewPages`, `Special:Contributions`, `Special:Log` | Entries from hidden tiers filtered out, including edit summaries and upload comments |
| `Special:ListFiles`, `NewFiles`, `MIMESearch`, `ListDuplicatedFiles`, `FileDuplicateSearch`, `UnusedFiles`, `UncategorizedFiles` | Refused to users who cannot read every tier: these list all files with their upload comments and offer no filter |
| Action API list modules (`recentchanges`, `allpages`, `allimages`, `logevents`, `usercontribs`, `allrevisions`, `exturlusage`, `pageswithprop`, …) | Entries from hidden tiers removed from the result |
| Listings built from the link tables: `Special:WantedPages`, `WantedCategories`, `WantedTemplates`, `WantedFiles`, `MostLinkedPages`, `MostLinkedCategories`, `MostLinkedTemplates`, `MostLinkedFiles`, `Categories`, `LinkSearch`, `PagesWithProp`, `ListRedirects`, `BrokenRedirects`, `DoubleRedirects`; API `alllinks`, `alltransclusions`, `allfileusages`, `allcategories`, `allredirects` and the matching `querypage` pages | Refused to users who cannot read every tier: their entries name what a page links to, so a tier page's red links, categories, templates, redirect targets and external URLs would show up |
| Redirects followed by the API (`redirects=1` in `query`, `parse`, `purge`) | The request is refused when a redirect starts in a hidden tier: following it would name the target in place of the tier page |
| Watchlist notification mails | Not sent for a tier page to a watcher outside its tier; anyone can watch any title, and members keep their watchlist after leaving a tier group |
| Lookups by content: the duplicate warnings on upload (UI and API), `prop=duplicatefiles` | Tier files left out, so uploading a copy of a document does not reveal whether, or under which name, it exists in a hidden tier; this covers deleted tier files too |
| Transclusion (`{{:Internal:Page}}`, `msgnw:`, `raw:`, `expandtemplates`, `parse`) and embedded tier files | Only allowed from a page in the same tier, so no rendered or cached page outside a tier carries its content; refused for a viewer outside the tier even when the parse names a tier page as context |

The break-glass admin is a member of the `all-tiers` group and passes every
tier.

`tests/run.sh` checks all of this automatically (see [Testing](#testing)).

### What is not protected

Lockdown is an access layer on top of a wiki built for openness, not a vault.
These still reveal that a page or file exists, and its title:

- red and blue link colours, `#ifexist`, `Special:WhatLinksHere`,
  `Special:AllPages`, category pages, title suggestions while typing;
- the title of a tier page or file in a link from a page the user can read.

Files without a tier prefix are not protected beyond the login, see
[Files](#files). Members of `MW_SYSOP_GROUPS` can reach every tier, see
[Administrators](#administrators).

The rule of thumb: **the wiki holds knowledge with visibility levels, not
secrets.** Keep credentials, personal data that needs protection, and anything
whose title alone is sensitive out of it. To keep files out of the wiki
altogether, set `MW_ENABLE_UPLOADS=false`.

### Administrators

Members of `MW_SYSOP_GROUPS` become sysop, bureaucrat and interface-admin in
the wiki. That makes them able to **read every tier**, whatever
`MW_NAMESPACE_READ_GROUPS` says:

- a bureaucrat can add any user, including themselves, to any tier group at
  `Special:UserRights`;
- a sysop may use `Special:Export`;
- an interface-admin can edit site-wide JavaScript, which runs in every
  user's browser.

A bureaucrat's change at `Special:UserRights` lasts until that user's next
login, when the group sync sets the tier groups from Keycloak again. List
only groups in `MW_SYSOP_GROUPS` whose members may see everything; the
default, `papaia-admin`, is in every tier anyway.

### Through the MCP server

The MCP server holds no access rules of its own. Each user signs in to it once
through the wiki (Keycloak login, then a consent page listing what the MCP
server may do), and every tool call runs as that wiki user with the user's
own groups. The tiers, the filters above and Lockdown therefore apply to
LibreChat exactly as to the browser, and every edit made through LibreChat is
recorded under the user's name.

What the MCP server may do is the grant list in `MEDIAWIKI_MCP_GRANTS`. The
default covers reading, editing and creating pages and uploading files. Moving
pages and files is off: a move out of a tier namespace publishes the page to
every user, and a model acting for a tier member should not be able to make
that slip. The add-on takes the move rights out of MediaWiki's
`createeditmovepage` and `uploadeditmovefile` grants and puts them into a
grant of its own, `movepage`. Add `movepage` to allow moving, `delete` and
`protect` to allow deleting and protecting pages, and `highvolume` for higher
API limits. A grant never adds a right the user does not have.

Changing the list asks every user to consent again; the MCP server picks up
the new consumer by itself within a few seconds, and going back to an earlier
list re-enables that list's consumer. A consumer an administrator disabled at
`Special:OAuthManageConsumers` stays disabled. Each user can review and revoke
the consent at `Special:OAuthManageMyGrants`.

### Group changes

Wiki groups follow Keycloak at the moment of a **browser login to the wiki**,
not continuously. Two consequences:

- **Granting a role** takes effect when the user next logs in to the wiki in
  the browser. Signing in to the MCP server from LibreChat counts as such a
  login only when the browser has no wiki session yet.
- **Revoking a role** takes effect at the same point. Until then the user keeps
  the tier -- in the browser while the wiki session lasts, and in LibreChat
  while the MCP connection lasts: the MCP server refreshes its wiki token on
  its own for up to 30 days without a new login.

### Offboarding

Disabling a user in Keycloak stops new logins, but **not** the MCP
connections the user already has: the MCP server refreshes its wiki token on
its own for up to 30 days, and through it the user keeps reading and editing
everything the wiki account may -- through LibreChat or an MCP client of their
own. To cut a departing user off at once:

1. **Keycloak:** disable the user (or remove the role).
2. **Wiki:** remove the user from the tier groups at `Special:UserRights`, as
   a sysop. This takes effect on the next request, in the browser and through
   the MCP server alike.
3. **MCP connections:** revoke them; this deletes the user's consent and the
   tokens issued under it, as the user could at
   `Special:OAuthManageMyGrants`:

   ```bash
   docker compose -p mediawiki -f addons/mediawiki/docker-compose.yml exec mediawiki \
     php /usr/local/share/papaia-mediawiki/RevokeMcpAccess.php --user=<WikiUser>
   ```

In that order, a login in between cannot add the group back, and the user
cannot sign in to the MCP server again. Disabling the `papaia-mcp` consumer at
`Special:OAuthManageConsumers` ends every user's connections at once.

---

## Mail

```bash
MW_SMTP_HOST=mail-relay:25        # host:port, no authentication; empty = off
MW_EMAIL_FROM=wiki@example.com    # sender and emergency contact
```

With a relay set the wiki sends watchlist and user-talk notifications. Users
cannot mail each other through the wiki. The relay must accept mail from this
host without authentication, as a local relay does; the papaia core ships none.

---

## Break-glass admin

`MW_ADMIN_USER` (default `Admin`) is a local account with sysop and bureaucrat
rights that passes every tier. Its password is `MW_ADMIN_PASSWORD` from the
`.env`, re-applied on every start.

Local login is off in the browser. To use the account:

```bash
# Browser: show the password form for the duration of the emergency
#   MW_ENABLE_LOCAL_LOGIN=true in the .env, then
papaia-ctl addon start mediawiki
#   ... log in at <MW_SERVER>/index.php/Special:UserLogin ...
#   MW_ENABLE_LOCAL_LOGIN=false, then start again

# Command line: no login needed
docker compose -p mediawiki -f addons/mediawiki/docker-compose.yml exec mediawiki \
  php maintenance/run.php createAndPromote --force --sysop --bureaucrat <WikiUser>
```

## Service account

Other add-ons that load or maintain pages over the API sign in as one service
account rather than as a person:

```env
# <user>@<app>: the wiki account and the app id of its bot password
MW_SERVICE_LOGIN=PapaiaService@service
MW_SERVICE_PASSWORD=GENERATE_SECRET   # generated on install
```

The password needs at least 32 characters from `0-9` and `a-w`, such as the
generated value or `openssl rand -hex 32`: MediaWiki does not try any other
bot password at sign-in, so the entrypoint refuses to start with one. The
`<user>` is a name of its own, which the entrypoint creates. It refuses the
break-glass admin and any existing account with a password or a Keycloak
login, which would otherwise end up in every tier.

The manifest lists both under `exports`, so an add-on that requires
`mediawiki` takes them with `default_from_addon: "mediawiki:MW_SERVICE_LOGIN"`
(papaia with `addon_api: 4`). It signs in with `action=login` and these two
values.

On every start the entrypoint:

- creates the account if needed, without a main password, and adds it to
  the groups `bot`, `sysop` and `all-tiers`, so it passes every tier;
- sets the bot password `<app>` to `MW_SERVICE_PASSWORD` with the grants
  `basic`, `highvolume`, `editpage`, `createeditmovepage`, `uploadfile`,
  `uploadeditmovefile` and `delete`. The grants bound what the session can
  do, whatever the groups allow: no moves, no protection, no user rights.
  An unchanged value leaves the bot password alone; a changed one replaces
  it, and the old one stops working;
- removes every other bot password, so this is the only one. After a change
  of `MW_SERVICE_LOGIN`, the former login stops working with the next start.
  The former account keeps its groups but has no way to sign in; take them
  away in `Special:UserRights` if you like.

An empty `MW_SERVICE_PASSWORD` removes the bot password as well; the account
stays, without a way to sign in. After a rotation, reinstall the add-ons that
read the value, since their bundle values are sticky.

Edits carry the bot flag and show the service account as author, so they stay
out of recent changes by default. Bot passwords are otherwise off:
`Special:BotPasswords` is removed for everyone, the break-glass admin
included, so no one can create another one, and people and their API clients
keep signing in through Keycloak and OAuth.

---

## Manual installation

If you are not using `papaia-ctl`, follow these steps.

### 1. Configure environment

```bash
cp .env.example .env
```

Fill in every `CHANGE_ME`, replace every `GENERATE_SECRET` with a random value
(e.g. `openssl rand -hex 24`), and set `KC_MEDIAWIKI_CLIENT_SECRET` after
step 2.

| Variable | Description |
|---|---|
| `OIDC_ISSUER` | Keycloak issuer URL, browser-facing (same value as the core `OIDC_ISSUER`). For a name below `.localhost` the start script forwards the port of this address to the proxy; port 80 cannot be used, it is the wiki's own in its container |
| `PAPAIA_CONFIG_DIR` | papaia config directory; its `certs/local-ca.crt` is trusted for the OIDC calls and by the MCP server, and `certs/local-ca.key` issues the certificate of the https port (since papaia 1.9.0 trusted for `host.docker.internal`, `localhost` and IP addresses only) |
| `MW_SERVER` | URL of the wiki that the browser and LibreChat both reach over https, see [Before you start](#before-you-start-one-url-for-the-browser-and-librechat) |
| `MW_SECRET_KEY`, `MW_UPGRADE_KEY` | Random values |
| `MW_DB_PASSWORD` | Random value |
| `MW_ADMIN_PASSWORD` | Break-glass admin password |
| `MW_SERVICE_PASSWORD` | Service account bot password, at least 32 characters from `0-9` and `a-w` (e.g. `openssl rand -hex 32`); empty = no service access |
| `KC_MEDIAWIKI_CLIENT_SECRET` | Secret of the `mediawiki` Keycloak client |
| `MEDIAWIKI_MCP_SIGNING_KEY` | Random value, at least 32 characters |
| `MEDIAWIKI_MCP_ALLOWED_REDIRECTS` | OAuth callbacks of the MCP clients, e.g. LibreChat's; papaia-work's is added from `WORK_PUBLIC_URL` |

With an external identity provider whose certificate is publicly trusted, set
`MW_OIDC_CA_FILE` of the wiki and `NODE_EXTRA_CA_CERTS` of the MCP server to
an empty value in a compose override, so the system CA bundle is used.

### 2. Register Keycloak clients

See [Keycloak](#keycloak) above.

### 3. Wire the network (Seam 1)

Attach `nginx-proxy-manager` to the add-on network:

```yaml
# papaia-config/overrides/docker-compose.mediawiki.override.yml
services:
  nginx-proxy-manager:
    networks:
      - ${PAPAIA_PROJECT:-papaia}-mediawiki-net
networks:
  ${PAPAIA_PROJECT:-papaia}-mediawiki-net:
    external: true
```

Start the add-on first (it creates the network), then restart the core with
the override:

```bash
docker compose -p mediawiki -f addons/mediawiki/docker-compose.yml \
  --env-file papaia/src/.env --env-file addons/mediawiki/.env up -d
docker compose -f papaia/src/docker-compose.yml \
  -f papaia-config/overrides/docker-compose.mediawiki.override.yml up -d
```

### 4. Add the MCP server to LibreChat (Seam 3)

See [LibreChat](#librechat) below.

### 5. Configure the reverse proxy (Seam 5, optional)

See [Reverse proxy](#reverse-proxy) below.

---

## Reverse proxy

For a real host name, put the wiki behind a TLS-terminating reverse proxy.
`integration/infra/nginx/mediawiki.conf` is a reference for the Nginx Proxy
Manager: a proxy host for `mediawiki:80` (plain http on the add-on network),
with `client_max_body_size` raised for uploads and response buffering off for
`/mcp`. Set `MW_SERVER` to the proxied URL; the MCP server follows at
`<MW_SERVER>/mcp`.

The wiki's own host port speaks https with a certificate from the papaia
local CA (or a self-signed one), which suits a single host and internal use.
A local CA created by papaia 1.9.0 or later signs for `host.docker.internal`,
`localhost` and IP addresses only; for any other host name on that port,
browsers and LibreChat reject the certificate with a permitted subtree
violation, so a real host name always goes through the proxy. Production use
with users outside that trust belongs behind the proxy; the host port can
then be bound to `127.0.0.1` (`HOST_IP`) or left unused. The MCP server,
which downloads files from `MW_SERVER`, trusts the papaia local CA and the
public CAs, but not a self-signed certificate.

---

## LibreChat

LibreChat reaches the MCP server at `<MW_SERVER>/mcp`, as the user's browser
does during sign-in. The add-on's fragment
(`integration/ai/librechat/librechat.yaml`, merged on install) registers it
at `https://host.docker.internal:8020/mcp`, the default. With a different
`MW_SERVER`, replace the URL in the customer overlay
`<papaia-config>/overlay/ai/librechat/librechat.yaml`, which is merged last:

```yaml
mcpServers:
  MediaWiki:
    url: https://wiki.example.org/mcp     # = <MW_SERVER>/mcp

mcpSettings:
  allowedDomains:
    - "wiki.example.org"                  # host of that URL
```

The MCP server accepts LibreChat's sign-in callback,
`<DOMAIN_SERVER>/api/mcp/MediaWiki/oauth/callback`, for the core default
`DOMAIN_SERVER=http://host.docker.internal:8000` and for any
`http://localhost` port. Any other `DOMAIN_SERVER` goes into the add-on `.env`:

```bash
MEDIAWIKI_MCP_ALLOWED_REDIRECTS=https://chat.example.org/api/mcp/MediaWiki/oauth/callback
```

Requirements, and the symptom when one is missing:

| Requirement | Symptom (LibreChat log, `logs/error-*.log`) |
|---|---|
| The LibreChat `url` is `<MW_SERVER>/mcp` | `No OAuth metadata discovered from https://...`, then *"The MCP server must be authenticated"* |
| The URL is https, and LibreChat trusts its certificate (papaia local CA via `NODE_EXTRA_CA_CERTS`, or a public CA) | connection or certificate errors on `/.well-known/oauth-protected-resource` |
| The LibreChat container reaches the URL -- not `localhost`, which is the container itself | `ECONNREFUSED`; the MCP container logs a warning for a `localhost` URL at start |
| The host of the URL is in `mcpSettings.allowedDomains` | `MCPDomainNotAllowedError: Domain "https://..." is not allowed`; the server is reported unreachable |
| LibreChat's callback is allowed | `[MCPOAuth] Failed to initiate OAuth flow` with `a redirect_uri is not permitted`; connecting fails before any sign-in page opens |
| LibreChat holds no registration from an earlier MCP server (see [below](#after-a-reinstall)) | The browser shows *Authorization failed: unknown client_id* (`/mcp/authorize` answers 400); LibreChat's token refresh was answered with `invalid_grant` |

Each user then connects once: in the chat, select the MediaWiki MCP server,
follow the sign-in link (wiki login via Keycloak, then the consent page), and
the tools are available. The connection lasts until the user revokes it or
does not use it for 30 days.

### After a reinstall

LibreChat keeps the client registration and the refresh token it received from
the MCP server in its own database (the `tokens` collection, identifiers
`mcp:MediaWiki:client` and `mcp:MediaWiki:refresh`). Deleting the add-on's
volumes (`papaia-ctl addon uninstall mediawiki --clean-up`) empties the MCP
server's store, and the next install generates a new signing key, so the
`client_id` LibreChat sends is unknown to the new server. Remove the stale
records, then connect again from the MCP menu:

```bash
docker exec papaia-librechat-mongodb-1 mongosh --quiet LibreChat \
  --eval 'db.tokens.deleteMany({identifier: /^mcp:MediaWiki:/})'
```

`papaia-librechat-mongodb-1` is `<PAPAIA_PROJECT>-librechat-mongodb-1`; `papaia`
on a default host. This clears the stored MediaWiki sign-in of every LibreChat
user, so each connects once more. Nothing in the add-on can do this at
uninstall: LibreChat's database belongs to the core.

Other MCP clients sign in the same way. The MCP server trusts loopback
callbacks and those of a few hosted clients by default (see its
documentation); any other client's callback goes into
`MEDIAWIKI_MCP_ALLOWED_REDIRECTS`.

---

## papaia-work

The workplace (papaia-work) connects to the MCP server as a server with its
own sign-in: papaia-work registers with the MCP server, and each person signs
in to the wiki and consents once, as in LibreChat.

papaia-work's callback is `<WORK_PUBLIC_URL>/api/v1/mcp/oauth/callback`. The
MCP server allows it without a setting: `papaia-ctl` passes the core's
`WORK_PUBLIC_URL` to the add-on, and the server's start script adds the
callback to the list in `MEDIAWIKI_MCP_ALLOWED_REDIRECTS`. A changed
`WORK_PUBLIC_URL` takes effect with the next `papaia-ctl addon start
mediawiki`. Without the core, set `WORK_PUBLIC_URL` in the add-on `.env`; an
empty value allows no papaia-work callback.

papaia-work's backend must reach `<MW_SERVER>/mcp` and trust its certificate,
like LibreChat (see [LibreChat](#librechat)).

### Fill the wiki through interviews

The add-on brings a template for the workplace, *Record knowledge* (German:
*Wissen festhalten*). It asks a person about a topic, one question at a time,
and writes a wiki page from the answers. The page is saved under the person's
own name, and only after they confirm the call. Where a system would fill a gap
better than an interview, such as a CRM or a document archive, the template
says so.

The template arrives with `papaia-ctl addon install` or `addon upgrade` and
needs papaia 1.16.0 and papaia-work 0.6.0; older versions ignore it. An
administrator of the workplace sets it up once:

1. Add the wiki's MCP server and sign in. Approve the reading tools, among
   them `search-page`, `get-page` and `get-category-members`, and the writing
   tools `create-page` and `update-page`.
2. In the server's settings, set *The server's instructions* to *replace with
   own text* and paste `integration/work/search-hints.en.md` (German:
   `search-hints.de.md`). The wiki's search finds exact words only; without the
   hints, a question in other words finds nothing.
3. Open the new template, choose the wiki as its tool, add the knowledge search
   if there is one, save and enable it.

Every person connects the server to their wiki account once before their first
interview. The template cannot name the wiki's server itself: it may only name
servers of the platform catalogue, and the wiki has no entry there. For the
same reason, choose the wiki again after taking a new version of the template.

An interview is voluntary. The texts keep names, judgements of colleagues,
customer data and passwords out of the page, and tell the model to add nothing
of its own. A model can still miss one or add a detail nobody mentioned, and
later interviews and answers take over what a page says. Read the draft
sentence by sentence before you confirm it. A page is visible to everyone who
may read its namespace.

---

## Site-specific settings

Every `*.php` file in `settings.d/` (or in `MW_SETTINGS_DIR`) is loaded after
the add-on's own settings — a logo, a skin default, another bundled extension.

---

## Testing

```bash
tests/run.sh            # [--port=18020] [--provider-port=18443] [--lang=en] [--keep]
```

Starts the wiki and its database from this `docker-compose.yml` under a
throw-away project (local login on, no Keycloak needed) with a Mailpit
container as its mail relay, seeds a tier member and a user outside the
tiers, and runs `tests/tier_check.py`: the member writes a tier page, a tier
talk page, a tier redirect, a tier file and a file talk page with random
markers in content, summaries, upload comments, file bytes, link targets,
categories, templates, external links and sort keys, and the outsider then
requests every path listed under [What is protected](#what-is-protected) --
browser, feeds, logs, search, Action API, REST API, revision and page ids,
edit forms, link-table listings, redirect following, `img_auth.php`, thumbnails, the watchlist
and its notification mails -- and tries to upload, overwrite, edit, create,
move and transclude into or from the tier.
No response may carry a marker. The member and the break-glass admin are
positive controls. `tests/service_check.py` then signs in as the
[service account](#service-account), creates, edits and deletes a tier page
with the bot flag, is refused moving and protecting, and finds
`Special:BotPasswords` gone; after a rotation of `MW_SERVICE_PASSWORD` the
former password is refused, and an unchanged one survives a restart. The
entrypoint's script refuses a password outside `0-9` and `a-w`, an existing
account with a password and the admin under another spelling; after a change
of `MW_SERVICE_LOGIN` the former login is refused, and an empty
`MW_SERVICE_PASSWORD` leaves no way in.

Local login then goes off, and `tests/signin_check.py` signs in the way a
browser does: from the login page, by the automatic redirect, and through the
MCP server up to a page made with one of its tools. A stand-in for Keycloak
(`tools/oidc_provider.py`) refuses every callback that
`integration/infra/keycloak/mediawiki.json` does not name. Everything is
removed afterwards.

`--lang` sets `MW_LANG`. MediaWiki names its special pages and namespaces in
that language, so the workflow runs all checks with `en` and with `de`.

The `mediawiki-image` workflow runs it on every change to the add-on, before
an image is published, against the image it has just built
(`MEDIAWIKI_IMAGE=<that tag>`). The compose default is pinned by digest, so a
local build of `image/` is tested by passing its tag the same way. Run it
after changing the tier hooks in `runtime/LocalSettings.php` and after
bumping MediaWiki or an extension;
Dependabot proposes base-image bumps, the extension commits in
`image/Dockerfile` are updated by hand.

---

## Stopping and removing

```bash
# Stop containers (config bundle and volumes kept)
papaia-ctl addon stop mediawiki

# Stop and remove containers and the network (volumes kept)
papaia-ctl addon stop mediawiki --clean-up

# Remove integration only (config bundle kept, containers untouched)
papaia-ctl addon remove mediawiki

# Uninstall: deployment entry, containers and networks removed, settings and volumes kept
papaia-ctl addon uninstall mediawiki

# Uninstall and delete the settings and volumes — wiki content, uploads and MCP sign-ins are gone
papaia-ctl addon uninstall mediawiki --purge-data
```

`papaia-ctl backup` captures the volumes and the config bundle with the
generated secrets; a restore brings back pages, users, groups, uploads, the
OAuth signing keys and the MCP sign-ins.

`uninstall` leaves LibreChat's side of the MCP sign-in untouched. After
`uninstall --clean-up` and a new install, remove the stale registration there
before connecting; see [After a reinstall](#after-a-reinstall).

---

## Security notes

- **Network isolation:** the database and the MCP server are not published;
  the MCP server is reachable only through the wiki's `/mcp` path. Only
  `nginx` joins the add-on network.
- **TLS:** the published host port speaks https only; plain http is served
  only on the add-on network, to the reverse proxy. For users outside the
  papaia local CA's trust, publish the wiki through the reverse proxy.
- **Per-user identity:** the MCP server acts as the signed-in user, never as
  a shared account. The wiki's own permission checks decide every call, and
  edits are attributed to the user. Bot passwords are switched off for
  people; the only one is the service account's (see
  [Service account](#service-account)), exported to add-ons that require
  `mediawiki`.
- **Least privilege for the MCP server:** it acts with the grants in
  `MEDIAWIKI_MCP_GRANTS` only; moving, deleting and protecting pages are off
  by default.
- **Per-service environment:** no container loads the `.env` wholesale. The
  MCP server never sees the database or admin password; the wiki never sees
  the MCP signing key.
- **OAuth consumer:** only sysops can create or approve consumers. The
  add-on's consumer is confidential (client secret), uses PKCE through the MCP
  server, and accepts exactly one callback URL.
- **Sign-in callbacks:** the MCP server hands an authorization only to
  loopback addresses, a few vendor clients, the callbacks in
  `MEDIAWIKI_MCP_ALLOWED_REDIRECTS` and papaia-work's callback under
  `WORK_PUBLIC_URL`.
- **Administrators** (`MW_SYSOP_GROUPS`) can reach every tier; see
  [Administrators](#administrators).
- **Account linking by e-mail** is off (`MW_OIDC_MIGRATE_BY_EMAIL=false`), so
  an identity-provider account cannot take over a wiki account by claiming its
  address.
- **Uploads:** images and PDF only by default. SVG is excluded because it can
  carry script. Files follow the tiers through their name only; see
  [Files](#files).

---

## Known limitations

- **Keycloak client registration** is manual; see [Keycloak](#keycloak).
- **LibreChat URL** of the MCP server is set in the overlay for any
  `MW_SERVER` other than the default; see [LibreChat](#librechat).
- **Group changes** reach the MCP server only with the next browser login to
  the wiki; see [Group changes](#group-changes) and [Offboarding](#offboarding).
- **File listings** (`Special:ListFiles` and similar) are available only to
  users who can read every tier.
- **Search** uses MediaWiki's built-in MariaDB full-text search. Tier members
  tick the tier namespace under *Advanced search* once to include it.
- **`get-file-data`**, the MCP tool that hands a file's image to the model,
  fails with HTTP 403. It downloads the file from the URL the wiki reports,
  which points at `img_auth.php` on `MW_SERVER`. `img_auth.php` serves files
  to browser sessions only: MediaWiki accepts the MCP server's OAuth sign-in
  on its API alone, and the MCP server sends its token only to the wiki's
  internal address, `http://mediawiki`. `get-file`, which returns a file's
  details and download URL, and the page tools are not affected.
