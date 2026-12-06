<?php
// WB-14 piece A: upload queue configuration (a). Loaded last by LocalSettings.php.
// Moderation is on. Ordinary text edits bypass it through the ModerationIntercept
// handler (UploadOnlyModeration) unless the breaker flag is present. Uploads do not
// go through that hook, so they stay queued.

$wgModerationEnable = true;
$wgCimWikiModerateEdits = file_exists( '/cimwiki/flags/breaker' );

// Moderation's skip-moderation right covers edits and uploads. Granted in this overlay only.
foreach ( [ 'trusted', 'moderator', 'sysop', 'import-bot', 'sync-bot' ] as $cimwikiSkipGroup ) {
	$wgGroupPermissions[$cimwikiSkipGroup]['skip-moderation'] = true;
}

// Bot logins carry grants, and a grant only narrows a session's rights. The harness creates
// every role's bot login with the basic grant, so the moderator role's session needs the
// moderation right inside basic for the U7 approval call. Users who lack the right gain nothing.
$wgGrantPermissions['basic']['moderation'] = true;
