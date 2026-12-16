# Source of the image papaia-espocrm

`ghcr.io/fidonis/papaia-espocrm` is a modified version of EspoCRM and, as a whole, licensed
under the GNU Affero General Public License, version 3 or later, with EspoCRM's additional
terms under section 7(b). This folder is the part of its source that is not published
elsewhere, and names the rest. An image links this folder at the commit it was built from:
in the footer of the CRM, on its page "About" and as the label
`org.opencontainers.image.revision`.

| Part | Source |
| --- | --- |
| EspoCRM 10.0.13, its own code unchanged | [espocrm/espocrm, tag 10.0.13](https://github.com/espocrm/espocrm/tree/10.0.13) |
| Base image `docker.io/espocrm/espocrm:10.0.13-apache` | [espocrm/espocrm-docker](https://github.com/espocrm/espocrm-docker), the commit in the base image's label `org.opencontainers.image.revision` |
| PHP libraries newer than in EspoCRM's release | [`vendor.lock`](vendor.lock): version, commit and archive of each |
| Debian packages newer than in the base image | `DEBIAN_SECURITY_UPGRADES` in the [`Dockerfile`](Dockerfile): name and version of each; their sources are in Debian's archive and at [snapshot.debian.org](https://snapshot.debian.org/) |
| Module OidcBearer, sign-in of the tool server | [Fidonis/espocrm-oidc-bearer, `d6e51c6`](https://github.com/Fidonis/espocrm-oidc-bearer/tree/d6e51c60ac6969e76b3661dcb2fb85d1a69378f4) |
| Module PapaiaSource, the link in the footer | [`PapaiaSource/`](PapaiaSource/) |
| Text on the page "About", start step, Apache configuration | [`about-source.md`](about-source.md), [`papaia-start.sh`](papaia-start.sh), [`papaia-currency.php`](papaia-currency.php), [`papaia-published.conf`](papaia-published.conf) |

Build the image from a checkout of this repository:

```
docker build -t papaia-espocrm:<tag> --build-arg RECIPE_REF="$(git rev-parse HEAD)" espocrm/image
```
