<?php
/*
 * papaia-addon-espocrm — provisioning of the CRM.
 *
 * Run by the one-shot service espocrm-init after every start of the CRM
 * (no argument) and by the actions of the manifest:
 *   php provision.php                 make the CRM match the add-on .env
 *   php provision.php events-setup    the above, then create or repair the
 *                                     webhooks of the event relay
 *   php provision.php events-remove   delete those webhooks, nothing else
 *
 * Idempotent; every value below is re-applied on each run:
 *   - the password of the local administrator (ESPOCRM_ADMIN_PASSWORD), the
 *     break-glass account;
 *   - the roles "CRM user" and "CRM admin" with the teams "CRM users" and
 *     "CRM admins": EspoCRM's sign-in puts a person into a team when the
 *     identity provider's group claim carries the team's group (the module
 *     roles espocrm-user and espocrm-admin), and the team gives the role;
 *   - the role "CRM automation" and one regular user per service account
 *     (ESPOCRM_SERVICE_ACCOUNTS, e.g. service-account-flow-engine), which the
 *     module OidcBearer signs in for a service account token. The role reads
 *     accounts, contacts, opportunities and cases and creates calls, tasks
 *     and notes on them; nothing else;
 *   - the Keycloak sign-in in the browser, switched on once
 *     KC_ESPOCRM_CLIENT_SECRET is set; with a module OidcBearer that offers it,
 *     the user type follows the realm role espocrm-admin on every sign-in
 *     (never for the break-glass account) and only the add-on's two teams
 *     follow the realm roles;
 *   - outbound system mail through the platform's relay (ESPOCRM_SMTP_SERVER,
 *     default smtp-relay:587 without login); empty leaves the mail settings
 *     to the administration UI;
 *   - the currency (ESPOCRM_DEFAULT_CURRENCY) while the installer's single
 *     USD entry is in place;
 *   - tasks without an assigned user, so a service account may create one.
 *
 * What the add-on did not create is left alone (README, "What provisioning
 * owns"): its roles keep the scopes the add-on does not set (custom entities
 * an operator granted there) and their field rights; roles the operator
 * related to the add-on's teams or service-account users stay related; only
 * service-account users this add-on applied are deactivated when they leave
 * the list; aclStrictMode is switched on once, on the first run of a fresh
 * installation, and never again (an imported instance keeps its own value).
 *
 * No role grants user, team or role administration. Every message goes to
 * standard error and never carries a secret or record content.
 */

declare(strict_types=1);

ini_set('display_errors', 'stderr');

chdir('/var/www/html');
require_once 'bootstrap.php';

use Espo\Core\Application;
use Espo\Core\DataManager;
use Espo\Core\Utils\Config;
use Espo\Core\Utils\Config\ConfigWriter;
use Espo\Core\Utils\Metadata;
use Espo\Core\Utils\PasswordHash;
use Espo\Core\Utils\Util;
use Espo\ORM\Entity;
use Espo\ORM\EntityManager;

const CRM_SCOPES = [
    'Account', 'Contact', 'Lead', 'Opportunity', 'Case', 'Document',
    'KnowledgeBaseArticle', 'Meeting', 'Call', 'Task', 'Email',
];
const BOOLEAN_SCOPES = ['Activities', 'Calendar'];
const ROLE_USER = 'CRM user';
const ROLE_ADMIN = 'CRM admin';
const ROLE_AUTOMATION = 'CRM automation';
const TEAM_USERS = 'CRM users';
const TEAM_ADMINS = 'CRM admins';
const SERVICE_ACCOUNT_PREFIX = 'service-account-';
/** Config: the service-account users this add-on applied (names only). */
const CONFIG_SERVICE_ACCOUNTS = 'papaiaServiceAccounts';
/** Config: aclStrictMode was decided once (set by the first run, or by the import). */
const CONFIG_STRICT_DECIDED = 'papaiaAclStrictModeDecided';
/** The module's provider that lets user type and teams follow the sign-in groups. */
const ROLE_PROVIDER_CLASS = 'Espo\\Modules\\OidcBearer\\Classes\\RoleUserProvider';
/** The event relay's webhooks: event => path below the relay's address. */
const WEBHOOK_EVENTS = [
    'Account.create',
    'Case.create',
    'Opportunity.create',
    'Opportunity.fieldUpdate.stage',
    'Opportunity.fieldUpdate.account',
];
const WEBHOOK_DESCRIPTION = 'papaia event relay (espocrm-bridge); managed by the add-on, do not edit';
/** Masked in error messages. */
const SECRET_VARS = ['ESPOCRM_ADMIN_PASSWORD', 'KC_ESPOCRM_CLIENT_SECRET', 'ESPOCRM_WEBHOOK_SECRET'];

