"""Live upgrade test of the paperless add-on: Paperless-ngx 3.5.1 to 3.6.1 on the same volumes.

Runs only when both variables are set (and Docker is available):

    PAPERLESS_UPGRADE_LIVE_PROJECT  Compose project name, for example `itk-upgrade`
    PAPERLESS_UPGRADE_LIVE_SUBNET   a free IPv4 /24, for example `10.212.121.0/24`
    PAPERLESS_UPGRADE_LIVE_PROTOCOL optional: path of the JSON protocol to write
    PAPERLESS_UPGRADE_LIVE_BULK     optional: that many synthetic documents on top (rows and
                                    index only, no files), to measure how long the first
                                    start rebuilds the search index

    PAPERLESS_UPGRADE_LIVE_PROJECT=itk-upgrade PAPERLESS_UPGRADE_LIVE_SUBNET=10.212.121.0/24 \\
      python3 -m unittest discover -s tools -p test_paperless_upgrade_live.py

The stack is `paperless/docker-compose.yml` plus an override written at run time, as in
tools/test_paperless_gate_live.py: no `.env`, Tika and Gotenberg left out, probe containers
for the proxy and the MCP server, secrets generated per run, no published port. The
sign-in service and the receiver of the add-on's events are tools/paperless_upgrade_standin.py;
the MCP server and the event relay are the add-on's default images.

Phase 1 starts Paperless-ngx 3.5.1 and writes synthetic data through the API: an admin, two
users, a person who signs in through the sign-in service and gets her groups from it, groups
with permissions, a tag tree of three levels, a correspondent, a document type, a custom
field, a storage path, a saved view and seven documents (PDF with a text layer and plain
text) with owners, tags, notes and custom field values. It reads them as the person through
the MCP server too. Phase 2 removes the containers but not the volumes and starts the
add-on's default image, 3.6.1, whose new index schema makes it rebuild the search index at
the first start. Phase 3 reads everything again and compares (tools/paperless_upgrade.py),
searches before anything else ran, signs the person in again, writes through the MCP server,
and checks the event relay, the retention date at filing and the bridge jobs.

Each version runs from a folder of its own, as `papaia-ctl addon upgrade` has it. The
documents lie in `./data` of the old version's folder, the compose file's default, and leave
it before the upgrade with the commands of the README (Where the documents are stored). The
last test upgrades without that move, finds every older file missing, and brings the files
back with the README's commands. Findings name document ids and user names, never content.
The project is removed with `down -v` at the end, also when a phase fails.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path

import paperless_upgrade as pu

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"
PROJECT = os.environ.get("PAPERLESS_UPGRADE_LIVE_PROJECT", "")
SUBNET = os.environ.get("PAPERLESS_UPGRADE_LIVE_SUBNET", "")
PROTOCOL = os.environ.get("PAPERLESS_UPGRADE_LIVE_PROTOCOL", "")
BULK = int(os.environ.get("PAPERLESS_UPGRADE_LIVE_BULK") or 0)
FROM_IMAGE = ("ghcr.io/paperless-ngx/paperless-ngx:3.5.1"
              "@sha256:8508853b8a0f8394074260957d0be186c8c64f346973b24a7583de4580f306b9")
FROM_VERSION = "3.5.1"
TO_VERSION = "3.6.1"
PROBE_IMAGE = "docker.io/library/python:3.12-alpine"
ADMIN = "upgrade-admin"
USER_A = "upgrade-a-" + secrets.token_hex(3)
USER_B = "upgrade-b-" + secrets.token_hex(3)
PERSON = "upgrade-p-" + secrets.token_hex(3)
STRANGER = "mallory-" + secrets.token_hex(4)
ISSUER = "http://standin:8080/realms/papaia"
GROUPS = ["upgrade-group", "upgrade-editors"]
RETENTION_FIELD = "Retain until"
NETWORKS = ("papaia-paperless-net", "paperless-front", "paperless-gotenberg-net",
            "paperless-tika-net", "paperless-model-net", "paperless-bridge-net",
            "paperless-bridge-out")
# Words that occur only in the synthetic documents; one search per word.
WORDS = {"s1": "quillmarsh", "s2": "brindlecove", "s3": "fenwickstone"}
# The documents of the plan, without those of PAPERLESS_UPGRADE_LIVE_BULK.
SEEDED = "title__istartswith=upgrade%20document"
FOLDERS = {"MEDIA_DIRECTORY": "media", "EXPORT_DIRECTORY": "export",
           "CONSUME_DIRECTORY": "consume"}
README = (ADDON / "README.md").read_text(encoding="utf-8")
MOVE_OUT = pu.readme_commands(README, "Move the documents out of the add-on's folder")
BRING_BACK = pu.readme_commands(README, "Documents left in the folder of an older version")
TASK_TIMEOUT = 600
START_TIMEOUT = 900

# Runs a batch of requests read from stdin as JSON and prints one JSON list of results:
# {"status", "json", "sha256" (of the body, for downloads), "version" (X-Version)}. The
# gate's secret is read inside the container, so it never shows up in a process list.
CLIENT = r"""
import base64, hashlib, json, sys, urllib.error, urllib.request
jobs = json.load(sys.stdin)
gate = open("/s/secret", encoding="ascii").read().strip()
out = []
for job in jobs:
    headers = dict(job.get("headers") or {})
    if job.get("gate", True):
        headers["X-Papaia-Gate"] = gate
    data = None
    if job.get("json") is not None:
        data = json.dumps(job["json"]).encode()
        headers["Content-Type"] = "application/json"
    elif job.get("body") is not None:
        data = base64.b64decode(job["body"])
        headers["Content-Type"] = job["content_type"]
    request = urllib.request.Request("http://paperless:8001" + job["path"], data=data,
                                     headers=headers, method=job.get("method", "GET"))
    res = {"status": None, "json": None, "sha256": None, "version": None}
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            res["status"] = response.status
            res["version"] = response.headers.get("X-Version")
            body = response.read()
    except urllib.error.HTTPError as error:
        res["status"] = error.code
        body = error.read()
    except OSError:
        res["status"] = "unreachable"
        body = b""
    if job.get("hash"):
        res["sha256"] = hashlib.sha256(body).hexdigest() if res["status"] == 200 else None
    else:
        try:
            res["json"] = json.loads(body)
        except ValueError:
            pass
    out.append(res)
