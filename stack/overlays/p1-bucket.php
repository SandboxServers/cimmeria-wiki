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

// The sysop bot password carries the createeditmovepage grant but not delete. A grant narrows the
// user's own rights, so the grant must include delete and undelete for the sysop group to delete
// and restore pages. Only groups that already hold delete (sysop) gain anything from this.
$wgGrantPermissions['createeditmovepage']['delete'] = true;
$wgGrantPermissions['createeditmovepage']['undelete'] = true;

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