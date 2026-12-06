<?php
// WB-11 overlay p0-guard-delay: the publish guard sleeps $wgCimWikiGuardDelayMs after its
// latest-revision read, widening the stale-base window for the race cases (300 ms). Loaded last
// by LocalSettings.php.
$wgCimWikiGuardDelayMs = 300;
