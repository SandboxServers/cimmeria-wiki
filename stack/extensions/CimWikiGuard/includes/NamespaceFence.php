<?php
// WB-09 stub. WB-12 fills the namespace fence for getUserPermissionsErrors.

namespace CimWikiGuard;

final class NamespaceFence {
	/**
	 * @param mixed ...$args Hook arguments; ignored by the stub.
	 * @return bool Always true in the stub.
	 */
	public static function onGetUserPermissionsErrors( ...$args ): bool {
		return true;
	}
}
