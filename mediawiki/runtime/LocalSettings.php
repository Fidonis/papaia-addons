<?php
# ═══════════════════════════════════════════════════════════════════════════
# papaia-addon-mediawiki — LocalSettings.php
# by Fidonis GmbH · https://fidonis.de
#
# Every deployment-specific value comes from the container environment (the
# add-on .env). Values are read with getenv() at request time instead of being
# substituted into this file: a secret containing a quote or a backslash can
# then never break the PHP syntax, and changing a value needs a container
# restart, not an image rebuild.
#
# Site-specific additions belong in /etc/papaia-mediawiki/settings.d/*.php
# (bind-mounted from MW_SETTINGS_DIR), loaded at the end of this file.
# ═══════════════════════════════════════════════════════════════════════════

if ( !defined( 'MEDIAWIKI' ) ) {
	exit;
}

use MediaWiki\MediaWikiServices;
use MediaWiki\Title\Title;

function papaiaEnv( string $name, ?string $default = null ): ?string {
	$value = getenv( $name );
	return ( $value === false || trim( $value ) === '' ) ? $default : trim( $value );
}

function papaiaEnvBool( string $name, bool $default ): bool {
	$value = papaiaEnv( $name );
	if ( $value === null ) {
		return $default;
	}
	return in_array( strtolower( $value ), [ '1', 'true', 'yes', 'on' ], true );
}

/** Split a comma-separated list, dropping empty entries. */
function papaiaList( ?string $raw ): array {
	return array_values( array_filter(
		array_map( 'trim', explode( ',', (string)$raw ) ),
		'strlen'
	) );
}

function papaiaRequire( string $name ): string {
	$value = papaiaEnv( $name );
	if ( $value === null ) {
		throw new RuntimeException( "papaia-mediawiki: $name is not set" );
	}
	return $value;
}

## ── Site ──────────────────────────────────────────────────────────────────
$wgSitename = papaiaEnv( 'MW_SITE_NAME', 'Wiki' );
# Fixed, so renaming the site does not rename the project namespace.
$wgMetaNamespace = 'Project';

# Browser-facing URL; OIDC redirect URIs and every generated link use it.
$wgServer = rtrim( papaiaRequire( 'MW_SERVER' ), '/' );
$wgCanonicalServer = $wgServer;
$wgScriptPath = '';
$wgResourceBasePath = $wgScriptPath;

$wgLanguageCode = papaiaEnv( 'MW_LANG', 'en' );
$wgLocaltimezone = papaiaEnv( 'MW_TIMEZONE', 'UTC' );

$wgSecretKey = papaiaRequire( 'MW_SECRET_KEY' );
$wgUpgradeKey = papaiaRequire( 'MW_UPGRADE_KEY' );

$wgLogos = [ 'icon' => "$wgResourceBasePath/resources/assets/change-your-logo.svg" ];
$wgRightsPage = '';
$wgRightsText = '';

## ── Database ──────────────────────────────────────────────────────────────
$wgDBtype = 'mysql';
$wgDBserver = papaiaEnv( 'MW_DB_HOST', 'mediawiki-db' );
$wgDBname = papaiaEnv( 'MW_DB_NAME', 'mediawiki' );
$wgDBuser = papaiaEnv( 'MW_DB_USER', 'mediawiki' );
$wgDBpassword = papaiaRequire( 'MW_DB_PASSWORD' );
$wgDBprefix = '';
$wgDBTableOptions = 'ENGINE=InnoDB, DEFAULT CHARSET=binary';

## ── Caching ───────────────────────────────────────────────────────────────
# APCu ships with the image. Sessions live in the database so they survive a
# container restart.
$wgMainCacheType = CACHE_ACCEL;
$wgSessionCacheType = CACHE_DB;
$wgParserCacheType = CACHE_DB;
$wgMessageCacheType = CACHE_ACCEL;

## ── Mail ──────────────────────────────────────────────────────────────────
# Off unless MW_SMTP_HOST (host:port) is set. The relay is used without
# authentication, as a local relay accepting mail from this host expects.
$papaiaSmtp = papaiaEnv( 'MW_SMTP_HOST' );
$wgEnableEmail = $papaiaSmtp !== null;
$wgEnableUserEmail = false;
$wgEmailAuthentication = false;
$wgPasswordSender = papaiaEnv( 'MW_EMAIL_FROM', 'wiki@localhost' );
$wgEmergencyContact = $wgPasswordSender;
$wgEnotifUserTalk = $wgEnableEmail;
$wgEnotifWatchlist = $wgEnableEmail;
if ( $papaiaSmtp !== null ) {
	[ $papaiaSmtpHost, $papaiaSmtpPort ] = array_pad( explode( ':', $papaiaSmtp, 2 ), 2, '25' );
	$wgSMTP = [
		'host' => $papaiaSmtpHost,
		'IDHost' => parse_url( $wgServer, PHP_URL_HOST ),
		'localhost' => parse_url( $wgServer, PHP_URL_HOST ),
		'port' => (int)$papaiaSmtpPort,
		'auth' => false,
	];
}

