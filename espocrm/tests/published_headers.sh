#!/bin/bash
# Runs inside the papaia-espocrm image (image_contents.sh passes it, no network):
# sends every spelling of X-Oidc-Token that EspoCRM's HTTP library takes for that
# header to the published virtual host on port 80, where none may arrive, and to a
# host without the rule on port 8081, where each must arrive.
set -euo pipefail

# EspoCRM's .htaccess sends every request below the document root to public/.
root=/var/www/html
autoload="$(find / -path /proc -prune -o -path '*/vendor/autoload.php' -print -quit 2>/dev/null)"
[[ -n "$autoload" ]] || { echo "EspoCRM's vendor/autoload.php not found" >&2; exit 1; }

cat > "$root/public/papaia-probe.php" <<EOF
<?php
require '$autoload';
\$request = Slim\\Factory\\ServerRequestCreatorFactory::create()->createServerRequestFromGlobals();
echo \$request->hasHeader('X-Oidc-Token') ? 'arrived' : 'absent';
EOF

cat > /etc/apache2/sites-enabled/papaia-probe.conf <<EOF
Listen 127.0.0.1:8081
<VirtualHost 127.0.0.1:8081>
    DocumentRoot $root
</VirtualHost>
EOF
apache2ctl -k start 2>/dev/null
for _ in {1..20}; do
    curl -fsS -o /dev/null http://127.0.0.1:8081/papaia-probe.php 2>/dev/null && break
    sleep 0.5
done

failed=0
expect() { # <port> <header name> <expected answer>
    local answer
    answer="$(curl -fsS -H "$2: probe" "http://127.0.0.1:$1/papaia-probe.php")" || answer="no answer"
    printf 'port %s  %-20s %s\n' "$1" "$2" "$answer"
    [[ "$answer" == "$3" ]] || failed=1
}

for name in {,HTTP-,HTTP_}X{-,_}Oidc{-,_}Token x-oidc-token http_x_oidc_token; do
    expect 8081 "$name" arrived
    expect 80 "$name" absent
done
[[ $failed -eq 0 ]] || { echo "unexpected answer, see above" >&2; exit 1; }
echo "the published host drops every spelling of the token header"
