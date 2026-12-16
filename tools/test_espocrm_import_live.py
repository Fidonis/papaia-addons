"""Live test: take over an EspoCRM 9.3.6 and a 10.0.11 instance into the espocrm add-on.

Runs only when both variables are set (and Docker is available):

    ESPOCRM_LIVE_PROJECT  a project name of its own, for example `espo-import-test`
    ESPOCRM_LIVE_IMAGE    the add-on's EspoCRM image (espocrm/image), for example a local
                          build `papaia-espocrm:10.0.13-dev`

    ESPOCRM_LIVE_PROJECT=espo-import-test ESPOCRM_LIVE_IMAGE=papaia-espocrm:10.0.13-dev \\
      python3 -m unittest discover -s tools -p test_espocrm_import_live.py

Once per source version: phase 1 installs that upstream EspoCRM (pinned by digest) and
writes a small synthetic dataset: an account, a custom entity with a record, an own role, an API user with it, a
second administrator and an attachment file. It exports what the README's export step
names: a dump, data/, custom/ and client/custom/. Phase 2 runs
espocrm/operator/import_instance.py with --dry-run (the add-on's volumes must not appear),
then for real, then once more (it must refuse). Phase 3 starts the add-on's image on the
imported volumes and runs provisioning: the data, the API user, the administrators, the
file and the three keys must be there, EspoCRM at 10.0.13. All containers, networks and
volumes of the test are removed at the end, also when a phase fails.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from espocrm_live import ADDON, Stack, docker

sys.path.insert(0, str(ADDON / "operator"))

import import_instance

PROJECT = os.environ.get("ESPOCRM_LIVE_PROJECT", "")
IMAGE = os.environ.get("ESPOCRM_LIVE_IMAGE", "")
OLD_IMAGES = {
    "9.3.6": "docker.io/espocrm/espocrm:9.3.6-apache"
             "@sha256:c579e193157ebc0b966604fe8a66d85742ca3f67a84f6416710f9d1206c2552a",
    "10.0.11": "docker.io/espocrm/espocrm:10.0.11-apache"
               "@sha256:8e1c7e97e0a1a08953a86af89c3808cb95410b6a5eb487d1e3475d2c7289357d",
}

SEED = r"""
$name = $factory->create(Espo\Tools\EntityManager\EntityManager::class)->create('CProbe', 'Base');
$factory->create(Espo\Core\DataManager::class)->rebuild();
$em->createEntity('Account', ['name' => 'Sample Holz GmbH']);
$em->createEntity($name, ['name' => 'probe record']);
$role = $em->createEntity('Role', ['name' => 'API sync', 'data' => (object) [
    'Account' => ['create' => 'no', 'read' => 'all', 'edit' => 'no', 'delete' => 'no', 'stream' => 'no']]]);
$api = $em->createEntity('User', ['userName' => 'api-sync', 'type' => 'api', 'authMethod' => 'ApiKey',
    'apiKey' => 'k' . bin2hex(random_bytes(12)), 'isActive' => true, 'lastName' => 'api-sync']);
