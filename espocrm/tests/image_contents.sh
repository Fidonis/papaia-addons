#!/usr/bin/env bash
# papaia-addon-espocrm — image contents check
#
# Checks a built EspoCRM image, without starting the stack:
#
# - the module with its license and source notice, the start script behind the
#   upstream entrypoint's apache2 command, the Apache configuration and socat;
# - compared with the base image of image/Dockerfile, vendor/composer/installed.json
#   differs only in the packages of image/vendor.lock, each at its pinned version and
#   dist reference, and no composer.json or composer.lock stays in the web root;
# - EspoCRM's autoloader loads a class of each raised library;
# - the published virtual host drops the token header (published_headers.sh).
#
#   tests/image_contents.sh <image reference>
#
# The base image is run for the platform of the checked image, so the check works for
# a linux/arm64 build under emulation too.
set -euo pipefail

if [[ $# -ne 1 || -z "$1" ]]; then
    echo "usage: $0 <image reference>" >&2
    exit 2
fi
image="$1"
addon_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
base="$(sed -n 's#^FROM \(docker\.io/espocrm/espocrm:[0-9.]*-apache@sha256:[0-9a-f]\{64\}\)$#\1#p' "$addon_dir/image/Dockerfile")"
[[ -n "$base" ]] || { echo "cannot read the EspoCRM base image from image/Dockerfile" >&2; exit 1; }
platform="$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")"
run() { docker run --rm -i --platform "$platform" --network none --entrypoint "$1" "${@:2}"; }

echo "== module, start script, Apache"
run bash "$image" -s <<'EOS'
set -euo pipefail
test -f /opt/papaia/OidcBearer/Resources/module.json
test -f /opt/papaia/OidcBearer.LICENSE
grep -Eq "^Source: https://github.com/" /opt/papaia/OidcBearer.SOURCE
grep -Eq "^Commit: [0-9a-f]{40}$" /opt/papaia/OidcBearer.SOURCE
test -x /usr/local/bin/papaia-start.sh
test "$(readlink /usr/local/bin/apache2-papaia)" = /usr/local/bin/papaia-start.sh
apache2ctl -t
modules="$(apache2ctl -M 2>/dev/null)"
grep -q headers_module <<<"$modules"
! grep -q "Listen 443" /etc/apache2/ports.conf
grep -q papaia-published.conf /etc/apache2/sites-available/000-default.conf
command -v socat >/dev/null
test ! -e /var/www/html/composer.json
test ! -e /var/www/html/composer.lock
EOS

# The offer of the source, in the footer and on the page About, names what is in this
# image: EspoCRM's own version number, the module's commit, the commit in the label.
echo "== source offer"
revision="$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")"
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo "FAIL the revision label is '$revision', not a commit" >&2; exit 1; }
version="$(run php "$image" -r '$c = include "/var/www/html/application/Espo/Resources/defaults/config.php"; echo $c["version"];')"
tag="${image##*:}"
[[ "$tag" == "$version"-* ]] || { echo "FAIL tag $tag does not start with EspoCRM's version $version" >&2; exit 1; }
recipe="https://github.com/Fidonis/papaia-addons/tree/$revision/espocrm/image"
run bash "$image" -s "$version" "$recipe" <<'EOS'
set -euo pipefail
notice=/opt/papaia/about-source.md
grep -qF "modified version of EspoCRM $1 " "$notice"
grep -qxF -- "- EspoCRM $1: https://github.com/espocrm/espocrm/tree/$1" "$notice"
commit="$(sed -n 's/^Commit: //p' /opt/papaia/OidcBearer.SOURCE)"
grep -q "^- OidcBearer: https://github.com/.*/tree/$commit$" "$notice"
test "$(grep -cF "$2" "$notice")" = 1
grep -qxF "        link.href = '$2';" /opt/papaia/PapaiaSource/footer-link.js
# What the link and the text hook into; gone after a new EspoCRM release, this fails.
cd /var/www/html
grep -q "views/site/footer" client/lib/espo-main.js
grep -q "espocrm.com" client/res/templates/site/footer.tpl
grep -q "texts/about.md" application/Espo/Tools/App/Api/GetAbout.php
echo "EspoCRM $1, $2"
EOS

echo "== vendor/composer/installed.json: base image -> $image ($platform)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
installed=/var/www/html/vendor/composer/installed.json
run cat "$base" "$installed" > "$work/before.json"
run cat "$image" "$installed" > "$work/after.json"
python3 - "$addon_dir/image/vendor.lock" "$work/before.json" "$work/after.json" <<'EOP'
import json
import sys

lock, before, after = (json.load(open(path, encoding="utf-8")) for path in sys.argv[1:])
pins = {p["name"]: p for p in lock["packages"]}
old = {p["name"]: p for p in before["packages"]}
new = {p["name"]: p for p in after["packages"]}
errors = []
if set(old) != set(new):
    errors.append(f"package set changed: {sorted(set(old) ^ set(new))}")
if after.get("dev") or after.get("dev-package-names"):
    errors.append("development packages are installed")
for name in sorted(set(old) & set(new)):
    if old[name]["version"] != new[name]["version"]:
        print(f"{name}: {old[name]['version']} -> {new[name]['version']}")
        if name not in pins:
            errors.append(f"{name} changed although it is not pinned")
for name, pin in pins.items():
    got = new.get(name, {"version": None, "dist": {"reference": None}})
    if (got["version"], got["dist"]["reference"]) != (pin["version"], pin["dist"]["reference"]):
        errors.append(f"{name} is {got['version']}, pinned {pin['version']}")
for error in errors:
    print(f"FAIL {error}")
sys.exit(1 if errors else 0)
EOP

echo "== EspoCRM's autoloader loads the raised libraries"
run php "$image" <<'EOS'
<?php
require '/var/www/html/vendor/autoload.php';
$classes = [
    'Espo\Core\Application',
    'GuzzleHttp\Client',
    'GuzzleHttp\Promise\Promise',
    'GuzzleHttp\Psr7\Request',
    'PhpOffice\PhpSpreadsheet\Spreadsheet',
    'Symfony\Component\HttpClient\CurlHttpClient',
    'Symfony\Component\HttpFoundation\Request',
];
foreach ($classes as $class) {
    if (!class_exists($class)) {
        fwrite(STDERR, "FAIL $class does not load\n");
        exit(1);
    }
}
$book = new PhpOffice\PhpSpreadsheet\Spreadsheet();
$book->getActiveSheet()->setCellValue('A1', 2)->setCellValue('A2', '=A1*21');
$file = tempnam(sys_get_temp_dir(), 'x');
(new PhpOffice\PhpSpreadsheet\Writer\Xlsx($book))->save($file);
$read = (new PhpOffice\PhpSpreadsheet\Reader\Xlsx())->load($file)->getActiveSheet();
if ((int) $read->getCell('A2')->getCalculatedValue() !== 42) {
    fwrite(STDERR, "FAIL spreadsheet round trip\n");
    exit(1);
}
echo count($classes), " classes, spreadsheet round trip ok\n";
EOS

echo "== published virtual host"
run bash "$image" -s < "$addon_dir/tests/published_headers.sh"
