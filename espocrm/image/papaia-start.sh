#!/bin/bash
# papaia-addon-espocrm — start step of the EspoCRM container.
#
# Runs as the command of the upstream entrypoint (docker-entrypoint.sh), which
# before it installs EspoCRM on the first start, migrates it on later ones and
# applies the ESPOCRM_CONFIG_* variables. Then, as root:
#   1. trust the CA named by ESPOCRM_OIDC_CA_FILE, so EspoCRM's server-side
#      calls to the identity provider (sign-in, key set) verify its certificate;
#   2. copy the modules OidcBearer and PapaiaSource (the link to the source in
#      the footer) from the image into custom/ and rebuild, and name the source
#      code on EspoCRM's page "About";
#   3. switch EspoCRM's websocket on while the compose profile `websocket`
#      runs the websocket service (ESPOCRM_PROFILES, the add-on's
#      COMPOSE_PROFILES), off otherwise;
#   4. open the internal API port 8080 on the address of the API network only
#      (the network alias ESPOCRM_API_ALIAS), where the tool server is the one
#      caller; this host passes X-Oidc-Token, the published one removes it;
#   5. hand over to Apache.
# Nothing here prints a secret.
set -euo pipefail

log() { echo "[papaia-espocrm] $*" >&2; }

cd /var/www/html

as_www() { su www-data -s /bin/bash -c "$1"; }

# ── 1. CA trust ───────────────────────────────────────────────────────────
# papaia-ctl clears ESPOCRM_OIDC_CA_FILE for an external, publicly trusted
# identity provider (local_ca_env); the system bundle is then used unchanged.
if [[ -n "${ESPOCRM_OIDC_CA_FILE:-}" ]]; then
    if [[ -r "$ESPOCRM_OIDC_CA_FILE" ]]; then
        install -m 0644 "$ESPOCRM_OIDC_CA_FILE" /usr/local/share/ca-certificates/papaia-local-ca.crt
        update-ca-certificates >/dev/null 2>&1
    else
        log "WARNING: ESPOCRM_OIDC_CA_FILE=$ESPOCRM_OIDC_CA_FILE is not readable; using the system CA bundle"
    fi
fi

# ── 1b. Local identity provider below .localhost ─────────────────────────
# libcurl (EspoCRM's sign-in and key set calls) resolves every name below
# .localhost to 127.0.0.1 and ignores /etc/hosts. On a local installation the
# core maps the identity provider's host to the Docker host (extra_hosts),
# where the proxy's HTTPS port is published: INGRESS_HTTPS_EXT_PORT, the port
# in the issuer's address, 443 when the address names none. Forward that port
# of 127.0.0.1 there so these calls reach it. Other installations skip this.
oidc_host="${ESPOCRM_CONFIG_OIDC_BEARER_ISSUER:-}"
oidc_host="${oidc_host#https://}"
oidc_host="${oidc_host%%/*}"
oidc_port=443
if [[ "$oidc_host" =~ ^(.+):([0-9]{1,5})$ ]]; then
    oidc_host="${BASH_REMATCH[1]}"
    oidc_port="${BASH_REMATCH[2]}"
