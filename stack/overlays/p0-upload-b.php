<?php
// WB-15 piece B: upload queue configuration (b). Loaded last by LocalSettings.php.
// Moderation is scoped to the File namespace. Uploads in NS_FILE are queued. Text edits in
// every other namespace are not moderated: Moderation's canSkip check (util/ModerationCanSkip.php)
// returns before the ModerationIntercept hook runs, so UploadOnlyModeration is not reached.
// Edits to File description pages (NS_FILE) are queued, because NS_FILE is in the list.
//
// Breaker (fail closed): while /cimwiki/flags/breaker exists the list is empty. In Moderation an
// empty $wgModerationOnlyInNamespaces means every namespace is moderated (the same util file:
// the restriction applies only when the list is non-empty), so all edits and uploads queue.
// Read per request: LocalSettings.php runs for each request, so setting or clearing the flag
// takes effect on the next request.
//
// $wgCimWikiModerateEdits = true: UploadOnlyModeration returns true, so Moderation intercepts
// whatever reaches the hook. It is never bypassed under this configuration.

$wgModerationEnable = true;
$wgCimWikiModerateEdits = true;
$wgModerationOnlyInNamespaces = file_exists( '/cimwiki/flags/breaker' ) ? [] : [ NS_FILE ];

// Moderation's skip-moderation right covers edits and uploads. Granted in this overlay only.
foreach ( [ 'trusted', 'moderator', 'sysop', 'import-bot', 'sync-bot' ] as $cimwikiSkipGroup ) {
	$wgGroupPermissions[$cimwikiSkipGroup]['skip-moderation'] = true;
}

// Bot logins carry grants, and a grant only narrows a session's rights. The harness creates
// every role's bot login with the basic grant, so the moderator role's session needs the
// moderation right inside basic for the U7 approval call. Users who lack the right gain nothing.
$wgGrantPermissions['basic']['moderation'] = true;
