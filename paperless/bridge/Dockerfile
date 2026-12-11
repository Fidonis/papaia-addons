# ═══════════════════════════════════════════════════════════════════════════
# papaia-paperless-bridge — the signing event relay of the paperless add-on
# by Fidonis GmbH · https://fidonis.de
#
# Python's standard library and one module (papaia_bridge/relay.py): no
# package is installed, nothing is fetched at build or start, and the base
# image's pip (with the packages it vendors) is removed, since nothing needs
# it at run time. The base image
# is pinned by tag and by the digest of its image index. The image runs as an
# unprivileged user and expects a read-only root file system (compose sets
# read_only, cap_drop ALL and no-new-privileges).
#
# The tag is the content of VERSION next to this file; a change in this
# directory that reaches the image needs a new VERSION
# (.github/workflows/paperless-bridge-image.yml).
# ═══════════════════════════════════════════════════════════════════════════
FROM docker.io/library/python:3.13.18-alpine3.25@sha256:87f4d9a392eadb3a39dc97fbed5a9cc78656c84b3d9b90661ec819ac16aa44c5

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/papaia-bridge

# No pip at run time: the relay installs nothing, and pip's vendored packages
# would be scanned as part of the image.
RUN rm -rf /usr/local/lib/python3*/site-packages/pip \
        /usr/local/lib/python3*/site-packages/pip-*.dist-info \
        /usr/local/lib/python3*/ensurepip/_bundled/*.whl \
        /usr/local/bin/pip /usr/local/bin/pip3* \
    && ! python3 -c "import pip" 2>/dev/null

# Read-only for everyone (directories need the search bit, so 0555).
COPY --chmod=0555 papaia_bridge/__init__.py papaia_bridge/relay.py /opt/papaia-bridge/papaia_bridge/

USER 10001:10001
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 --start-period=10s \
    CMD ["python3", "-m", "papaia_bridge.relay", "health"]

ENTRYPOINT ["python3", "-m", "papaia_bridge.relay"]
