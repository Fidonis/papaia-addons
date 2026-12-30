# papaia-addons

Add-ons for the [papaia](https://github.com/Fidonis/papaia) stack — each one a
self-contained bundle (Compose service, manifest, and Keycloak/LibreChat/Nginx
integration assets) that `papaia-ctl` can install into a running papAIa
deployment.

## Add-ons

| Add-on | Description |
|---|---|
| [`espocrm`](espocrm/) | EspoCRM CRM with Keycloak sign-in + checked MCP server acting with the person's own rights; CRM events for papaia Flow |
| [`mediawiki`](mediawiki/) | MediaWiki knowledge base with access tiers + MCP server with per-user sign-in |
| [`n8n`](n8n/) | n8n workflow automation behind a Keycloak SSO gate |
| [`paperless`](paperless/) | Paperless-ngx document management + OIDC/RBAC MCP server |
| [`paperless-connect`](paperless-connect/) | OIDC/RBAC MCP server for an existing standalone Paperless-ngx instance; unrelated to papaia Connect |
| [`qdrant`](qdrant/) | Qdrant vector database + OIDC/RBAC MCP server |
| [`qdrant-connect`](qdrant-connect/) | OIDC/RBAC MCP server for an existing standalone Qdrant instance |
| [`qdrant-ingest`](qdrant-ingest/) | Scheduled multi-source document ingestion into an existing Qdrant |

## Modules in their own repositories

Modules that keep their add-on bundle in their own repository
(`deploy/papaia-addon/`) are listed in [`catalogue.yaml`](catalogue.yaml), each
pinned to one bundle by version, full commit and bundle digest. This release
lists papaia Studio (`papaia-studio`) and papaia Flow (`papaia-flow`) at 0.3.0,
papaia Assist (`papaia-assist`) at 0.2.0 and papaia Data (`papaia-data`) at
0.1.0, each pinned to the commit of its release tag.

`python tools/catalogue.py list` shows version, description and prerequisites
of each entry. `python tools/catalogue.py fetch <name> --repo <clone> --into <dir>`
copies the pinned bundle out of a clone of the module repository and refuses it
when its digest differs from the catalogue; the copy is what `papaia-ctl addon
install` installs.

Each add-on directory carries its own README, `.env.example`, and
`papaia-app.yaml` manifest. The manifest `version` counts changes to the
add-on; the `components` list in the manifest, mirrored as a table in the
add-on's README, names the software and versions it runs. See
[docs/development.md](docs/development.md) for the manifest contract and the repository's
engineering conventions.

Maintained by [Fidonis](https://fidonis.de).
