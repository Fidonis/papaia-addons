# ═══════════════════════════════════════════════════════════════════════════
# papaia-addon-mediawiki — MediaWiki image
# by Fidonis GmbH · https://fidonis.de
#
# MediaWiki 1.43 (LTS) with the extensions the add-on relies on baked in, so
# a container start never reaches out to the network:
#   PluggableAuth + OpenIDConnect  Keycloak login with group sync
#   Lockdown                       namespace-level read restrictions
#   OAuth                          per-user sign-in for the MCP server
#   VisualEditor, Cite, ParserFunctions, WikiEditor  bundled with core
#
# Extensions are pinned to a commit on their REL1_43 branch rather than the
# branch head, and both base images to the tag and the digest of their image
# index, so two builds of the same tag start from the same layers. A rebuilt
# upstream tag (new Debian packages under the same MediaWiki release) is
# taken by moving the digest, together with a new add-on version.
#
# The image holds no add-on logic: LocalSettings.php, the entrypoint and the
# OAuth bootstrap live in ../runtime and are mounted read-only by
# docker-compose.yml, so an add-on update takes effect on the next start
# without a new image. A change in this directory needs a new image tag:
# <MediaWiki version>-<add-on version>, see papaia-app.yaml.
# ═══════════════════════════════════════════════════════════════════════════
FROM docker.io/library/composer:2.11.3@sha256:7300b1d7254fa3d1db0d6b30f006f7898fc768f28db6720607cb66e59566032f AS composer

FROM docker.io/library/mediawiki:1.43.13@sha256:37070403ae62f77add55017a7692d9e4e1d068128f002d2ac91e278b2ffd8bd2

ARG PLUGGABLEAUTH_REF=afec61097c7b08e0c67641cc9cb5ee27b2d627f7
ARG OPENIDCONNECT_REF=975992f2978e11f66b1ad5fd64e005592ba2fec3
ARG LOCKDOWN_REF=acd8edcd542f8b057929908667d4962ee295cc0f
ARG OAUTH_REF=ce3cc800e24142c04654d59597b0f89c107e3dd2

COPY --from=composer /usr/bin/composer /usr/local/bin/composer

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Debian security updates that the base digest does not carry yet, each
# raised to exactly the fixed version (no blanket upgrade). Drop a line once
# the base image ships that version or a newer one. One comment line per pin
# names the package, the version and the advisory it fixes
# (tools/test_mediawiki_image.py holds the two lists together):
#
#   libzstd1                 1.5.7+dfsg-1+deb13u1  CVE-2026-124851
#   libssl3t64               3.5.10-1~deb13u1      CVE-2026-107494, CVE-2026-124709 (DSA-6682-1)
#   openssl                  3.5.10-1~deb13u1      CVE-2026-107494, CVE-2026-124709 (DSA-6682-1)
#   openssl-provider-legacy  3.5.10-1~deb13u1      CVE-2026-107494, CVE-2026-124709 (DSA-6682-1)
#   libc6                    2.41-12+deb13u6       CVE-2026-136270
#   libc-bin                 2.41-12+deb13u6       CVE-2026-136270
#   libc-dev-bin             2.41-12+deb13u6       CVE-2026-136270
#   libc6-dev                2.41-12+deb13u6       CVE-2026-136270
#   login.defs               1:4.17.5-0+deb13u1    CVE-2026-150246 (DSA-6714-1)
#   passwd                   1:4.17.5-0+deb13u1    CVE-2026-150246 (DSA-6714-1)
#   linux-libc-dev           6.12.122-1            CVE-2026-139281, CVE-2026-145924 (CRITICAL) and 177 HIGH kernel CVEs
#   apache2                  2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#   apache2-bin              2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#   apache2-data             2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#   apache2-utils            2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#
# The build fails on purpose when a pin no longer applies: the Debian security
# mirror keeps only the newest version of a package, and `--only-upgrade` to a
# version older than the one in the base digest would be a downgrade. Both
# break a rebuild of an already released tag (and the compose `build:`
# fallback), instead of silently taking a different package set than the one
# that was scanned. So the pins move with every rebuild: re-pin each line to
# the current fixed version or drop it, and remove the whole block at the next
# wiki base image bump that carries these versions.
ARG DEBIAN_SECURITY_UPGRADES="\
libzstd1=1.5.7+dfsg-1+deb13u1 \
libssl3t64=3.5.10-1~deb13u1 \
openssl=3.5.10-1~deb13u1 \
openssl-provider-legacy=3.5.10-1~deb13u1 \
libc6=2.41-12+deb13u6 \
libc-bin=2.41-12+deb13u6 \
libc-dev-bin=2.41-12+deb13u6 \
libc6-dev=2.41-12+deb13u6 \
login.defs=1:4.17.5-0+deb13u1 \
passwd=1:4.17.5-0+deb13u1 \
linux-libc-dev=6.12.122-1 \
apache2=2.4.72-1~deb13u1 \
apache2-bin=2.4.72-1~deb13u1 \
apache2-data=2.4.72-1~deb13u1 \
apache2-utils=2.4.72-1~deb13u1"

