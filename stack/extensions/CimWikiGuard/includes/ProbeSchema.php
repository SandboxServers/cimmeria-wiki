<?php
// WB-18 schema probe (C9). Runs only when $wgCimWikiProbeSchema is set (LocalSettings reads
// CIMWIKI_PROBE_SCHEMA). The probe table is the schema change that a release with
// needs-update-php brings. Throwaway P0 stack only.

namespace CimWikiGuard;

final class ProbeSchema {
	/**
	 * Adds the cimwiki_probe table when the probe flag is on. Otherwise it changes nothing.
	 *
	 * @param mixed ...$args The DatabaseUpdater is the first argument; any others are ignored.
	 * @return bool Always true, so the update chain continues.
	 */
	public static function onLoadExtensionSchemaUpdates( ...$args ): bool {
		global $wgCimWikiProbeSchema;
		$updater = $args[0] ?? null;
		if ( !$wgCimWikiProbeSchema || $updater === null ) {
			return true;
		}
		$updater->addExtensionTable( 'cimwiki_probe', __DIR__ . '/../sql/cimwiki_probe.sql' );
		return true;
	}
}
