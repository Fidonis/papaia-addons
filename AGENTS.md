# papaia-addons — contributor guide

The structure of this repository, the manifest contract, the conventions and the
release process are described in [docs/development.md](docs/development.md). This
file is the short version for anyone about to change the repository.

## Before you change something

- Each add-on is a self-contained directory: `papaia-app.yaml` (the manifest),
  `docker-compose.yml`, `.env.example`, `README.md` and `CHANGELOG.md`. Add-ons share
  no code.
- The image defaults in `docker-compose.yml` are the source of truth for component
  versions. After changing one, run `python tools/components.py fix` instead of
  editing the manifest, `.env.example` and the README table by hand.
- Every image default is pinned as `name:tag@sha256:<digest>`.
- Add-on versions and their changelog sections are written in the release-cut pull
  request, not in feature or fix pull requests.
- Modules that keep their bundle in their own repository are listed in
  `catalogue.yaml`, which `python tools/catalogue.py pin` writes; do not edit it by
  hand.

## Checks to run before pushing

Run them with the pinned CI tool set, `UV_PROJECT=tools/ci uv run --locked <command>`:

| Check | Command |
|---|---|
| YAML | `yamllint .` |
| Shell scripts | `shellcheck --severity=warning <script>` |
| Python | `ruff check .` |
| Manifests, versions, changelogs, catalogue | `python tools/components.py check` |
| Image pins | `python tools/image_refs.py check` |
| Unit tests | `python -m unittest discover -s tools` |
| Markdown files at the root | `python tools/root_markdown.py` |
| Denied terms in the lines you add | `python tools/word_check.py <base>..HEAD` |
| Commit metadata | `papaia-kit repo commits <base>..HEAD` |

## Commits and pull requests

- Pull request titles follow Conventional Commits (`feat:`, `fix:`, `docs:`,
  `chore:`, ...): lower case, imperative mood, no trailing period; `!` marks a
  breaking change.
- Every commit carries the `Signed-off-by:` line of its author (Developer
  Certificate of Origin); co-author trailers are not accepted.
- Branch prefixes: `feat/`, `fix/`, `docs/`, `refactor/`, `test/`, `ci/`, `chore/`.
  Milestone branches are `releases/<x.y.z>`; never push to them or to `main`
  directly.
- Never commit `.env` files, generated secrets or credentials; `.env.example` holds
  placeholders only.
- LF line endings, no trailing whitespace.
