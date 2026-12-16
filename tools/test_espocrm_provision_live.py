"""Live test: provisioning of the espocrm add-on keeps what the operator made.

Runs only when both variables are set (and Docker is available):

    ESPOCRM_LIVE_PROJECT  a project name of its own, for example `espo-prov-test`
    ESPOCRM_LIVE_IMAGE    the add-on's EspoCRM image (espocrm/image), for example a local
                          build `papaia-espocrm:10.0.13-dev`

    ESPOCRM_LIVE_PROJECT=espo-prov-test ESPOCRM_LIVE_IMAGE=papaia-espocrm:10.0.13-dev \\
      python3 -m unittest discover -s tools -p test_espocrm_provision_live.py

The stack is tools/espocrm_live.py (EspoCRM and MariaDB, no Compose file). After a first
run of runtime/provision.php the test makes what an operator makes: a custom entity, an own
role with it, an own team, an API user and an own service-account user with that role, the
own role on the add-on's team "CRM users", the custom entity on the role "CRM user", strict
mode switched off. Then EspoCRM is restarted and provisioned twice; all of it must be
unchanged. Finally a service account the add-on applied leaves ESPOCRM_SERVICE_ACCOUNTS:
it is deactivated, the operator's is not. The project is removed at the end.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest

from espocrm_live import Stack, docker

PROJECT = os.environ.get("ESPOCRM_LIVE_PROJECT", "")
IMAGE = os.environ.get("ESPOCRM_LIVE_IMAGE", "")

SNAPSHOT = r"""
$out = ['roles' => [], 'teams' => [], 'users' => []];
foreach ($em->getRDBRepository('Role')->order('name')->find() as $r) {
    $out['roles'][$r->get('name')] = ['data' => $r->get('data'), 'fieldData' => $r->get('fieldData')];
}
foreach ($em->getRDBRepository('Team')->order('name')->find() as $t) {
    $roles = [];
    foreach ($em->getRDBRepository('Team')->getRelation($t, 'roles')->find() as $r) { $roles[] = $r->get('name'); }
    sort($roles);
    $out['teams'][$t->get('name')] = $roles;
}
foreach ($em->getRDBRepository('User')->order('userName')->find() as $u) {
    if ($u->get('type') === 'system') { continue; }
    $roles = [];
    foreach ($em->getRDBRepository('User')->getRelation($u, 'roles')->find() as $r) { $roles[] = $r->get('name'); }
    sort($roles);
    $out['users'][$u->get('userName')] = [$u->get('type'), (bool) $u->get('isActive'), $roles];
}
$out['strict'] = $config->get('aclStrictMode');
$out['hash_key'] = hash('sha256', (string) $config->get('hashSecretKey'));
echo json_encode($out);
"""

OPERATOR = r"""
$name = $factory->create(Espo\Tools\EntityManager\EntityManager::class)->create('CProbe', 'Base');
$factory->create(Espo\Core\DataManager::class)->rebuild();
$role = $em->getNewEntity('Role');
$role->set(['name' => 'Ops role', 'data' => (object) [
    $name => ['create' => 'yes', 'read' => 'all', 'edit' => 'all', 'delete' => 'no', 'stream' => 'no'],
    'Account' => ['create' => 'no', 'read' => 'all', 'edit' => 'no', 'delete' => 'no', 'stream' => 'no'],
], 'fieldData' => (object) ['Account' => ['website' => ['read' => 'no', 'edit' => 'no']]]]);
$em->saveEntity($role);
$team = $em->getNewEntity('Team'); $team->set('name', 'Ops team'); $em->saveEntity($team);
$em->getRDBRepository('Team')->getRelation($team, 'roles')->relate($role);
foreach ([['api-ops', 'api'], ['service-account-ops', 'regular']] as [$userName, $type]) {
    $u = $em->getNewEntity('User');
    $u->set(['userName' => $userName, 'lastName' => $userName, 'type' => $type, 'isActive' => true, 'authMethod' => $type === 'api' ? 'ApiKey' : null]);
    $em->saveEntity($u);
    $em->getRDBRepository('User')->getRelation($u, 'roles')->relate($role);
}
$users = $em->getRDBRepository('Team')->where(['name' => 'CRM users'])->findOne();
$em->getRDBRepository('Team')->getRelation($users, 'roles')->relate($role);
$crmUser = $em->getRDBRepository('Role')->where(['name' => 'CRM user'])->findOne();
$data = (array) $crmUser->get('data');
$data[$name] = ['create' => 'yes', 'read' => 'team', 'edit' => 'own', 'delete' => 'no', 'stream' => 'team'];
$crmUser->set(['data' => (object) $data, 'fieldData' => (object) ['Lead' => ['website' => ['read' => 'yes', 'edit' => 'no']]]]);
$em->saveEntity($crmUser);
$writer = $factory->create(Espo\Core\Utils\Config\ConfigWriter::class);
$writer->set('aclStrictMode', false); $writer->save();
echo json_encode($name);
"""


# What the page About shows: read as EspoCRM's own GetAbout does.
ABOUT = r"""
$reader = $factory->create(Espo\Core\Utils\Resource\FileReader::class);
echo json_encode($reader->read('texts/about.md', Espo\Core\Utils\Resource\FileReader\Params::create()));
"""


@unittest.skipUnless(PROJECT and IMAGE and shutil.which("docker"), "live test: set ESPOCRM_LIVE_*")
class ProvisionKeepsOperatorObjects(unittest.TestCase):
    def test_two_restarts_change_nothing_of_the_operator(self) -> None:
        stack = Stack(PROJECT, IMAGE)
        stack.remove()
        self.addCleanup(stack.remove)
        stack.start_db()
        stack.start_crm()
        env = {
            "ESPOCRM_ADMIN_USER": "admin",
            "ESPOCRM_ADMIN_PASSWORD": stack.admin_password,
            "ESPOCRM_SERVICE_ACCOUNTS": "service-account-flow-engine",
            "ESPOCRM_USER_ROLE": "espocrm-user",
            "ESPOCRM_ADMIN_ROLE": "espocrm-admin",
            "ESPOCRM_SMTP_SERVER": "",
            "OIDC_ISSUER": "https://login.test/realms/papaia",
            "KC_ESPOCRM_CLIENT_SECRET": "s" * 32,
        }
        first = stack.provision(env)
        self.assertIn("strict access mode switched on", first)
        self.assertTrue(stack.php(SNAPSHOT)["strict"])
        # The container sets no key for the opt-out links; provisioning does, once (the
        # comparison after the restarts covers "once"), and where only the server reads it.
        self.assertIn("key of the opt-out links generated", first)
        self.assertIn("hashSecretKey", docker("exec", stack.crm, "cat", "/var/www/html/data/config-internal.php"))
        self.assertNotIn("hashSecretKey", docker("exec", stack.crm, "cat", "/var/www/html/data/config.php"))

        # The page About: EspoCRM's own text, unchanged, then the source notice, once.
        own = docker("exec", stack.crm, "cat", "/var/www/html/application/Espo/Resources/texts/about.md")
        notice = docker("exec", stack.crm, "cat", "/opt/papaia/about-source.md")
        self.assertEqual(stack.php(ABOUT), f"{own}\n---\n\n{notice}")
        # The link in the footer: the page loads the script, and Apache serves it.
        script = "client/custom/modules/papaia-source/footer-link.js"
        self.assertIn(f'src="{script}?r=', docker("exec", stack.crm, "curl", "-fsS", "http://127.0.0.1/"))
        self.assertEqual(docker("exec", stack.crm, "curl", "-fsS", f"http://127.0.0.1/{script}"),
                         docker("exec", stack.crm, "cat", "/opt/papaia/PapaiaSource/footer-link.js"))

        entity = stack.php(OPERATOR)
        before = stack.php(SNAPSHOT)
        self.assertIn(entity, before["roles"]["CRM user"]["data"])

        for _ in range(2):
            stack.restart_crm()
            stack.provision(env)
        after = stack.php(SNAPSHOT)
        self.assertEqual(before, after)
        self.assertEqual(stack.php(ABOUT), f"{own}\n---\n\n{notice}")
        self.assertFalse(after["strict"])
        self.assertIn("Ops role", after["teams"]["CRM users"])
        self.assertEqual(after["users"]["api-ops"], ["api", True, ["Ops role"]])
        self.assertEqual(after["users"]["service-account-ops"], ["regular", True, ["Ops role"]])

        config = stack.php(
            "echo json_encode([$config->get('oidcSyncTeams'), $config->get('oidcRoleAdminGroup'),"
            " $config->get('oidcRoleKeepUserNames'), count((array) $config->get('oidcRoleTeams'))]);"
        )
        self.assertEqual(config, [False, "espocrm-admin", ["admin"], 2])

        stack.provision({**env, "ESPOCRM_SERVICE_ACCOUNTS": ""})
        users = stack.php(SNAPSHOT)["users"]
        self.assertFalse(users["service-account-flow-engine"][1])
        self.assertTrue(users["service-account-ops"][1])

        # A text of the operator stays, with the notice or without; without it the log says so.
        about = "/var/www/html/custom/Espo/Custom/Resources/texts/about.md"
        for text, warned in (("## Our CRM\n", True), (f"## Our CRM\n\n{notice}", False)):
            docker("exec", "-i", "-u", "www-data", stack.crm, "sh", "-c", f"cat > {about}", stdin=text.encode())
            stack.restart_crm()
            self.assertEqual(stack.php(ABOUT), text)
            log = subprocess.run(["docker", "logs", stack.crm], capture_output=True, check=True, text=True).stderr
            self.assertEqual("lacks the source notice" in log, warned)
        self.assertTrue(users["api-ops"][1])


if __name__ == "__main__":
    unittest.main()
