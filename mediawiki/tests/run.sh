#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════
# papaia-addon-mediawiki — access-tier and sign-in test run
# by Fidonis GmbH · https://fidonis.de
#
# Starts the wiki and its database from the add-on's own docker-compose.yml
# under a throw-away project, with local login on and a placeholder identity
# provider, plus a Mailpit mail catcher as the wiki's relay, seeds three users
# and runs tier_check.py and service_check.py against it. Then local login
# goes off, tools/oidc_provider.py stands in for Keycloak on --provider-port,
# and signin_check.py signs in with and without the automatic redirect,
# through the MCP server, and with a provider named below .localhost.
# Everything is removed afterwards, volumes included, unless --keep is given.
#
#   tests/run.sh [--port=18020] [--provider-port=18443] [--lang=en] [--keep]
#
# --lang is the wiki's MW_LANG (en, de): MediaWiki names special pages and
# namespaces in that language, so both the access and the sign-in checks run
# once per language in CI.
#
# The image is MEDIAWIKI_IMAGE from the environment, else the default
# docker-compose.yml names. A reference without a digest is built from image/
# when it is not present locally; a digest-pinned default must be pullable,
# because a local build never carries that digest. To test a local build,
# pass its tag: MEDIAWIKI_IMAGE=<tag> tests/run.sh. Run it after every change
# to the tier hooks or the sign-in in runtime/LocalSettings.php and after a
# MediaWiki or extension bump.
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail

port=18020
provider_port=18443
lang=en
keep=false
for arg in "$@"; do
    case "$arg" in
        --port=*) port="${arg#--port=}" ;;
        --provider-port=*) provider_port="${arg#--provider-port=}" ;;
        --lang=*) lang="${arg#--lang=}" ;;
        --keep) keep=true ;;
        *) echo "usage: $0 [--port=N] [--provider-port=N] [--lang=en|de] [--keep]" >&2; exit 2 ;;
    esac
done

addon_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
project="mwtiertest$$"
work="$(mktemp -d)"
mkdir -p "$work/config/certs"
password="$(openssl rand -hex 12)"
admin_password="$(openssl rand -hex 12)"
service_login="Service@check"
service_password="$(openssl rand -hex 32)"

cat > "$work/.env" <<EOF
PAPAIA_PROJECT=$project
PAPAIA_CONFIG_DIR=$work/config
HOST_IP=127.0.0.1
MEDIAWIKI_EXT_PORT=$port
MW_SERVER=https://127.0.0.1:$port
MW_LANG=$lang
OIDC_ISSUER=https://idp.invalid/realms/test
KC_MEDIAWIKI_CLIENT_SECRET=unused
MW_SECRET_KEY=$(openssl rand -hex 32)
MW_UPGRADE_KEY=$(openssl rand -hex 8)
MW_DB_PASSWORD=$(openssl rand -hex 12)
MW_ADMIN_PASSWORD=$admin_password
MW_SERVICE_LOGIN=$service_login
MW_SERVICE_PASSWORD=$service_password
MW_ENABLE_LOCAL_LOGIN=true
MW_AUTO_LOGIN=false
MW_SMTP_HOST=$project-mailpit:1025
MW_NAMESPACES=Internal:3000,Management:3002,Operations:3004
MW_NAMESPACE_READ_GROUPS=Internal=internal,management,papaia-admin;Management=management,papaia-admin;Operations=papaia-admin
MW_SYSOP_GROUPS=papaia-admin
MEDIAWIKI_MCP_SIGNING_KEY=$(openssl rand -hex 32)
MEDIAWIKI_MCP_ALLOWED_REDIRECTS=http://localhost:3080/api/mcp/MediaWiki/oauth/callback
EOF

files=(-f "$addon_dir/docker-compose.yml")
compose() {
    docker compose -p "$project" --env-file "$work/.env" "${files[@]}" "$@"
}