# PHP packages of the vendor directory of MediaWiki core (/var/www/html/vendor)
# with a published security fix that the MediaWiki release does not ship yet,
# each raised to exactly the fixed version (no other package is upgraded).
# One comment line per pin names the package, the version and the advisory
# it fixes; the entry itself (version, dist reference and sha1 checksum of the
# archive) is in core-vendor.lock, which tools/test_mediawiki_image.py holds
# to this list:
#
#   symfony/yaml  v5.4.57  CVE-2026-109413
#
# Composer installs the entries from that file alone: packagist is switched
# off for the vendor directory, so an entry cannot resolve to anything else,
# and the archive is checked against its checksum. Only the pinned packages
# may change (`composer update <names>` without -w); a pin that needs another
# package changed fails the build. No dev packages, scripts or plugins.
# vendor/composer.json and composer.lock keep the result, so the installed
# set stays reviewable in the image. Core's own composer.json names the same
# exact versions, which MediaWiki's update.php checks the vendor directory
# against (checkComposerLockUpToDate). Drop a line (and its entry) once the
# MediaWiki release ships that version or a newer one.
# PHP code in single quotes is meant to reach php unexpanded (SC2016).
# hadolint ignore=DL3008,SC2016
RUN --mount=type=bind,source=core-vendor.lock,target=/tmp/core-vendor.lock \
    apt-get update \
    && read -r -a upgrades <<< "$DEBIAN_SECURITY_UPGRADES" \
    && apt-get install -y --no-install-recommends --only-upgrade "${upgrades[@]}" \
    && apt-get install -y --no-install-recommends git unzip \
    && fetch() { \
         git init -q "$2" \
         && git -C "$2" fetch -q --depth 1 "https://github.com/wikimedia/mediawiki-extensions-$1.git" "$3" \
         && git -C "$2" checkout -q FETCH_HEAD \
         && rm -rf "$2/.git"; \
       } \
    && fetch PluggableAuth  extensions/PluggableAuth  "$PLUGGABLEAUTH_REF" \
    && fetch OpenIDConnect  extensions/OpenIDConnect  "$OPENIDCONNECT_REF" \
    && fetch Lockdown       extensions/Lockdown       "$LOCKDOWN_REF" \
    && fetch OAuth          extensions/OAuth          "$OAUTH_REF" \
    && for ext in OpenIDConnect OAuth; do \
         COMPOSER_ALLOW_SUPERUSER=1 composer install --working-dir="extensions/$ext" \
           --no-dev --no-interaction --no-progress --optimize-autoloader || exit 1; \
       done \
    && export COMPOSER_ALLOW_SUPERUSER=1 \
    && pins="$(php -r '$l = json_decode(file_get_contents($argv[1]), true, 512, JSON_THROW_ON_ERROR); foreach ($l["packages"] as $p) { echo $p["name"], ":", ltrim($p["version"], "v"), " "; }' /tmp/core-vendor.lock)" \
    && repo="$(php -r '$l = json_decode(file_get_contents($argv[1]), true, 512, JSON_THROW_ON_ERROR); echo json_encode(["type" => "package", "package" => $l["packages"]], JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);' /tmp/core-vendor.lock)" \
    && read -r -a pins <<< "$pins" \
    && composer config --working-dir=vendor --no-plugins repositories.packagist.org false \
    && composer config --working-dir=vendor --no-plugins repositories.papaia-core-vendor "$repo" \
    && composer require --working-dir=vendor --no-plugins --no-scripts --no-update "${pins[@]}" \
    && composer update --working-dir=vendor --no-dev --no-scripts --no-plugins --no-audit --prefer-dist --no-interaction --no-progress "${pins[@]%%:*}" \
    && composer require --no-plugins --no-scripts --no-update "${pins[@]}" \
    && rm /usr/local/bin/composer \
    && apt-get purge -y --auto-remove git unzip \
    && rm -rf /var/lib/apt/lists/* /root/.composer

# Uploads: PHP limits must cover MW_MAX_UPLOAD_MB (MediaWiki enforces the
# lower of its own limit and these).
RUN { \
      echo 'upload_max_filesize = 100M'; \
      echo 'post_max_size = 100M'; \
      echo 'memory_limit = 256M'; \
      echo 'expose_php = Off'; \
    } > /usr/local/etc/php/conf.d/papaia-mediawiki.ini

# The wiki is private, but Apache would serve /images/ to anyone who knows a
# file's URL. Files go through img_auth.php instead ($wgUploadPath in
# LocalSettings.php), which checks read permission per request.
RUN { \
      echo '<Directory /var/www/html/images>'; \
      echo '    Require all denied'; \
      echo '</Directory>'; \
      echo 'ServerTokens Prod'; \
      echo 'ServerSignature Off'; \
    } > /etc/apache2/conf-available/papaia-mediawiki.conf \
    && a2enconf papaia-mediawiki

# The MCP server is published under the wiki's own origin (<MW_SERVER>/mcp),
# so a single host, certificate and proxy entry serve both. Its OAuth
# discovery documents live at the root of that origin. The upstream is
# resolved per request: without the MCP service these paths answer 503 and
# the wiki is unaffected.
COPY mcp-proxy.conf /etc/apache2/conf-available/papaia-mediawiki-mcp.conf
RUN a2enmod proxy proxy_http && a2enconf papaia-mediawiki-mcp

# The published port speaks TLS (see runtime/entrypoint.sh, which provides
# the certificate before Apache starts). Port 80 stays plain http for the
# reverse proxy, the MCP server and the health check on the add-on network.
COPY tls.conf /etc/apache2/sites-available/papaia-mediawiki-tls.conf
RUN a2enmod ssl && a2ensite papaia-mediawiki-tls \
    && mkdir -p /etc/papaia-mediawiki/settings.d /var/lib/papaia-mediawiki \
       /var/lib/papaia-mediawiki-oauth /var/lib/papaia-mediawiki-mcp \
       /var/lib/papaia-mediawiki-tls

LABEL org.opencontainers.image.source="https://github.com/Fidonis/papaia-addons" \
      org.opencontainers.image.description="MediaWiki 1.43 with the extensions of the papaia mediawiki add-on"