## ── Uploads ───────────────────────────────────────────────────────────────
$wgEnableUploads = papaiaEnvBool( 'MW_ENABLE_UPLOADS', true );
$wgUseImageMagick = true;
$wgImageMagickConvertCommand = '/usr/bin/convert';
# Conservative: images and PDF only. SVG is left out on purpose -- an SVG
# can carry script, and MediaWiki's filter is the only thing standing
# between an upload and a stored XSS.
$wgFileExtensions = papaiaList( papaiaEnv( 'MW_FILE_EXTENSIONS', 'png,gif,jpg,jpeg,webp,pdf' ) );
$wgMaxUploadSize = (int)papaiaEnv( 'MW_MAX_UPLOAD_MB', '50' ) * 1024 * 1024;
# Files are served through img_auth.php, which checks read permission; the
# image's Apache config denies direct access to /images.
$wgUploadPath = "$wgScriptPath/img_auth.php";

## ── Skin and editing ──────────────────────────────────────────────────────
wfLoadSkin( 'Vector' );
$wgDefaultSkin = 'vector-2022';

wfLoadExtension( 'ParserFunctions' );
wfLoadExtension( 'Cite' );
wfLoadExtension( 'WikiEditor' );
wfLoadExtension( 'VisualEditor' );
$wgDefaultUserOptions['visualeditor-enable'] = 1;
$wgDefaultUserOptions['visualeditor-editor'] = 'visualeditor';

## ── Access: private wiki ──────────────────────────────────────────────────
$wgGroupPermissions['*']['read'] = false;
$wgGroupPermissions['*']['edit'] = false;
$wgGroupPermissions['*']['createaccount'] = false;
# PluggableAuth creates the wiki account on the first Keycloak login.
$wgGroupPermissions['*']['autocreateaccount'] = true;
$wgGroupPermissions['user']['read'] = true;
$wgGroupPermissions['user']['edit'] = true;
# Pages reachable before login, so the OIDC round-trip can start and finish.
$wgWhitelistRead = [ 'Special:UserLogin', 'Special:PluggableAuthLogin', 'Special:UserLogout' ];

# API clients sign in per user through OAuth (see below); shared bot
# passwords would bypass that. Bot passwords are on only for the service
# account other add-ons use (MW_SERVICE_LOGIN), which the entrypoint
# provisions. Special:BotPasswords, the only way to create one otherwise,
# is gone for everyone: it requires no right of its own beyond
# editmyprivateinfo, which every user needs for their preferences.
$wgEnableBotPasswords = true;
$wgHooks['SpecialPage_initList'][] = static function ( array &$list ) {
	unset( $list['BotPasswords'] );
};

## ── Authentication: Keycloak (PluggableAuth + OpenIDConnect) ──────────────
wfLoadExtension( 'PluggableAuth' );
wfLoadExtension( 'OpenIDConnect' );

# MW_ENABLE_LOCAL_LOGIN=true is the break-glass switch (see README): it shows
# the password form again and turns off the automatic redirect to Keycloak.
$papaiaLocalLogin = papaiaEnvBool( 'MW_ENABLE_LOCAL_LOGIN', false );
$wgPluggableAuth_EnableLocalLogin = $papaiaLocalLogin;
$wgPluggableAuth_EnableAutoLogin = !$papaiaLocalLogin && papaiaEnvBool( 'MW_AUTO_LOGIN', true );
$wgPluggableAuth_EnableLocalProperties = false;

# The callback of the sign-in has the English page name in every language: the
# client in Keycloak names that address (integration/infra/keycloak/
# mediawiki.json), and MediaWiki answers it whatever MW_LANG is. Left alone,
# the extension asks for the page in the wiki's language, with MW_LANG=de
# index.php/Spezial:PluggableAuthLogin, which Keycloak refuses. Every other
# special page keeps its name in the wiki's language.
$wgHooks['GetFullURL'][] = static function ( $title, &$url, $query ) {
	if ( $title->isSpecial( 'PluggableAuthLogin' ) ) {
		$url = str_replace( wfUrlencode( $title->getPrefixedDBkey() ), 'Special:PluggableAuthLogin', $url );
	}
};
# MediaWiki redirects a page to its address in the wiki's language. Here that
# is the address just asked for, which it reports as a redirect loop.
$wgHooks['TestCanonicalRedirect'][] = static function ( $request, $title, $output ) {
	return !$title->isSpecial( 'PluggableAuthLogin' );
};

# Username from preferred_username; real name and e-mail from the token.
$wgOpenIDConnect_UseRealNameAsUserName = false;
$wgOpenIDConnect_UseEmailNameAsUserName = false;
# Off by default: linking an existing account by e-mail lets anyone who can
# set that address in the identity provider take the account over.
$wgOpenIDConnect_MigrateUsersByEmail = papaiaEnvBool( 'MW_OIDC_MIGRATE_BY_EMAIL', false );

## ── Access tiers ──────────────────────────────────────────────────────────
# MW_NAMESPACES          Name:id[,Name:id...]   id even, >= 3000
# MW_NAMESPACE_READ_GROUPS Name=group[,group...][;Name=...]
# MW_SYSOP_GROUPS        groups whose members become sysop + bureaucrat +
#                        interface-admin, and thereby able to reach every
#                        tier (see README, "Administrators")
#
# Group names are the values of the groups claim; each one becomes a wiki
# group of the same name, synced on every login. The local admin is a member
# of PAPAIA_ALL_TIERS_GROUP and passes every tier.
#
# Uploaded files all live in the File namespace, which is not a tier. A file
# belongs to a tier through its name instead: File:Management-Plan.pdf is in
# the Management tier. MediaWiki turns a colon in an uploaded file name into a
# hyphen, so an upload named "Management:Plan.pdf" lands there as well. The
# prefix is matched case-insensitively, with stray underscores and either
# separator, so File:MANAGEMENT_-Plan.pdf is in the tier too.
const PAPAIA_ALL_TIERS_GROUP = 'all-tiers';

