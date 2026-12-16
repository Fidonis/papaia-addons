"""A small EspoCRM stack in Docker for the live tests of the espocrm add-on.

Used by the live tests tools/test_espocrm_*_live.py; not a test itself. Plain `docker`
commands, no Compose file and no `.env`: one network (internal unless asked otherwise),
MariaDB with the alias `espocrm-db`, EspoCRM with the alias `espocrm-api`, named volumes
`<project>_espocrm-*` like the add-on's Compose project, and one-off containers for
`runtime/provision.php` and PHP snippets. Every name starts with the project, so a test
never touches another installation; `remove()` deletes all of it, volumes included.
Secrets are generated per run and never printed.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "espocrm"
DB_IMAGE = (
    "docker.io/library/mariadb:11.8.10"
    "@sha256:f9c8e1499321d4fef75cd16828bfa6e64a108710ab50c27a27e27812f22afc24"
)
VOLUMES = ("espocrm-dbdata", "espocrm-data", "espocrm-custom", "espocrm-client-custom")
MOUNTS = {
    "espocrm-data": "/var/www/html/data",
    "espocrm-custom": "/var/www/html/custom",
    "espocrm-client-custom": "/var/www/html/client/custom",
}
START_TIMEOUT = 900
DB_START_TIMEOUT = 180


def docker(*args: str, stdin: bytes | None = None, check: bool = True) -> str:
    done = subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, check=False, timeout=1800
    )
    if check and done.returncode != 0:
        tail = (done.stderr + done.stdout).decode(errors="replace")[-2000:]
        raise RuntimeError(f"docker {args[0]} {args[1] if len(args) > 1 else ''} failed: {tail}")
    return done.stdout.decode(errors="replace")


class Stack:
    """EspoCRM `image` with its database under the project name `project`."""

    def __init__(self, project: str, image: str, db_name: str = "espocrm", *,
                 internal: bool = True, crm_options: tuple[str, ...] = ()) -> None:
        # `internal` False lets EspoCRM reach the Docker host; `crm_options` are further
        # options of its `docker run`, such as a host entry or a mount.
        self.internal = internal
        self.crm_options = crm_options
        self.project = project
        self.image = image
        self.network = f"{project}-espocrm-net"
        self.db = f"{project}-espocrm-db-1"
        self.crm = f"{project}-espocrm-1"
        self.db_name = db_name
        self.db_user = "espocrm"
        # Hex, as the core generates them: EspoCRM's `config:set` takes a value with a
        # leading `-` for an option, and the upstream entrypoint stops.
        self.db_password = secrets.token_hex(24)
        self.admin_password = secrets.token_hex(24)

    def volume(self, name: str) -> str:
        return f"{self.project}_{name}"

    def mounts(self) -> list[str]:
        args: list[str] = []
        for name, target in MOUNTS.items():
            args += ["-v", f"{self.volume(name)}:{target}"]
        return args

    def crm_env(self) -> list[str]:
        values = {
            "ESPOCRM_DATABASE_PLATFORM": "Mysql",
            "ESPOCRM_DATABASE_HOST": "espocrm-db",
            "ESPOCRM_DATABASE_NAME": self.db_name,
            "ESPOCRM_DATABASE_USER": self.db_user,
            "ESPOCRM_DATABASE_PASSWORD": self.db_password,
            "ESPOCRM_ADMIN_USERNAME": "admin",
            "ESPOCRM_ADMIN_PASSWORD": self.admin_password,
            "ESPOCRM_SITE_URL": "http://crm.test",
            "ESPOCRM_CONFIG_SITE_URL": "http://crm.test",
            "ESPOCRM_DEFAULT_CURRENCY": "EUR",
            "ESPOCRM_API_ALIAS": "espocrm-api",
        }
        args: list[str] = []
        for key, value in values.items():
            args += ["-e", f"{key}={value}"]
        return args

    # --- lifecycle ---------------------------------------------------------------------

    def start_db(self) -> None:
        docker("network", "create", *(["--internal"] if self.internal else []), self.network)
        docker(
            "run", "-d", "--name", self.db, "--network", self.network,
            "--network-alias", "espocrm-db",
            "-e", f"MARIADB_DATABASE={self.db_name}", "-e", f"MARIADB_USER={self.db_user}",
            "-e", f"MARIADB_PASSWORD={self.db_password}",
            "-e", "MARIADB_RANDOM_ROOT_PASSWORD=yes", "-e", "MARIADB_AUTO_UPGRADE=1",
            "-v", f"{self.volume('espocrm-dbdata')}:/var/lib/mysql",
            # As the add-on's user over TCP, which the image's first-start server does not
            # offer. Not the image's healthcheck.sh: its own account has a random password
            # that a quoting error now and then makes unusable.
            "--health-cmd", 'mariadb -h 127.0.0.1 -u"$MARIADB_USER" -p"$MARIADB_PASSWORD"'
                            ' -e "select 1" "$MARIADB_DATABASE"',
            "--health-interval", "3s",
            DB_IMAGE,
        )
        try:
            self.wait(lambda: docker(
                "inspect", "-f", "{{.State.Health.Status}}", self.db).strip() == "healthy",
                "database", DB_START_TIMEOUT)
        except RuntimeError as e:
            # The container is removed afterwards, its log with it.
            done = subprocess.run(["docker", "logs", "--tail", "15", self.db], capture_output=True, check=False)
            log = (done.stdout + done.stderr).decode(errors="replace")
            raise RuntimeError(f"{e}; its log ends with:\n{log}") from e

    def start_crm(self, image: str | None = None) -> None:
        docker(
            "run", "-d", "--name", self.crm, "--network", self.network,
            "--network-alias", "espocrm-api", *self.crm_env(), *self.mounts(),
            *self.crm_options, image or self.image,
        )
        self.wait(self.crm_ready, "EspoCRM")

    def crm_ready(self) -> bool:
        state = docker("inspect", "-f", "{{.State.Status}}", self.crm).strip()
        if state != "running":
            logs = docker("logs", "--tail", "30", self.crm, check=False)
            raise RuntimeError(f"EspoCRM stopped ({state}): {logs[-1500:]}")
        probe = subprocess.run(
            ["docker", "exec", self.crm, "curl", "-fsS", "-o", "/dev/null", "http://127.0.0.1/"],
            capture_output=True, check=False,
        )
        return probe.returncode == 0

    def restart_crm(self) -> None:
        docker("rm", "-f", self.crm)
        self.start_crm()

    def remove(self) -> None:
        for name in (self.crm, self.db):
            docker("rm", "-f", "-v", name, check=False)
        docker("network", "rm", self.network, check=False)
        for name in VOLUMES:
            docker("volume", "rm", "-f", self.volume(name), check=False)

    @staticmethod
    def wait(ready, what: str, timeout: float = START_TIMEOUT) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if ready():
                return
            time.sleep(3)
        raise RuntimeError(f"{what} not ready after {timeout:.0f} s")

    # --- calls -------------------------------------------------------------------------

    def provision(self, env: dict[str, str], action: str = "provision") -> str:
        """`runtime/provision.php` in a one-off container, as espocrm-init runs it."""
        args = ["run", "--rm", "--network", self.network, "-u", "www-data",
                "-v", f"{ADDON / 'runtime'}:/papaia:ro", *self.mounts(),
                "--entrypoint", "php"]
        for key, value in env.items():
            args += ["-e", f"{key}={value}"]
        done = subprocess.run(
            ["docker", *args, self.image, "/papaia/provision.php", action],
            capture_output=True, check=False, timeout=900,
        )
        log = done.stderr.decode(errors="replace")
        if done.returncode != 0:
            raise RuntimeError(f"provision.php {action} failed: {log[-2000:]}")
        return log

    def php(self, code: str) -> object:
        """Runs a PHP snippet inside EspoCRM (application bootstrapped, `$em`, `$config`
        and `$factory` set) as the web server user; its JSON output comes back decoded."""
        script = (
            "<?php chdir('/var/www/html'); require_once 'bootstrap.php';\n"
            "$app = new Espo\\Core\\Application(); $app->setupSystemUser();\n"
            "$container = $app->getContainer();\n"
            "$factory = $container->getByClass(Espo\\Core\\InjectableFactory::class);\n"
            "$em = $container->getByClass(Espo\\ORM\\EntityManager::class);\n"
            "$config = $container->getByClass(Espo\\Core\\Utils\\Config::class);\n"
            + code
        )
        out = docker("exec", "-i", "-u", "www-data", self.crm, "php", stdin=script.encode())
        return json.loads(out) if out.strip() else None

    def sql(self, query: str) -> list[list[str]]:
        """A query as the add-on's database user; tab-separated rows."""
        out = docker(
            "exec", "-i", "-e", f"MYSQL_PWD={self.db_password}", self.db,
            "mariadb", "-N", "-B", "-u", self.db_user, self.db_name,
            stdin=query.encode(),
        )
        return [line.split("\t") for line in out.splitlines()]