print(json.dumps(out))
"""

# A browser's sign-in through the add-on's gate, by the authorization code flow: prints the
# account as /api/ui_settings/ shows it to that session. Redirects are followed by hand,
# always to the gate: PAPERLESS_PUBLIC_URL is not reachable here.
SIGN_IN = r"""
import http.cookiejar, json, sys, urllib.error, urllib.parse, urllib.request
person = json.load(sys.stdin)
gate = open("/s/secret", encoding="ascii").read().strip()
jar = http.cookiejar.CookieJar()
class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args): return None
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), Stay)
def go(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with opener.open(req, timeout=60) as res: return res.status, res.headers, res.read()
    except urllib.error.HTTPError as err: return err.code, err.headers, err.read()
def paperless(path, data=None):
    return go("http://paperless:8001" + path, data, {"X-Papaia-Gate": gate})
def path_of(url):
    parts = urllib.parse.urlsplit(url)
    return parts.path + ("?" + parts.query if parts.query else "")
go("http://standin:8080/person", json.dumps(person).encode(), method="PUT")
paperless("/accounts/login/")
token = next(c.value for c in jar if c.name.endswith("csrftoken"))
status, headers, _ = paperless("/accounts/oidc/keycloak/login/?process=login",
                               urllib.parse.urlencode({"csrfmiddlewaretoken": token}).encode())
steps = [status]
status, headers, _ = go(headers["Location"])
steps.append(status)
for _ in range(4):
    if status not in (301, 302, 303): break
    status, headers, _ = paperless(path_of(headers["Location"]))
    steps.append(status)
status, _, body = paperless("/api/ui_settings/")
got = json.loads(body) if status == 200 else {}
print(json.dumps({"steps": steps, "status": status, "user": got.get("user"),
                  "permissions": sorted(got.get("permissions") or [])}))
"""

# Calls operations of the MCP server with a token of the stand-in; prints one JSON list of
# {"error", "result"} (the text of a refusal, the structured result), or the status of a
# refused session.
MCP = r"""
import json, sys, urllib.error, urllib.request
job = json.load(sys.stdin)
def post(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=120) as res: return res.headers, res.read().decode()
_, raw = post("http://standin:8080/mint", job["claims"], {})
headers = {"Authorization": "Bearer " + json.loads(raw)["token"],
           "Accept": "application/json, text/event-stream"}
def send(method, params=None, number=None):
    body = {"jsonrpc": "2.0", "method": method}
    if params is not None: body["params"] = params
    if number is not None: body["id"] = number
    got, text = post("http://paperless-mcp:8000/mcp", body, headers)
    if got.get("mcp-session-id"): headers["mcp-session-id"] = got["mcp-session-id"]
    for line in [text, *(l[5:] for l in text.splitlines() if l.startswith("data:"))]:
        try: message = json.loads(line)
        except ValueError: continue
        if isinstance(message, dict) and message.get("id") == number: return message
try:
    send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "upgrade-test", "version": "1"}}, 1)
    send("notifications/initialized", {})
    out = []
    for number, (name, arguments) in enumerate(job["calls"], start=2):
        result = send("tools/call", {"name": name, "arguments": arguments}, number)["result"]
        text = result["content"][0].get("text") if result.get("content") else None
        out.append({"error": text if result.get("isError") else None,
                    "result": None if result.get("isError") else
                    result.get("structuredContent") or (json.loads(text) if text else None)})
    print(json.dumps(out))
except urllib.error.HTTPError as error:
    print(json.dumps({"status": error.code}))
"""

# Writes BULK documents without files, each with about 6 000 characters of text (two to
# three pages), and prints how many there are.
BULK_DOCUMENTS = r"""
import hashlib, random
from django.contrib.auth.models import User
from documents.models import Document
rnd = random.Random(4711)
letters = "aaabcdeeeefghiiklmnnooprrssttuuvwz"
words = ["".join(rnd.choice(letters) for _ in range(rnd.randint(3, 12))) for _ in range(20000)]
owner = User.objects.get(username=ADMIN)
for start in range(0, BULK, 500):
    Document.objects.bulk_create([Document(
        title=f"bulk {n}", owner=owner, mime_type="application/pdf",
        checksum=hashlib.sha256(f"bulk {n}".encode()).hexdigest(),
        content=" ".join(words[int(rnd.paretovariate(0.6)) % 20000] for _ in range(800)))
        for n in range(start, min(BULK, start + 500))])
print(Document.objects.filter(title__startswith="bulk ").count())
"""


def compose_image(variable: str) -> str:
    text = (ADDON / "docker-compose.yml").read_text(encoding="utf-8")
    return re.search(r"\$\{" + variable + r":-([^}]+)\}", text).group(1)


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


def basic(user: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


class ApiError(AssertionError):
    pass


@unittest.skipUnless(
    PROJECT and SUBNET and docker_available(),
    "set PAPERLESS_UPGRADE_LIVE_PROJECT and PAPERLESS_UPGRADE_LIVE_SUBNET (needs Docker)",
)
class LiveUpgrade(unittest.TestCase):
    tmp: Path
    folder: Path
    override: Path
    env: dict[str, str]
    passwords: dict[str, str]
    tokens: dict[str, str]
    ids: dict[str, int]
    expected_visible: dict[str, list[int]]
    expected_searches: dict[str, list[int]]
    before: dict
    after: dict
    versions: dict[str, str | None]
    migrations: list[str]
    images: dict[str, str]
    checks: dict[str, str]
    retention: Path
    index: dict[str, object]
    first_searches: dict[str, list[int]]
    signed_in: dict[str, dict]
    mcp_before: dict[str, object]
    mcp_after: dict[str, object]

    @classmethod
    def setUpClass(cls) -> None:
        cls.checks = {}
        cls.images = {}
        cls.versions = {}
        cls.migrations = []
        cls.index = {}
        cls.signed_in = {}
        cls.tmp = Path(tempfile.mkdtemp(prefix="paperless-upgrade-"))
        cls.addClassCleanup(cls.write_protocol)
        cls.write_stack()
        # Registered before `up`: unittest runs class cleanups also when setUpClass fails.
        cls.addClassCleanup(cls.remove_stack)
        # Phase 1: 3.5.1 with synthetic data.
        cls.env["PAPERLESS_IMAGE"] = FROM_IMAGE
        cls.folder = cls.version_folder("1-old")
        cls.start()
        cls.versions["before"] = cls.server_version()
        cls.images["before"] = cls.running_image()
        cls.seed()
        cls.before = cls.snapshot(cls.versions["before"])
        cls.mcp_before = cls.mcp_reads()
        cls.index["schema_before"] = cls.index_schema()
        if BULK:
            cls.add_bulk()
        # Phase 2: same volumes, the add-on's default image, another folder. The documents
        # leave the old one first.
        cls.compose("down")
        del cls.env["PAPERLESS_IMAGE"]
        cls.follow_readme(MOVE_OUT[:1], CURRENT=cls.folder, STORE=cls.tmp / "store")
        cls.store_in(cls.tmp / "store")
        cls.folder = cls.version_folder("2-new")
        begun = time.monotonic()
        cls.start()
        cls.index["first_start_seconds"] = round(time.monotonic() - begun)
        # Before anything else ran: nothing but the start itself can have built the index.
        cls.first_searches = {key: cls.search(word) for key, word in WORDS.items()}
        cls.index["schema_after"] = cls.index_schema()
        cls.index["rebuild_seconds"] = cls.init_seconds()
        cls.index["documents"] = len(cls.before["documents"]) + BULK
        cls.versions["after"] = cls.server_version()
        cls.images["after"] = cls.running_image()
        logs = cls.compose("logs", "--no-log-prefix", "paperless", check=False).stdout
        cls.migrations = pu.migration_lines(logs)
        # Phase 3: read everything again.
        cls.after = cls.snapshot(cls.versions["after"])
        cls.mcp_after = cls.mcp_reads()

    # --- stack ----------------------------------------------------------------------------

    @classmethod
    def write_stack(cls) -> None:
        net = ipaddress.ip_network(SUBNET)
        # Every network gets a part of the given subnet: none is taken from Docker's pools.
        ipam = "\n".join(
            f'  {name}:\n    ipam:\n      config: [{{subnet: "{part}"}}]'
            for name, part in zip(NETWORKS, net.subnets(new_prefix=net.prefixlen + 3),
                                  strict=False))
        config = cls.tmp / "config"
        (config / "certs").mkdir(parents=True)
        secret_dir = config / "secrets" / "paperless-gate" / "proxy"
        secret_dir.mkdir(parents=True, mode=0o700)
        secret = secret_dir / "secret"
        secret.write_text(secrets.token_urlsafe(32) + "\n", encoding="ascii")
        secret.chmod(0o600)
        users_dir = config / "security" / "paperless-gate"
        users_dir.mkdir(parents=True)
        users_dir.chmod(0o755)
        users = users_dir / "users.json"
        users.write_text(json.dumps({"format": "papaia.paperless-users/1",
                                     "users": sorted([USER_A, PERSON])}) + "\n",
                         encoding="utf-8")
        users.chmod(0o644)
        # Bind mounts of the MCP server the core makes; empty here (no halt, no Me endpoint).
        (config / "state").mkdir()
        (config / "pki" / "paperless" / "paperless-mcp").mkdir(parents=True)
        cls.retention = cls.tmp / "retention.yaml"
        cls.retention.touch()
        cls.retention.chmod(0o644)
        event_secret = secrets.token_hex(24)
        cls.override = cls.tmp / "override.yml"
        cls.override.write_text(
            f"""\