$em->getRDBRepository('User')->getRelation($api, 'roles')->relate($role);
$em->createEntity('User', ['userName' => 'old.admin', 'type' => 'admin', 'isActive' => true, 'lastName' => 'Old']);
$att = $em->createEntity('Attachment', ['name' => 'note.txt', 'type' => 'text/plain', 'role' => 'Attachment', 'size' => 5]);
if (!is_dir('data/upload')) { mkdir('data/upload', 0775, true); }
if (file_put_contents('data/upload/' . $att->getId(), 'hello') !== 5) { throw new RuntimeException('upload'); }
echo json_encode(['entity' => $name, 'attachment' => $att->getId()]);
"""

# The container of 10.0 installs ESPOCRM_DEFAULT_CURRENCY without adding it to the currency
# list, and no rebuild works until it is there. The test seeds with a consistent list and
# puts the installer's list back before the export.
CURRENCY = r"""
$writer = $factory->create(Espo\Core\Utils\Config\ConfigWriter::class);
$writer->setMultiple(['currencyList' => ['CODE'], 'baseCurrency' => 'CODE']);
$writer->save();
echo json_encode(true);
"""

STATE = r"""
$u = fn ($n) => $em->getRDBRepository('User')->where(['userName' => $n])->findOne();
echo json_encode([
    'version' => $config->get('version'),
    'accounts' => $em->getRDBRepository('Account')->where(['name' => 'Sample Holz GmbH'])->count(),
    'probes' => $em->getRDBRepository(ENTITY)->count(),
    'api' => [$u('api-sync')?->get('type'), (bool) $u('api-sync')?->get('isActive')],
    'old_admin' => $u('old.admin')?->get('type'),
    'keys' => hash('sha256', json_encode([$config->get('cryptKey'), $config->get('passwordSalt'), $config->get('hashSecretKey')])),
    'db_host' => $config->get('database')['host'] ?? null,
    'strict_decided' => $config->get('papaiaAclStrictModeDecided'),
    'currency' => [$config->get('defaultCurrency'), $config->get('currencyList')],
    'hash_key' => hash('sha256', (string) $config->get('hashSecretKey')),
]);
"""


NO_KEY = hashlib.sha256(b"").hexdigest()


@unittest.skipUnless(PROJECT and IMAGE and shutil.which("docker"), "live test: set ESPOCRM_LIVE_*")
class ImportAnInstance(unittest.TestCase):
    def test_import_from_9_3_6(self) -> None:
        self.take_over("9.3.6")

    def test_import_from_10_0_11(self) -> None:
        self.take_over("10.0.11")

    def take_over(self, version: str) -> None:
        old_image = OLD_IMAGES[version]
        old = Stack(f"{PROJECT}-old", old_image)
        new = Stack(PROJECT, IMAGE)
        for stack in (old, new):
            stack.remove()
            self.addCleanup(stack.remove)
        work = Path(tempfile.mkdtemp(prefix="espocrm-import-"))
        self.addCleanup(shutil.rmtree, work, True)

        # Phase 1: the old instance, its whole tree in the container (no volumes).
        old.start_db()
        docker("run", "-d", "--name", old.crm, "--network", old.network,
               "--network-alias", "espocrm-api", *old.crm_env(), old_image)
        old.wait(old.crm_ready, f"EspoCRM {version}")
        installer_list = version.startswith("10.")
        if installer_list:
            old.php(CURRENCY.replace("CODE", "EUR"))
        seeded = old.php(SEED)
        state_php = STATE.replace("ENTITY", repr(seeded["entity"]))
        before = old.php(state_php)
        self.assertEqual(before["version"], version)
        keys = before["keys"]
        if installer_list:
            old.php(CURRENCY.replace("CODE", "USD"))
        source = work / "source"
        source.mkdir()
        with (source / "espocrm.sql").open("wb") as dump:
            subprocess.run(
                ["docker", "exec", "-e", f"MYSQL_PWD={old.db_password}", old.db, "mariadb-dump",
                 "--single-transaction", "-u", old.db_user, old.db_name],
                stdout=dump, check=True)
        for part, target in (("data", "data"), ("custom", "custom"), ("client/custom", "client-custom")):
            docker("cp", f"{old.crm}:/var/www/html/{part}", str(source / target))
        docker("rm", "-f", "-v", old.crm)

        env = work / "addon.env"
        env.write_text(
            f"ESPOCRM_DB_NAME=espocrm\nESPOCRM_DB_USER=espocrm\nESPOCRM_DB_PASSWORD={new.db_password}\n"
            f"ESPOCRM_IMAGE={IMAGE}\n")
        args = ["--source", str(source), "--env-file", str(env), "--project", PROJECT]

        # Phase 2: dry run, real run, refused second run.
        code = import_instance.main([*args, "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(docker("volume", "ls", "-q", "--filter", f"name=^{PROJECT}_").strip(), "")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(import_instance.main(args), 0)
        printed = out.getvalue()
        self.assertNotIn(new.db_password, printed)
        self.assertEqual("no hashSecretKey" in printed, before["hash_key"] == NO_KEY)
        # EspoCRM installs with strict mode off: the checklist warns.
        self.assertIn("WARNING: strict access mode (aclStrictMode) is OFF", printed)
        self.assertEqual(import_instance.main(args), 2)

        # Phase 3: the add-on on the imported volumes.
        new.start_db()
        new.start_crm()
        state = new.php(state_php)
        self.assertEqual(state["version"], "10.0.13")
        self.assertEqual(state["accounts"], 1)
        self.assertEqual(state["probes"], 1)
        self.assertEqual(state["api"], ["api", True])
        self.assertEqual(state["old_admin"], "admin")
        self.assertEqual(state["keys"], keys)
        self.assertEqual(state["db_host"], "espocrm-db")
        self.assertTrue(state["strict_decided"])
        if installer_list:
            self.assertEqual(state["currency"], ["EUR", ["EUR"]])
        # The password went to config-internal.php only.
        self.assertNotIn(new.db_password, docker("exec", new.crm, "cat", "/var/www/html/data/config.php"))
        self.assertIn(new.db_password, docker("exec", new.crm, "cat", "/var/www/html/data/config-internal.php"))
        upload = docker("exec", new.crm, "cat", f"/var/www/html/data/upload/{seeded['attachment']}")
        self.assertEqual(upload, "hello")

        new.provision({"ESPOCRM_ADMIN_USER": "admin", "ESPOCRM_ADMIN_PASSWORD": new.admin_password,
                       "ESPOCRM_SERVICE_ACCOUNTS": "", "ESPOCRM_SMTP_SERVER": ""})
        after = new.php(state_php)
        self.assertEqual(after["api"], ["api", True])
        self.assertEqual(after["old_admin"], "admin")
        self.assertNotEqual(after["hash_key"], NO_KEY)
        if before["hash_key"] != NO_KEY:
            self.assertEqual(after["hash_key"], before["hash_key"])


if __name__ == "__main__":
    unittest.main()
