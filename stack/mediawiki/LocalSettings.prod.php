<?php
// Production MediaWiki settings (LR-03, LR-10). Baked into the web image at
// /var/www/html/LocalSettings.prod.php by stack/mediawiki/Dockerfile. The colo host
// stub requires this file, so every setting lives here, inside the image.
// Secrets come only from the environment (CIMWIKI_* names, set by compose from the
// root-only host .env). No secret value is written in this file.
// Not allowed here: the P0 LocalSettings.php, its overlay loader, any cimwiki-* grant,
// any P0 autoconfirm group. The static test in tests/unit/test_prod_settings.py checks these.
if ( !defined( 'MEDIAWIKI' ) ) {
	exit;
}

## Required values. An empty value stops the load: no silent empty key, password or server.
foreach ( [ 'CIMWIKI_SERVER', 'CIMWIKI_SECRET_KEY', 'CIMWIKI_DB_PASSWORD' ] as $cimwikiRequiredEnv ) {
	if ( (string)getenv( $cimwikiRequiredEnv ) === '' ) {
		throw new \RuntimeException( "$cimwikiRequiredEnv is not set. Compose supplies it from the host .env." );
	}
}
if ( strpos( (string)getenv( 'CIMWIKI_SERVER' ), 'https://' ) !== 0 ) {
	throw new \RuntimeException( 'CIMWIKI_SERVER must be an https:// URL behind the public proxy.' );
}
// Cookies only over TLS. Do not rely on 'detect', which depends on X-Forwarded-Proto.
$wgCookieSecure = true;

## Site and database
// Owner decision D14: the site is "Cimmeria Wiki", and its project namespace is "Project".
$wgSitename = 'Cimmeria Wiki';
$wgMetaNamespace = 'Project';
$wgServer = getenv( 'CIMWIKI_SERVER' );
$wgScriptPath = '';
// Pretty URLs: the public proxy rewrites non-file paths to /index.php, so articles resolve at /Page_Name.
$wgArticlePath = '/$1';
$wgLanguageCode = 'en';
// HTTPS is enforced at the public proxy, not by MediaWiki. TLS ends at the proxy, which sends
// X-Forwarded-Proto: https on every request. CIMWIKI_SERVER must be an https:// URL (checked above),
// so $wgServer and every canonical link are https.
// $wgForceHTTPS is deliberately NOT set. With it on, MediaWiki redirects every plain-HTTP request to
// CIMWIKI_SERVER, including the in-container health checks (the web healthcheck in compose.yaml and
// http_ok in post-update.sh, which call http://localhost and accept only HTTP 200). They would fail
// and the deploy would stop in deploy-mode. LR-03 fix; see deploy/colo/README.md.
// Do not announce the software version in response headers, and remove the PHP header.
$wgShowVersionInHTTPHeader = false;
// Readers get no stack traces and no development warnings.
$wgShowExceptionDetails = false;
$wgDevelopmentWarnings = false;
// Readers cannot add site-wide CSS or JavaScript through user pages.
$wgAllowUserCss = false;
$wgAllowUserJs = false;
if ( function_exists( 'header_remove' ) ) {
	header_remove( 'X-Powered-By' );
}
## Public read-facing policy (LR-10): licence, email, cookies, debug output, robots.
// Licence footer: CC BY-SA 4.0. The icon ships in the pinned image (resources/assets/licenses), and $wgScriptPath is ''.
// $wgRightsPage stays unset until Project:Copyrights (LR-40) is published, then a one-line follow-up sets it (D-10b).
$wgRightsUrl = 'https://creativecommons.org/licenses/by-sa/4.0/';
$wgRightsText = 'Creative Commons Attribution-ShareAlike 4.0 International';
$wgRightsIcon = '/resources/assets/licenses/cc-by-sa.png';
// Email is off at launch (D9). No mail transport is configured.
$wgEnableEmail = false;
$wgEnableUserEmail = false;
// Cookies are not readable by page scripts. Lax still sends the session cookie on the top-level redirect back from an OAuth provider (D3).
$wgCookieHttpOnly = true;
$wgCookieSameSite = 'Lax';
// Debug output off for readers. Each name is in the config schema of the pinned 1.47 image.
$wgDebugToolbar = false;
$wgShowDebug = false;
$wgDebugComments = false;
$wgDebugLogFile = '';
$wgDebugDumpSql = false;
// noindex until LR-99 removes it (D-10d). Needed before any AI page goes live; this file survives the LR-91 stub swap.
$wgDefaultRobotPolicy = 'noindex,nofollow';
$wgSecretKey = getenv( 'CIMWIKI_SECRET_KEY' ) ?: '';
$wgDBtype = 'mysql';
$wgDBserver = 'db';
$wgDBname = 'wiki';
$wgDBuser = 'wiki';
$wgDBpassword = getenv( 'CIMWIKI_DB_PASSWORD' ) ?: '';
$wgDBprefix = '';