function info(string $message): void
{
    fwrite(STDERR, "[espocrm-init] $message\n");
}

function env(string $name, string $default = ''): string
{
    $value = getenv($name);
    return $value === false ? $default : trim($value);
}

/** A value still carrying a placeholder from .env.example counts as unset. */
function hasValue(string $value): bool
{
    return $value !== '' && !preg_match('/^(CHANGE_ME|GENERATE_|REPLACE_WITH_)/', $value);
}

function findOrCreate(EntityManager $em, string $type, array $where, array $data): Entity
{
    $entity = $em->getRDBRepository($type)->where($where)->findOne();
    if (!$entity) {
        $entity = $em->getNewEntity($type);
        info("creating $type " . json_encode($where));
    }
    $entity->set($where);
    $entity->set($data);
    $em->saveEntity($entity);
    return $entity;
}

/** @param array<string, array{0: string, 1: string, 2: string, 3: string}> $levels create, read, edit, delete */
function roleData(array $levels): array
{
    $data = [];
    foreach ($levels as $scope => [$create, $read, $edit, $delete]) {
        $data[$scope] = [
            'create' => $create,
            'read' => $read,
            'edit' => $edit,
            'delete' => $delete,
            'stream' => $read,
        ];
    }
    foreach (BOOLEAN_SCOPES as $scope) {
        $data[$scope] = true;
    }
    return $data;
}

/**
 * The add-on's role: the scopes in $data are set, every other scope the role
 * holds (a custom entity an operator granted here) is kept, and so are its
 * field rights; a new role starts without field rights.
 */
function ensureRole(EntityManager $em, string $name, array $data, string $export): Entity
{
    $role = $em->getRDBRepository('Role')->where(['name' => $name])->findOne();
    $current = $role ? (array) ($role->get('data') ?? []) : [];
    $values = ['data' => (object) array_merge($current, $data)];
    if (!$role || $role->get('fieldData') === null) {
        $values['fieldData'] = (object) [];
    }
    return findOrCreate($em, 'Role', ['name' => $name], $values + [
        'assignmentPermission' => 'all',
        'userPermission' => 'all',
        'messagePermission' => 'all',
        'mentionPermission' => 'all',
        'userCalendarPermission' => 'all',
        'exportPermission' => $export,
        'massUpdatePermission' => 'yes',
        'auditPermission' => 'no',
        'dataPrivacyPermission' => 'no',
        'portalPermission' => 'no',
        'groupEmailAccountPermission' => 'no',
        'followerManagementPermission' => 'no',
    ]);
}

/** Relates the targets; whatever else is related (by an operator) stays. */
function relateAdd(EntityManager $em, Entity $entity, string $link, array $targets): void
{
    $relation = $em->getRDBRepository($entity->getEntityType())->getRelation($entity, $link);
    foreach ($targets as $target) {
        if (!$relation->isRelated($target)) {
            $relation->relate($target);
        }
    }
}

