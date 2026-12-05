<?php
// WB-09 stub. WB-18 fills the schema probe, which runs only when CIMWIKI_PROBE_SCHEMA is set.

namespace CimWikiGuard;

final class ProbeSchema {
	/**
	 * @param mixed ...$args Hook arguments; ignored by the stub.
	 * @return bool Always true in the stub.
	 */
	public static function onLoadExtensionSchemaUpdates( ...$args ): bool {
		return true;
	}
}