## Uploads: images only. Copy uploads from a URL stay off.
$wgEnableUploads = true;
$wgFileExtensions = [ 'png', 'jpg', 'jpeg', 'webp' ];
$wgAllowCopyUploads = false;
$wgUseRCPatrol = true;

## Content models
$wgNamespaceContentModels[3024] = CONTENT_MODEL_JSON;

## Namespaces (C3). Talk namespaces are the odd IDs above each subject.
$wgExtraNamespaces[3000] = 'Lore';
$wgExtraNamespaces[3001] = 'Lore_talk';
$wgExtraNamespaces[3002] = 'Guide';
$wgExtraNamespaces[3003] = 'Guide_talk';
$wgExtraNamespaces[3004] = 'Transcript';
$wgExtraNamespaces[3005] = 'Transcript_talk';
$wgExtraNamespaces[3006] = 'Data';
$wgExtraNamespaces[3007] = 'Data_talk';
$wgExtraNamespaces[3008] = 'RE';
$wgExtraNamespaces[3009] = 'RE_talk';
$wgExtraNamespaces[3010] = 'Dev';
$wgExtraNamespaces[3011] = 'Dev_talk';
$wgExtraNamespaces[3012] = 'Archive';
$wgExtraNamespaces[3013] = 'Archive_talk';
$wgExtraNamespaces[3014] = 'Update';
$wgExtraNamespaces[3015] = 'Update_talk';
$wgExtraNamespaces[3016] = 'Agent';
$wgExtraNamespaces[3017] = 'Agent_talk';
$wgExtraNamespaces[3018] = 'Calculator';
$wgExtraNamespaces[3019] = 'Calculator_talk';
$wgExtraNamespaces[3020] = 'Feedback';
$wgExtraNamespaces[3021] = 'Feedback_talk';
$wgExtraNamespaces[3022] = 'Record';
$wgExtraNamespaces[3023] = 'Record_talk';
$wgExtraNamespaces[3024] = 'Review';
$wgExtraNamespaces[3025] = 'Review_talk';
// Robots (LR-10 B1): __INDEX__ and __NOINDEX__ in a page cannot override the site robot policy above.
// The list covers core namespaces 0-15, 828, 829 and every namespace added above, so no page can opt out of noindex.
$wgExemptFromUserRobotsControl = array_merge( range( 0, 15 ), [ 828, 829 ], array_keys( $wgExtraNamespaces ) );

## Protection by namespace (C3). Content namespaces stay open to anyone who can edit.
$wgNamespaceProtection[NS_MEDIAWIKI] = [ 'editinterface' ];
$wgNamespaceProtection[NS_TEMPLATE] = [ 'editsync' ];
$wgNamespaceProtection[828] = [ 'editsync' ];
$wgNamespaceProtection[3004] = [ 'editgenerated' ];
$wgNamespaceProtection[3006] = [ 'editgenerated' ];
$wgNamespaceProtection[3014] = [ 'editgenerated' ];
$wgNamespaceProtection[3016] = [ 'editagentpages' ];
$wgNamespaceProtection[3018] = [ 'editsync' ];
$wgNamespaceProtection[3022] = [ 'editrecord' ];
$wgNamespaceProtection[3024] = [ 'editreview' ];

## Containment (LR-03 fix). Anonymous and logged-in readers get no write, upload or account rights here.
## Later packets (moderation/accounts, LR-11 onward) open accounts and uploads deliberately, in their own settings and tests.
## Opening accounts is blocked until [include:client-ip] lands: createaccount stays false until then.
$wgGroupPermissions['*']['edit'] = false;
$wgGroupPermissions['*']['createpage'] = false;
$wgGroupPermissions['*']['createtalk'] = false;
$wgGroupPermissions['*']['upload'] = false;
$wgGroupPermissions['*']['writeapi'] = false;
$wgGroupPermissions['*']['createaccount'] = false;
$wgGroupPermissions['user']['upload'] = false;
$wgGroupPermissions['user']['reupload'] = false;
$wgGroupPermissions['user']['reupload-shared'] = false;
$wgGroupPermissions['user']['createaccount'] = false;

## Groups. Autoconfirmed uses the MediaWiki default promotion; no extra group feeds it.
// Group 'trusted' holds upload and reupload while $wgEnableUploads is true. It must stay empty until the
// moderation/accounts packet decides who joins it. Do not add a user to it before then.
$wgGroupPermissions['trusted']['upload'] = true;
$wgGroupPermissions['trusted']['reupload'] = true;
$wgGroupPermissions['trusted']['patrol'] = true;
$wgGroupPermissions['trusted']['autopatrol'] = true;