function ensureAdminPassword(EntityManager $em, PasswordHash $hash, string $userName, string $password): void
{
    if (!hasValue($password)) {
        info('ESPOCRM_ADMIN_PASSWORD is not set: leaving the admin password unchanged');
        return;
    }
    $admin = $em->getRDBRepository('User')->where(['userName' => $userName, 'type' => 'admin'])->findOne();
    if (!$admin) {
        info("no admin user '$userName' found: skipping its password");
        return;
    }
    if ($hash->verify($password, (string) $admin->get('password'))) {
        return;
    }
    $admin->set('password', $hash->hash($password));
    $em->saveEntity($admin);
    info("re-applied the password of '$userName'");
}

/**
 * One regular user per service account named in ESPOCRM_SERVICE_ACCOUNTS. A
 * user that leaves the list is deactivated, never deleted: its records keep
 * their author. Only users this add-on applied are deactivated (the names
 * kept in CONFIG_SERVICE_ACCOUNTS; before that list existed, the users holding
 * the role CRM automation); a service-account user of the operator stays.
 *
 * @return string[] the names applied now, for CONFIG_SERVICE_ACCOUNTS
 */
function ensureServiceAccounts(EntityManager $em, Config $config, Entity $role): array
{
    $wanted = [];
    foreach (preg_split('/[\s,]+/', env('ESPOCRM_SERVICE_ACCOUNTS'), -1, PREG_SPLIT_NO_EMPTY) as $name) {
        $name = strtolower($name);
        if (!preg_match('/^service-account-[a-z0-9][a-z0-9._-]{0,80}$/', $name)) {
            info("ignoring '$name' in ESPOCRM_SERVICE_ACCOUNTS: not service-account-<client id>");
            continue;
        }
        $wanted[$name] = true;
    }
    foreach (array_keys($wanted) as $name) {
        $user = findOrCreate($em, 'User', ['userName' => $name], [
            'type' => 'regular',
            'isActive' => true,
            'lastName' => $name,
        ]);
        relateAdd($em, $user, 'roles', [$role]);
    }
    $applied = $config->get(CONFIG_SERVICE_ACCOUNTS);
    $existing = $em->getRDBRepository('User')
        ->where(['userName*' => SERVICE_ACCOUNT_PREFIX . '%', 'isActive' => true])
        ->find();
    foreach ($existing as $user) {
        $name = (string) $user->get('userName');
        if (isset($wanted[$name])) {
            continue;
        }
        $ours = is_array($applied)
            ? in_array($name, $applied, true)
            : $em->getRDBRepository('User')->getRelation($user, 'roles')->isRelated($role);
        if (!$ours) {
            continue;
        }
        $user->set('isActive', false);
        $em->saveEntity($user);
        info("deactivated $name: no longer in ESPOCRM_SERVICE_ACCOUNTS");
    }
    return array_keys($wanted);
}