/** @var array<int,array{name:string,groups:string[]}> $papaiaTiers keyed by namespace id */
$papaiaTiers = [];
$papaiaReadGroups = [];
foreach ( explode( ';', (string)papaiaEnv( 'MW_NAMESPACE_READ_GROUPS', '' ) ) as $papaiaRule ) {
	if ( trim( $papaiaRule ) === '' ) {
		continue;
	}
	if ( !preg_match( '/^\s*([A-Za-z][A-Za-z0-9_]*)\s*=\s*(.+)$/', $papaiaRule, $m ) ) {
		throw new RuntimeException( "papaia-mediawiki: MW_NAMESPACE_READ_GROUPS: cannot parse '$papaiaRule'" );
	}
	$papaiaReadGroups[$m[1]] = papaiaList( $m[2] );
}
foreach ( papaiaList( papaiaEnv( 'MW_NAMESPACES', '' ) ) as $papaiaNsSpec ) {
	if ( !preg_match( '/^([A-Za-z][A-Za-z0-9_]*):(\d+)$/', $papaiaNsSpec, $m ) ) {
		throw new RuntimeException( "papaia-mediawiki: MW_NAMESPACES: cannot parse '$papaiaNsSpec' (expected Name:id)" );
	}
	[ , $papaiaNsName, $papaiaNsId ] = $m;
	$papaiaNsId = (int)$papaiaNsId;
	if ( $papaiaNsId < 3000 || $papaiaNsId % 2 !== 0 || isset( $papaiaTiers[$papaiaNsId] ) ) {
		throw new RuntimeException( "papaia-mediawiki: MW_NAMESPACES: id $papaiaNsId for $papaiaNsName must be even, >= 3000 and unique" );
	}
	if ( empty( $papaiaReadGroups[$papaiaNsName] ) ) {
		throw new RuntimeException( "papaia-mediawiki: MW_NAMESPACE_READ_GROUPS has no groups for namespace $papaiaNsName" );
	}
	$papaiaTiers[$papaiaNsId] = [ 'name' => $papaiaNsName, 'groups' => $papaiaReadGroups[$papaiaNsName] ];
	unset( $papaiaReadGroups[$papaiaNsName] );
}
if ( $papaiaReadGroups ) {
	throw new RuntimeException( 'papaia-mediawiki: MW_NAMESPACE_READ_GROUPS names namespaces missing from MW_NAMESPACES: '
		. implode( ', ', array_keys( $papaiaReadGroups ) ) );
}

# File name prefix -> tier. Tier names are [A-Za-z][A-Za-z0-9_]*, so they are
# safe both in this pattern and in the SQL built by papaiaHiddenConds().
$papaiaFileTiers = [];
foreach ( $papaiaTiers as $papaiaNsId => $papaiaTier ) {
	$papaiaFileTiers[strtolower( $papaiaTier['name'] )] = $papaiaNsId;
}
$papaiaFileTierRegex = $papaiaFileTiers
	? '/^(' . implode( '|', array_keys( $papaiaFileTiers ) ) . ')_*[-:]/i'
	: null;

wfLoadExtension( 'Lockdown' );

foreach ( $papaiaTiers as $papaiaNsId => $papaiaTier ) {
	$papaiaAllowed = array_values( array_unique( array_merge( $papaiaTier['groups'], [ PAPAIA_ALL_TIERS_GROUP ] ) ) );
	$papaiaEditRight = 'papaia-edit-' . strtolower( $papaiaTier['name'] );
	foreach ( [ $papaiaNsId, $papaiaNsId + 1 ] as $papaiaId ) {
		# Lockdown: every action -- read, edit, move, history, ... -- only for
		# the listed groups. Also removes the namespace from search for
		# everyone else.
		$wgNamespacePermissionLockdown[$papaiaId]['*'] = $papaiaAllowed;
		# Second line of defence for writes, independent of Lockdown.
		$wgNamespaceProtection[$papaiaId] = [ $papaiaEditRight ];
		$wgNamespacesWithSubpages[$papaiaId] = true;
		# Not searched by default: members tick the namespace under
		# "Advanced search" once; MediaWiki remembers the choice.
		$wgNamespacesToBeSearchedDefault[$papaiaId] = false;
	}
	$wgExtraNamespaces[$papaiaNsId] = $papaiaTier['name'];
	$wgExtraNamespaces[$papaiaNsId + 1] = $papaiaTier['name'] . '_talk';
	$wgContentNamespaces[] = $papaiaNsId;
	$wgVisualEditorAvailableNamespaces[$papaiaNsId] = true;
	foreach ( $papaiaAllowed as $papaiaGroup ) {
		$wgGroupPermissions[$papaiaGroup][$papaiaEditRight] = true;
	}
	# OAuth sessions only keep rights some grant covers; without this a
	# member signed in through the MCP server could read a tier but not edit
	# it. The right itself stays limited to the groups.
	$wgGrantPermissions['editpage'][$papaiaEditRight] = true;
}

# Special:Export bypasses the per-page read check on some paths; restrict it
# to the groups that can read everything anyway.
$wgSpecialPageLockdown['Export'] = [ 'sysop', PAPAIA_ALL_TIERS_GROUP ];

/**
 * Restricted namespace ids (subject and talk) the given user may not read.
 * @return int[]
 */
