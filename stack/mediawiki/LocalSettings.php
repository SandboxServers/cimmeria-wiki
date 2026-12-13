<?php
// Throwaway P0/P1 stack settings. Loopback only. Secrets come from the environment.
// Rights, namespaces and fence follow the WB-09 packet (C3, D-WB7..D-WB12).
if ( !defined( 'MEDIAWIKI' ) ) {
	exit;
}

## Site and database. Missing secrets stop the load: no silent empty key or password.
foreach ( [ 'CIMWIKI_SECRET_KEY', 'CIMWIKI_DB_PASSWORD' ] as $cimwikiRequiredEnv ) {
	if ( (string)getenv( $cimwikiRequiredEnv ) === '' ) {
		throw new \RuntimeException( "$cimwikiRequiredEnv is not set. Run stack.ps1 up to write state/.env." );
	}
}
$wgSitename = 'CimWiki P0';
$wgMetaNamespace = 'CimWiki';
$wgServer = getenv( 'CIMWIKI_SERVER' ) ?: 'http://127.0.0.1';
$wgScriptPath = '';
// Pretty URLs: the public proxy rewrites non-file paths to /index.php, so articles resolve at /Page_Name.
$wgArticlePath = '/$1';
$wgLanguageCode = 'en';
$wgSecretKey = getenv( 'CIMWIKI_SECRET_KEY' ) ?: '';
$wgDBtype = 'mysql';
$wgDBserver = 'db';
$wgDBname = 'wiki';
$wgDBuser = 'wiki';
$wgDBpassword = getenv( 'CIMWIKI_DB_PASSWORD' ) ?: '';
$wgDBprefix = '';

## Uploads: images only, generated in code by tests, never copied from a URL
$wgEnableUploads = true;
$wgFileExtensions = [ 'png', 'jpg', 'jpeg', 'webp' ];
$wgAllowCopyUploads = false;
$wgUseRCPatrol = true;

## Content models and autopatrol
$wgNamespaceContentModels[3024] = CONTENT_MODEL_JSON;
$wgGroupPermissions['autoconfirmed']['autopatrol'] = true;
$wgCimWikiProbeSchema = (bool)getenv( 'CIMWIKI_PROBE_SCHEMA' );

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

## Groups (C3). p0-autoconfirm carries no rights; it only feeds autoconfirmed (D-WB12).
$wgGroupPermissions['p0-autoconfirm'] = [];
$wgAutopromote['autoconfirmed'] = [ APCOND_INGROUPS, 'p0-autoconfirm' ];

$wgGroupPermissions['trusted']['upload'] = true;
$wgGroupPermissions['trusted']['reupload'] = true;
$wgGroupPermissions['trusted']['patrol'] = true;
$wgGroupPermissions['trusted']['autopatrol'] = true;
$wgGroupPermissions['trusted']['skip-moderation'] = true;

$wgGroupPermissions['moderator']['patrol'] = true;
$wgGroupPermissions['moderator']['rollback'] = true;
$wgGroupPermissions['moderator']['block'] = true;
$wgGroupPermissions['moderator']['moderation'] = true;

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

## Grants (D-WB11): bot passwords get custom rights only through these grants.
$wgGrantPermissions['cimwiki-records']['editrecord'] = true;
$wgGrantPermissions['cimwiki-review']['editreview'] = true;
$wgGrantPermissions['cimwiki-agentpages']['editagentpages'] = true;
$wgGrantPermissions['cimwiki-sync']['editsync'] = true;
$wgGrantPermissions['cimwiki-sync']['editinterface'] = true;
$wgGrantPermissions['cimwiki-sync']['editsitecss'] = true;
$wgGrantPermissions['cimwiki-sync']['editsitejson'] = true;
## Test-stack only: sysop seeding (3004, 3006, 3014) runs through the sysop bot password.
$wgGrantPermissions['cimwiki-generated']['editgenerated'] = true;
$wgGrantPermissionGroups['cimwiki-records'] = 'cimwiki';
$wgGrantPermissionGroups['cimwiki-review'] = 'cimwiki';
$wgGrantPermissionGroups['cimwiki-agentpages'] = 'cimwiki';
$wgGrantPermissionGroups['cimwiki-sync'] = 'cimwiki';
$wgGrantPermissionGroups['cimwiki-generated'] = 'cimwiki';

## Throwaway test stack only: the matrix creates many pages per minute from
## the bot accounts, so wiki-side rate limits are disabled here. Not for any live wiki.
## Applied only when CIMWIKI_SERVER is a loopback URL (stack.ps1 writes it); any other
## or unset server keeps the default limits.
$cimwikiServerEnv = (string)getenv( 'CIMWIKI_SERVER' );
if ( preg_match( '#^http://127\.0\.0\.1(:\d+)?$#', $cimwikiServerEnv ) === 1 ) {
	$wgRateLimits = [];
}

## Permission fence (D-WB9). Human groups are not fenced.
$wgCimWikiFenceEnabled = true;
$wgCimWikiFence = [
	'import-bot' => [ 3022, 0, 3000, 3002, 3008, 3010, 3012 ],
	'sync-bot' => [ 8, 10, 828, 3018 ],
	'feedback-bot' => [ 3020 ],
	'ai-agent' => [ 0, 3000, 3002, 3008, 3010, 3012, 3016, 3024, 4, 12 ],
];

## Extensions. Bucket is not loaded here; the WB-16 overlay loads it.
$wgModerationEnable = false;
wfLoadExtension( 'Moderation' );
wfLoadExtension( 'Scribunto' );
wfLoadExtension( 'CimWikiGuard' );
$wgDebugLogGroups['CimWikiGuard'] = '/cimwiki/logs/guard.log';

// The base image ships the Vector skin but does not enable it, and the drills never rendered HTML.
wfLoadSkin( 'Vector' );
$wgDefaultSkin = 'vector-2022';

## Flags written by the stack script (D-WB7, D-WB8).
// Baseline: writes stay open until state/flags/deploy-mode exists (a later packet writes it).
// With no flag present this is the open baseline, not a rights result.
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

## Opt-in overlays, one file per experiment. Loaded last.
foreach ( glob( '/cimwiki/overlays/*.php' ) ?: [] as $cimwikiOverlay ) {
	require $cimwikiOverlay;
}
