<?php
// WB-14: upload queue configuration (a). ModerationIntercept handler.
// Returning false bypasses Moderation for the edit (Moderation's ModerationInterceptHook).
// Returning true lets Moderation intercept it as usual.

namespace CimWikiGuard;

final class UploadOnlyModeration {
	/**
	 * Moderation calls this hook before it intercepts a non-skipping user's edit.
	 * Text edits are bypassed while $wgCimWikiModerateEdits is false (the default).
	 * Uploads do not reach this hook; Moderation queues them on its own path.
	 *
	 * @param mixed ...$args Hook arguments (WikiPage, User, Content, summary, ...); not used.
	 * @return bool True to moderate as usual, false to apply the edit at once.
	 */
	public static function onModerationIntercept( ...$args ): bool {
		global $wgCimWikiModerateEdits;
		return (bool)( $wgCimWikiModerateEdits ?? false );
	}
}