$wgGroupPermissions['moderator']['patrol'] = true;
$wgGroupPermissions['moderator']['rollback'] = true;
$wgGroupPermissions['moderator']['block'] = true;

$wgGroupPermissions['sysop']['editgenerated'] = true;
$wgGroupPermissions['sysop']['editagentpages'] = true;
$wgGroupPermissions['sysop']['editsync'] = true;

$wgGroupPermissions['import-bot']['bot'] = true;
$wgGroupPermissions['import-bot']['edit'] = true;
$wgGroupPermissions['import-bot']['createpage'] = true;
$wgGroupPermissions['import-bot']['editrecord'] = true;

$wgGroupPermissions['sync-bot']['bot'] = true;
$wgGroupPermissions['sync-bot']['edit'] = true;
$wgGroupPermissions['sync-bot']['createpage'] = true;
$wgGroupPermissions['sync-bot']['editsync'] = true;
$wgGroupPermissions['sync-bot']['editinterface'] = true;
$wgGroupPermissions['sync-bot']['editsitecss'] = true;
$wgGroupPermissions['sync-bot']['editsitejson'] = true;

$wgGroupPermissions['feedback-bot']['edit'] = true;
$wgGroupPermissions['feedback-bot']['createpage'] = true;

$wgGroupPermissions['ai-agent']['edit'] = true;
$wgGroupPermissions['ai-agent']['createpage'] = true;
$wgGroupPermissions['ai-agent']['editagentpages'] = true;
$wgGroupPermissions['ai-agent']['editreview'] = true;
$wgGroupPermissions['ai-agent']['noratelimit'] = true;

$wgRevokePermissions['ai-agent'] = [
	'move' => true,
	'delete' => true,
	'block' => true,
	'protect' => true,
	'editinterface' => true,
	'editsitecss' => true,
	'editsitejs' => true,
	'autopatrol' => true,
	'rollback' => true,
	'upload' => true,
	'applychangetags' => true,
];
$wgRevokePermissions['import-bot'] = [
	'move' => true,
	'delete' => true,
	'upload' => true,
];

## Permission fence (D-WB9). Human groups are not fenced.
$wgCimWikiFenceEnabled = true;
$wgCimWikiFence = [
	'import-bot' => [ 3022, 0, 3000, 3002, 3008, 3010, 3012 ],
	'sync-bot' => [ 8, 10, 828, 3018 ],
	'feedback-bot' => [ 3020 ],
	'ai-agent' => [ 0, 3000, 3002, 3008, 3010, 3012, 3016, 3024, 4, 12 ],
];

## Extensions. Only the ones the public wiki runs now.
wfLoadExtension( 'Scribunto' );
wfLoadExtension( 'CimWikiGuard' );

