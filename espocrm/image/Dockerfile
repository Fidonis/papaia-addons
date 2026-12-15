# ═══════════════════════════════════════════════════════════════════════════
# papaia-addon-espocrm — EspoCRM image
# by Fidonis GmbH · https://fidonis.de
#
# The upstream image docker.io/espocrm/espocrm, unmodified, plus:
#   - the EspoCRM module OidcBearer (repository Fidonis/espocrm-oidc-bearer,
#     AGPL-3.0-or-later), fetched at a pinned commit and kept under
#     /opt/papaia/OidcBearer; the start script copies it into custom/ on every
#     start and rebuilds, because the image's entrypoint changes the owner of
#     the whole tree and a read-only mount would break it;
#   - the add-on's start script (papaia-start.sh, linked as apache2-papaia so
#     the upstream entrypoint still installs or migrates EspoCRM first);
#   - Apache configuration: the published virtual host on port 80 removes the
#     header X-Oidc-Token from every request, so the module's sign-in works
#     only on the internal port 8080 that papaia-start.sh opens on the add-on's
#     API network alone.
#
# No EspoCRM source file is changed. The module source is not part of this
# repository; it is fetched from its own repository at OIDC_BEARER_REF.
#
# Build (published module, default):
#   docker build -t papaia-espocrm:<tag> espocrm/image
# Build against a local checkout of the module (for tests before it is published):
#   docker build -t papaia-espocrm:10.0.11-dev \
#     --build-arg OIDC_BEARER_SOURCE=local \
#     --build-context oidc-bearer-local=<path to espocrm-oidc-bearer> \
#     espocrm/image
# ═══════════════════════════════════════════════════════════════════════════

# `git` fetches the module from its repository at OIDC_BEARER_REF; `local`
# takes the named build context oidc-bearer-local instead.
ARG OIDC_BEARER_SOURCE=git

FROM scratch AS oidc-bearer-git
ARG OIDC_BEARER_REPO=https://github.com/Fidonis/espocrm-oidc-bearer.git
# Full commit id of the module release; changing it needs a new image tag.
ARG OIDC_BEARER_REF=c05a80cd779d7dc0d075599dfdce142ab7429d56
# A git source is what ADD exists for (COPY cannot fetch it); without
# --keep-git-dir the .git directory is left out.
# hadolint ignore=DL3020
ADD ${OIDC_BEARER_REPO}#${OIDC_BEARER_REF} /

# hadolint ignore=DL3006
FROM oidc-bearer-${OIDC_BEARER_SOURCE} AS oidc-bearer

FROM docker.io/espocrm/espocrm:10.0.11-apache@sha256:8e1c7e97e0a1a08953a86af89c3808cb95410b6a5eb487d1e3475d2c7289357d

ARG OIDC_BEARER_REF=c05a80cd779d7dc0d075599dfdce142ab7429d56

LABEL org.opencontainers.image.title="papaia-espocrm" \
      org.opencontainers.image.description="EspoCRM with the OidcBearer module for the papaia add-on espocrm" \
      org.opencontainers.image.vendor="Fidonis GmbH" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/Fidonis/papaia-addons/tree/main/espocrm/image" \
      de.fidonis.espocrm-oidc-bearer.ref="${OIDC_BEARER_REF}"

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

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

RUN test -f /opt/papaia/OidcBearer/Resources/module.json \
    && ln -s /usr/local/bin/papaia-start.sh /usr/local/bin/apache2-papaia \
    && a2enmod -q headers \
    && a2dismod -q ssl \
    && sed -i '/Listen 443/d' /etc/apache2/ports.conf \
    && sed -i 's|^</VirtualHost>|\tInclude conf-available/papaia-published.conf\n</VirtualHost>|' \
        /etc/apache2/sites-available/000-default.conf \
    && grep -q 'papaia-published.conf' /etc/apache2/sites-available/000-default.conf

CMD ["apache2-papaia"]