function papaiaHiddenNamespaces( $user ): array {
	global $papaiaTiers;
	static $cache = [];
	if ( !$papaiaTiers ) {
		return [];
	}
	$key = $user->getName();
	if ( !isset( $cache[$key] ) ) {
		$groups = MediaWikiServices::getInstance()->getUserGroupManager()->getUserEffectiveGroups( $user );
		$hidden = [];
		foreach ( $papaiaTiers as $nsId => $tier ) {
			if ( !array_intersect( $groups, array_merge( $tier['groups'], [ PAPAIA_ALL_TIERS_GROUP ] ) ) ) {
				$hidden[] = $nsId;
				$hidden[] = $nsId + 1;
			}
		}
		$cache[$key] = $hidden;
	}
	return $cache[$key];
}

/**
 * The tier (subject namespace id) a title belongs to, or null: a page in a
 * tier namespace, or a file (File:, File talk:, Media:) whose name carries a
 * tier prefix.
 */
function papaiaTierOfTitle( int $ns, string $dbkey ): ?int {
	global $papaiaTiers, $papaiaFileTiers, $papaiaFileTierRegex;
	$subject = $ns - ( $ns % 2 );
	if ( isset( $papaiaTiers[$subject] ) ) {
		return $subject;
	}
	if ( ( $subject === NS_FILE || $ns === NS_MEDIA ) && $papaiaFileTierRegex !== null
		&& preg_match( $papaiaFileTierRegex, $dbkey, $m )
	) {
		return $papaiaFileTiers[strtolower( $m[1] )];
	}
	return null;
}

/** papaiaTierOfTitle() for a LinkTarget or PageReference; null for none. */
function papaiaTierOf( $title ): ?int {
	return $title ? papaiaTierOfTitle( $title->getNamespace(), $title->getDBkey() ) : null;
}

/** Whether the tier of the given title is hidden from the user. */
function papaiaIsHidden( $user, int $ns, string $dbkey ): bool {
	$tier = papaiaTierOfTitle( $ns, $dbkey );
	return $tier !== null && in_array( $tier, papaiaHiddenNamespaces( $user ), true );
}

/**
 * papaiaIsHidden() for an API result entry, which carries "ns" and the
 * prefixed "title". The namespace prefix is cut at the first colon, which is
 * the File: prefix for the titles that need the name at all.
 */
function papaiaIsHiddenEntry( $user, array $entry ): bool {
	if ( !isset( $entry['ns'] ) ) {
		return false;
	}
	$title = (string)( $entry['title'] ?? '' );
	$name = str_replace( ' ', '_', substr( $title, strpos( $title, ':' ) + 1 ) );
	return papaiaIsHidden( $user, (int)$entry['ns'], $name );
}

/**
 * Whether an API "redirects" list ([ [ 'from' => ..., 'to' => ... ], ... ])
 * starts at a page of a tier the user cannot read.
 */
function papaiaStartsAtHiddenPage( $user, $redirects ): bool {
	if ( !is_array( $redirects ) ) {
		return false;
	}
	foreach ( $redirects as $key => $redirect ) {
		if ( !is_int( $key ) || !is_array( $redirect ) ) {
			continue;
		}
		$title = Title::newFromText( (string)( $redirect['from'] ?? '' ) );
		if ( $title && papaiaIsHidden( $user, $title->getNamespace(), $title->getDBkey() ) ) {
			return true;
		}
	}
	return false;
}

# Pages in a tier namespace are guarded by Lockdown. Files carry their tier in
# the name instead, so every action on them -- view, raw, edit, upload,
# re-upload, move to or from, delete -- is checked here, and img_auth.php,
# thumbnails and the REST file endpoints refuse the file itself through the
# same check.
$wgHooks['getUserPermissionsErrors'][] = static function ( $title, $user, $action, &$result ) {
	$ns = $title->getNamespace();
	if ( $ns !== NS_FILE && $ns !== NS_FILE_TALK && $ns !== NS_MEDIA ) {
		return true;
	}
	if ( !papaiaIsHidden( $user, $ns, $title->getDBkey() ) ) {
		return true;
	}
	$result = [ 'badaccess-group0' ];
	return false;
};

# Transclusion ({{:Internal:Page}}, msgnw:, raw:, expandtemplates, parse
# with text) bypasses Lockdown: the parser fetches the source without a
# permission check, and the rendered result lands in the shared parser
# cache, where every later reader gets it. A page may therefore transclude
# from a tier only if it lives in that same tier. The rule depends on the
# two titles alone, never on the viewer, so cached output stays correct.
#
# The context title alone is not enough: action=parse, expandtemplates,
# Special:ExpandTemplates and the VisualEditor/REST transforms accept any
# title as context, so a reader outside the tier could pass a tier title and
# transclude from it. Such a request is also refused for a logged-in viewer
# who cannot read the tier. Anonymous and maintenance contexts (job runner,
# CLI) keep the title rule only: they cannot read the wiki at all, and a
# render from there may land in the parser cache, where a viewer-based skip
# would leave tier members with an incomplete page.
function papaiaSkipTierSource( $contextTitle, $sourceTitle ): bool {
	$sourceTier = papaiaTierOf( $sourceTitle );
	if ( $sourceTier === null ) {
		return false;
	}
	if ( papaiaTierOf( $contextTitle ) !== $sourceTier ) {
		return true;
	}
	$viewer = RequestContext::getMain()->getUser();
	return $viewer->isRegistered() && in_array( $sourceTier, papaiaHiddenNamespaces( $viewer ), true );
}

