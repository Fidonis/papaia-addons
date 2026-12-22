# ═══════════════════════════════════════════════════════════════════════════
# papaia-espocrm-bridge — the signing event relay of the espocrm add-on
# by Fidonis GmbH · https://fidonis.de
#
# Python's standard library and one module (espocrm_bridge/relay.py): no
# Python package is installed, nothing is fetched at start, and the base
# image's pip and SQLite are removed. The base image is pinned by tag and by
# the digest of its image index (the same as the paperless relay's). The image
# runs as an
# unprivileged user and expects a read-only root file system; only the state
# directory /var/lib/espocrm-bridge (a volume) is writable.
#
# The tag is the content of VERSION next to this file; a change in this
# directory that reaches the image needs a new VERSION.
# ═══════════════════════════════════════════════════════════════════════════
FROM docker.io/library/python:3.13.18-alpine3.25@sha256:87f4d9a392eadb3a39dc97fbed5a9cc78656c84b3d9b90661ec819ac16aa44c5

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/espocrm-bridge \
    ESPOCRM_BRIDGE_STATE_DIR=/var/lib/espocrm-bridge

# No pip at run time; the state directory belongs to the relay's user, so a
# new named volume mounted there takes that owner.
#
# No SQLite either: the relay keeps no database, and the library would be
# scanned as part of the image. The base image holds the libraries of Python in
# the package .python-rundeps; a package with the same list but without SQLite
# takes its place, so the package manager removes the library. That step needs no
# network. The build fails if a file of SQLite is left.
#
# BusyBox is upgraded from the Alpine repository, the one thing the build fetches
# besides the base: the base image still ships it with CVE-2026-124747. The
# build fails below the fixed release 1.38.0-r12. A floor, not an exact pin:
# the repository serves only the newest release of a package.
RUN rm -rf /usr/local/lib/python3*/site-packages/pip \
        /usr/local/lib/python3*/site-packages/pip-*.dist-info \
        /usr/local/lib/python3*/ensurepip/_bundled/*.whl \
        /usr/local/bin/pip /usr/local/bin/pip3* \
        /usr/local/lib/python3*/lib-dynload/_sqlite3.*.so \
        /usr/local/lib/python3*/sqlite3 \
    && ! python3 -c "import pip" 2>/dev/null \
    && apk upgrade --no-cache busybox busybox-binsh ssl_client \
    && apk info -e 'busybox>=1.38.0-r12' \
    && apk info -e 'busybox-binsh>=1.38.0-r12' \
    && apk info -e 'ssl_client>=1.38.0-r12' \
    && apk info -R .python-rundeps > /tmp/needed \
    && sed -n -e '/^so:libsqlite3\./d' -e '/^so:/p' /tmp/needed > /tmp/kept \
    && grep -q '^so:libssl\.' /tmp/kept \
    && xargs apk add --no-network --virtual .relay-rundeps < /tmp/kept \
    && apk del --no-network .python-rundeps \
    && rm /tmp/needed /tmp/kept \
    && ! apk info -e sqlite-libs \
    && [ -z "$(find / -xdev \( -name 'libsqlite3*' -o -name '_sqlite3*' -o -path '*/python3*/sqlite3' \) -print)" ] \
    && ! python3 -c "import sqlite3" 2>/dev/null \
    && python3 -c "import hashlib, http.server, json, ssl, uuid" \
    && mkdir -p /var/lib/espocrm-bridge \
    && chown 10001:10001 /var/lib/espocrm-bridge \
    && chmod 0700 /var/lib/espocrm-bridge

COPY --chmod=0555 espocrm_bridge/__init__.py espocrm_bridge/relay.py /opt/espocrm-bridge/espocrm_bridge/

USER 10001:10001
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 --start-period=10s \
    CMD ["python3", "-m", "espocrm_bridge.relay", "health"]

ENTRYPOINT ["python3", "-m", "espocrm_bridge.relay"]