services:
  paperless:
    env_file: !reset []
    depends_on: !override [paperless-db, paperless-broker]
    environment:
      PAPERLESS_TIKA_ENABLED: "0"
      PAPERLESS_DBPASS: "${{PAPERLESS_DBPASS}}"
      REQUESTS_CA_BUNDLE: ""
  paperless-db:
    environment:
      POSTGRES_PASSWORD: "${{PAPERLESS_DBPASS}}"
  paperless-mcp:
    depends_on: !override [paperless, paperless-gate, standin]
    environment:
      SSL_CERT_FILE: ""
      AUDIT_URL: ""
      AUDIT_CERT_FILE: ""
      AUDIT_KEY_FILE: ""
      AUDIT_CA_FILE: ""
      ME_TLS_DIR: ""
  standin:
    image: {compose_image("PAPERLESS_MCP_IMAGE")}
    entrypoint: ["python", "/standin.py"]
    environment:
      STANDIN_ISSUER: "{ISSUER}"
      STANDIN_EVENT_SECRET: "{event_secret}"
      PYTHONDONTWRITEBYTECODE: "1"
    healthcheck:
      disable: true
    networks: [papaia-paperless-net, paperless-bridge-out]
    volumes:
      - {REPO_ROOT / "tools" / "paperless_upgrade_standin.py"}:/standin.py:ro
  probe-proxy:
    image: {PROBE_IMAGE}
    command: ["sleep", "infinity"]
    networks: [papaia-paperless-net]
    volumes:
      - {secret_dir}:/s:ro
  probe-mcp:
    image: {PROBE_IMAGE}
    command: ["sleep", "infinity"]
    networks: [papaia-paperless-net, paperless-front]
    volumes:
      - paperless-gate-mcp:/s:ro
