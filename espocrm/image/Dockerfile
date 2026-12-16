# ═══════════════════════════════════════════════════════════════════════════
# papaia-addon-espocrm — EspoCRM image
# by Fidonis GmbH · https://fidonis.de
#
# The upstream image docker.io/espocrm/espocrm plus:
#   - the EspoCRM module OidcBearer (repository Fidonis/espocrm-oidc-bearer,
#     AGPL-3.0-or-later), fetched at a pinned commit and kept under
#     /opt/papaia/OidcBearer; the start script copies it into custom/ on every
#     start and rebuilds, because the image's entrypoint changes the owner of
#     the whole tree and a read-only mount would break it;
#   - the add-on's start script (papaia-start.sh, linked as apache2-papaia so
#     the upstream entrypoint still installs or migrates EspoCRM first);
#   - Apache configuration: the published virtual host on port 80 removes the
#     header X-Oidc-Token from every request, in every spelling EspoCRM reads,
#     so the module's sign-in works only on the internal port 8080 that
#     papaia-start.sh opens on the add-on's API network alone.
#
#   - security updates the base image does not carry yet: Debian packages and
#     PHP libraries of EspoCRM's vendor directory, each at an exact version;
#   - the offer of the source: the module PapaiaSource (a link in the footer) and
#     a text for the page "About". README.md in this folder lists every source.
#
# No file of EspoCRM's own code is changed. The module source is not part of this
# repository; it is fetched from its own repository at OIDC_BEARER_REF.
#
# Build (published module, default):
#   docker build -t papaia-espocrm:<tag> --build-arg RECIPE_REF="$(git rev-parse HEAD)" espocrm/image
# Build against a local checkout of the module (for tests before it is published):
#   docker build -t papaia-espocrm:10.0.13-dev --build-arg RECIPE_REF="$(git rev-parse HEAD)" \
#     --build-arg OIDC_BEARER_SOURCE=local \
#     --build-context oidc-bearer-local=<path to espocrm-oidc-bearer> \
#     espocrm/image
# ═══════════════════════════════════════════════════════════════════════════

# `git` fetches the module from its repository at OIDC_BEARER_REF; `local`
# takes the named build context oidc-bearer-local instead.
ARG OIDC_BEARER_SOURCE=git
ARG OIDC_BEARER_REPO=https://github.com/Fidonis/espocrm-oidc-bearer.git
# Full commit id of the module release v0.1.1; changing it needs a new image tag.
ARG OIDC_BEARER_REF=81875c74d6b5be05ee7445d049dfb5b05bc9c27c

FROM scratch AS oidc-bearer-git
ARG OIDC_BEARER_REPO
ARG OIDC_BEARER_REF
# A git source is what ADD exists for (COPY cannot fetch it); without
# --keep-git-dir the .git directory is left out.
# hadolint ignore=DL3020
ADD ${OIDC_BEARER_REPO}#${OIDC_BEARER_REF} /

# hadolint ignore=DL3006
FROM oidc-bearer-${OIDC_BEARER_SOURCE} AS oidc-bearer

FROM docker.io/library/composer:2.11.3@sha256:7300b1d7254fa3d1db0d6b30f006f7898fc768f28db6720607cb66e59566032f AS composer

# composer.json and composer.lock of the EspoCRM release below (tag 10.0.13), each
# checked against its SHA-256: the release image leaves them out, and Composer needs
# them to change single packages.
FROM composer AS espocrm-composer
WORKDIR /espocrm
RUN base=https://raw.githubusercontent.com/espocrm/espocrm/153e24aaaf6412ffa25729efd325e90b7b164406 \
    && curl -fsSLO "$base/composer.json" \
    && curl -fsSLO "$base/composer.lock" \
    && printf '%s  %s\n' \
        b5ff4edd8edb0d2ce75d069a5e8175e4f2d658d39ac2f6ac390b7474bc66f1a0 composer.json \
        5bebae51fa020601860a686ccaf6a1eb2da91086b481be75e2dad44e6c862d06 composer.lock > SHA256SUMS \
    && sha256sum -c SHA256SUMS

FROM docker.io/espocrm/espocrm:10.0.13-apache@sha256:0b9d350078f87272a9e132a60c27893360d44fbf4ad88a4e07170e10bdb95ee8

ARG OIDC_BEARER_REPO
ARG OIDC_BEARER_REF