/** Keycloak sign-in in the browser: on with a client secret, local sign-in (Espo) without. */
function oidcConfig(Entity $usersTeam, Entity $adminsTeam): array
{
    $issuer = rtrim(env('OIDC_ISSUER'), '/');
    $secret = env('KC_ESPOCRM_CLIENT_SECRET');
    if (!hasValue($issuer) || !hasValue($secret)) {
        info('Keycloak sign-in off: OIDC_ISSUER or KC_ESPOCRM_CLIENT_SECRET is not set');
        return ['authenticationMethod' => 'Espo'];
    }
    $endpoint = "$issuer/protocol/openid-connect";
    // Local sign-in stays possible for the administrator (break-glass), or
    // for every user with ESPOCRM_LOCAL_LOGIN=all, or for nobody with none.
    $localLogin = env('ESPOCRM_LOCAL_LOGIN', 'admin');
    return [
        'authenticationMethod' => 'Oidc',
        'oidcClientId' => env('ESPOCRM_OIDC_CLIENT_ID', 'espocrm'),
        'oidcClientSecret' => $secret,
        'oidcAuthorizationEndpoint' => "$endpoint/auth",
        'oidcTokenEndpoint' => "$endpoint/token",
        'oidcUserInfoEndpoint' => "$endpoint/userinfo",
        'oidcJwksEndpoint' => "$endpoint/certs",
        'oidcJwtSignatureAlgorithmList' => ['RS256'],
        'oidcScopes' => ['profile', 'email'],
        'oidcUsernameClaim' => 'preferred_username',
        'oidcCreateUser' => true,
        'oidcSync' => true,
        'oidcGroupClaim' => env('ESPOCRM_OIDC_GROUP_CLAIM', 'groups'),
        'oidcTeamsIds' => [$usersTeam->getId(), $adminsTeam->getId()],
        'oidcTeamsNames' => (object) [
            $usersTeam->getId() => TEAM_USERS,
            $adminsTeam->getId() => TEAM_ADMINS,
        ],
        'oidcTeamsColumns' => (object) [
            $usersTeam->getId() => (object) ['group' => env('ESPOCRM_USER_ROLE', 'espocrm-user')],
            $adminsTeam->getId() => (object) ['group' => env('ESPOCRM_ADMIN_ROLE', 'espocrm-admin')],
        ],
        'oidcFallback' => $localLogin !== 'none',
        'oidcAllowRegularUserFallback' => $localLogin === 'all',
        'oidcAllowAdminUser' => true,
        'oidcAuthorizationPkce' => true,
        'oidcLogoutUrl' => "$endpoint/logout?client_id={clientId}&post_logout_redirect_uri={siteUrl}",
    ] + roleSyncConfig($usersTeam, $adminsTeam);
}

/**
 * User type and teams from the realm roles on every sign-in. With the
 * module's RoleUserProvider: the type follows espocrm-admin, the break-glass
 * account cannot sign in through Keycloak at all (oidcRoleKeepUserNames; a
 * realm user of that name is refused), and only the add-on's two teams
 * follow the roles, so teams an operator added stay. EspoCRM's own team sync, the fallback of an
 * older module, replaces all teams of the person on every sign-in.
 */
function roleSyncConfig(Entity $usersTeam, Entity $adminsTeam): array
{
    $teams = [
        $usersTeam->getId() => env('ESPOCRM_USER_ROLE', 'espocrm-user'),
        $adminsTeam->getId() => env('ESPOCRM_ADMIN_ROLE', 'espocrm-admin'),
    ];
    if (!class_exists(ROLE_PROVIDER_CLASS)) {
        info('the module OidcBearer has no role sync: teams follow EspoCRM\'s own team sync, the user type is not changed');
        return ['oidcSyncTeams' => true];
    }
    return [
        'oidcSyncTeams' => false,
        'oidcRoleTeams' => (object) $teams,
        'oidcRoleAdminGroup' => env('ESPOCRM_ADMIN_ROLE', 'espocrm-admin'),
        'oidcRoleKeepUserNames' => [env('ESPOCRM_ADMIN_USER', 'admin')],
    ];
}

/** System mail through the platform's relay (no login, no TLS inside the network). */
function smtpConfig(): array
{
    $server = env('ESPOCRM_SMTP_SERVER', 'smtp-relay');
    if ($server === '') {
        return [];
    }
    $from = env('ESPOCRM_MAIL_FROM');
    $config = [
        'smtpServer' => $server,
        'smtpPort' => (int) env('ESPOCRM_SMTP_PORT', '587'),
        'smtpAuth' => false,
        'smtpSecurity' => '',
        'outboundEmailIsShared' => true,
        'outboundEmailFromName' => env('ESPOCRM_MAIL_FROM_NAME', 'CRM'),
    ];
    if (hasValue($from)) {
        $config['outboundEmailFromAddress'] = $from;
    } else {
        info('ESPOCRM_MAIL_FROM is not set: EspoCRM sends no system mail until a sender address is set');
    }
    return $config;
}