networks:
{ipam}
""",
            encoding="utf-8",
        )
        cls.passwords = {name: secrets.token_urlsafe(24) for name in (ADMIN, USER_A, USER_B)}
        cls.env = {
            **os.environ,
            "PAPAIA_PROJECT": PROJECT,
            "PAPAIA_CONFIG_DIR": str(config),
            "OIDC_ISSUER": ISSUER,
            "PAPERLESS_PUBLIC_URL": "http://paperless.invalid",
            "PAPERLESS_DBPASS": secrets.token_urlsafe(24),
            # The compose file requires it (no .env means `up` must fail).
            "PAPERLESS_SECRET_KEY": secrets.token_urlsafe(48),
            "PAPERLESS_ADMIN_USER": ADMIN,
            "PAPERLESS_ADMIN_PASSWORD": cls.passwords[ADMIN],
            "KC_PAPERLESS_CLIENT_SECRET": secrets.token_urlsafe(24),
            "PAPERLESS_RETENTION_TABLE_FILE": str(cls.retention),
            "PAPERLESS_RETENTION_FIELD": RETENTION_FIELD,
            "PAPERLESS_BOOTSTRAP_GROUPS": "upgrade-bootstrap",
            "PAPERLESS_EVENTS_TARGET_URL": "http://standin:8080/links/paperless-documents/events",
            "PAPERLESS_EVENTS_SECRET": event_secret,
            "PAPERLESS_EVENTS_TOKEN": secrets.token_hex(24),
        }
        for name in ("PAPERLESS_IMAGE", *FOLDERS):
            cls.env.pop(name, None)

    @classmethod
    def remove_stack(cls) -> None:
        cls.compose("down", "-v", "--remove-orphans", check=False)
        # Docker and Paperless made files there that belong to other accounts.
        cls.as_root(f"rm -rf {shlex.quote(str(cls.tmp))}/[0-9]-* {shlex.quote(str(cls.tmp))}/store*")
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def version_folder(cls, name: str) -> Path:
        """The add-on as a version of its own: without documents and without an .env."""
        folder = cls.tmp / name / "paperless"
        shutil.copytree(ADDON, folder, ignore=shutil.ignore_patterns(".env", "data", "__pycache__"))
        return folder

    @classmethod
    def store_in(cls, store: Path | None) -> None:
        """Sets the folders of the documents as the README has it, or back to the defaults."""
        for name, folder in FOLDERS.items():
            cls.env.pop(name, None)
            if store:
                cls.env[name] = str(store / folder)

    @classmethod
    def as_root(cls, commands: str) -> str:
        """Runs commands as root on the test's own folder, in a container without network."""
        result = subprocess.run(
            ["docker", "run", "--rm", "-i", "--network", "none", "--user", "0", "--entrypoint",
             "bash", "-v", f"{cls.tmp}:{cls.tmp}", compose_image("PAPERLESS_IMAGE"), "-eu", "-s"],
            input=commands, capture_output=True, text=True, timeout=300, check=False)
        if result.returncode != 0:
            raise AssertionError(f"commands failed: {result.stderr[-1000:]}")
        return result.stdout

    @classmethod
    def follow_readme(cls, blocks: list[str], **places: Path) -> None:
        """Runs commands of the README with this test's places; compose() stands for papaia-ctl."""
        lines = []
        for line in "".join(blocks).splitlines():
            name = line.partition("=")[0]
            if name in places:
                line = f"{name}={shlex.quote(str(places.pop(name)))}"
            if not line.startswith("papaia-ctl "):
                lines.append(line.removeprefix("sudo "))
        if places:
            raise AssertionError(f"the README's commands do not use {sorted(places)}")
        cls.as_root("\n".join(lines) + "\n")

    @classmethod
    def owners(cls, folder: Path) -> set[str]:
        """Path, owner and rights of every file below a folder."""
        return set(cls.as_root(f"cd {shlex.quote(str(folder))} && "
                               "find . -type f -printf '%P %U:%G %m\\n'").splitlines())

    @classmethod
    def compose(cls, *args: str, check: bool = True, stdin: str | None = None,
                ) -> subprocess.CompletedProcess:
        result = subprocess.run(
            ["docker", "compose", "-p", PROJECT, "--project-directory", str(cls.folder),
             "-f", str(cls.folder / "docker-compose.yml"), "-f", str(cls.override), *args],
            env=cls.env, capture_output=True, text=True, timeout=900, check=False, input=stdin,
        )
        if check and result.returncode != 0:
            raise AssertionError(f"docker compose {args[0]} failed: {result.stderr[-2000:]}")
        return result

    @classmethod
    def start(cls) -> None:
        cls.compose("up", "-d", "paperless", "paperless-gate", "paperless-mcp", "paperless-bridge",
                    "standin", "probe-proxy", "probe-mcp")
        deadline = time.monotonic() + START_TIMEOUT
        last = None
        while time.monotonic() < deadline:
            last = cls.call([{"path": "/api/", "headers": basic(ADMIN, cls.passwords[ADMIN])}])[0]
            if last["status"] == 200:
                break
            time.sleep(5)
        else:
            logs = cls.compose("logs", "--tail", "40", "paperless", check=False)
            raise AssertionError(f"Paperless did not come up: {last['status']}\n"
                                 f"{logs.stdout[-3000:]}")
        # The web server answers once the migrations ran; this confirms none is left.
        cls.compose("exec", "-T", "--user", "paperless", "paperless",
                    "python3", "manage.py", "migrate", "--check")

    @classmethod
    def in_paperless(cls, *args: str) -> str:
        return cls.compose("exec", "-T", "--user", "paperless", "paperless", "python3",
                           *args).stdout

    @classmethod
    def index_schema(cls) -> int:
        return int(cls.in_paperless("-c", "import json; print(json.load(open("
                                    "'/usr/src/paperless/data/index/.index_settings.json'"
                                    "))['schema_version'])"))

    @classmethod
    def init_seconds(cls) -> float | None:
        """From the start of the image's index step to the end of its preparation."""
        logs = cls.compose("logs", "--no-log-prefix", "--timestamps", "paperless").stdout
        begin = end = None
        for line in logs.splitlines():
            if "[init-index]" in line and begin is None:
                begin = line.split(" ", 1)[0]
            elif "[init-complete]" in line and begin is not None:
                end = line.split(" ", 1)[0]
                break
        if not begin or not end:
            return None
        # Docker writes nanoseconds, datetime reads microseconds.
        first, last = (datetime.fromisoformat(re.sub(r"(\.\d{6})\d*", r"\1", t))
                       for t in (begin, end))
        return round((last - first).total_seconds(), 1)

    @classmethod
    def add_bulk(cls) -> None:
        made = cls.in_paperless("manage.py", "shell", "-c",
                                f"ADMIN, BULK = {ADMIN!r}, {BULK}\n{BULK_DOCUMENTS}")
        if int(made.split()[-1]) != BULK:
            raise AssertionError(f"bulk documents: {made.split()[-1]} of {BULK}")
        begun = time.monotonic()
        cls.in_paperless("manage.py", "document_index", "reindex", "--no-progress-bar")
        cls.index["reindex_before_seconds"] = round(time.monotonic() - begun, 1)

    @classmethod
    def running_image(cls) -> str:
        cid = cls.compose("ps", "-q", "paperless").stdout.strip()
        image = subprocess.run(["docker", "inspect", cid, "--format", "{{.Image}}"],
                               capture_output=True, text=True, check=True).stdout.strip()
        digests = subprocess.run(["docker", "image", "inspect", image, "--format",
                                  "{{json .RepoDigests}}"],
                                 capture_output=True, text=True, check=True).stdout
        found = [d.split("@", 1)[1] for d in json.loads(digests)
                 if d.startswith("ghcr.io/paperless-ngx/paperless-ngx@")]
        return found[0] if found else image

    # --- API ------------------------------------------------------------------------------

    @classmethod
    def call(cls, jobs: list[dict], service: str = "probe-proxy") -> list[dict]:
        result = cls.compose("exec", "-T", service, "python", "-c", CLIENT,
                             stdin=json.dumps(jobs))
        return json.loads(result.stdout.strip().splitlines()[-1])

    @classmethod
    def api(cls, method: str, path: str, *, user: str = ADMIN, body: dict | None = None,
            expect: tuple[int, ...] = (200, 201)) -> object:
        job = {"method": method, "path": path, "json": body,
               "headers": {"Authorization": f"Token {cls.tokens[user]}"}}
        got = cls.call([job])[0]
        if got["status"] not in expect:
            # The path holds ids only; the body is not repeated, it may hold content.
            raise ApiError(f"{method} {path.split('?')[0]} as {user}: {got['status']}")
        return got["json"]

    @classmethod
    def results(cls, path: str, user: str = ADMIN) -> list[dict]:
        sep = "&" if "?" in path else "?"
        page = cls.api("GET", f"{path}{sep}page_size=100000", user=user)
        if page["next"]:
            raise ApiError(f"{path.split('?')[0]}: more results than one page")
        return page["results"]

    @classmethod
    def server_version(cls) -> str | None:
        got = cls.call([{"path": "/api/documents/?page_size=1",
                         "headers": basic(ADMIN, cls.passwords[ADMIN])}])[0]
        return got["version"]

    @classmethod
    def login(cls, user: str) -> str:
        got = cls.call([{"method": "POST", "path": "/api/token/",
                         "json": {"username": user, "password": cls.passwords[user]}}])[0]
        if got["status"] != 200:
            raise ApiError(f"token for {user}: {got['status']}")
        return got["json"]["token"]

    @classmethod
    def consume(cls, filename: str, data: bytes, title: str) -> int:
        body, content_type = pu.multipart({"title": title}, filename, data)
        got = cls.call([{"method": "POST", "path": "/api/documents/post_document/",
                         "body": base64.b64encode(body).decode(), "content_type": content_type,
                         "headers": {"Authorization": f"Token {cls.tokens[ADMIN]}"}}])[0]
        if got["status"] != 200 or not isinstance(got["json"], str):
            raise ApiError(f"upload {filename}: {got['status']}")
        return cls.wait_task(got["json"], filename)

    @classmethod
    def wait_task(cls, task: str, filename: str) -> int:
        deadline = time.monotonic() + TASK_TIMEOUT
        while time.monotonic() < deadline:
            tasks = cls.api("GET", f"/api/tasks/?task_id={task}")
            # A list up to Paperless-ngx 2.x, a page from 3.x on.
            tasks = tasks["results"] if isinstance(tasks, dict) else tasks
            status = str(tasks[0]["status"]).lower() if tasks else ""
            if status == "success":
                ids = tasks[0].get("related_document_ids") or [tasks[0].get("related_document")]
                return int(ids[0])
            if status in ("failure", "revoked"):
                raise ApiError(f"consumption of {filename} failed")
            time.sleep(3)
        raise ApiError(f"consumption of {filename} did not finish")

    @classmethod
    def search(cls, word: str, user: str = ADMIN) -> list[int]:
        return sorted(d["id"] for d in cls.results(f"/api/documents/?query={word}&fields=id",
                                                   user))

    @classmethod
    def sign_in(cls, groups: list[str]) -> dict:
        claims = {"sub": f"sub-{PERSON}", "preferred_username": PERSON, "name": "Upgrade Person",
                  "email": f"{PERSON}@example.test", "email_verified": True, "groups": groups}
        result = cls.compose("exec", "-T", "probe-proxy", "python", "-c", SIGN_IN,
                             stdin=json.dumps(claims))
        return json.loads(result.stdout.strip().splitlines()[-1])

    @classmethod
    def mcp(cls, calls: list[tuple[str, dict]], username: str = PERSON,
            audience: str = "mcp-paperless", roles: tuple[str, ...] = ("paperless-user",),
            ) -> list[dict] | dict:
        job = {"claims": {"sub": f"sub-{username}", "preferred_username": username,
                          "aud": audience, "azp": "upgrade-test", "roles": roles},
               "calls": calls}
        result = cls.compose("exec", "-T", "probe-mcp", "python", "-c", MCP, stdin=json.dumps(job))
        return json.loads(result.stdout.strip().splitlines()[-1])

    @classmethod
    def mcp_reads(cls) -> dict[str, object]:
        """The answers of the MCP server's reading operations to the person."""
        own, foreign = cls.ids["person_document"], cls.ids["foreign_document"]
        calls = [
            ("search_documents", {"query": WORDS["s1"], "ordering": "created"}),
            ("get_document", {"id": own}), ("get_document_metadata", {"id": own}),
            ("get_document_content", {"id": own}), ("download_document", {"id": own}),
            ("get_notes", {"id": own}), ("list_tags", {}), ("list_correspondents", {}),
            ("list_document_types", {}), ("list_custom_fields", {}), ("describe_access", {}),
            ("check_access", {"resources": [own, foreign], "right": "read"}),
            ("check_access", {"resources": [own, foreign], "right": "delete"}),
            ("get_document_content", {"id": foreign}),
        ]
        answers = cls.mcp(calls)
        if isinstance(answers, dict):
            raise ApiError(f"MCP server: {answers['status']}")
        for answer in answers:
            # The time of the answer, and the language Paperless guesses anew on every call.
            for key in ("as_of", "lang"):
                (answer["result"] or {}).pop(key, None)
        return {f"{n:02d} {name}": answer for n, ((name, _), answer) in
                enumerate(zip(calls, answers, strict=True), start=1)}

    # --- phase 1 --------------------------------------------------------------------------

    @classmethod
    def seed(cls) -> None:
        cls.tokens = {ADMIN: cls.login(ADMIN)}
        # A PDF with a text layer gets an archive file only on request; the setting is
        # stored in the database, so it is carried through the upgrade as well.
        config = cls.api("GET", "/api/config/")
        cls.api("PATCH", f"/api/config/{config[0]['id']}/",
                body={"archive_file_generation": "always"})
        view = ["view_document", "view_tag", "view_note", "view_uisettings"]
        group = cls.api("POST", "/api/groups/", body={"name": "upgrade-group",
                                                      "permissions": view})
        ids = {"group": group["id"]}
        ids["editors"] = cls.api("POST", "/api/groups/", body={
            "name": "upgrade-editors",
            "permissions": [f"{action}_{kind}" for action in ("view", "add", "change", "delete")
                            for kind in ("document", "tag", "correspondent", "documenttype",
                                         "customfield", "note")]})["id"]
        # The first sign-in creates the account, with the groups of the token.
        cls.signed_in["before"] = cls.sign_in(GROUPS)
        if cls.signed_in["before"]["status"] != 200:
            raise ApiError(f"sign-in: {cls.signed_in['before']['steps']}, then "
                           f"{cls.signed_in['before']['status']}")
        ids[PERSON] = cls.signed_in["before"]["user"]["id"]
        cls.compose("run", "--rm", "-T", "paperless-bridge-actions", "events-setup")
        for user, groups, perms in ((USER_A, [group["id"]], []), (USER_B, [], view)):
            got = cls.api("POST", "/api/users/", body={
                "username": user, "password": cls.passwords[user], "is_active": True,
                "groups": groups, "user_permissions": perms})
            ids[user] = got["id"]
            cls.tokens[user] = cls.login(user)
        ids[ADMIN] = next(u["id"] for u in cls.results("/api/users/")
                          if u["username"] == ADMIN)
        parent = None
        for level in ("root", "middle", "leaf"):
            got = cls.api("POST", "/api/tags/", body={"name": f"upgrade-{level}",
                                                      "parent": parent})
            ids[level] = parent = got["id"]
        ids["flat"] = cls.api("POST", "/api/tags/", body={"name": "upgrade-flat"})["id"]
        ids["correspondent"] = cls.api("POST", "/api/correspondents/",
                                       body={"name": "upgrade-correspondent"})["id"]
        ids["document_type"] = cls.api("POST", "/api/document_types/",
                                       body={"name": "upgrade-type"})["id"]
        # Written in place: the containers mount this file.
        cls.retention.write_text(f"document_types:\n  {ids['document_type']}: 10\n",
                                 encoding="utf-8")
        ids["field"] = cls.api("POST", "/api/custom_fields/",
                               body={"name": "upgrade-field", "data_type": "string"})["id"]
        ids["storage_path"] = cls.api("POST", "/api/storage_paths/", body={
            "name": "upgrade-path", "path": "upgrade/{{ title }}"})["id"]
        cls.api("POST", "/api/saved_views/", body={
            "name": "upgrade-view", "show_on_dashboard": False, "show_in_sidebar": False,
            "sort_field": "created", "sort_reverse": True,
            "filter_rules": [{"rule_type": 6, "value": str(ids["leaf"])}]})
        a, b, g, person = ids[USER_A], ids[USER_B], ids["group"], ids[PERSON]
        # (kind, words, owner, view users, view groups, change users, tags)
        plan = [
            ("pdf", ["s1", "s3"], a, [], [], [], ["leaf"]),
            ("pdf", ["s2"], b, [], [g], [], ["middle", "flat"]),
            ("pdf", ["s2"], ids[ADMIN], [b], [], [], ["root"]),
            ("txt", ["s1"], a, [b], [], [b], ["leaf", "flat"]),
            ("txt", ["s2"], None, [], [], [], []),
            ("txt", ["s3"], b, [], [], [], ["middle"]),
            ("pdf", ["s1"], person, [], [], [], ["flat"]),
        ]
        docs = []
        searches: dict[str, list[int]] = {key: [] for key in WORDS}
        for number, (kind, words, owner, view_users, view_groups, change_users, tags) in \
                enumerate(plan, start=1):
            lines = [f"Upgrade smoke document {number} {secrets.token_hex(8)}",
                     *(f"Keyword {WORDS[key]} line {number}" for key in words)]
            data = (pu.text_pdf(lines) if kind == "pdf"
                    else ("\n".join(lines) + "\n").encode("ascii"))
            doc = cls.consume(f"upgrade-{number}.{kind}", data, f"upgrade document {number}")
            cls.api("PATCH", f"/api/documents/{doc}/", body={
                "owner": owner, "tags": [ids[t] for t in tags],
                "correspondent": ids["correspondent"] if number % 2 else None,
                "document_type": ids["document_type"] if number < 4 else None,
                "storage_path": ids["storage_path"] if number == 1 else None,
                "custom_fields": [{"field": ids["field"], "value": f"value {number}"}],
                "set_permissions": {"view": {"users": view_users, "groups": view_groups},
                                    "change": {"users": change_users, "groups": []}},
            })
            cls.api("POST", f"/api/documents/{doc}/notes/", body={"note": f"note {number}"})
            docs.append((doc, owner, view_users, view_groups))
            for key in words:
                searches[key].append(doc)
        # The person's own document, and one that only another user sees.
        ids["person_document"], ids["foreign_document"] = docs[6][0], docs[5][0]
        cls.ids = ids
        everyone = sorted(d[0] for d in docs)
        cls.expected_visible = {
            ADMIN: everyone,
            USER_A: sorted(d for d, owner, vu, vg in docs
                           if owner in (a, None) or a in vu or g in vg),
            USER_B: sorted(d for d, owner, vu, vg in docs if owner in (b, None) or b in vu),
        }
        cls.expected_searches = {key: sorted(v) for key, v in searches.items()}
        # Indexing runs after the consumption task; wait until each search finds its set.
        deadline = time.monotonic() + TASK_TIMEOUT
        while time.monotonic() < deadline:
            if all(cls.search(WORDS[k]) == v for k, v in cls.expected_searches.items()):
                break
            time.sleep(3)

    # --- snapshot -------------------------------------------------------------------------

    @classmethod
    def snapshot(cls, version: str | None) -> dict:
        documents = []
        for doc in cls.results(f"/api/documents/?full_perms=true&ordering=id&{SEEDED}"):
            downloads = [{"path": f"/api/documents/{doc['id']}/download/?original=true",
                          "hash": True, "headers": {"Authorization": f"Token {cls.tokens[ADMIN]}"}}]
            if doc.get("archived_file_name"):
                downloads.append({"path": f"/api/documents/{doc['id']}/download/",
                                  "hash": True,
                                  "headers": {"Authorization": f"Token {cls.tokens[ADMIN]}"}})
            # A file that cannot be read is recorded without a checksum (null), so the
            # comparison names the document instead of the run ending here.
            files = cls.call(downloads)
            notes = cls.api("GET", f"/api/documents/{doc['id']}/notes/")
            perms = doc["permissions"]
            documents.append({
                "id": doc["id"], "title": doc["title"], "original": files[0]["sha256"],
                "archive": files[1]["sha256"] if len(files) > 1 else None,
                "tags": doc["tags"], "owner": doc["owner"],
                "correspondent": doc["correspondent"], "document_type": doc["document_type"],
                "storage_path": doc["storage_path"],
                "custom_fields": [[f["field"], f["value"]] for f in doc["custom_fields"]],
                "notes": [n["note"] for n in (notes["results"] if isinstance(notes, dict)
                                              else notes)],
                "view_users": perms["view"]["users"], "view_groups": perms["view"]["groups"],
                "change_users": perms["change"]["users"],
                "change_groups": perms["change"]["groups"],
            })
        tags = [{"id": t["id"], "name": t["name"], "parent": t.get("parent")}
                for t in cls.results("/api/tags/")]
        objects = {kind: [{"id": o["id"], "name": o["name"]}
                          for o in cls.results(f"/api/{kind}/")]
                   for kind in ("correspondents", "document_types", "custom_fields",
                                "storage_paths", "saved_views")}
        users = [{"id": u["id"], "username": u["username"], "groups": u["groups"],
                  "is_superuser": u["is_superuser"], "permissions": u["user_permissions"]}
                 for u in cls.results("/api/users/")
                 if u["username"] in (ADMIN, USER_A, USER_B, PERSON)]
        groups = [{"id": g["id"], "name": g["name"], "permissions": g["permissions"]}
                  for g in cls.results("/api/groups/")]
        searches = {key: cls.search(word) for key, word in WORDS.items()}
        visible = {user: sorted(d["id"] for d in cls.results(
                       f"/api/documents/?fields=id&{SEEDED}", user))
                   for user in (ADMIN, USER_A, USER_B)}
        return pu.parse_snapshot({
            "format": pu.SNAPSHOT_FORMAT, "version": version or "0.0.0",
            "documents": documents, "tags": tags, "objects": objects, "users": users,
            "groups": groups, "searches": searches, "visible": visible,
        })

    # --- protocol -------------------------------------------------------------------------

    @classmethod
    def write_protocol(cls) -> None:
        if not PROTOCOL:
            return
        commit = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                                capture_output=True, text=True, check=False).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(REPO_ROOT), "status", "--porcelain",
                                "--untracked-files=no"],
                               capture_output=True, text=True, check=False).stdout.strip()
        before = getattr(cls, "before", None)
        after = getattr(cls, "after", None)
        protocol = {
            "format": "papaia.paperless-upgrade-protocol/1",
            "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": commit, "worktree_clean": not dirty,
            "project": PROJECT, "subnet": SUBNET,
            "from": {"version": cls.versions.get("before"), "image": FROM_IMAGE,
                     "running_digest": cls.images.get("before")},
            "to": {"version": cls.versions.get("after"), "running_digest":
                   cls.images.get("after")},
            "migrations_applied": cls.migrations,
            "search_index": cls.index,
            "counts_before": pu.counts(before) if before else None,
            "counts_after": pu.counts(after) if after else None,
            "visible_counts_before": {u: len(v) for u, v in before["visible"].items()}
            if before else None,
            "checks": dict(sorted(cls.checks.items())),
        }
        Path(PROTOCOL).write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")

    def record(self, name: str, findings: list[str]) -> None:
        type(self).checks[name] = "pass" if not findings else f"fail ({len(findings)})"
        self.assertEqual(findings, [])

    # --- phase 1 sanity: the data the comparison rests on ------------------------------

    def test_a_phase_one_data_has_teeth(self) -> None:
        findings = []
        if self.before["visible"] != self.expected_visible:
            findings.append("visible documents before the upgrade differ from the plan")
        if self.before["searches"] != self.expected_searches:
            findings.append("searches before the upgrade differ from the plan")
        if any(d["original"] is None for d in self.before["documents"]):
            findings.append("an original file could not be read before the upgrade")
        counts = pu.counts(self.before)
        if counts["documents"] < 5 or counts["archive_files"] < 3 or counts["tag_children"] < 2:
            findings.append(f"too little data: {counts}")
        self.record("phase_one_data_as_planned", findings)

    # --- phase 2 ------------------------------------------------------------------------

    def test_b_versions_and_images(self) -> None:
        findings = []
        if self.versions.get("before") != FROM_VERSION:
            findings.append(f"version before: {self.versions.get('before')}")
        if self.versions.get("after") != TO_VERSION:
            findings.append(f"version after: {self.versions.get('after')}")
        if self.images.get("before") != FROM_IMAGE.split("@", 1)[1]:
            findings.append(f"image before is not the {FROM_VERSION} digest")
        compose = (ADDON / "docker-compose.yml").read_text(encoding="utf-8")
        if f"@{self.images.get('after')}" not in compose:
            findings.append("image after is not the add-on default")
        self.record("versions_and_digests", findings)

    def test_c_migrations_were_applied(self) -> None:
        self.record("migrations_applied",
                    [] if self.migrations else ["no migration was applied at the upgrade"])

    def test_c_search_index_was_rebuilt_by_the_start_alone(self) -> None:
        findings = []
        if self.index["schema_before"] == self.index["schema_after"]:
            findings.append("the index schema did not change; this test shows nothing")
        if self.first_searches != self.expected_searches:
            findings.append("the first searches after the start miss documents")
        again = self.in_paperless("manage.py", "document_index", "reindex", "--if-needed",
                                  "--no-progress-bar")
        if "up to date" not in again:
            findings.append("the index still asks for a rebuild")
        self.record("search_index_rebuilt_by_the_start", findings)

    # --- phase 3 ------------------------------------------------------------------------

    def findings(self, prefixes: tuple[str, ...]) -> list[str]:
        return [f for f in pu.compare(self.before, self.after) if f.startswith(prefixes)]

    def test_d_documents_and_files_are_unchanged(self) -> None:
        self.record("documents_files_owners_permissions_notes",
                    self.findings(("document ",)))

    def test_e_tag_tree_is_unchanged(self) -> None:
        self.record("tag_tree", self.findings(("tag ",)))

    def test_f_searches_return_the_same_documents(self) -> None:
        self.record("searches", self.findings(("search ",)))

    def test_g_users_groups_and_visibility_are_unchanged(self) -> None:
        self.record("users_groups_visibility", self.findings(("user ", "group ")))

    def test_h_other_objects_are_unchanged(self) -> None:
        self.record("correspondent_type_field_path_view", self.findings(
            ("correspondent ", "document_type ", "custom_field ", "storage_path ",
             "saved_view ")))

    def test_i_gate_admits_the_listed_person_and_refuses_a_stranger(self) -> None:
        mcp = "probe-mcp"
        got = self.call([
            {"path": "/api/documents/?page_size=100&fields=id",
             "headers": {"X-Papaia-Remote-User": USER_A}},
            {"path": "/api/documents/", "headers": {"X-Papaia-Remote-User": STRANGER}},
            {"path": "/api/documents/", "headers": {"X-Papaia-Remote-User": USER_A},
             "gate": False},
        ], service=mcp)
        findings = []
        listed = sorted(d["id"] for d in (got[0]["json"] or {}).get("results", []))
        if got[0]["status"] != 200:
            findings.append(f"user {USER_A}: through the gate {got[0]['status']}")
        elif listed != self.after["visible"][USER_A]:
            findings.append(f"user {USER_A}: documents through the gate differ")
        error = (got[1]["json"] or {}).get("error") if isinstance(got[1]["json"], dict) else None
        if got[1]["status"] != 403 or error != "paperless_unknown_user":
            findings.append(f"stranger: {got[1]['status']} {error}")
        if got[2]["status"] != 403:
            findings.append(f"no secret: {got[2]['status']}")
        self.record("gate_listed_and_stranger", findings)

    def test_j_person_signs_in_to_the_same_account_with_her_groups(self) -> None:
        before, findings = self.signed_in["before"], []
        for claim, groups in ((GROUPS, {"group", "editors"}), (GROUPS[:1], {"group"}),
                              (GROUPS, {"group", "editors"})):
            got = self.sign_in(claim)
            if got["status"] != 200:
                findings.append(f"sign-in with {len(claim)} groups: {got['steps']}")
                continue
            if got["user"]["id"] != before["user"]["id"]:
                findings.append("the sign-in gives another account")
            if set(got["user"]["groups"]) != {self.ids[g] for g in groups}:
                findings.append(f"groups after a sign-in with {len(claim)}: not those of the token")
            if claim == GROUPS and got["permissions"] != before["permissions"]:
                findings.append("permissions differ from those before the upgrade")
        self.record("sign_in_account_groups_permissions", findings)

    def test_k_mcp_server_reads_the_same(self) -> None:
        findings = []
        for name, answer in self.mcp_before.items():
            old, new = (a["result"] or {} for a in (answer, self.mcp_after[name]))
            keys = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
            if keys or answer["error"] != self.mcp_after[name]["error"]:
                findings.append(f"{name}: the answer differs in {keys}")
        own, foreign = self.ids["person_document"], self.ids["foreign_document"]
        refused = [name for name, answer in self.mcp_after.items() if answer["error"]]
        if refused != ["14 get_document_content"]:
            findings.append(f"refused after the upgrade: {refused}")
        access = json.dumps(self.mcp_after["12 check_access"]["result"])
        if str(own) not in access or str(foreign) not in access:
            findings.append("check_access does not answer for both documents")
        self.record("mcp_server_reads", findings)

    def test_l_mcp_server_writes_and_keeps_the_limits(self) -> None:
        own, foreign = self.ids["person_document"], self.ids["foreign_document"]
        suffix, findings = secrets.token_hex(3), []
        made = self.mcp([("create_tag", {"name": f"mcp-{suffix}"}),
                         ("create_correspondent", {"name": f"mcp-{suffix}"}),
                         ("upload_document", {
                             "filename": "mcp.txt", "title": "upgrade mcp",
                             "file_base64": base64.b64encode(
                                 f"Through the MCP server {suffix}".encode()).decode()})])
        if any(answer["error"] for answer in made):
            self.record("mcp_server_writes", [f"create: {[a['error'] for a in made]}"])
        tag = made[0]["result"]["id"]
        doc = self.wait_task(made[2]["result"]["task_id"], "mcp.txt")
        calls = [
            ("update_document", {"id": own, "title": "upgrade document 7 changed"}),
            ("get_document", {"id": own}),
            ("add_note", {"id": own, "note": "from the MCP server"}), ("get_notes", {"id": own}),
            ("delete_document", {"id": doc}), ("get_document", {"id": doc}),
            ("update_document", {"id": foreign, "title": "not hers"}),
        ]
        got = self.mcp(calls)
        errors = [n for n, answer in enumerate(got) if answer["error"]]
        if errors != [5, 6]:
            findings.append(f"refused calls: {[(calls[n][0], got[n]['error']) for n in errors]}")
        else:
            if got[1]["result"]["title"] != "upgrade document 7 changed":
                findings.append("the title was not changed")
            # Paperless-ngx 3.6 answers the write with the notes from before.
            for call in (2, 3):
                if "from the MCP server" not in json.dumps(got[call]["result"]):
                    findings.append(f"{calls[call][0]}: the note is missing")
        # Paperless changes tags in a task: wait for each change.
        for operation, carried in (("add_tags", True), ("remove_tags", False)):
            answer = self.mcp([(operation, {"id": own, "tags": [tag]})])[0]
            deadline = time.monotonic() + 60
            while not answer["error"] and time.monotonic() < deadline:
                tags = self.mcp([("get_document", {"id": own})])[0]["result"]["tags"]
                if (tag in tags) == carried:
                    break
                time.sleep(2)
            else:
                findings.append(f"{operation}: no change ({answer['error']})")
        stranger = self.mcp([("get_document", {"id": own})], username=STRANGER)
        if isinstance(stranger, list) and not stranger[0]["error"]:
            findings.append("a person who is not on the gate's list reads a document")
        # The person is on the gate's list, so only the MCP server can refuse here.
        refused, access = self.mcp([("get_document", {"id": own}), ("describe_access", {})],
                                   roles=("default-roles-papaia",))
        if not str(refused["error"]).startswith("role_missing") or access["error"]:
            findings.append("a token without a module role is not refused as expected")
        audience = self.mcp([("get_document", {"id": own})], audience="paperless")
        if audience != {"status": 401}:
            findings.append("a token for another audience is taken")
        self.record("mcp_server_writes", findings)

    def retention_date(self, document: int, field: int) -> str | None:
        fields = self.api("GET", f"/api/documents/{document}/")["custom_fields"]
        return next((f["value"] for f in fields if f["field"] == field), None)

    def test_m_event_retention_date_and_bridge_jobs(self) -> None:
        """Filing a document of a type in the retention table: one signed event, and the
        date from the post-consume script; then the jobs, which fill the older documents."""
        findings: list[str] = []
        body, content_type = pu.multipart(
            {"title": "upgrade filed", "document_type": str(self.ids["document_type"])},
            "upgrade-filed.txt", f"Filed after the upgrade {secrets.token_hex(8)}\n".encode())
        got = self.call([{"method": "POST", "path": "/api/documents/post_document/",
                          "body": base64.b64encode(body).decode(), "content_type": content_type,
                          "headers": {"Authorization": f"Token {self.tokens[ADMIN]}"}}])[0]
        doc = self.wait_task(got["json"], "upgrade-filed.txt")
        field = next(f["id"] for f in self.results("/api/custom_fields/")
                     if f["name"] == RETENTION_FIELD)
        if not str(self.retention_date(doc, field)).endswith("-12-31"):
            findings.append(f"document {doc}: no retention date at filing")
        deadline = time.monotonic() + 60
        events: list[dict] = []
        while time.monotonic() < deadline and not events:
            time.sleep(2)
            seen = self.compose("exec", "-T", "probe-proxy", "python", "-c",
                                "import urllib.request; print(urllib.request.urlopen("
                                "'http://standin:8080/events').read().decode())").stdout
            events = [e for e in json.loads(seen) if e["event"]["data"] == {"document_id": doc}]
        if [e["valid"] for e in events] != [True]:
            findings.append(f"document {doc}: events {[e['valid'] for e in events]}")
        # `up` waits until Paperless is healthy, as the core's start of the add-on does.
        self.compose("up", "-d", "paperless-bridge-jobs")
        older = self.before["documents"][0]["id"]
        deadline = time.monotonic() + 180
        while True:
            state = self.compose("exec", "-T", "paperless-bridge-jobs", "python3", "-m",
                                 "papaia_bridge.state", check=False)
            if state.returncode == 0 and self.retention_date(older, field):
                break
            if time.monotonic() > deadline:
                findings.append(f"bridge jobs: {state.stdout.strip()[-300:]}")
                break
            time.sleep(5)
        groups = {g["name"]: g["permissions"] for g in self.results("/api/groups/")}
        if groups.get("upgrade-bootstrap") != []:
            findings.append("the bridge jobs did not create the group without permissions")
        self.record("event_retention_jobs", findings)

    def test_z_new_document_after_upgrade_is_found(self) -> None:
        word = "glimmerfold" + secrets.token_hex(3)
        findings = []
        try:
            doc = self.consume("upgrade-new.pdf",
                               pu.text_pdf([f"After the upgrade {word}"]), "upgrade new")
            deadline = time.monotonic() + TASK_TIMEOUT
            found: list[int] = []
            while time.monotonic() < deadline:
                found = self.search(word)
                if found:
                    break
                time.sleep(3)
            if found != [doc]:
                findings.append(f"document {doc}: search after the upgrade gives {found}")
        except ApiError as error:
            findings.append(str(error))
        self.record("new_document_consumed_and_found", findings)

    def statuses(self, what: str) -> dict[int, int]:
        """The answer to one kind of file request for every planned document."""
        ids = [d["id"] for d in self.before["documents"]]
        got = self.call([{"path": f"/api/documents/{n}/{what}/", "hash": True,
                          "headers": {"Authorization": f"Token {self.tokens[ADMIN]}"}}
                         for n in ids])
        return dict(zip(ids, (answer["status"] for answer in got), strict=True))

    def test_zz_documents_left_in_an_older_folder_come_back(self) -> None:
        """An upgrade without the move: every older file is missing. The README's commands
        bring them back, beside a document filed in between."""
        cls, findings = type(self), []
        files = {d["id"]: (d["original"], d["archive"]) for d in self.before["documents"]}
        # An installation with the defaults, then the folder of another version.
        self.compose("down")
        older = cls.version_folder("3-older")
        store = shlex.quote(str(self.tmp / "store"))
        self.as_root(f"mkdir {shlex.quote(str(older))}/data\n"
                     f"mv {store}/media {store}/export {store}/consume "
                     f"{shlex.quote(str(older))}/data/\n")
        cls.store_in(None)
        cls.folder = cls.version_folder("4-newer")
        self.start()
        for what in ("download", "preview", "thumb"):
            if set(self.statuses(what).values()) != {404}:
                findings.append(f"{what} without the move: {self.statuses(what)}")
        if sorted(d["id"] for d in self.results(f"/api/documents/?fields=id&{SEEDED}")) \
                != sorted(files):
            findings.append("the older documents are not listed without the move")
        text = f"Filed in between {secrets.token_hex(8)}\n".encode()
        between = self.consume("upgrade-between.txt", text, "filed in between")
        # The way back.
        self.compose("down")
        self.follow_readme(MOVE_OUT[:1] + BRING_BACK, CURRENT=self.folder,
                           STORE=self.tmp / "store-2", OLDER=older)
        cls.store_in(self.tmp / "store-2")
        self.start()
        got = {d["id"]: (d["original"], d["archive"])
               for d in self.snapshot(self.server_version())["documents"]}
        if got != files:
            findings.append(f"files after the way back: {[n for n in files if got.get(n) != files[n]]}")
        for what in ("preview", "thumb"):
            if set(self.statuses(what).values()) != {200}:
                findings.append(f"{what} after the way back: {self.statuses(what)}")
        kept = self.call([{"path": f"/api/documents/{between}/download/?original=true",
                           "hash": True,
                           "headers": {"Authorization": f"Token {self.tokens[ADMIN]}"}}])[0]
        if kept["sha256"] != hashlib.sha256(text).hexdigest():
            findings.append("the document filed in between is not there")
        moved = self.owners(older / "data" / "media") - self.owners(self.tmp / "store-2" / "media")
        if any(not line.startswith("media.lock ") for line in moved):
            findings.append(f"{len(moved)} files lost their owner or rights")
        check = self.compose("run", "--rm", "-T", "paperless-bridge-actions", "sanity-check",
                             check=False).stdout
        # The documents of PAPERLESS_UPGRADE_LIVE_BULK have no files.
        if not BULK and json.loads(check.strip().splitlines()[-1])["has_error"]:
            findings.append("the sanity check finds errors")
        self.record("documents_left_behind_come_back", findings)


if __name__ == "__main__":
    unittest.main()