LABEL org.opencontainers.image.title="papaia-espocrm" \
      org.opencontainers.image.description="EspoCRM with the OidcBearer module for the papaia add-on espocrm" \
      org.opencontainers.image.vendor="Fidonis GmbH" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      de.fidonis.espocrm-oidc-bearer.ref="${OIDC_BEARER_REF}"

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Debian security updates that the base digest does not carry yet, each raised to
# exactly the fixed version (no blanket upgrade). One comment line per pin names
# the package, the version and the advisory (tools/test_espocrm_image.py holds the
# lists together):
#
#   libzstd1        1.5.7+dfsg-1+deb13u1  CVE-2026-124851
#   libc6           2.41-12+deb13u6       CVE-2026-136270
#   libc-bin        2.41-12+deb13u6       CVE-2026-136270
#   libc-dev-bin    2.41-12+deb13u6       CVE-2026-136270
#   libc6-dev       2.41-12+deb13u6       CVE-2026-136270
#   login.defs      1:4.17.5-0+deb13u1    CVE-2026-150246 (DSA-6714-1)
#   passwd          1:4.17.5-0+deb13u1    CVE-2026-150246 (DSA-6714-1)
#   linux-libc-dev  6.12.122-1            CVE-2026-139281, CVE-2026-145924 (CRITICAL) and 176 HIGH kernel CVEs
#   apache2         2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#   apache2-bin     2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#   apache2-data    2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#   apache2-utils   2.4.72-1~deb13u1      CVE-2026-137827 (CRITICAL), CVE-2026-121991, CVE-2026-130807, CVE-2026-138782, CVE-2026-141404
#
# The build fails on purpose when a pin no longer applies (the Debian mirror keeps
# only the newest version): re-pin the line to the current fixed version, or drop
# it once the base image carries that version or a newer one.
ARG DEBIAN_SECURITY_UPGRADES="\
libzstd1=1.5.7+dfsg-1+deb13u1 \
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

