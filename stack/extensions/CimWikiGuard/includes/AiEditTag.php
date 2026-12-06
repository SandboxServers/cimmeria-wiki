<?php
// WB-11b AI edit tag (C9 amendment, C3 amendment). Every revision saved by a member of the
// ai-agent group carries the change tag cimwiki-ai, set by the software and not by hand. The tag
// is not a throttle: ai-agent gets no rate cap and no kill switch from this class. Throwaway P0
// stack only.

namespace CimWikiGuard;

use MediaWiki\MediaWikiServices;

final class AiEditTag {
	/** Change tag set on every ai-agent edit. */
	public const TAG = 'cimwiki-ai';

	/** Group whose saves are tagged. */
	private const GROUP = 'ai-agent';

	/**
	 * ListDefinedTags handler. Makes the tag known to MediaWiki.
	 *
	 * @param array &$tags The defined tags
	 * @return bool Always true
	 */
	public static function onListDefinedTags( array &$tags ): bool {
		if ( !in_array( self::TAG, $tags, true ) ) {
			$tags[] = self::TAG;
		}
		return true;
	}

	/**
	 * ChangeTagsListActive handler. Keeps the tag active so it shows in history and recent changes.
	 *
	 * @param array &$tags The active tags
	 * @return bool Always true
	 */
	public static function onChangeTagsListActive( array &$tags ): bool {
		if ( !in_array( self::TAG, $tags, true ) ) {
			$tags[] = self::TAG;
		}
		return true;
	}

	/**
	 * RecentChange_save handler. Adds the tag to the recent-change row of an ai-agent edit. Core
	 * writes that row with the revision id too, so the saved revision carries the tag as well.
	 * This is server-side, so it does not need applychangetags, which ai-agent does not have.
	 * A separate tag row on the revision made before this save would collide with the
	 * (rev, tag) unique key of change_tag and drop the recent-change tag, so no PageSaveComplete
	 * handler is used.
	 *
	 * @param \MediaWiki\RecentChanges\RecentChange $rc The recent change being saved
	 * @return bool Always true
	 */
	public static function onRecentChange_save( $rc ): bool {
		if ( self::isAiPerformer( $rc->getPerformerIdentity() ) ) {
			$rc->addTags( [ self::TAG ] );
		}
		return true;
	}

	/**
	 * Whether a performer is in the ai-agent group.
	 *
	 * @param mixed $performer A UserIdentity, or null
	 * @return bool
	 */
	private static function isAiPerformer( $performer ): bool {
		if ( $performer === null || !$performer->isRegistered() ) {
			return false;
		}
		$groups = MediaWikiServices::getInstance()->getUserGroupManager()
			->getUserEffectiveGroups( $performer );
		return in_array( self::GROUP, $groups, true );
	}
}