provider=
cleanup() {
    [[ -z "$provider" ]] || kill "$provider" 2>/dev/null || true
    if [[ "$keep" == true ]]; then
        echo "kept: project $project, env $work/.env (docker compose -p $project ... down -v)"
        return
    fi
    docker rm -f "$project-mailpit" >/dev/null 2>&1 || true
    compose down -v --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

# <variable> <value>: changes a line of the .env; the next `compose up` applies it.
setting() { sed -i.bak "s|^$1=.*|$1=$2|" "$work/.env"; }

echo "starting the wiki (project $project, https://127.0.0.1:$port, MW_LANG=$lang)"
compose up -d --wait mediawiki
# Watchlist notifications are checked at the relay: the wiki resolves the
# catcher by name on its own network when it sends.
docker run -d --name "$project-mailpit" --network "$project-mediawiki-net" \
    -p 127.0.0.1::8025 docker.io/axllent/mailpit:v1.27 >/dev/null
mail_api="http://$(docker port "$project-mailpit" 8025/tcp | head -1)"

mw() { compose exec -T mediawiki "$@"; }
mw env MW_ENABLE_LOCAL_LOGIN=true php maintenance/run.php createAndPromote \
    --custom-groups=management Member "$password" >/dev/null
mw env MW_ENABLE_LOCAL_LOGIN=true php maintenance/run.php createAndPromote \
    Outsider "$password" >/dev/null
for user in Member Outsider; do
    mw php maintenance/run.php resetUserEmail --no-reset-password \
        "$user" "$(tr '[:upper:]' '[:lower:]' <<<"$user")@example.org" >/dev/null
done

python3 "$addon_dir/tests/tier_check.py" --base "https://127.0.0.1:$port" \
    --password "$password" --admin-password "$admin_password" --mail-api "$mail_api"

python3 "$addon_dir/tests/service_check.py" --base "https://127.0.0.1:$port" \
    --login "$service_login" --password "$service_password" --admin-password "$admin_password"

# A rotated password takes effect with the next start, and the old one stops
# working.
echo "rotating the service password"
former_password="$service_password"
service_password="$(openssl rand -hex 32)"
sed -i.bak "s/^MW_SERVICE_PASSWORD=.*/MW_SERVICE_PASSWORD=$service_password/" "$work/.env"
compose up -d --wait mediawiki
python3 "$addon_dir/tests/service_check.py" --base "https://127.0.0.1:$port" \
    --login "$service_login" --password "$service_password" --admin-password "$admin_password" \
    --rejected "$service_login" "$former_password"

# An unchanged password survives a restart: the bot password is left alone.
compose restart mediawiki >/dev/null
kept=false
for _ in $(seq 1 60); do
    # Not grep -q: with pipefail, compose logs would fail on the closed pipe.
    if compose logs mediawiki 2>/dev/null | grep "bot password of ${service_login%@*} is current" >/dev/null; then
        kept=true
        break
    fi
    sleep 2
done
[[ "$kept" == true ]] || { echo "FAIL  the bot password was rewritten on a restart without a change"; exit 1; }
echo "  ok    an unchanged bot password is kept on a restart"

# The script stops, before it changes anything, on a password action=login
# would ignore, on an existing account with a password and on the admin under
# another spelling.
compose up -d --wait mediawiki >/dev/null
refused() {  # <what> <password> <user> <expected message>
    local out
    if out="$(mw env MW_INSTALL_PATH=/var/www/html MW_SERVICE_PASSWORD="$2" \
        php /usr/local/share/papaia-mediawiki/EnsureServiceAccount.php --user="$3" --appid=check \
        --admin=Admin --groups=bot --grants=basic 2>&1)"; then
        echo "FAIL  $1 was accepted"
        exit 1
    fi
    [[ "$out" == *"$4"* ]] || { echo "FAIL  $1 failed for another reason: $out"; exit 1; }
    echo "  ok    $1 is refused"
}
refused "a password outside 0-9 and a-w" "$(openssl rand -hex 20 | tr 'a-f' 'A-F')" "${service_login%@*}" \
    "from 0-9 and a-w"
refused "an existing account with a password" "$service_password" Member "which has a password"
refused "the admin spelled in lower case" "$service_password" admin "must not name the admin account"

# There is only ever one bot password: a changed login leaves the former one
# without a way in.
echo "changing the service login"
former_login="$service_login"
service_login="Service@renamed"
sed -i.bak "s/^MW_SERVICE_LOGIN=.*/MW_SERVICE_LOGIN=$service_login/" "$work/.env"
compose up -d --wait mediawiki
python3 "$addon_dir/tests/service_check.py" --base "https://127.0.0.1:$port" \
    --login "$service_login" --password "$service_password" --admin-password "$admin_password" \
    --rejected "$former_login" "$service_password"

# An empty password removes that one as well.
echo "removing the service password"
sed -i.bak "s/^MW_SERVICE_PASSWORD=.*/MW_SERVICE_PASSWORD=/" "$work/.env"
compose up -d --wait mediawiki
python3 "$addon_dir/tests/service_check.py" --base "https://127.0.0.1:$port" \
    --login "$service_login" --password "" --admin-password "$admin_password" \
    --rejected "$service_login" "$service_password" --rejected "$former_login" "$service_password"

# ── Sign-in, with local login off ─────────────────────────────────────────
# The stand-in provider runs on this machine; the containers reach it as
# host.docker.internal, like the bundled Keycloak of a local installation.
echo "signing in through an identity provider"
provider_secret="$(openssl rand -hex 24)"
start_provider() {  # <host name> <user>
    provider_host="$1"
    provider_user="$2"
    [[ -z "$provider" ]] || { kill "$provider" 2>/dev/null || true; wait "$provider" 2>/dev/null || true; }
    rm -rf "$work/provider"
    mkdir -p "$work/provider"
    python3 "$addon_dir/../tools/oidc_provider.py" --host "$provider_host" --port "$provider_port" \
        --folder "$work/provider" --client-file "$addon_dir/integration/infra/keycloak/mediawiki.json" \
        --secret "$provider_secret" --root-url "https://127.0.0.1:$port" --user "$provider_user" --groups management &
    provider=$!
    for _ in $(seq 1 60); do
        [[ -e "$work/provider/ready" ]] && break
        sleep 0.5
    done
    [[ -e "$work/provider/ready" ]] || { echo "FAIL  the stand-in identity provider did not start"; exit 1; }
    cp "$work/provider/ca.crt" "$work/config/certs/local-ca.crt"
    setting OIDC_ISSUER "https://$provider_host:$provider_port/realms/papaia"
}
start_provider host.docker.internal uwe
setting KC_MEDIAWIKI_CLIENT_SECRET "$provider_secret"
setting MW_ENABLE_LOCAL_LOGIN false

failed=false
signin_check() {
    python3 "$addon_dir/tests/signin_check.py" --base "https://127.0.0.1:$port" \
        --provider-host "$provider_host" --user "$provider_user" --groups management --lang "$lang" "$@" || failed=true
}
compose up -d --wait mediawiki
signin_check --mode=button
setting MW_AUTO_LOGIN true
compose up -d --wait mediawiki mediawiki-mcp
signin_check --mode=auto --mcp

# A local installation names the provider below .localhost and maps the name to
# the Docker host, as papaia-ctl does; libcurl does not read that mapping.
echo "signing in through a provider below .localhost"
# A person of its own: the wiki tells accounts apart by issuer as well.
start_provider auth.papaia.localhost vera
printf 'services:\n  mediawiki:\n    extra_hosts: ["%s:host-gateway"]\n' "$provider_host" > "$work/local.yml"
files+=(-f "$work/local.yml")
compose up -d --wait --force-recreate mediawiki
signin_check --mode=auto
[[ "$failed" == false ]]