function ensureTaskAssigneeOptional(Metadata $metadata, DataManager $dataManager): void
{
    $path = ['entityDefs', 'Task', 'fields', 'assignedUser', 'required'];
    if ($metadata->get($path) === false) {
        return;
    }
    // Written to custom/ (volume espocrm-custom), so it survives image updates.
    $metadata->set('entityDefs', 'Task', ['fields' => ['assignedUser' => ['required' => false]]]);
    $metadata->save();
    $dataManager->clearCache();
    info('tasks no longer require an assigned user');
}

/**
 * The installer writes ESPOCRM_DEFAULT_CURRENCY as defaultCurrency but keeps
 * currencyList and baseCurrency at USD, and EspoCRM then refuses every amount
 * in that currency. A list someone extended in the UI is left alone.
 */
function currencyConfig(array $list, string $base, string $currency): array
{
    if (in_array($currency, $list, true)) {
        return [];
    }
    if ($list === ['USD'] && $base === 'USD') {
        return ['currencyList' => [$currency], 'baseCurrency' => $currency, 'defaultCurrency' => $currency];
    }
    return ['currencyList' => array_values(array_merge($list, [$currency]))];
}

function bridgeUrl(): string
{
    $url = rtrim(env('ESPOCRM_BRIDGE_URL', 'http://espocrm-bridge:8080'), '/');
    if (!preg_match('#^http://[a-z0-9.-]+:[0-9]{1,5}$#', $url)) {
        throw new RuntimeException('ESPOCRM_BRIDGE_URL must be http://<host>:<port>');
    }
    return $url;
}

/** The webhooks of the relay, each with the shared secret ESPOCRM_WEBHOOK_SECRET. */
function eventsSetup(EntityManager $em, Config $config, ConfigWriter $writer): void
{
    $secret = env('ESPOCRM_WEBHOOK_SECRET');
    if (!hasValue($secret) || strlen($secret) < 32) {
        throw new RuntimeException('ESPOCRM_WEBHOOK_SECRET must be set, at least 32 characters');
    }
    $base = bridgeUrl();
    $address = (string) preg_replace('#^http://#', '', $base);
    $allowed = (array) $config->get('webhookAllowedAddressList', []);
    if (!in_array($address, $allowed, true)) {
        $writer->set('webhookAllowedAddressList', array_values(array_merge($allowed, [$address])));
        $writer->save();
    }
    foreach (WEBHOOK_EVENTS as $event) {
        $url = "$base/espocrm/webhook/$event";
        $webhook = $em->getRDBRepository('Webhook')->where(['event' => $event, 'url' => $url])->findOne();
        if (!$webhook) {
            $webhook = $em->getNewEntity('Webhook');
            $webhook->set(['event' => $event, 'url' => $url]);
            info("creating the webhook for $event");
        }
        $webhook->set(['isActive' => true, 'description' => WEBHOOK_DESCRIPTION, 'userId' => null]);
        $em->saveEntity($webhook);
        // A new webhook gets a random key in beforeSave; the relay checks
        // signatures with the add-on's secret, so it is set afterwards.
        if ($webhook->get('secretKey') !== $secret) {
            $webhook->set('secretKey', $secret);
            $em->saveEntity($webhook);
        }
    }
    seedOpportunityAccounts($em, $base, $secret);
}

/**
 * EspoCRM's stage change carries no account, but opportunity.won names one:
 * the relay keeps the account of each opportunity, learned from the
 * webhooks; this hands it the ones that existed before. Ids only.
 */