$wgHooks['BeforeParserFetchTemplateRevisionRecord'][] = static function (
	$contextTitle, $title, &$skip, &$revRecord
) {
	if ( papaiaSkipTierSource( $contextTitle, $title ) ) {
		$skip = true;
	}
};

# The same rule for embedded files ([[File:Management-Plan.pdf]], galleries,
# Media: links): outside the file's tier it renders as a missing file, so no
# page or cache entry outside the tier carries its URL, size or metadata.
$wgHooks['BeforeParserFetchFileAndTitle'][] = static function ( $parser, $nt, &$options, &$descQuery ) {
	if ( papaiaSkipTierSource( $parser->getPage(), $nt ) ) {
		$options['broken'] = true;
	}
};

function papaiaNsCondition( string $column, array $hidden ): string {
	return $column . ' NOT IN (' . implode( ',', array_map( 'intval', $hidden ) ) . ')';
}

/**
 * SQL conditions excluding the given hidden tiers: their namespaces, and
 * files whose name carries their prefix (matched as papaiaTierOfTitle does).
 * @return string[]
 */
function papaiaHiddenConds( string $nsColumn, string $titleColumn, array $hidden ): array {
	global $papaiaTiers;
	$conds = [ papaiaNsCondition( $nsColumn, $hidden ) ];
	$names = [];
	foreach ( $hidden as $nsId ) {
		if ( isset( $papaiaTiers[$nsId] ) ) {
			$names[] = strtolower( $papaiaTiers[$nsId]['name'] );
		}
	}
	if ( $names ) {
		$conds[] = "NOT ($nsColumn IN (" . NS_FILE . ',' . NS_FILE_TALK . ')'
			. " AND LOWER(CONVERT($titleColumn USING utf8mb4)) REGEXP '^(" . implode( '|', $names ) . ")_*[-:]')";
	}
	return $conds;
}

# Lockdown guards the pages themselves. Listings that show edit summaries or
# content from many pages at once are filtered here, per viewer.

# Special:RecentChanges, Special:Watchlist, Special:RecentChangesLinked and
# their Atom/RSS feeds.
$wgHooks['ChangesListSpecialPageQuery'][] = static function (
	$name, &$tables, &$fields, &$conds, &$query_options, &$join_conds, $opts
) {
	$hidden = papaiaHiddenNamespaces( RequestContext::getMain()->getUser() );
	if ( $hidden ) {
		$conds = array_merge( $conds, papaiaHiddenConds( 'rc_namespace', 'rc_title', $hidden ) );
	}
};

# Special:NewPages.
$wgHooks['SpecialNewpagesConditions'][] = static function (
	$special, $opts, &$conds, &$tables, &$fields, &$join_conds
) {
	$hidden = papaiaHiddenNamespaces( RequestContext::getMain()->getUser() );
	if ( $hidden ) {
		$conds = array_merge( $conds, papaiaHiddenConds( 'rc_namespace', 'rc_title', $hidden ) );
	}
};

# Special:Contributions.
$wgHooks['ContribsPager::getQueryInfo'][] = static function ( $pager, &$queryInfo ) {
	$hidden = papaiaHiddenNamespaces( $pager->getUser() );
	if ( $hidden ) {
		$queryInfo['conds'] = array_merge( $queryInfo['conds'],
			papaiaHiddenConds( 'page_namespace', 'page_title', $hidden ) );
	}
};

# Special:Log: upload, move and delete entries carry the summary a user gave.
$wgHooks['SpecialLogAddLogSearchRelations'][] = static function ( $type, $request, &$qc ) {
	$hidden = papaiaHiddenNamespaces( RequestContext::getMain()->getUser() );
	if ( $hidden ) {
		$qc = array_merge( $qc, papaiaHiddenConds( 'log_namespace', 'log_title', $hidden ) );
	}
};

# Watchlist mails carry the editor, the time and the edit summary. Anyone can
# watch any title (the API does not check read access), and a member keeps
# their watchlist after leaving a tier group, so the mail is checked against
# the watcher, not the editor.
$wgHooks['SendWatchlistEmailNotification'][] = static function ( $targetUser, $title, $enotif ) {
	return !papaiaIsHidden( $targetUser, $title->getNamespace(), $title->getDBkey() );
};

# Special:Search: drop hits from hidden tiers. Tier namespaces never reach
# the result (Lockdown removes them from the search); files of a hidden tier
# share the File namespace with everything else and are dropped here.
$wgHooks['ShowSearchHit'][] = static function (
	$searchPage, $result, $terms, &$link, &$redirect, &$section, &$extract,
	&$score, &$size, &$date, &$related, &$html
) {
	$title = $result->getTitle();
	if ( $title && papaiaIsHidden( $searchPage->getUser(), $title->getNamespace(), $title->getDBkey() ) ) {
		$html = '';
		return false;
	}
	return true;
};

# Listings built from the link tables of the whole wiki: the targets of links,
# transclusions, file embeds, categories and redirects, external URLs and
# page properties. Each entry names what a page's text points to, not the
# page, so the namespace of a row says nothing about where it came from, and
# a tier page's red links, categories and URLs would show up for everyone.
# Refused to a user with a hidden tier, as a special page, as a query page
# and as an Action API list or generator. BrokenRedirects and DoubleRedirects
# print the target of every redirect, whatever the namespace of its source.
const PAPAIA_LINK_TABLE_PAGES = [
	'Wantedpages', 'Wantedcategories', 'Wantedtemplates', 'Wantedfiles', 'Mostlinked',
	'Mostlinkedcategories', 'Mostlinkedtemplates', 'Mostimages', 'Categories', 'LinkSearch',
	'PagesWithProp', 'Listredirects', 'BrokenRedirects', 'DoubleRedirects',
];
# list=exturlusage and list=pageswithprop report the linking page and are
# filtered with the other query modules below.
const PAPAIA_LINK_TABLE_MODULES = [
	'alllinks', 'alltransclusions', 'allfileusages', 'allcategories', 'allredirects',
];