fi
if [[ "$oidc_host" == *.localhost ]]; then
    proxy_ip="$(awk -v h="$oidc_host" '$2 == h && $1 ~ /^[0-9.]+$/ { print $1; exit }' /etc/hosts)"
    if [[ "$proxy_ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
        socat "TCP-LISTEN:${oidc_port},bind=127.0.0.1,fork,reuseaddr" "TCP:${proxy_ip}:${oidc_port}" &
        log "local identity provider: 127.0.0.1:${oidc_port} forwarded to the proxy"
    else
        log "WARNING: $oidc_host has no IPv4 entry in /etc/hosts; sign-in calls of EspoCRM will fail"
    fi
fi

# ── 2. Modules OidcBearer and PapaiaSource ────────────────────────────────
# Copied on every start, so an image update brings the module's new release;
# a module someone changed inside the volume is replaced. The browser's part of
# PapaiaSource belongs below client/custom, the other volume.
module_dir=custom/Espo/Modules/OidcBearer
source_dir=custom/Espo/Modules/PapaiaSource
mkdir -p custom/Espo/Modules
rm -rf "$module_dir" "$source_dir"
cp -a /opt/papaia/OidcBearer "$module_dir"
mkdir "$source_dir"
cp -a /opt/papaia/PapaiaSource/Resources "$source_dir/"
chown -R www-data:www-data custom/Espo/Modules
client_dir=client/custom/modules/papaia-source
if ! as_www "mkdir -p $client_dir && rm -rf $client_dir/footer-link.js && cp /opt/papaia/PapaiaSource/footer-link.js $client_dir/"; then
    log "ERROR: cannot write $client_dir"
    exit 1
fi
# The installer leaves the default currency outside the currency list, which
# makes the rebuild fail; set it consistently first.
if ! as_www "php /opt/papaia/papaia-currency.php"; then
    log "ERROR: the currency settings could not be made consistent"
    exit 1
fi
if ! as_www "php command.php rebuild" >/dev/null; then
    log "ERROR: rebuild with the module OidcBearer failed; details in data/logs/"
    exit 1
fi
log "modules OidcBearer and PapaiaSource installed"

# ── 2b. Source notice ─────────────────────────────────────────────────────
# The page "About" offers the source as well: EspoCRM's own text, unchanged,
# followed by the notice of this image. EspoCRM reads the file in custom/ in
# place of its own. Only a file this step wrote (its checksum is kept next to
# it) is replaced; an about.md of the operator stays as it is. Runs as
# www-data, which owns the volume, so a link in there leads no write of root.
# shellcheck disable=SC2016
if ! about="$(as_www '
    set -e
    dir=custom/Espo/Custom/Resources/texts
    notice=/opt/papaia/about-source.md
    if [[ -e $dir/about.md ]] && ! sha256sum --status -c "$dir/.about.papaia" 2>/dev/null; then
        link="$(grep -o -m 1 "https://[^ ]*/espocrm/image$" "$notice")"
        if grep -qF "$link" "$dir/about.md"; then echo own; else echo outdated; fi
        exit 0
    fi
    mkdir -p "$dir"
    { cat application/Espo/Resources/texts/about.md; printf "\n---\n\n"; cat "$notice"; } > "$dir/about.md"
    sha256sum "$dir/about.md" > "$dir/.about.papaia"
    echo written')"; then
    log "ERROR: cannot write the source notice of the page About"
    exit 1
fi
if [[ "$about" == outdated ]]; then
    log "WARNING: your own text of the page About lacks the source notice of this image; add the text of /opt/papaia/about-source.md"
fi

# ── 3. Websocket ──────────────────────────────────────────────────────────
# The browser reaches the websocket service at its own host name
# (ESPOCRM_WEBSOCKET_PUBLIC_URL, https becomes wss).
if [[ ",${ESPOCRM_PROFILES:-}," == *",websocket,"* && -n "${ESPOCRM_WEBSOCKET_PUBLIC_URL:-}" ]]; then
    ws_url="${ESPOCRM_WEBSOCKET_PUBLIC_URL%/}"
    ws_url="${ws_url/#https:/wss:}"
    ws_url="${ws_url/#http:/ws:}"
    if [[ ! "$ws_url" =~ ^wss?://[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]]; then
        log "ERROR: ESPOCRM_WEBSOCKET_PUBLIC_URL must be scheme, host and port only"
        exit 1
    fi
    as_www "bin/command config:set useWebSocket true --type=bool" >/dev/null
    as_www "bin/command config:set webSocketUrl '$ws_url'" >/dev/null
    log "websocket on"
else
    as_www "bin/command config:set useWebSocket false --type=bool" >/dev/null
    log "websocket off"
fi

# ── 4. Internal API port ──────────────────────────────────────────────────
# Bound to this container's address on the API network: the proxy and every
# other network of the container cannot reach it. Without that address the
# port stays closed and the tool server fails closed.
internal_conf=/etc/apache2/sites-enabled/papaia-internal.conf
rm -f "$internal_conf"
api_alias="${ESPOCRM_API_ALIAS:-espocrm-api}"
api_ip="$(getent ahostsv4 "$api_alias" 2>/dev/null | awk 'NR == 1 { print $1 }')"
if [[ "$api_ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
    cat > "$internal_conf" <<EOF
# Written by papaia-start.sh on every start: the internal API host for the
# tool server espocrm-mcp. X-Oidc-Token passes here.
Listen ${api_ip}:8080
<VirtualHost ${api_ip}:8080>
    DocumentRoot /var/www/html
    ErrorLog \${APACHE_LOG_DIR}/error.log
    CustomLog \${APACHE_LOG_DIR}/access.log combined
</VirtualHost>
EOF
    log "internal API port open on the API network"
else
    log "ERROR: the API network alias '$api_alias' does not resolve; the internal API port stays closed"
fi

exec apache2-foreground "$@"