function seedOpportunityAccounts(EntityManager $em, string $base, string $secret): void
{
    $map = [];
    $list = $em->getRDBRepository('Opportunity')->select(['id', 'accountId'])->where(['accountId!=' => null])->find();
    foreach ($list as $opportunity) {
        $map[$opportunity->getId()] = $opportunity->get('accountId');
    }
    $payload = json_encode(['opportunities' => (object) $map], JSON_THROW_ON_ERROR);
    $signature = base64_encode('seed:' . hash_hmac('sha256', $payload, $secret));
    $context = stream_context_create(['http' => [
        'method' => 'POST',
        'header' => "Content-Type: application/json\r\nSignature: $signature\r\n",
        'content' => $payload,
        'timeout' => 20,
        'ignore_errors' => true,
        'follow_location' => 0,
    ]]);
    $answer = @file_get_contents("$base/espocrm/seed", false, $context);
    $status = isset($http_response_header[0]) ? $http_response_header[0] : 'no answer';
    if ($answer === false || !preg_match('#^HTTP/\S+ 2\d\d#', $status)) {
        throw new RuntimeException("the event relay refused the opportunity list ($status)");
    }
    info('handed ' . count($map) . ' opportunity accounts to the event relay');
}

function eventsRemove(EntityManager $em): void
{
    $base = bridgeUrl();
    $list = $em->getRDBRepository('Webhook')->where(['url*' => "$base/espocrm/webhook/%"])->find();
    $count = 0;
    foreach ($list as $webhook) {
        $em->removeEntity($webhook);
        $count++;
    }
    info("removed $count webhooks of the event relay");
}

function provision(string $action): void
{
    $app = new Application();
    if (!$app->isInstalled()) {
        throw new RuntimeException('EspoCRM is not installed yet');
    }
    $app->setupSystemUser();
    $factory = $app->getInjectableFactory();
    $container = $app->getContainer();
    $em = $container->getByClass(EntityManager::class);
    $config = $container->getByClass(Config::class);
    $writer = $factory->create(ConfigWriter::class);
    $dataManager = $factory->create(DataManager::class);

    if ($action === 'events-remove') {
        eventsRemove($em);
        $dataManager->clearCache();
        return;
    }

    ensureAdminPassword(
        $em,
        $factory->create(PasswordHash::class),
        env('ESPOCRM_ADMIN_USER', 'admin'),
        env('ESPOCRM_ADMIN_PASSWORD'),
    );

    $userLevels = $adminLevels = [];
    foreach (CRM_SCOPES as $scope) {
        $userLevels[$scope] = ['yes', 'all', 'all', 'own'];
        $adminLevels[$scope] = ['yes', 'all', 'all', 'all'];
    }
    $automationLevels = [
        'Account' => ['no', 'all', 'no', 'no'],
        'Contact' => ['no', 'all', 'no', 'no'],
        'Opportunity' => ['no', 'all', 'no', 'no'],
        'Case' => ['no', 'all', 'no', 'no'],
        'Call' => ['yes', 'own', 'own', 'no'],
        'Task' => ['yes', 'own', 'own', 'no'],
        'Meeting' => ['no', 'all', 'no', 'no'],
        'Email' => ['no', 'all', 'no', 'no'],
    ];
    $userRole = ensureRole($em, ROLE_USER, roleData($userLevels), 'no');
    $adminRole = ensureRole($em, ROLE_ADMIN, roleData($adminLevels), 'yes');
    $automationRole = ensureRole($em, ROLE_AUTOMATION, roleData($automationLevels), 'no');
    $usersTeam = findOrCreate($em, 'Team', ['name' => TEAM_USERS], []);
    $adminsTeam = findOrCreate($em, 'Team', ['name' => TEAM_ADMINS], []);
    relateAdd($em, $usersTeam, 'roles', [$userRole]);
    relateAdd($em, $adminsTeam, 'roles', [$adminRole]);

    $serviceAccounts = ensureServiceAccounts($em, $config, $automationRole);

    ensureTaskAssigneeOptional($container->getByClass(Metadata::class), $dataManager);

    $currency = currencyConfig(
        (array) $config->get('currencyList', []),
        (string) $config->get('baseCurrency', ''),
        strtoupper(env('ESPOCRM_DEFAULT_CURRENCY', 'EUR')),
    );
    if ($currency) {
        info('currency set: ' . implode(', ', $currency['currencyList']));
    }

    // Strict mode: a person without a role (no espocrm-* realm role) gets no access at all,
    // instead of every scope no role mentions. Decided once: on the first run of a fresh
    // installation; afterwards (and in an imported instance, whose import sets the
    // marker) the administration owns the setting.
    $strict = [];
    if (!$config->get(CONFIG_STRICT_DECIDED)) {
        $strict = ['aclStrictMode' => true, CONFIG_STRICT_DECIDED => true];
        info('strict access mode switched on (first run)');
    }
    // The key of the opt-out and tracking links in mass e-mails. The container of EspoCRM 10
    // sets none and then signs them with an empty key, so anyone who knows an e-mail address
    // could opt it out. Set once; a key that is there stays.
    $hashKey = [];
    if (!hasValue((string) $config->get('hashSecretKey', ''))) {
        $hashKey = ['hashSecretKey' => Util::generateSecretKey()];
        info('key of the opt-out links generated');
    }
    $writer->setMultiple(
        $strict
        + $hashKey
        + [CONFIG_SERVICE_ACCOUNTS => $serviceAccounts]
        + oidcConfig($usersTeam, $adminsTeam)
        + smtpConfig()
        + $currency
    );
    $writer->save();

    if ($action === 'events-setup') {
        eventsSetup($em, $config, $writer);
        $dataManager->clearCache();
    }
}