# File listings without a query hook: description, uploader, size and
# thumbnail of every file at once. Refused to a user with a hidden tier
# rather than shown with tier files; the thumbnails would be refused by
# img_auth.php anyway, the upload summaries would not.
$wgHooks['SpecialPageBeforeExecute'][] = static function ( $special, $subPage ) {
	static $fileListings = [
		'Listfiles', 'Newimages', 'MIMEsearch', 'ListDuplicatedFiles',
		'FileDuplicateSearch', 'Unusedimages', 'Uncategorizedimages',
	];
	if ( in_array( $special->getName(), array_merge( $fileListings, PAPAIA_LINK_TABLE_PAGES ), true )
		&& papaiaHiddenNamespaces( $special->getUser() )
	) {
		throw new PermissionsError( null, [ [ 'badaccess-group0' ] ] );
	}
	return true;
};

# Lookups by content hash: the upload warning "this file is a duplicate of
# ...", prop=duplicatefiles and Special:FileDuplicateSearch name every file
# with the same content. A user outside a tier could otherwise upload a copy
# of a document to learn whether, and under which name, it exists in the
# tier. The local repository leaves out the files of the viewer's hidden
# tiers; maintenance scripts (CLI) see every file.
class PapaiaLocalRepo extends LocalRepo {
	/** @param File[] $files */
	private static function papaiaVisible( array $files ): array {
		if ( MW_ENTRY_POINT === 'cli' ) {
			return $files;
		}
		$user = RequestContext::getMain()->getUser();
		return array_values( array_filter( $files, static function ( $file ) use ( $user ) {
			$title = $file->getTitle();
			return !$title || !papaiaIsHidden( $user, NS_FILE, $title->getDBkey() );
		} ) );
	}

	public function findBySha1( $hash ) {
		return self::papaiaVisible( parent::findBySha1( $hash ) );
	}

	public function findBySha1s( array $hashes ) {
		$result = [];
		foreach ( parent::findBySha1s( $hashes ) as $hash => $files ) {
			$files = self::papaiaVisible( $files );
			if ( $files ) {
				$result[$hash] = $files;
			}
		}
		return $result;
	}
}

# $wgLocalFileRepo gets its dynamic default only after this file; the class
# is swapped once it is set, before the first file lookup.
$wgExtensionFunctions[] = static function () {
	global $wgLocalFileRepo;
	if ( ( $wgLocalFileRepo['class'] ?? null ) === LocalRepo::class ) {
		$wgLocalFileRepo['class'] = PapaiaLocalRepo::class;
	}
};

# The same for deleted files: the upload warning "a file with this content
# was deleted before" names the deleted file. Special:Upload builds its
# upload object through this hook; the action API's upload module is
# handled in APIAfterExecute below.
trait PapaiaUploadWarnings {
	public function checkWarnings( $user = null ) {
		return papaiaFilterUploadWarnings( parent::checkWarnings( $user ),
			$user ?? RequestContext::getMain()->getUser() );
	}
}

class PapaiaUploadFromFile extends UploadFromFile {
	use PapaiaUploadWarnings;
}

class PapaiaUploadFromStash extends UploadFromStash {
	use PapaiaUploadWarnings;
}

class PapaiaUploadFromUrl extends UploadFromUrl {
	use PapaiaUploadWarnings;
}

# $className is null unless another hook claimed the request; File, Stash
# and Url are the core handlers that check warnings.
$wgHooks['UploadCreateFromRequest'][] = static function ( $type, &$className ) {
	if ( $className === null && in_array( $type, [ 'File', 'Stash', 'Url' ], true ) ) {
		$className = 'PapaiaUploadFrom' . $type;
	}
};

/** Blanks a "duplicate-archive" warning that names a file of a hidden tier. */
function papaiaFilterUploadWarnings( array $warnings, $user ): array {
	$name = $warnings['duplicate-archive'] ?? '';
	if ( is_string( $name ) && $name !== ''
		&& papaiaIsHidden( $user, NS_FILE, str_replace( ' ', '_', $name ) )
	) {
		$warnings['duplicate-archive'] = '';
	}
	return $warnings;
}

# Action API query modules (allpages, allimages, recentchanges, logevents,
# usercontribs, allrevisions, search, watchlist, ...): drop result entries
# from hidden tiers after the module ran. Filtering the result rather than
# the SQL covers every module that reports an "ns" field, including those
# that never offer a query hook -- at the cost of short pages, which
# continuation handles.
$wgHooks['APIQueryAfterExecute'][] = static function ( $module ) {
	$user = $module->getUser();
	if ( !papaiaHiddenNamespaces( $user ) ) {
		return;
	}
	$path = [ 'query', $module->getModuleName() ];
	$result = $module->getResult();
	$data = $result->getResultData( $path );
	if ( !is_array( $data ) ) {
		return;
	}
	# Rebuilt rather than unset in place: a list with gaps in its keys would
	# be returned as a JSON object instead of an array (formatversion=2),
	# which breaks clients iterating over it.
	$changed = false;
	$kept = [];
	foreach ( $data as $key => $item ) {
		if ( !is_int( $key ) ) {
			$kept[$key] = $item;
		} elseif ( is_array( $item ) && papaiaIsHiddenEntry( $user, $item ) ) {
			$changed = true;
		} else {
			$kept[] = $item;
		}
	}
	$data = $kept;
	if ( $changed ) {
		$result->addValue( [ 'query' ], $module->getModuleName(), $data,
			ApiResult::OVERRIDE | ApiResult::NO_SIZE_CHECK );
	}
};

