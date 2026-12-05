<?php
// WB-09 stub. WB-11 fills the publish guard for EditFilterMergedContent.

namespace CimWikiGuard;

final class PublishGuard {
	/**
	 * @param mixed ...$args Hook arguments; ignored by the stub.
	 * @return bool Always true in the stub.
	 */
	public static function onEditFilterMergedContent( ...$args ): bool {
		return true;
	}
}
