#!/usr/bin/env python3
"""Take over an existing EspoCRM (9.x or 10.x) into the espocrm add-on.

Run by the operator on the add-on's host, after `papaia-ctl addon install espocrm` and
before the add-on's first start (README, "Take over an existing EspoCRM"). The source is a
folder with what the old instance holds:

    <source>/espocrm.sql (or espocrm.sql.gz)  mariadb-dump --single-transaction <database>
    <source>/data/                            config.php, config-internal.php, state.php, upload/
    <source>/custom/                          custom/ of the old instance
    <source>/client-custom/                   client/custom/ (optional)

What it does, with plain `docker` commands against the add-on's Compose project:

1. checks the source: EspoCRM version 9.0 to the add-on's version, cryptKey and
   hashSecretKey present (passwordSalt exists only in old installations), a dump of one database (no CREATE DATABASE or
   USE);
2. checks the target: no container of the project runs, the data volume holds no
   configuration, the add-on's database has no table (it refuses otherwise);
3. starts a temporary MariaDB on the volume espocrm-dbdata with the credentials of the
   add-on's .env, loads the dump, copies data/ (configuration and upload/), custom/ and
   client/custom/ into their volumes for the web server's user and clears the cache;
4. rewrites only the database settings of data/config-internal.php (host espocrm-db, the
   .env's database, user and password; EspoCRM's ESPOCRM_DATABASE_* act on a fresh
   installation only) and checks that cryptKey, passwordSalt and hashSecretKey are
   unchanged; sets the marker that keeps provisioning from switching strict mode on;
5. runs EspoCRM's upgrade steps (`bin/command migrate`) from the source's version to the
   image's and `rebuild`, in a one-off container of the add-on's image;
6. prints a checklist read from the imported data: extensions, custom entities, active
   scheduled jobs, API users, administrators, webhooks, roles.

`--dry-run` does all of it on temporary volumes and removes them: the add-on's volumes are
only read (the checks of step 2), the dump is really loaded and migrated, and the
checklist comes from the real data. The source folder is only read. Nothing here prints a
secret: the database password goes to containers as an environment variable and is read
there from the environment, never from a command line; the three keys are compared by
their hash; a failed step shows the error code, not the data MariaDB quotes with it. Standard library only; Python 3.11 or later.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

ADDON = Path(__file__).resolve().parent.parent
COMPOSE = ADDON / "docker-compose.yml"
VOLUMES = ("espocrm-dbdata", "espocrm-data", "espocrm-custom", "espocrm-client-custom")
MOUNTS = {
    "espocrm-data": "/var/www/html/data",
    "espocrm-custom": "/var/www/html/custom",
    "espocrm-client-custom": "/var/www/html/client/custom",
}
KEYS = ("cryptKey", "passwordSalt", "hashSecretKey")
# Every installation has a cryptKey. passwordSalt exists only in installations older than
# EspoCRM 7, which hash passwords with it. hashSecretKey, the key of the opt-out links in
# mass e-mails, is written by EspoCRM's web installer, not by its container since 10.0.
REQUIRED_KEYS = ("cryptKey",)
MIN_VERSION = (9, 0, 0)
PLACEHOLDER_PREFIXES = ("CHANGE_ME", "GENERATE_", "REPLACE_WITH_")
# The add-on's own records, left out of the list of the operator's roles.
ADDON_ROLES = {"CRM user", "CRM admin", "CRM automation"}
_VERSION = re.compile(r"""['"]version['"]\s*=>\s*['"](\d+)\.(\d+)\.(\d+)['"]""")
_DUMP_REFUSED = re.compile(rb"^\s*(CREATE\s+DATABASE|USE\s+`?\w)", re.IGNORECASE)
_PROJECT = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
START_TIMEOUT = 300


class ImportError_(Exception):
    """A refusal or a failed step; the message never carries a secret."""


# --- input --------------------------------------------------------------------------------

def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def compose_default(variable: str) -> str:
    """The default of `${VARIABLE:-default}` in the add-on's Compose file."""
    found = re.search(r"\$\{" + re.escape(variable) + r":-([^}]+)\}", COMPOSE.read_text(encoding="utf-8"))
    if not found:
        raise ImportError_(f"{variable} has no default in {COMPOSE.name}")
    return found[1]


def version_of(text: str) -> tuple[int, int, int]:
    found = _VERSION.search(text)
    if not found:
        raise ImportError_("data/state.php and data/config.php name no EspoCRM version")
    return int(found[1]), int(found[2]), int(found[3])


def image_version(image: str) -> tuple[int, int, int]:
    """`.../papaia-espocrm:10.0.13-0.1.0@sha256:...` -> (10, 0, 13)."""
    tag = image.split("@", 1)[0].rsplit("/", 1)[-1].partition(":")[2]
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", tag)
    if not found:
        raise ImportError_(f"cannot read EspoCRM's version from the image tag '{tag}'")
    return int(found[1]), int(found[2]), int(found[3])


def dotted(version: tuple[int, int, int]) -> str:
    return ".".join(map(str, version))


@dataclass
class Source:
    root: Path
    dump: Path
    version: tuple[int, int, int]
    client_custom: bool
    custom_entities: list[str] = field(default_factory=list)
    has_hash_key: bool = True


def check_source(root: Path, target: tuple[int, int, int]) -> Source:
    if not root.is_dir():
        raise ImportError_(f"{root}: not a folder")
    dumps = [p for p in (root / "espocrm.sql", root / "espocrm.sql.gz") if p.is_file()]
    if len(dumps) != 1:
        raise ImportError_(f"{root}: needs exactly one of espocrm.sql and espocrm.sql.gz")
    for name in ("data/config.php", "data/config-internal.php"):
        if not (root / name).is_file():
            raise ImportError_(f"{root}: {name} is missing")
    if not (root / "custom").is_dir():
        raise ImportError_(f"{root}: custom/ is missing (an empty folder if the old instance had none)")
    # EspoCRM 9 and later keep the version in data/state.php, older ones in config.php;
    # migrate reads it from there, so state.php comes along.
    state = root / "data" / "state.php"
    version = version_of(
        (state if state.is_file() else root / "data" / "config.php").read_text(encoding="utf-8", errors="replace"))
    if version < MIN_VERSION:
        raise ImportError_(f"the old instance runs EspoCRM {dotted(version)}; upgrade it to 9.x first")
    if version > target:
        raise ImportError_(
            f"the old instance runs EspoCRM {dotted(version)}, newer than the add-on's {dotted(target)}")
    internal = (root / "data" / "config-internal.php").read_text(encoding="utf-8", errors="replace")
    config = (root / "data" / "config.php").read_text(encoding="utf-8", errors="replace")
    def has(key: str) -> bool:
        return f"'{key}'" in internal + config or f'"{key}"' in internal + config

    for key in REQUIRED_KEYS:
        if not has(key):
            raise ImportError_(f"{key} is not in the old configuration; without it encrypted fields break")
    check_dump(dumps[0])
    return Source(root, dumps[0], version, (root / "client-custom").is_dir(), custom_entities(root / "custom"),
                  has("hashSecretKey"))


def open_dump(path: Path):
    return gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")


def check_dump(path: Path) -> None:
    with open_dump(path) as dump:
        for line in dump:
            if _DUMP_REFUSED.match(line):
                raise ImportError_(
                    f"{path.name} switches databases (CREATE DATABASE or USE); dump one database "
                    "without --databases")


def custom_entities(custom: Path) -> list[str]:
    """Entities the old instance defined itself (`isCustom` in custom/ metadata)."""
    found = []
    scopes = custom / "Espo" / "Custom" / "Resources" / "metadata" / "scopes"
    for path in sorted(scopes.glob("*.json")) if scopes.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("isCustom") is True and data.get("entity") is not False:
            found.append(path.stem)
    return found


# --- docker -------------------------------------------------------------------------------

_SQL_ERROR = re.compile(r"^ERROR(?: \d+ \(\w+\))?(?: at line \d+)?")
_QUOTE = re.compile(r"['\"`]")


def brief(stderr: bytes) -> str:
    """The error of a failed command without data: MariaDB quotes the statement (rows of the
    dump) after its error code, so only the code and line are kept; otherwise the first line,
    cut before the first quote."""
    text = stderr.decode(errors="replace").strip()
    first = text.splitlines()[0].strip() if text else ""
    found = _SQL_ERROR.match(first)
    if found:
        return found[0]
    return _QUOTE.split(first, maxsplit=1)[0].strip()[:200]


def docker(*args: str, stdin=None, check: bool = True, quiet: bool = False) -> str:
    done = subprocess.run(["docker", *args], stdin=stdin, capture_output=True, check=False)
    if check and done.returncode != 0:
        detail = "" if quiet else brief(done.stderr)
        raise ImportError_(f"docker {args[0]} failed{': ' + detail if detail else ''}")
    return done.stdout.decode(errors="replace")


@dataclass
class Target:
    project: str
    image: str
    db_image: str
    db_name: str
    db_user: str
    db_password: str
    prefix: str  # volume prefix: the project, or a temporary one for --dry-run

    @property
    def network(self) -> str:
        return f"{self.project}-espocrm-import"

    @property
    def db(self) -> str:
        return f"{self.project}-espocrm-import-db"

    def volume(self, name: str) -> str:
        return f"{self.prefix}_{name}"

    def mounts(self) -> list[str]:
        args: list[str] = []
        for name, path in MOUNTS.items():
            args += ["-v", f"{self.volume(name)}:{path}"]
        return args


def running_containers(project: str) -> list[str]:
    out = docker("ps", "--filter", f"label=com.docker.compose.project={project}", "--format", "{{.Names}}")
    return [line for line in out.splitlines() if line]


def volume_exists(name: str) -> bool:
    return bool(docker("volume", "ls", "-q", "--filter", f"name=^{name}$").strip())


def ensure_volume(target: Target, name: str) -> None:
    full = target.volume(name)
    if volume_exists(full):
        return
    # The labels Compose sets, so `addon start` takes the volume as its own.
    docker("volume", "create", "--label", f"com.docker.compose.project={target.prefix}",
           "--label", f"com.docker.compose.volume={name}", full)


def data_has_configuration(target: Target) -> bool:
    if not volume_exists(target.volume("espocrm-data")):
        return False
    out = docker("run", "--rm", "--network", "none", "-v", f"{target.volume('espocrm-data')}:/d:ro",
                 "--entrypoint", "sh", target.image, "-c",
                 "ls /d/config.php /d/config-internal.php 2>/dev/null | wc -l")
    return out.strip() not in ("", "0")


def db_env(target: Target) -> list[str]:
    # Values go in by name from this process' environment: never on a command line.
    return ["-e", "MARIADB_DATABASE", "-e", "MARIADB_USER", "-e", "MARIADB_PASSWORD"]


def run_env(target: Target) -> dict[str, str]:
    env = dict(os.environ)
    env.update({"MARIADB_DATABASE": target.db_name, "MARIADB_USER": target.db_user,
                "MARIADB_PASSWORD": target.db_password})
    return env


def docker_env(target: Target, *args: str, stdin=None) -> str:
    done = subprocess.run(["docker", *args], stdin=stdin, capture_output=True, check=False,
                          env=run_env(target))
    if done.returncode != 0:
        raise ImportError_(f"docker {args[0]} failed: {brief(done.stderr)}")
    return done.stdout.decode(errors="replace")


def start_db(target: Target) -> None:
    docker("network", "create", "--internal", target.network)
    docker_env(target, "run", "-d", "--name", target.db, "--network", target.network,
               "--network-alias", "espocrm-db", *db_env(target),
               "-e", "MARIADB_RANDOM_ROOT_PASSWORD=yes", "-e", "MARIADB_AUTO_UPGRADE=1",
               "-v", f"{target.volume('espocrm-dbdata')}:/var/lib/mysql",
               "--health-cmd", "healthcheck.sh --connect --innodb_initialized",
               "--health-interval", "2s", target.db_image)
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        state = docker("inspect", "-f", "{{.State.Status}} {{.State.Health.Status}}", target.db).split()
        if state[:1] != ["running"]:
            raise ImportError_("the temporary database stopped; see `docker logs " + target.db + "`")
        if state[1:] == ["healthy"]:
            return
        time.sleep(2)
    raise ImportError_("the temporary database did not become ready")


def sql(target: Target, query: str) -> list[list[str]]:
    done = subprocess.run(
        ["docker", "exec", "-i", target.db, "sh", "-c",
         'MYSQL_PWD="$MARIADB_PASSWORD" exec mariadb -N -B -u"$MARIADB_USER" "$MARIADB_DATABASE"'],
        input=query.encode(), capture_output=True, check=False)
    if done.returncode != 0:
        raise ImportError_("query on the add-on's database failed: " + brief(done.stderr))
    return [line.split("\t") for line in done.stdout.decode(errors="replace").splitlines()]


def stop(target: Target) -> None:
    docker("stop", "-t", "60", target.db, check=False)
    docker("rm", "-f", "-v", target.db, check=False)
    docker("network", "rm", target.network, check=False)


# --- the steps ----------------------------------------------------------------------------

def load_dump(target: Target, source: Source) -> None:
    with open_dump(source.dump) as dump:
        done = subprocess.run(
            ["docker", "exec", "-i", target.db, "sh", "-c",
             'MYSQL_PWD="$MARIADB_PASSWORD" exec mariadb -u"$MARIADB_USER" "$MARIADB_DATABASE"'],
            stdin=dump, capture_output=True, check=False)
    if done.returncode != 0:
        raise ImportError_("loading the dump failed: " + brief(done.stderr))


COPY = r"""
set -eu
cp -a /src/data/config.php /src/data/config-internal.php /var/www/html/data/
if [ -f /src/data/state.php ]; then cp -a /src/data/state.php /var/www/html/data/; fi
if [ -d /src/data/upload ]; then
    mkdir -p /var/www/html/data/upload
    cp -a /src/data/upload/. /var/www/html/data/upload/
fi
cp -a /src/custom/. /var/www/html/custom/
if [ -d /src/client-custom ]; then cp -a /src/client-custom/. /var/www/html/client/custom/; fi
rm -rf /var/www/html/data/cache
chown -R www-data:www-data /var/www/html/data /var/www/html/custom /var/www/html/client/custom
"""

# Hash of the three keys of a configuration pair, read by PHP from the files themselves.
KEY_HASH = r"""
$c = array_merge((array) include $argv[1], (array) include $argv[2]);
$v = [];
foreach (['cryptKey', 'passwordSalt', 'hashSecretKey'] as $k) { $v[$k] = $c[$k] ?? null; }
echo hash('sha256', json_encode($v));
"""

# The database block of the configuration, written by EspoCRM's ConfigWriter (it goes to
# config-internal.php) like `config:set database.<name>` does. The values are read from the
# container's environment, so the password never appears on a command line.
REWRITE_DATABASE = r"""
chdir('/var/www/html');
require 'bootstrap.php';
$container = (new Espo\Core\Application())->getContainer();
$config = $container->getByClass(Espo\Core\Utils\Config::class);
$writer = $container->getByClass(Espo\Core\InjectableFactory::class)
    ->create(Espo\Core\Utils\Config\ConfigWriter::class);
$values = ['platform' => 'Mysql', 'host' => 'espocrm-db', 'port' => ''];
foreach (['dbname' => 'MARIADB_DATABASE', 'user' => 'MARIADB_USER', 'password' => 'MARIADB_PASSWORD'] as $key => $name) {
    $value = getenv($name);
    if (!is_string($value) || $value === '') {
        fwrite(STDERR, "$name is not set\n");
        exit(1);
    }
    $values[$key] = $value;
}
$writer->set('database', array_merge((array) ($config->get('database') ?? []), $values));
$writer->save();
"""

REWRITE = r"""
set -eu
cd /var/www/html
php -r "$1"
bin/command config:set papaiaAclStrictModeDecided true --type=bool >/dev/null
"""

# The container of EspoCRM 10.0 installs ESPOCRM_DEFAULT_CURRENCY without adding it to the
# currency list; every rebuild of such an instance fails, so the image's own step that
# makes the currency settings consistent runs first. It changes nothing otherwise.
MIGRATE = r"""
set -eu
cd /var/www/html
bin/command clear-cache >/dev/null
php /opt/papaia/papaia-currency.php
bin/command migrate
bin/command rebuild >/dev/null
chown -R www-data:www-data data custom client/custom
bin/command config:get version
"""


def copy_files(target: Target, source: Source) -> None:
    docker("run", "--rm", "--network", "none", "-v", f"{source.root.resolve()}:/src:ro",
           *target.mounts(), "--entrypoint", "sh", target.image, "-c", COPY)


def key_hash(target: Target, image_args: list[str], internal: str, config: str) -> str:
    return docker("run", "--rm", "--network", "none", *image_args, "--entrypoint", "php",
                  target.image, "-r", KEY_HASH, config, internal).strip()


def rewrite_database(target: Target, source: Source) -> None:
    before = key_hash(target, ["-v", f"{source.root.resolve()}:/src:ro"],
                      "/src/data/config-internal.php", "/src/data/config.php")
    docker_env(target, "run", "--rm", "--network", "none", "-u", "www-data", *target.mounts(),
               *db_env(target), "--entrypoint", "sh", target.image, "-c", REWRITE, "sh", REWRITE_DATABASE)
    after = key_hash(target, target.mounts(),
                     "/var/www/html/data/config-internal.php", "/var/www/html/data/config.php")
    if not before or before != after:
        raise ImportError_("cryptKey, passwordSalt or hashSecretKey changed while rewriting the configuration")


# aclStrictMode as EspoCRM reads it: config-internal.php over config.php, off when unset.
ACL_STRICT = r"""
$c = array_merge((array) include $argv[1], (array) include $argv[2]);
echo empty($c['aclStrictMode']) ? 'off' : 'on';
"""


def acl_strict_mode(target: Target) -> bool | None:
    """aclStrictMode of the imported configuration; None when it cannot be read."""
    try:
        out = docker("run", "--rm", "--network", "none", *target.mounts(), "--entrypoint", "php",
                     target.image, "-r", ACL_STRICT, "/var/www/html/data/config.php",
                     "/var/www/html/data/config-internal.php").strip()
    except ImportError_:
        return None
    return {"on": True, "off": False}.get(out)


def migrate(target: Target) -> str:
    out = docker("run", "--rm", "--network", target.network, *target.mounts(),
                 "--entrypoint", "sh", target.image, "-c", MIGRATE)
    return out.strip().splitlines()[-1] if out.strip() else "?"


def origin(url: str) -> str:
    """Scheme, host and port of a webhook target; user info, path and query may carry a token."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return "?"
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return "?"
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme.lower()}://{host}{f':{port}' if port is not None else ''}"


def checklist(target: Target, source: Source) -> list[str]:
    def rows(query: str) -> list[list[str]]:
        try:
            return sql(target, query)
        except ImportError_:
            return []

    lines = ["Checklist (names only):"]
    ext = rows("SELECT name, version FROM extension WHERE deleted = 0 AND is_installed = 1 ORDER BY name")
    lines.append(f"- Extensions ({len(ext)}): " + (", ".join(f"{n} {v}" for n, v in ext) or "none")
                 + ("; install each again in the add-on's EspoCRM if it is not part of custom/ already"
                    " and check it supports the new version" if ext else ""))
    lines.append(f"- Custom entities ({len(source.custom_entities)}): "
                 + (", ".join(source.custom_entities) or "none")
                 + ("; the add-on's roles do not grant them: add them to the role CRM user or give"
                    " an own role to the team CRM users (README, What provisioning owns)"
                    if source.custom_entities else ""))
    jobs = rows("SELECT name, job, scheduling FROM scheduled_job WHERE deleted = 0 AND status = 'Active' ORDER BY name")
    lines.append(f"- Active scheduled jobs ({len(jobs)}), run by espocrm-daemon: "
                 + ", ".join(f"{n} [{j}, {s}]" for n, j, s in jobs))
    api = rows("SELECT user_name, auth_method, is_active FROM user WHERE deleted = 0 AND type = 'api' ORDER BY user_name")
    lines.append(f"- API users ({len(api)}): "
                 + (", ".join(f"{u} ({m or 'ApiKey'}{'' if a == '1' else ', inactive'})" for u, m, a in api) or "none")
                 + ("; their keys came along; check their roles cover every scope they use if you"
                    " switch strict mode on" if api else ""))
    admins = rows("SELECT user_name FROM user WHERE deleted = 0 AND is_active = 1 AND type = 'admin' ORDER BY user_name")
    lines.append(f"- Administrators ({len(admins)}): " + ", ".join(a[0] for a in admins)
                 + "; give each of them the realm role espocrm-admin before the first sign-in, or the"
                   " sign-in makes them regular users; the password of ESPOCRM_ADMIN_USER is set from"
                   " the add-on's .env at every start")
    hooks = rows("SELECT event, url FROM webhook WHERE deleted = 0 AND is_active = 1 ORDER BY event")
    lines.append(f"- Active webhooks ({len(hooks)}): "
                 + (", ".join(f"{e} -> {origin(u)}" for e, u in hooks) or "none")
                 + ("; check the targets are reachable from the add-on's network" if hooks else ""))
    roles = rows("SELECT name FROM role WHERE deleted = 0 ORDER BY name")
    own = [r[0] for r in roles if r[0] not in ADDON_ROLES]
    lines.append(f"- Own roles ({len(own)}), kept by provisioning: " + (", ".join(own) or "none"))
    if not source.has_hash_key:
        lines.append("- The old instance has no hashSecretKey, so its opt-out links in mass e-mails were"
                     " signed with an empty key. Provisioning sets a key at the first start; opt-out"
                     " links in mails sent before then no longer work")
    strict = acl_strict_mode(target)
    if strict is True:
        lines.append("- Strict access mode (aclStrictMode) is on and stays on; provisioning does not"
                     " change it for an imported instance")
    else:
        state = "is OFF" if strict is False else "could not be read; check it"
        lines.append(f"- WARNING: strict access mode (aclStrictMode) {state}. While it is off, every"
                     " person of the realm who signs in gets a user with access to every scope no"
                     " role mentions. Provisioning does not switch it on for an imported instance;"
                     " after checking the roles of the API users, switch it on once the add-on runs:"
                     f" docker exec -u www-data {target.project}-espocrm-1 bin/command config:set"
                     " aclStrictMode true --type=bool")
    return lines


# --- main ---------------------------------------------------------------------------------

def plan_target(args: argparse.Namespace, env: dict[str, str]) -> Target:
    password = env.get("ESPOCRM_DB_PASSWORD", "")
    if not password or password.startswith(PLACEHOLDER_PREFIXES):
        raise ImportError_("ESPOCRM_DB_PASSWORD is not set in the add-on's .env; run papaia-ctl addon install first")
    image = args.image or env.get("ESPOCRM_IMAGE") or compose_default("ESPOCRM_IMAGE")
    db_image = env.get("ESPOCRM_DB_IMAGE") or compose_default("ESPOCRM_DB_IMAGE")
    prefix = args.project if not args.dry_run else f"{args.project}-import-dryrun-{secrets.token_hex(3)}"
    return Target(args.project, image, db_image, env.get("ESPOCRM_DB_NAME") or "espocrm",
                  env.get("ESPOCRM_DB_USER") or "espocrm", password, prefix)


def run(args: argparse.Namespace) -> list[str]:
    if not _PROJECT.match(args.project):
        raise ImportError_("--project: not a Compose project name")
    if shutil.which("docker") is None:
        raise ImportError_("docker is not on PATH")
    env = parse_env(args.env_file.read_text(encoding="utf-8"))
    target = plan_target(args, env)
    target_version = image_version(target.image)
    source = check_source(args.source, target_version)
    say = print
    say(f"source: EspoCRM {dotted(source.version)}, dump {source.dump.name}, "
        f"{len(source.custom_entities)} custom entities; target: EspoCRM {dotted(target_version)} "
        f"in the project {args.project}{' (dry run on temporary volumes)' if args.dry_run else ''}")

    # The real import refuses these; a dry run, which touches only its own volumes, says
    # so and goes on. The add-on's database is checked for tables once it runs.
    refusals = []
    busy = running_containers(args.project)
    if busy:
        refusals.append(f"containers of the project run ({', '.join(busy)}); stop the add-on first "
                        "(papaia-ctl addon stop espocrm)")
    real = Target(**{**target.__dict__, "prefix": args.project})
    if data_has_configuration(real):
        refusals.append(f"the volume {real.volume('espocrm-data')} holds an EspoCRM configuration "
                        "already; the import never overwrites an installation")
    if refusals and not args.dry_run:
        raise ImportError_("; ".join(refusals))
    for refusal in refusals:
        say(f"note: the real import would refuse: {refusal}")

    for name in VOLUMES:
        ensure_volume(target, name)
    lines: list[str] = []
    writing = False
    try:
        start_db(target)
        tables = sql(target, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()")
        if tables != [["0"]]:
            raise ImportError_("the add-on's database is not empty; the import never overwrites a database")
        writing = not args.dry_run
        say("loading the dump ...")
        load_dump(target, source)
        say("copying data/, custom/ and client/custom/ ...")
        copy_files(target, source)
        say("rewriting the database settings of data/config-internal.php ...")
        rewrite_database(target, source)
        say(f"running EspoCRM's upgrade steps from {dotted(source.version)} and rebuild ...")
        version = migrate(target)
        say(f"EspoCRM is now at {version}")
        lines = checklist(target, source)
    except ImportError_ as exc:
        if not writing:
            raise
        # Checked above: the volumes held no EspoCRM installation before this run.
        names = " ".join(target.volume(name) for name in VOLUMES)
        raise ImportError_(
            f"{exc}\nThe import stopped half way: the add-on's volumes, which held no installation "
            "before, now hold an incomplete copy, and a new run refuses them. The source is "
            f"unchanged. To start again, remove them: docker volume rm {names}"
        ) from exc
    finally:
        stop(target)
        if args.dry_run:
            for name in VOLUMES:
                docker("volume", "rm", "-f", target.volume(name), check=False)
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", required=True, type=Path, help="folder with espocrm.sql[.gz], data/, custom/, client-custom/")
    parser.add_argument("--env-file", required=True, type=Path, help="the add-on's .env ($PAPAIA_CONFIG_DIR/addons/espocrm/.env)")
    parser.add_argument("--project", default="espocrm", help="the add-on's Compose project (default espocrm)")
    parser.add_argument("--image", help="EspoCRM image (default: ESPOCRM_IMAGE of the .env, else the Compose default)")
    parser.add_argument("--dry-run", action="store_true", help="do everything on temporary volumes, then remove them")
    args = parser.parse_args(argv)
    try:
        lines = run(args)
    except (ImportError_, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    if args.dry_run:
        print("dry run: nothing of the add-on was changed; the temporary volumes are removed")
    else:
        print("next: give the administrators espocrm-admin, then papaia-ctl addon start espocrm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
