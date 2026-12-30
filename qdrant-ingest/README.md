# papaia-addon-qdrant-ingest

Scheduled multi-source document ingestion into an existing Qdrant, for
[papaia](https://github.com/Fidonis/papaia). Built on
[qdrant-ingest](https://github.com/Fidonis/qdrant-ingest) with an
[Apache Tika](https://tika.apache.org/) sidecar for text extraction.

Vectorises documents — PDF, Word, Excel, PowerPoint, Markdown and more — from
S3, WebDAV, SFTP, SMB, FTP, Google Drive, Azure Blob, HTTP or a local
directory into a Qdrant collection, on a cron schedule or on demand.

This is the ingestion half that the [`qdrant`](https://github.com/Fidonis/papaia-addon-qdrant)
and [`qdrant-connect`](https://github.com/Fidonis/papaia-addon-qdrant-connect)
add-ons deliberately leave out. It works with either of them, and with a
Qdrant instance running somewhere else entirely.

**Requires papaia ≥ 1.16.0** (`addon_api` 32). On an older core the add-on stays on its installed
version: the core refuses the upgrade before it changes anything.

---

## Prerequisites

Two things must be in place before the first ingestion run, and neither is
created by this add-on.

**1. At least one Qdrant instance, configured as a named connection.** The
ingester writes points and the per-collection embedding metadata directly to
the Qdrant REST API, so a connection holds the instance's api-key rather than a
scoped token. Connections are declared in
`<papaia-config>/addons/qdrant-ingest/catalog/connections.yaml`, with the api-key
encrypted (keyed by `QI_CONNECTIONS_SECRET`); see
[Add a connection](#add-a-connection). With the `qdrant` add-on on the same host
the URL is `http://host.docker.internal:6333` and the api-key is `QDRANT_JWT_SECRET` from
`<papaia-config>/addons/qdrant/.env`.

**2. An embedding model that the endpoint actually serves.** The model is a
`jobs.yaml` concern — `defaults.embedding.model` or a per-job override, with no
environment fallback, and the core ships none switched on. Declare one first, with
`type: embedding` in `<papaia-config>/overlay/ai/model-gateway/models.yaml`
(`docs/model-gateway.md` of papaia); with LiteLLM, adding it in the LiteLLM Admin UI
works as well. `nomic-embed-text` is the name used in the examples. A model served by
the bundled LocalAI needs no entry; enable its download in `src/ai/localai/models.txt`,
where it is commented out by default. Set a model that is actually served before
running a job; otherwise the dimension probe fails with an error of the model gateway
that does not name the cause (a 404 from LiteLLM).

A Qdrant collection holds vectors of exactly one model: the `_collection_meta`
record the ingester writes carries one `embedding_model` per collection, and
the MCP layer reads it to embed queries the same way. Several jobs may write
into one collection, but they must agree on both the model and the connection —
a mismatch is a validation error at catalog load time.

---

## Services

| Service | Port | Description |
|---|---|---|
| `qdrant-ingest` | `${HOST_IP}:${QI_EXT_PORT:-8300}` → `QI_HTTP_PORT` (8300) | Scheduler, ingestion engine, REST control plane, MCP endpoint |
| `qdrant-ingest-tika` | internal | Apache Tika server for text extraction |

Both run on the add-on's own isolated Docker bridge network,
`${PAPAIA_PROJECT:-papaia}-qdrant-ingest-net` — `papaia-qdrant-ingest-net` on a default
single-stack host, or `papaia-<env>-qdrant-ingest-net` when several papAIa deployments
share a host. `papaia-ctl` resolves the same value when it generates the Seam-1 override.
The ingester publishes one host port, `QI_EXT_PORT` (default 8300), bound to
`HOST_IP` from the core `.env` — loopback when `HOST_IP` is not set. REST and MCP
share it, so restrict who can reach it (a trusted `HOST_IP` or a firewall) and put
no public proxy host in front of it; see the [Security notes](#security-notes). The
Tika sidecar publishes nothing.

## Components

The images this add-on runs. Each version is the default of its image variable; set the
variable in `<papaia-config>/addons/qdrant-ingest/.env` to run another one.

<!-- components:start -->
| Component | Version | Role | Image variable |
|---|---|---|---|
| [qdrant-ingest](https://github.com/Fidonis/qdrant-ingest) | `1.5.0` | primary | `QI_INGEST_IMAGE` |
| [Apache Tika](https://tika.apache.org) | `3.4.0.0` | sidecar | `QI_TIKA_IMAGE` |
<!-- components:end -->

**No web interface.** qdrant-ingest has none since 1.0.0. Jobs, connections and source
credentials are files on the host, runs are started over REST or from the chat; see
[Managing jobs and connections](#managing-jobs-and-connections). papaia-manager manages the
ingester of the core's `rag` profile, not this add-on. An installation that still runs
qdrant-ingest 0.3.4 has steps to do by hand before and after the upgrade: see the upgrade
notes in [`CHANGELOG.md`](CHANGELOG.md).

**Tika 3.4** is the version the `paperless` add-on pins as well. The ingester works with
Tika 3 and 4; the OCR variables `QI_TIKA_OCR_*` take effect with Tika 3 only.

---

## How it reaches Qdrant

An add-on cannot attach to another add-on's network — `attach:` is validated
against the core's compose services — so this add-on reaches every vector
database over the URL of its named connection plus `extra_hosts`, exactly as
`qdrant-connect` reaches a standalone instance. That is not a workaround: it is
why the same code path serves the `qdrant` add-on, `qdrant-connect`, and remote
Qdrant instances.

If you would rather avoid the host-port detour when the `qdrant` add-on runs
on the same machine, add your own override that also joins this container to
the other add-on's network:

```yaml
# <papaia-config>/overrides/addons/docker-compose.qdrant-ingest-net.override.yml
services:
  qdrant-ingest:
    networks:
      - ${PAPAIA_PROJECT:-papaia}-qdrant-net
networks:
  ${PAPAIA_PROJECT:-papaia}-qdrant-net:
    external: true
```

Then set the connection's `url` to `http://qdrant:6333`. Files in
`overrides/addons/` named `docker-compose.qdrant-ingest-*.override.yml` are
applied automatically by `papaia-ctl addon start`. This is an operator
decision, so it is documented here rather than shipped.

---

## How access control works

The two control surfaces are protected differently, because their
consumers are different.

**MCP — OIDC.** Every request must present a Keycloak Bearer token whose
signature, expiry, issuer and audience validate, and whose realm roles include
`QI_OIDC_OPERATOR_ROLE`. LibreChat forwards the caller's own token. The
add-on network is not a sufficient boundary on its own: LibreChat is a
multi-tenant, prompt-injectable, tool-executing runtime sitting on the same
bridge.

The tools are deliberately non-destructive: `list_ingest_jobs`,
`get_ingest_job`, `trigger_reindex`, `get_ingest_status`, `list_ingest_runs`,
`get_ingest_run`, `list_ingest_collections`, `reload_ingest_config`, and
`describe_access` and `check_access` for the caller's own rights. There is
no collection deletion, no orphan cleanup, no run abort. `trigger_reindex` may
only pick a mode no more destructive than the configured one, and a full
reindex requires `mcp_allow_full: true` on the job.

**REST — static bearer token.** `QI_API_TOKEN` is generated on install and
required on every `/v1` route; `/health` is exempt so the container
healthcheck works, `/metrics` follows `QI_METRICS_AUTH`. The consumers here
are operators with `curl` and, later, machines without a user identity — a
client-credentials flow would mean a second Keycloak client and a client
secret in the bundle for a surface whose threat model is "another container on
this bridge".

Neither belongs on a public hostname: REST is a mutation API behind a static
token, MCP a tool server for the chat. The published host port serves both, which
is why it follows `HOST_IP` and falls back to loopback.

---

## Managing jobs and connections

Everything is a file in `<papaia-config>/addons/qdrant-ingest/catalog/`, edited on the
host, plus a REST API for running and watching jobs:

| File | Holds |
|---|---|
| `connections.yaml` | the Qdrant instances, each with a name, a URL and an encrypted api-key |
| `jobs.yaml` | the jobs: source, target collection, mode, schedule |
| `secrets.yaml` | optional: source credentials, encrypted |

The container reads them at `/config/catalog/` and writes none of them; the whole
bundle directory is mounted read-only. It runs as `${UID:-1000}:${GID:-1000}` of the
core `.env`, so the files must be readable for that user. Nothing creates them on
install:

```bash
CATALOG="$PAPAIA_CONFIG_DIR/addons/qdrant-ingest/catalog"
mkdir -p "$CATALOG"
cp qdrant-ingest/connections.example.yaml "$CATALOG/connections.yaml"
cp qdrant-ingest/jobs.example.yaml "$CATALOG/jobs.yaml"
```

A changed file takes effect on start and through a poll every `QI_JOBS_RELOAD_INTERVAL`
seconds (30). `POST /v1/config/reload` and the MCP tool `reload_ingest_config` read
`connections.yaml` and `jobs.yaml` at once. Reloads are transactional: if validation
fails, the previous catalog keeps serving and the errors appear under `GET /v1/config`
and in `/health.config_error`. A run in flight is never interrupted; the new definition
applies at the next one.

Without the files the container starts cleanly: zero jobs, REST and MCP up, `/health`
answering HTTP 200 with `"status": "degraded"` and a `config_error`. A missing catalog
must not put the container into a restart loop.

### Prepare the shell

The commands below use the REST API and the running container. Run this once per
shell, as a user who may read the add-on's `.env` and use Docker:

```bash
QI_ENV="$PAPAIA_CONFIG_DIR/addons/qdrant-ingest/.env"
QI_URL=http://127.0.0.1:8300/v1     # HOST_IP of the core .env and QI_EXT_PORT
qi() {                              # curl with the token, kept off the command line
  curl -sS -H @<(printf 'Authorization: Bearer %s' \
      "$(sed -n 's/^QI_API_TOKEN=//p' "$QI_ENV")") \
    -H 'Content-Type: application/json' "$@"
}
QI_CONTAINER="$(docker ps -q --filter label=de.fidonis.module=papaia-qdrant-ingest \
  --filter label=de.fidonis.role=ingester)"

qi "$QI_URL/jobs"
```

With several papAIa deployments on one host the last filter names one container per
deployment; set `QI_CONTAINER` to the right one.

### Add a connection

A connection's `api_key` is stored encrypted, never in the clear: a literal value is a
validation error. Make the encrypted value with the ingester's own code. The command
asks for the key, so it stays out of the shell history, and uses the
`QI_CONNECTIONS_SECRET` of the container:

```bash
docker exec -it "$QI_CONTAINER" python -c \
  "import getpass, os; from connections.crypto import encrypt; print(encrypt(getpass.getpass('value: '), os.environ['QI_CONNECTIONS_SECRET']))"
```

Paste the printed `enc:1:…` value into `connections.yaml`:

```yaml
version: 1
connections:
  - name: primary                             # a-z, 0-9, _ and -; unique
    url: http://host.docker.internal:6333     # the `qdrant` add-on on this host
    api_key: "enc:1:…"                        # leave out for a Qdrant without a key
```

For the `qdrant` add-on the key is `QDRANT_JWT_SECRET` from
`<papaia-config>/addons/qdrant/.env`. The change is picked up within 30 seconds, or at once
with `qi -X POST "$QI_URL/config/reload"`. Then `connections.errors` is empty and
`count` is the number of entries:

```bash
qi "$QI_URL/config" | jq .connections
```

- Every job names one connection in `target.connection`, and all enabled jobs on one
  collection must name the same one.
- To change a key, make a new value and replace the old one. Before a connection is
  removed, remove the jobs that name it.
- **A new `QI_CONNECTIONS_SECRET` makes every stored value unreadable**, here and in
  `secrets.yaml`. Encrypt them all again after the restart.

### Create, change and remove a job

A job is an entry under `jobs:` in `jobs.yaml`; `defaults:` holds what all jobs share.
[`jobs.example.yaml`](jobs.example.yaml) has entries for a local directory, S3 and
WebDAV:

```yaml
jobs:
  - id: handbook
    enabled: true
    source:
      type: local
      label: handbook
      path: /data/local/handbook
    filters:
      include: ["**/*.md", "**/*.pdf"]
    target:
      collection: handbook
      connection: primary
    mode: upsert
    schedule:
      cron: "0 3 * * *"
```

Check a draft before it takes effect (needs `jq`; nothing is written), then put it in
place and load it:

```bash
jq -Rs '{raw: .}' jobs.draft.yaml | qi --data-binary @- "$QI_URL/config/validate"
cp jobs.draft.yaml "$CATALOG/jobs.yaml"
qi -X POST "$QI_URL/config/reload"
qi "$QI_URL/jobs/handbook/preview"        # the files the filters match
```

- **Change:** edit the entry and reload. A new model, other chunking or `hybrid` embeds the
  job's documents again at the next run; another schedule or description does not.
- **Rename or remove:** the points of the old id stay in Qdrant. List them with
  `qi "$QI_URL/orphans"` and delete them with
  `qi -X DELETE "$QI_URL/orphans/<old id>?confirm=true"`, while their connection still
  exists.

Each job picks one of three modes:

| Mode | Behaviour |
|---|---|
| `full` | Rebuilds the job's slice from scratch via a generation sweep — no blind window, and sibling jobs writing to the same collection are untouched |
| `append` | Only adds documents whose source is not yet known. Never updates, never deletes; changed documents are counted so the drift is visible |
| `upsert` | Adds new documents, re-embeds changed ones, and removes those that vanished from the source, behind two deletion guards |

Documents for sources of type `local` are read from `/data/local`, bound from
`QI_LOCAL_MOUNT`. Its default is this add-on's own bundle directory — a path
that always exists, so a fresh install never fails on the mount — and it is
meant to be pointed at the real document directory.

### Run, watch and pause a job

```bash
qi -X POST "$QI_URL/jobs/handbook/run" -d '{"dry_run": true}'   # no embedding, no writes
qi -X POST "$QI_URL/jobs/handbook/run"                          # in the job's own mode
qi -X POST "$QI_URL/jobs/handbook/run" -d '{"mode": "full"}'    # rebuild
qi "$QI_URL/runs?job_id=handbook&limit=5"                       # status and counters
qi "$QI_URL/runs/<run id>"                                      # with the event log
qi "$QI_URL/jobs/handbook/documents?status=failed_extract"      # what happened to a file
qi -X DELETE "$QI_URL/runs/<run id>"                            # stop a run
qi -X POST "$QI_URL/jobs/handbook/pause"                        # no scheduled runs ...
qi -X POST "$QI_URL/jobs/handbook/resume"                       # ... until this
```

A pause ends with a restart of the container. To switch a job off for good, set
`enabled: false` in `jobs.yaml`. Holders of the operator role can list, inspect and start
jobs from the chat as well.

### Store source credentials

Credentials never go in `jobs.yaml`. Every secret-typed source field accepts only
`${env:QI_SECRET_<NAME>}`; a literal is a validation error naming the job and the field.
Only names matching `^QI_SECRET_[A-Z0-9_]+$` resolve, so a tampered catalog cannot read
`QI_CONNECTIONS_SECRET` or `QI_API_TOKEN`. The value comes from one of two places:

- **`secrets.yaml`, encrypted.** Make the value with the command from
  [Add a connection](#add-a-connection) and add it. It takes effect without a restart:

  ```yaml
  version: 1
  secrets:
    - name: QI_SECRET_NEXTCLOUD_APP_PASSWORD
      value: "enc:1:…"
  ```

- **The add-on's `.env`, in the clear.** Three empty slots ship in `.env.example`, and any
  number of further `QI_SECRET_<NAME>` keys may be appended; the seeding step never removes
  or overwrites them. Then run `papaia-ctl addon start qdrant-ingest`. A value here wins
  over the one in `secrets.yaml`.

The encryption keeps a credential out of casual sight, such as a copied file or a
screenshot. Whoever can read both `secrets.yaml` and the `.env` can decrypt it.

### Reference

The schema of the files, all source types (SharePoint, OneDrive and IMAP included), ZIP
archives, rights per document, hybrid search, review before indexing, and every setting and
REST call are in the
[qdrant-ingest documentation](https://github.com/Fidonis/qdrant-ingest/tree/v1.5.0/docs).
Its connection registry (`${connect:…}`) and change events are not set up by this add-on.

---

## Model gateway key

`QI_EMBEDDING_API_KEY` is the key the add-on embeds with. With the model gateway of papaia,
`PAPAIA_MODEL_GATEWAY` in `<papaia-config>/.env` decides which one it is:

| `PAPAIA_MODEL_GATEWAY` | Key |
|---|---|
| `agentgateway`, the default of a new installation since papaia 1.16.0, without LiteLLM | a key of your own, made in the steps below |
| `litellm` or empty | `LITELLM_MASTER_KEY` from `<papaia-config>/ai/litellm/.env`; LiteLLM does not know the keys of the steps below |

1. Add an entry to the list `keys` in
   `<papaia-config>/overlay/ai/model-gateway/keys.yaml`; create the file if it is missing.
   Keep the entries it has: removing one revokes its key.

   ```yaml
   keys:
     - name: qdrant-ingest
       models: [nomic-embed-text]  # every embedding model of jobs.yaml
       class: internal             # the highest data class to embed
   ```

2. Run `papaia-ctl start`. It writes the key to
   `<papaia-config>/ai/agentgateway/secrets/operator/qdrant-ingest`.
3. Enter the content of that file as `QI_EMBEDDING_API_KEY` in
   `<papaia-config>/addons/qdrant-ingest/.env` and run `papaia-ctl addon start qdrant-ingest`.

`models` names every embedding model of `jobs.yaml`: `defaults.embedding.model` and the
overrides of single jobs. The key reaches no other model.

**Class.** Each request names the class of the job's target collection, the field `data_class` of
its entry in `_collection_meta`, or `internal` without one.
The gateway refuses a request with `403 class_exceeded` when that class is above the `class` of
the key, and also when it is above the class of the model, which is `internal` unless you raised
it. For data of a higher class raise both, the model's only if it may receive such data, and run
`papaia-ctl start`. The class of a model is part of its entry in
`<papaia-config>/overlay/ai/model-gateway/models.yaml`, here for a model of the bundled LocalAI:

```yaml
models:
  - name: nomic-embed-text
    url: http://localai:8080/v1
    key: LOCALAI_API_KEY
    type: embedding
    class: personal
```

A model declared in `overlay/ai/litellm/config.yaml` takes it from
`model_info.papaia_max_class` there. `docs/model-gateway.md` of papaia describes these files.

agentgateway also accepts `LITELLM_MASTER_KEY` while the `.env` of an active add-on holds it, for
embeddings and reranking only. That is a transition for existing installations: such requests are
not checked against a data class, and `papaia-ctl doctor` names the add-on.

---

## Installation via papaia-ctl

```bash
# 1. Clone this addon into your workspace
git clone https://github.com/Fidonis/papaia-addon-qdrant-ingest addons/qdrant-ingest

# 2. Install — seeds .env in the config bundle, registers in deployment.yaml, renders config
papaia-ctl addon install qdrant-ingest --path=addons/qdrant-ingest

# 3. Follow the Keycloak checklist printed by install (see below)

# 4. Edit CHANGE_ME values in <papaia-config>/addons/qdrant-ingest/.env
#    (QI_EMBEDDING_API_KEY: see Model gateway key, above)

# 5. Place the connection list and the job catalog
mkdir -p "$PAPAIA_CONFIG_DIR/addons/qdrant-ingest/catalog"
cp addons/qdrant-ingest/connections.example.yaml \
   "$PAPAIA_CONFIG_DIR/addons/qdrant-ingest/catalog/connections.yaml"
cp addons/qdrant-ingest/jobs.example.yaml \
   "$PAPAIA_CONFIG_DIR/addons/qdrant-ingest/catalog/jobs.yaml"

# 6. Start the addon
papaia-ctl addon start qdrant-ingest

# 7. Encrypt the api-key of the connection and adjust the jobs
#    (Managing jobs and connections, above)
```

`QI_API_TOKEN` and `QI_CONNECTIONS_SECRET` are generated during install — you never
enter them by hand.

`GET /health` reports the catalog state and the reachability of Qdrant, the
embeddings endpoint and Tika; `GET /v1/jobs/<id>/preview` shows what the
filters actually match, and `POST /v1/jobs/<id>/run` with `{"dry_run": true}`
runs everything except embedding and writing.

---

## Manual installation

If you are not using `papaia-ctl`, follow these steps manually.

### 1. Configure environment

Copy `.env.example` to `.env` in this directory:

```bash
cp .env.example .env
```

Edit `.env`, fill in all `CHANGE_ME` values, and replace `GENERATE_SECRET`
with a strong random value (`openssl rand -hex 24`):

| Variable | Description |
|---|---|
| `OIDC_ISSUER` | Keycloak issuer URL (same value as `AUTH_HOST` in your papaia setup) |
| `PAPAIA_CONFIG_DIR` | Path to the directory created by `papaia-ctl setup` |
| `QI_CONNECTIONS_SECRET` | Encrypts the Qdrant api-keys in `connections.yaml` and the values in `secrets.yaml`; any strong random value |
| `QI_EMBEDDING_API_KEY` | The key for the embeddings endpoint, see [Model gateway key](#model-gateway-key) |
| `QI_API_TOKEN` | Bearer token for the REST control plane |
| `QI_EXT_PORT` | Optional. Host port the ingester is published on (default `8300`), bound to `HOST_IP` from the core `.env` |

`mcp-qdrant-ingest` needs no client secret: it is a Bearer-token resource
server that verifies incoming tokens against Keycloak's public JWKS endpoint
and never authenticates itself to Keycloak.

### 2. Register Keycloak objects

In the Keycloak admin UI, in the `papaia` realm:

**Client `mcp-qdrant-ingest`** (resource server, no flows):
- Client ID: `mcp-qdrant-ingest`
- No redirect URIs
- All flows disabled
- (see `integration/infra/keycloak/mcp-qdrant-ingest.json`)

**Audience mapper on the `librechat` client — mandatory, do not skip:**
Add a protocol mapper of type *Audience* to the existing `librechat` client:
- Name: `mcp-qdrant-ingest-audience`
- Included Client Audience: `mcp-qdrant-ingest`
- Add to access token: yes
- (see `integration/infra/keycloak/librechat-audience-mapper.json`)

> **Why this step is security-critical.** This mapper is the only thing that
> puts `mcp-qdrant-ingest` into the `aud` claim of the access token LibreChat
> forwards. Any token whose audience does not match `QI_OIDC_AUDIENCE` is
> rejected, so without the mapper every MCP call fails with `401`.
>
> Verify it with **Clients → librechat → Client scopes → Evaluate**: generate
> an access token and confirm `mcp-qdrant-ingest` appears in `aud`. Checking
> the *Dedicated* mappers tab alone is not sufficient — a mapper can also
> arrive through an assigned client scope.

**Realm role `qdrant-ingest-operator` — mandatory, manual:**
Realm roles are outside the add-on integration contract, so neither
`papaia-ctl` nor the papaia manager creates them.

- **Realm roles → Create role** → name `qdrant-ingest-operator`
  (see `integration/infra/keycloak/qdrant-ingest-operator-role.json`)
- Assign it to the users allowed to drive ingestion — **Users → *user* →
  Role mapping**.

The role name must match `QI_OIDC_OPERATOR_ROLE`. It reaches the server
through `realm_access.roles`, which the `librechat` client already emits.
Without it every MCP call is rejected with `403 missing_operator_role`.

### 3. Wire the network (Seam 1)

`papaia-ctl` writes this override for you (`papaia-ctl addon install qdrant-ingest`),
resolving the network name from `PAPAIA_PROJECT` in the core `.env`. To wire it by hand,
attach `librechat` and the model gateway to the same network the add-on creates:

```yaml
# papaia-config/overrides/docker-compose.qdrant-ingest.override.yml
services:
  librechat:
    networks: [qdrant-ingest]
  agentgateway:  # or litellm, see below
    networks:
      qdrant-ingest:
        aliases: [model-gateway]
networks:
  qdrant-ingest:
    name: ${PAPAIA_PROJECT:-papaia}-qdrant-ingest-net
    external: true
```

The service of the model gateway is `agentgateway` where `PAPAIA_MODEL_GATEWAY` in
`<papaia-config>/.env` says so, and `litellm` where it says `litellm` or is empty. Name
that one: `model-gateway` is its alias on the network, not a service Compose knows. Where
both run, only the one the setting names gets the alias.

The model gateway is attached for the embeddings endpoint at
`http://model-gateway:4000`; drop it if
`QI_EMBEDDING_API_URL` points somewhere else. `librechat` is the MCP client;
drop it if you only use the REST control plane.

Start the addon network first (creates the Docker network):

```bash
docker compose -f addons/qdrant-ingest/docker-compose.yml up -d
```

Then restart the core stack to pick up the override:

```bash
docker compose -f papaia/src/docker-compose.yml \
  -f papaia-config/overrides/agentgateway.compose.yml \
  -f papaia-config/overrides/docker-compose.qdrant-ingest.override.yml \
  up -d
```

`agentgateway.compose.yml` holds the keys and the names of agentgateway; leave the line out
with LiteLLM. Compose applies only the files named here, so add every other override of
`papaia-config/overrides/` your installation uses, or run `papaia-ctl start` instead, which
loads them all, this one included.

### 4. Add the MCP server to LibreChat (Seam 3)

Add the following to your effective `librechat.yaml`
(or to `papaia-config/overlay/ai/librechat/librechat.yaml`):

```yaml
mcpServers:
  QdrantIngest:
    title: 'Qdrant Ingest'
    description: 'Inspect and trigger the document ingestion jobs feeding your Qdrant collections.'
    type: streamable-http
    url: http://qdrant-ingest:8300/mcp
    headers:
      Authorization: "Bearer {{LIBRECHAT_OPENID_ACCESS_TOKEN}}"
    startup: false
```

Also add `qdrant-ingest:8300` to `mcpSettings.allowedDomains`:

```yaml
mcpSettings:
  allowedDomains:
    - "http://qdrant-ingest:8300"
    # ... keep any existing entries
```

---

## Stopping and removing

```bash
# Stop containers (leave config bundle and data intact)
papaia-ctl addon stop qdrant-ingest

# Stop and remove containers (volumes kept)
papaia-ctl addon stop qdrant-ingest --clean-up

# Remove integration only (config bundle kept, containers untouched)
papaia-ctl addon remove qdrant-ingest

# Uninstall (deployment entry + containers + networks; settings and volumes are kept)
papaia-ctl addon uninstall qdrant-ingest

# ... and delete the settings and the cache and state volumes as well
papaia-ctl addon uninstall qdrant-ingest --purge-data
```

The `qi-cache` and `qi-state` volumes survive everything except `--clean-up` /
`down -v`. Losing them is recoverable but not free: without `qi-state` an
`upsert` job re-extracts and re-embeds its whole corpus (correct, expensive),
and an `append` job relies on its state-loss probe to avoid duplicating it.
Vectors already written to Qdrant are never affected — they live in the
vector database, not here.

---

## Security notes

- **Network isolation:** both services run on the add-on's own bridge
  (`papaia-qdrant-ingest-net`, or `papaia-<env>-qdrant-ingest-net` — one per deployment
  on a shared host), isolated from the papaia core network. Only `librechat` and the model gateway
  are attached, via the generated compose override.
- **The ingester holds the Qdrant api-key.** It writes `_collection_meta` on
  every run, which the MCP layer refuses as a system collection, so it talks
  to Qdrant directly. Treat this container as privileged with respect to the
  vector database.
- **Two authenticated surfaces, none of them public.** MCP validates Keycloak
  tokens and requires the operator realm role; REST requires a static bearer
  token.
- **The published port serves both surfaces.** `QI_EXT_PORT` is bound to
  `HOST_IP` from the core `.env` and falls back to `127.0.0.1` when `HOST_IP`
  is unset. On a host where `HOST_IP` is `0.0.0.0`, REST and MCP are reachable
  on every interface and are protected only by their token and OIDC checks:
  set `HOST_IP` to a trusted interface or restrict the port with a firewall,
  and do not forward it to the internet.
- **The bundle directory is mounted read-only.** The container writes only to its
  two volumes. It runs as the host uid (`UID`/`GID` from the core `.env`, default
  1000), so that it can read the catalog files. If that uid is not the owner of an
  existing `qi-cache` or `qi-state` volume, change the owner once.
- **Source credentials stay out of git.** They live in the bundle `.env` or
  encrypted in `secrets.yaml`; `jobs.yaml` may reference them but never contain
  them, and that is enforced, not merely documented.
- **`acl_tags` are what the MCP layer's document-level policies filter on.**
  A job that omits them produces documents no `doc_policy` can narrow.

---

## Known limitations

- **No interface for managing jobs.** papaia-manager owns the add-on's lifecycle and
  its `.env`, not the catalog; see
  [Managing jobs and connections](#managing-jobs-and-connections).
- **Realm roles** are outside the integration contract — `qdrant-ingest-operator`
  is always a manual step, as is the ACL grant that lets a role read the
  collection afterwards.
- **`mcpSettings.allowedDomains`** must be updated manually (or via overlay)
  when adding this addon to a papaia core that merges lists by replacement
  rather than by append.
- **Keycloak client registration** is not automated in this version; see
  step 2 above.
- **One embedding model per collection.** Changing a collection's model means
  a `full` run with `full_scope: collection` — that is the only path that
  recreates the collection with a new vector dimension.
- **One connection per collection.** A collection lives in exactly one Qdrant,
  so all enabled jobs on it must name the same `target.connection`.
- **Orphan cleanup needs the connection still defined.** A renamed job's
  points are counted and deleted across every connection currently in
  `connections.yaml`; if the connection was removed, its orphan points stay
  (the state rows are still cleaned).
- **OCR for scanned PDFs and images needs the `-full` Tika image**, selected
  via `QI_TIKA_IMAGE`. The default image skips image-only pages, records them
  as `skipped_no_text`, and does not retry until the file changes.
- **Renaming a job orphans its points.** They are detected at reload, listed
  under `GET /v1/orphans` and removed with
  `DELETE /v1/orphans/{job_id}?confirm=true`. Deliberately not exposed
  over MCP.
- **The add-on's own `.env` is visible inside the container** as `/config/.env`.
  Those values are already in the process environment, so no additional secret is
  exposed by the mount.
