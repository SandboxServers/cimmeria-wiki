<?php
// WB-09 stub. WB-14 fills the upload-only moderation hook.

namespace CimWikiGuard;

final class UploadOnlyModeration {
	/**
	 * @param mixed ...$args Hook arguments; ignored by the stub.
	 * @return bool Always true in the stub.
	 */
	public static function onModerationIntercept( ...$args ): bool {
		return true;
	}
}
