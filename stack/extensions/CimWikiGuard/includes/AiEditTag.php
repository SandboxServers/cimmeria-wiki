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
	 * RecentChange_save handler. Adds the tag to the recent-change row of an ai-agent edit. This
	 * is server-side, so it does not need applychangetags, which ai-agent does not have.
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
	 * PageSaveComplete handler. Tags the saved revision itself, so prop=revisions&rvprop=tags
	 * shows the tag as well as recent changes.
	 *
	 * @param mixed ...$args WikiPage, UserIdentity, summary, flags, RevisionRecord, EditResult
	 * @return bool Always true
	 */
	public static function onPageSaveComplete( ...$args ): bool {
		$user = $args[1] ?? null;
		$revisionRecord = $args[4] ?? null;
		if ( $revisionRecord === null || !self::isAiPerformer( $user ) ) {
			return true;
		}
		$revId = (int)$revisionRecord->getId();
		if ( $revId > 0 ) {
			MediaWikiServices::getInstance()->getChangeTagsStore()
				->addTags( [ self::TAG ], null, $revId, null );
		}
		return true;
	}

	/**
	 * ChangeTagsAllowedAdd handler. Removes the tag from the set a user may add by hand, so
	 * action=tag&add=cimwiki-ai is refused for everyone.
	 *
	 * @param array &$allowedTags Tags the user may add
	 * @param array $addTags Tags the request adds
	 * @param mixed $user The acting authority
	 * @return bool Always true; the tag is removed from the allowed set, not refused by error
	 */
	public static function onChangeTagsAllowedAdd( array &$allowedTags, array $addTags, $user ): bool {
		$allowedTags = array_values( array_diff( $allowedTags, [ self::TAG ] ) );
		return true;
	}

	/**
	 * ChangeTagCanDelete handler. Refuses to delete the tag, so it cannot be removed from the
	 * wiki by hand.
	 *
	 * @param string $tag The tag asked about
	 * @param mixed $user The acting user (core passes a User object)
	 * @param mixed &$status The status returned to the caller
	 * @return bool false refuses the deletion for the cimwiki-ai tag; true leaves other tags to core
	 */
	public static function onChangeTagCanDelete( $tag, $user, &$status ): bool {
		if ( $tag !== self::TAG ) {
			return true;
		}
		$status = \MediaWiki\Status\Status::newFatal(
			'cimwiki-publishguard-refused',
			'the AI edit tag is set by the software and cannot be deleted'
		);
		return false;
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