## Anti-abuse (LR-13). The extensions are bundled in the pinned image (versions.lock.json, bundled_extensions).
## This block loads them and sets safe defaults. It adds no grant except skipcaptcha for named groups, inside the captcha block. Readers get no filter or log rights (see below).
// LR-13 anti-abuse begin
wfLoadExtension( 'AbuseFilter' );
wfLoadExtension( 'SpamBlacklist' );
wfLoadExtension( 'TitleBlacklist' );
wfLoadExtension( 'Nuke' );
// CAPTCHA (ConfirmEdit with QuestyCaptcha). The question and answer are secret-store values, read only here.
// Both must be non-empty. When either is unset, ConfirmEdit is not loaded and no captcha runs. Account opening
// stays blocked until both are set and [include:client-ip] lands (createaccount stays false above).
$cimwikiCaptchaQuestion = (string)getenv( 'CIMWIKI_CAPTCHA_QUESTION' );
$cimwikiCaptchaAnswer = (string)getenv( 'CIMWIKI_CAPTCHA_ANSWER' );
if ( $cimwikiCaptchaQuestion !== '' && $cimwikiCaptchaAnswer !== '' ) {
	wfLoadExtension( 'ConfirmEdit' );
	wfLoadExtension( 'ConfirmEdit/QuestyCaptcha' );
	// Format from includes/QuestyCaptcha/QuestyCaptcha.php in the pinned image: a list of question and answer pairs.
	$wgCaptchaClass = 'QuestyCaptcha';
	$wgCaptchaQuestions = [ [ 'question' => $cimwikiCaptchaQuestion, 'answer' => $cimwikiCaptchaAnswer ] ];
	// Trigger keys as in the ConfirmEdit README of the pinned image. Edits, creates, account creation and failed logins get the captcha.
	$wgCaptchaTriggers = [ 'edit' => true, 'create' => true, 'sendemail' => false, 'addurl' => true, 'createaccount' => true, 'badlogin' => true ];
	// skipcaptcha is not a reader right and gives anonymous or ordinary users nothing. These automation and staff
	// groups skip the captcha on web and API edits. '*' and 'user' never get it. Set here, inside the captcha block only.
	$wgGroupPermissions['sync-bot']['skipcaptcha'] = true;
	$wgGroupPermissions['import-bot']['skipcaptcha'] = true;
	$wgGroupPermissions['feedback-bot']['skipcaptcha'] = true;
	$wgGroupPermissions['ai-agent']['skipcaptcha'] = true;
	$wgGroupPermissions['moderator']['skipcaptcha'] = true;
	$wgGroupPermissions['trusted']['skipcaptcha'] = true;
}
// No central filter database: no filter set is fetched from another wiki.
$wgAbuseFilterCentralDB = false;
// Safe actions only: warn, disallow and tag. Block, block-autopromote, range block, degroup and throttle stay off.
$wgAbuseFilterActions = [ 'throttle' => false, 'warn' => true, 'disallow' => true, 'blockautopromote' => false, 'block' => false, 'rangeblock' => false, 'degroup' => false, 'tag' => true ];
// Local lists only: the on-wiki MediaWiki page. No remote URL is fetched.
// This version of SpamBlacklist reads $wgBlacklistSettings['spam']['files'], not $wgSpamBlacklistFiles. Empty means no remote list.
$wgTitleBlacklistSources = [ [ 'type' => 'localpage', 'src' => 'MediaWiki:Titleblacklist' ] ];
$wgBlacklistSettings = [ 'spam' => [ 'files' => [] ] ];
// Readers get no filter or log rights. Anonymous ('*') and logged-in ('user') users must not see filter patterns or logs.
// The extensions give '*' abusefilter-view and abusefilter-log. 'user' also gets the blocked-domain log and the spam-hit log.
// Sysop keeps the extension defaults. These revokes run after the loads above, so they hold in file order.
$wgGroupPermissions['*']['abusefilter-view'] = false;
$wgGroupPermissions['*']['abusefilter-log'] = false;
$wgGroupPermissions['user']['abusefilter-view'] = false;
$wgGroupPermissions['user']['abusefilter-log'] = false;
$wgGroupPermissions['user']['abusefilter-blocked-external-domains-log'] = false;
$wgGroupPermissions['user']['spamblacklistlog'] = false;
// LR-13 anti-abuse end

## Skin: Vector is an interim load, as in the P0 base file.
wfLoadSkin( 'Vector' );
$wgDefaultSkin = 'vector-2022';

## INCLUDE POINTS for later packets. Each one is a marker comment only and sets nothing yet.
## A packet that fills one in keeps every secret in getenv( 'CIMWIKI_...' ) and passes the LR-03 static test.
## [include:moderation]      moderation extension: load and its settings go here.
## [include:rate-limits]     wiki-side rate limits go here. The defaults apply until then.
## [include:client-ip]       trusted proxy and real client IP settings go here.

## Flags written by the stack script (D-WB7, D-WB8). Same flag files as the P0 base.
// No flag present means the open baseline. A deploy-mode flag stops human, ai and feedback writes.
$cimwikiFlagDir = '/cimwiki/flags';
if ( is_file( "$cimwikiFlagDir/deploy-mode" ) ) {
	// Deploy mode: human, ai and feedback writes stop. import-bot and sync-bot keep theirs.
	$cimwikiDeployGroups = [ '*', 'user', 'autoconfirmed', 'trusted', 'moderator', 'sysop', 'ai-agent', 'feedback-bot' ];
	$cimwikiDeployRights = [ 'edit', 'createpage', 'createtalk', 'upload', 'reupload', 'move', 'createaccount' ];
	foreach ( $cimwikiDeployGroups as $cimwikiGroup ) {
		foreach ( $cimwikiDeployRights as $cimwikiRight ) {
			$wgGroupPermissions[$cimwikiGroup][$cimwikiRight] = false;
		}
	}
	$wgSiteNotice = 'Deploy in progress. Editing is paused.';
}
if ( is_file( "$cimwikiFlagDir/read-only" ) ) {
	$cimwikiReadOnlyLines = file( "$cimwikiFlagDir/read-only", FILE_IGNORE_NEW_LINES );
	$wgReadOnly = trim( (string)( $cimwikiReadOnlyLines[0] ?? 'Read-only for maintenance.' ) );
}