# Action API prop modules (prop=revisions, info, ...) attach their data to the
# page entries under query.pages. MediaWiki withholds the content of a page
# the caller cannot read, but not revision metadata such as edit summaries.
# Strip a hidden page down to the fields that only name it.
$wgHooks['APIAfterExecute'][] = static function ( $module ) {
	if ( $module->getModuleName() === 'upload' ) {
		$warnings = $module->getResult()->getResultData( [ 'upload', 'warnings' ] );
		if ( is_array( $warnings ) ) {
			$filtered = papaiaFilterUploadWarnings( $warnings, $module->getUser() );
			if ( $filtered !== $warnings ) {
				$module->getResult()->addValue( [ 'upload' ], 'warnings', $filtered,
					ApiResult::OVERRIDE | ApiResult::NO_SIZE_CHECK );
			}
		}
		return;
	}
	$user = $module->getUser();
	if ( !papaiaHiddenNamespaces( $user ) ) {
		return;
	}
	$result = $module->getResult();
	# redirects=1 (query, parse, purge, ...) follows a redirect without a read
	# check on the page it starts from, and the result then names the target
	# in place of the redirect. Dropping the entry would not help: the target
	# page stays in the result. Refuse the request, as for a hidden page that
	# is asked for by title.
	foreach ( [ [ 'query', 'redirects' ], [ 'parse', 'redirects' ], [ 'redirects' ] ] as $path ) {
		if ( papaiaStartsAtHiddenPage( $user, $result->getResultData( $path ) ) ) {
			$module->dieWithError(
				ApiMessage::create( 'apierror-permissiondenied-generic', 'permissiondenied' ) );
		}
	}
	if ( $module->getModuleName() !== 'query' ) {
		return;
	}
	$pages = $result->getResultData( [ 'query', 'pages' ] );
	if ( !is_array( $pages ) ) {
		return;
	}
	$changed = false;
	foreach ( $pages as $key => $page ) {
		if ( !is_array( $page ) || !papaiaIsHiddenEntry( $user, $page ) ) {
			continue;
		}
		$kept = array_intersect_key( $page, array_flip( [ 'pageid', 'ns', 'title', 'missing', 'invalid' ] ) );
		if ( $kept !== $page ) {
			$pages[$key] = $kept;
			$changed = true;
		}
	}
	if ( $changed ) {
		$result->addValue( [ 'query' ], 'pages', $pages, ApiResult::OVERRIDE | ApiResult::NO_SIZE_CHECK );
	}
};

# Action API export (action=query&export): refuse outright. Full-text search:
# drop hidden namespaces from the requested ones, so a client that searches
# every content namespace (as MCP clients do) still gets the visible
# matches; refuse only when nothing visible is left.
$wgHooks['ApiCheckCanExecute'][] = static function ( $module, $user, &$message ) {
	$hidden = papaiaHiddenNamespaces( $user );
	if ( !$hidden || $module->getModuleName() !== 'query' ) {
		return true;
	}
	$request = $module->getMain()->getRequest();
	if ( $request->getCheck( 'export' ) || $request->getCheck( 'exportnowrap' ) ) {
		$message = ApiMessage::create( 'apierror-permissiondenied-generic', 'permissiondenied' );
		return false;
	}
	# Link-table listings, see PAPAIA_LINK_TABLE_PAGES.
	$lists = array_merge( explode( '|', (string)$request->getVal( 'list', '' ) ),
		[ (string)$request->getVal( 'generator', '' ) ] );
	$queryPages = [ (string)$request->getVal( 'qppage', '' ), (string)$request->getVal( 'gqppage', '' ) ];
	if ( array_intersect( $lists, PAPAIA_LINK_TABLE_MODULES )
		|| ( array_intersect( $lists, [ 'querypage' ] ) && array_intersect( $queryPages, PAPAIA_LINK_TABLE_PAGES ) )
	) {
		$message = ApiMessage::create( 'apierror-permissiondenied-generic', 'permissiondenied' );
		return false;
	}
	foreach ( [ 'srnamespace', 'gsrnamespace' ] as $param ) {
		if ( !$request->getCheck( $param ) ) {
			continue;
		}
		$requested = array_map( 'intval', explode( '|', (string)$request->getVal( $param, '' ) ) );
		$visible = array_values( array_diff( $requested, $hidden ) );
		if ( !$visible ) {
			$message = ApiMessage::create( 'apierror-permissiondenied-generic', 'permissiondenied' );
			return false;
		}
		$request->setVal( $param, implode( '|', $visible ) );
	}
	return true;
};

