<?php
// WB-12 namespace fence (D-WB9, contract C3). A member of a fenced group may edit, create or
// move only in the namespaces listed for its groups in $wgCimWikiFence (LocalSettings.php).
// Human groups are not fenced. $wgCimWikiFenceEnabled = false (overlay p0-fence-off) turns the
// fence off so the core-only result can be measured.

namespace CimWikiGuard;

use MediaWiki\MediaWikiServices;

final class NamespaceFence {
	/** Actions the fence checks. Everything else is left to core. */
	private const ACTIONS = [
		'edit', 'create', 'createpage', 'createtalk', 'move', 'move-target', 'upload', 'reupload',
	];

	/**
	 * getUserPermissionsErrors handler. Refuses a checked action on a title outside the namespaces
	 * allowed to the user's fenced groups, and sets the message key and namespace in $result.
	 *
	 * @param \MediaWiki\Title\Title $title
	 * @param \MediaWiki\User\User $user
	 * @param string $action
	 * @param mixed &$result
	 * @return bool false refuses the action; true leaves the decision to core
	 */
	public static function onGetUserPermissionsErrors( $title, $user, $action, &$result ): bool {
		global $wgCimWikiFenceEnabled, $wgCimWikiFence;
		if ( empty( $wgCimWikiFenceEnabled ) || !in_array( $action, self::ACTIONS, true ) ) {
			return true;
		}
		$allowed = self::allowedNamespaces( $user, (array)$wgCimWikiFence );
		$namespace = $title->getNamespace();
		if ( $allowed === null || in_array( $namespace, $allowed, true ) ) {
			return true;
		}
		$result = [ 'cimwiki-fence-refused', $namespace ];
		return false;
	}

	/**
	 * Union of the namespaces of every fenced group the user is in.
	 *
	 * @param \MediaWiki\User\User $user
	 * @param array $fence group name => list of namespace IDs
	 * @return int[]|null null when the user is in no fenced group
	 */
	public static function allowedNamespaces( $user, array $fence ): ?array {
		$groups = MediaWikiServices::getInstance()->getUserGroupManager()->getUserEffectiveGroups( $user );
		$allowed = null;
		foreach ( $fence as $group => $namespaces ) {
			if ( in_array( (string)$group, $groups, true ) ) {
				$merged = array_merge( $allowed ?? [], array_map( 'intval', (array)$namespaces ) );
				$allowed = array_values( array_unique( $merged ) );
			}
		}
		return $allowed;
	}
}