# PHP libraries of EspoCRM's vendor directory with a published security fix that the
# EspoCRM release does not ship yet, each raised to exactly the version below; the
# entries with archive reference and checksum are in vendor.lock:
#
#   guzzlehttp/guzzle         7.15.2   CVE-2026-69246
#   guzzlehttp/promises       2.5.1    needed by guzzlehttp/guzzle 7.15.2 (CVE-2026-69246)
#   guzzlehttp/psr7           2.13.2   needed by guzzlehttp/guzzle 7.15.2 (CVE-2026-69246)
#   phpoffice/phpspreadsheet  5.10.0   CVE-2026-59931, CVE-2026-59932, CVE-2026-59933, CVE-2026-108357, CVE-2026-108358, CVE-2026-108359
#   symfony/http-client       v7.4.23  CVE-2026-121971
#   symfony/http-foundation   v7.4.21  CVE-2026-108082
#
# Composer installs the entries from that file alone (it replaces packagist and
# EspoCRM's own repositories) and checks each archive against its checksum. Only these
# packages change; a pin that needs another package changed fails the build. EspoCRM's
# own composer files are there for this step only. Drop a line and its entry once the
# EspoCRM release ships that version or a newer one.
# PHP code in single quotes is meant to reach php unexpanded (SC2016); the packages are
# pinned in DEBIAN_SECURITY_UPGRADES (DL3008); only this step works in the web root (DL3003).
# hadolint ignore=SC2016,DL3003,DL3008
RUN --mount=type=bind,source=vendor.lock,target=/tmp/vendor.lock \
    --mount=type=bind,from=composer,source=/usr/bin/composer,target=/usr/local/bin/composer \
    --mount=type=bind,from=espocrm-composer,source=/espocrm,target=/tmp/espocrm-composer \
    apt-get update \
    && read -r -a upgrades <<< "$DEBIAN_SECURITY_UPGRADES" \
    && apt-get install -y --no-install-recommends --only-upgrade "${upgrades[@]}" \
    && rm -rf /var/lib/apt/lists/* \
    && cd /var/www/html \
    && cp /tmp/espocrm-composer/composer.json /tmp/espocrm-composer/composer.lock . \
    && export COMPOSER_ALLOW_SUPERUSER=1 COMPOSER_HOME=/tmp/composer-home COMPOSER_ROOT_VERSION=dev-master \
    && pins="$(php -r '$l = json_decode(file_get_contents($argv[1]), true, 512, JSON_THROW_ON_ERROR); foreach ($l["packages"] as $p) { echo $p["name"], ":", ltrim($p["version"], "v"), " "; }' /tmp/vendor.lock)" \
    && read -r -a pins <<< "$pins" \
    && php -r '$c = json_decode(file_get_contents("composer.json"), false, 512, JSON_THROW_ON_ERROR); $l = json_decode(file_get_contents($argv[1]), false, 512, JSON_THROW_ON_ERROR); $c->repositories = [["type" => "package", "package" => $l->packages], ["packagist.org" => false]]; file_put_contents("composer.json", json_encode($c, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR));' /tmp/vendor.lock \
    && composer require --no-plugins --no-scripts --no-update "${pins[@]}" \
    && composer update --no-dev --no-scripts --no-plugins --no-audit --prefer-dist --no-interaction --no-progress "${pins[@]%%:*}" \
    && rm -rf composer.json composer.lock /tmp/composer-home

COPY --from=oidc-bearer src/custom/Espo/Modules/OidcBearer /opt/papaia/OidcBearer
COPY --from=oidc-bearer LICENSE /opt/papaia/OidcBearer.LICENSE
COPY --chmod=0755 papaia-start.sh /usr/local/bin/papaia-start.sh
COPY --chmod=0644 papaia-currency.php /opt/papaia/papaia-currency.php
COPY --chmod=0644 papaia-published.conf /etc/apache2/conf-available/papaia-published.conf

# The upstream entrypoint installs or migrates EspoCRM only when the command
# starts with "apache2"; the link keeps that while running the add-on's step.
# mod_headers for RequestHeader; the published host gets the header rule.
# TLS ends at the proxy: no port 443 in Apache (papaia-start.sh may use it).
# socat: on a local installation the identity provider has a name below
# .localhost, which libcurl always sends to the loopback address; papaia-start.sh
# forwards that port to the proxy (see step 1 there).
RUN apt-get update \
    && apt-get install -y --no-install-recommends socat=1.8.0.3-1+deb13u1 \
    && rm -rf /var/lib/apt/lists/*

# The module's source (AGPL-3.0-or-later, sections 6 and 13): repository and exact
# commit, next to its license.
RUN printf 'OidcBearer, AGPL-3.0-or-later\nSource: %s\nCommit: %s\n' \
        "$OIDC_BEARER_REPO" "$OIDC_BEARER_REF" > /opt/papaia/OidcBearer.SOURCE

# The same for the people who use the CRM (section 13): the module PapaiaSource
# links this folder in EspoCRM's footer, and papaia-start.sh appends
# about-source.md to the page "About". Both name the exact version: EspoCRM's
# from the base image, the module's commit, and RECIPE_REF, the commit of this
# repository the image is built from. Without that commit the build stops.
ARG RECIPE_REF
COPY PapaiaSource /opt/papaia/PapaiaSource
COPY --chmod=0644 about-source.md /opt/papaia/about-source.md
RUN [[ "$RECIPE_REF" =~ ^[0-9a-f]{40}$ ]] \
        || { echo "set --build-arg RECIPE_REF to the commit this image is built from" >&2; exit 1; } \
    && sed -i -e "s|@ESPOCRM_VERSION@|${ESPOCRM_VERSION}|g" \
        -e "s|@OIDC_BEARER_URL@|${OIDC_BEARER_REPO%.git}/tree/${OIDC_BEARER_REF}|g" \
        -e "s|@RECIPE_URL@|https://github.com/Fidonis/papaia-addons/tree/${RECIPE_REF}/espocrm/image|g" \
        /opt/papaia/about-source.md /opt/papaia/PapaiaSource/footer-link.js \
    && ! grep -rq '@[A-Z_]*@' /opt/papaia/about-source.md /opt/papaia/PapaiaSource
LABEL org.opencontainers.image.revision="${RECIPE_REF}" \
      org.opencontainers.image.source="https://github.com/Fidonis/papaia-addons/tree/${RECIPE_REF}/espocrm/image"

RUN test -f /opt/papaia/OidcBearer/Resources/module.json \
    && ln -s /usr/local/bin/papaia-start.sh /usr/local/bin/apache2-papaia \
    && a2enmod -q headers \
    && a2dismod -q ssl \
    && sed -i '/Listen 443/d' /etc/apache2/ports.conf \
    && sed -i 's|^</VirtualHost>|\tInclude conf-available/papaia-published.conf\n</VirtualHost>|' \
        /etc/apache2/sites-available/000-default.conf \
    && grep -q 'papaia-published.conf' /etc/apache2/sites-available/000-default.conf

CMD ["apache2-papaia"]