## ── Group sync from the groups claim ──────────────────────────────────────
# Mapped, not "sync all": only groups that mean something here are touched,
# so Keycloak's housekeeping roles (offline_access, default-roles-*) do not
# show up as wiki groups. Mapped groups are also removed again on login when
# the claim no longer carries them.
# The rule key is the claim name, which OpenIDConnect exposes as an attribute.
$papaiaGroupsClaim = papaiaEnv( 'OIDC_GROUPS_CLAIM', 'groups' );
$papaiaGroupMap = [];
foreach ( $papaiaTiers as $papaiaTier ) {
	foreach ( $papaiaTier['groups'] as $papaiaGroup ) {
		$papaiaGroupMap[$papaiaGroup] = [ $papaiaGroupsClaim => [ $papaiaGroup ] ];
	}
}
$papaiaSysopGroups = papaiaList( papaiaEnv( 'MW_SYSOP_GROUPS', '' ) );
if ( $papaiaSysopGroups ) {
	$papaiaGroupMap['sysop'] = [ $papaiaGroupsClaim => $papaiaSysopGroups ];
	$papaiaGroupMap['bureaucrat'] = [ $papaiaGroupsClaim => $papaiaSysopGroups ];
	$papaiaGroupMap['interface-admin'] = [ $papaiaGroupsClaim => $papaiaSysopGroups ];
}
foreach ( array_keys( $papaiaGroupMap ) as $papaiaGroup ) {
	# Declares the group, so it is listed under Special:ListGroupRights.
	$wgGroupPermissions[$papaiaGroup]['read'] = true;
}

$papaiaOidc = [
	'providerURL' => papaiaRequire( 'OIDC_ISSUER' ),
	'clientID' => papaiaEnv( 'MW_OIDC_CLIENT_ID', 'mediawiki' ),
	'clientsecret' => papaiaRequire( 'KC_MEDIAWIKI_CLIENT_SECRET' ),
	'scope' => [ 'openid', 'profile', 'email' ],
];
$wgPluggableAuth_Config[papaiaEnv( 'MW_LOGIN_BUTTON_LABEL', 'Log in with Keycloak' )] = [
	'plugin' => 'OpenIDConnect',
	'data' => $papaiaOidc,
	'groupsyncs' => $papaiaGroupMap ? [ [
		'type' => 'mapped',
		'map' => $papaiaGroupMap,
	] ] : [],
];

## ── OAuth: per-user sign-in for the MCP server ────────────────────────────
# The MCP server signs each user in through one OAuth 2.0 consumer that the
# entrypoint creates (EnsureOAuthConsumer.php). Every MCP call then runs as
# that user, so the access tiers above apply unchanged. Tokens carry the
# user's wiki identity, not their Keycloak groups: groups follow Keycloak
# only on the next browser login to the wiki (see README, "Access tiers").
wfLoadExtension( 'OAuth' );
$wgMWOAuthCentralWiki = false;
# Only redirects OAuth 1.0a token requests to https; the wiki may run on
# plain http behind a TLS-terminating proxy or on a local test host.
$wgMWOAuthSecureTokenTransfer = str_starts_with( $wgServer, 'https://' );
# Signing key pair for OAuth 2.0 access tokens, generated on first start and
# kept on a volume so tokens survive a container recreate.
$wgOAuth2PrivateKey = '/var/lib/papaia-mediawiki-oauth/oauth2.key';
$wgOAuth2PublicKey = '/var/lib/papaia-mediawiki-oauth/oauth2.pub';
# Consumers are managed by administrators only; every user may review and
# revoke what they authorized (Special:OAuthManageMyGrants).
$wgGroupPermissions['user']['mwoauthproposeconsumer'] = false;
$wgGroupPermissions['user']['mwoauthupdateownconsumer'] = false;
$wgGroupPermissions['user']['mwoauthmanagemygrants'] = true;
foreach ( [ 'mwoauthproposeconsumer', 'mwoauthupdateownconsumer', 'mwoauthmanageconsumer' ] as $papaiaRight ) {
	$wgGroupPermissions['sysop'][$papaiaRight] = true;
}

# Moving is its own grant, "movepage", off by default. The core grants that
# create pages and upload files also carry the move rights, and a move out of
# a tier namespace publishes the page to everyone: a slip a model acting for a
# tier member should not be able to make. Taking the rights out of the core
# grants applies to existing consents as well, without asking users again.
$papaiaMoveRights = [ 'move', 'move-rootuserpages', 'move-subpages', 'move-categorypages', 'movefile',
	'suppressredirect', 'delete-redirect' ];
foreach ( [ 'createeditmovepage', 'uploadeditmovefile' ] as $papaiaGrant ) {
	foreach ( $papaiaMoveRights as $papaiaRight ) {
		unset( $wgGrantPermissions[$papaiaGrant][$papaiaRight] );
	}
}
$wgGrantPermissions['movepage'] = array_fill_keys( $papaiaMoveRights, true );
$wgGrantPermissionGroups['movepage'] = 'page-interaction';
$wgHooks['MessagesPreLoad'][] = static function ( $title, &$message, $code ) {
	# Every language gets the English text; the title carries "/<code>" outside the content language.
	if ( $title === 'Grant-movepage' || str_starts_with( $title, 'Grant-movepage/' ) ) {
		$message = 'Move pages and files';
		return false;
	}
	return true;
};

## ── Misc ──────────────────────────────────────────────────────────────────
$wgShowExceptionDetails = papaiaEnvBool( 'MW_DEBUG', false );
$wgRawHtml = false;
$wgDiff3 = '/usr/bin/diff3';
$wgPingback = false;

## ── Site-specific additions ───────────────────────────────────────────────
foreach ( glob( '/etc/papaia-mediawiki/settings.d/*.php' ) ?: [] as $papaiaExtra ) {
	require_once $papaiaExtra;
}
