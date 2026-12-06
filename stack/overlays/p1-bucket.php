<?php
// WB-16 (P1) overlay: Bucket write isolation. Loaded last by LocalSettings.php.
// Synthetic prototype only. Results are observations, not launch gates.

wfLoadExtension( 'Bucket' );

// Write-enabled namespaces: Record (3022) only (Bucket extension.json, BucketWriteEnabledNamespaces).
// Bucket's defaults enable 0, 2, 4, 6, 12 and 14, so those are set false here.
$wgBucketWriteEnabledNamespaces[0] = false;
$wgBucketWriteEnabledNamespaces[2] = false;
$wgBucketWriteEnabledNamespaces[4] = false;
$wgBucketWriteEnabledNamespaces[6] = false;
$wgBucketWriteEnabledNamespaces[12] = false;
$wgBucketWriteEnabledNamespaces[14] = false;
$wgBucketWriteEnabledNamespaces[3022] = true;

// Prototype only: every account here edits from the loopback address, so the default per-IP and
// newbie edit limits (8 per 60 s) stop the scripted cases before they reach the rights under test.
// A null limit is not accepted by WRStats (window must be positive), so the limit is raised instead.
// A refusal then shows its real reason (namespace protection, fence or rights).
$wgRateLimits['edit']['ip'] = [ 100000, 60 ];
$wgRateLimits['edit']['newbie'] = [ 100000, 60 ];

// Test-only maintenance group p1-maint (WB-16 stack fixture). It models a privileged maintenance path
// that does not exist in production. Only this overlay defines it, and accounts creates its account
// only while p1-bucket is active (stack.ps1 P1MaintRole), so the group is unreachable on any other stack.
// It holds the rights the I4, I5 and I10 cases need and nothing else. The sysop group is unchanged.
$wgGroupPermissions['p1-maint']['editrecord'] = true;
$wgGroupPermissions['p1-maint']['move'] = true;
$wgGroupPermissions['p1-maint']['delete'] = true;
$wgGroupPermissions['p1-maint']['undelete'] = true;
$wgGroupPermissions['p1-maint']['deletedhistory'] = true;
// A bot password grant narrows the user's rights to the grants it selects. The p1-maint bot password
// selects delete, so the delete grant must also carry undelete for the account to restore pages.
$wgGrantPermissions['delete']['undelete'] = true;

// Bucket schema namespace (Bucket:, 9592) edit right: sync-bot through the cimwiki-sync grant, and sysop.
// A bot password grant only narrows the user's own rights, so the sync-bot group needs the right too.
$wgGrantPermissions['cimwiki-sync']['editbucket'] = true;
$wgGroupPermissions['sysop']['editbucket'] = true;
$wgGroupPermissions['sync-bot']['editbucket'] = true;

// Fence (D-WB9): sync-bot may also edit, create or move in the Bucket schema namespace.
$wgCimWikiFence['sync-bot'][] = 9592;

// Bucket's own DB account (WB-16 stack fix). Bucket refuses to save without it. The account is created
// by stack/mariadb/bucket-account.sh; the password comes from state/.env by variable name.
$cimwikiBucketPassword = (string)getenv( 'CIMWIKI_BUCKET_DB_PASSWORD' );
if ( $cimwikiBucketPassword === '' ) {
	throw new \RuntimeException( 'CIMWIKI_BUCKET_DB_PASSWORD is not set. Run stack.ps1 up -Overlay p1-bucket.' );
}
$wgBucketDBuser = 'bucket';
$wgBucketDBpassword = $cimwikiBucketPassword;