/** One line for the log, with the secrets from the .env masked. */
function describe(Throwable $e): string
{
    $text = sprintf('%s: %s (%s:%d)', (new ReflectionClass($e))->getShortName(), $e->getMessage(), basename($e->getFile()), $e->getLine());
    $text = (string) preg_replace('/\s+/', ' ', $text);
    foreach (SECRET_VARS as $name) {
        $value = env($name);
        if (strlen($value) >= 4) {
            $text = str_replace($value, '***', $text);
        }
    }
    return $text;
}

$action = $argv[1] ?? 'provision';
if ($action === 'person-export') {
    // Reserved action of `papaia-ctl person export` (generation 15). Not
    // supported yet: the core names the person by the subject (`sub`) of the
    // identity provider, and EspoCRM keeps only the user name, so the person
    // cannot be found here. Failing keeps a person export from looking complete.
    info('person-export is not supported by this add-on version (README, Requests of a person)');
    exit(3);
}
if (!in_array($action, ['provision', 'events-setup', 'events-remove'], true)) {
    info("unknown action '$action'");
    exit(2);
}

/*
 * Every attempt runs in a forked child, so a retry starts from a fresh
 * EspoCRM container rather than one a failed attempt left half-built. The
 * retries cover a race on EspoCRM's file cache with the daemon, which writes
 * cache files as root before it hands them to www-data.
 */
const ATTEMPTS = 5;

for ($attempt = 1; ; $attempt++) {
    $pid = pcntl_fork();
    if ($pid === -1) {
        info('failed: cannot fork the provisioning process');
        exit(1);
    }
    if ($pid === 0) {
        try {
            provision($action);
        } catch (Throwable $e) {
            info("attempt $attempt/" . ATTEMPTS . ' failed: ' . describe($e));
            exit(1);
        }
        exit(0);
    }
    pcntl_waitpid($pid, $status);
    $code = pcntl_wifexited($status) ? pcntl_wexitstatus($status) : 1;
    if ($code === 0) {
        info("$action: done");
        exit(0);
    }
    if ($code !== 1) {
        info("attempt $attempt/" . ATTEMPTS . " failed with exit code $code");
    }
    if ($attempt >= ATTEMPTS) {
        info('failed after ' . ATTEMPTS . ' attempts; details in the CRM log data/logs/');
        exit(1);
    }
    sleep(2 ** $attempt);
}
