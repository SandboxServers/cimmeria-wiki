<?php
// WB-11 publish guard (contract C9). An ai-agent edit is saved only when its summary carries
// [cimwiki-publish sha256=<64 hex> base=<int|new>], the SHA-256 of the text to be saved equals
// the tag hash, and the latest revision equals base. Other editors are not checked. The tag is the
// publisher's own hash of the text it sent; it is not an approval.

namespace CimWikiGuard;

use MediaWiki\Content\Content;
use MediaWiki\Context\IContextSource;
use MediaWiki\MediaWikiServices;
use MediaWiki\Status\Status;
use MediaWiki\User\User;
use Wikimedia\Rdbms\IDBAccessObject;

final class PublishGuard {
	private const GROUP = 'ai-agent';
	private const TAG = '/\[cimwiki-publish sha256=([0-9a-f]{64}) base=(new|[0-9]+)\]/';

	/**
	 * EditFilterMergedContent handler. Refuses an ai-agent edit that fails the stale-base or hash
	 * check, and sets the refusal reason in the status.
	 *
	 * @param IContextSource $context
	 * @param Content $content text about to be saved
	 * @param Status $status
	 * @param string $summary edit summary including the publish tag
	 * @param User $user
	 * @param bool $minoredit
	 * @return bool true lets the save continue; false refuses it
	 */
	public static function onEditFilterMergedContent(
		IContextSource $context, Content $content, Status $status, $summary, User $user, $minoredit
	): bool {
		$groups = MediaWikiServices::getInstance()->getUserGroupManager()->getUserEffectiveGroups( $user );
		if ( !in_array( self::GROUP, $groups, true ) ) {
			return true;
		}
		$title = $context->getTitle();
		$received = hash( 'sha256', $content->serialize() );
		$tag = self::parseTag( (string)$summary );
		$latestRev = MediaWikiServices::getInstance()->getRevisionLookup()
			->getRevisionByTitle( $title, 0, IDBAccessObject::READ_LATEST );
		$latest = $latestRev ? $latestRev->getId() : null;
		$delayMs = (int)( $GLOBALS['wgCimWikiGuardDelayMs'] ?? 0 );
		if ( $delayMs > 0 ) {
			usleep( $delayMs * 1000 );
		}
		$reason = self::refusal( $tag, $received, $latest );
		wfDebugLog( 'CimWikiGuard', json_encode( [
			'title' => $title ? $title->getPrefixedText() : null,
			'received_sha256' => $received,
			'sent_sha256' => $tag['sha256'] ?? null,
			'latest' => $latest,
			'base' => $tag['base'] ?? null,
			'decision' => $reason === null ? 'allow' : 'refuse',
		] ) );
		if ( $reason === null ) {
			return true;
		}
		$status->fatal( 'cimwiki-publishguard-refused', $reason );
		return false;
	}

	/**
	 * The last publish tag in the summary, or null when there is none or it is malformed.
	 *
	 * @return array{sha256: string, base: string}|null
	 */
	private static function parseTag( string $summary ): ?array {
		if ( preg_match_all( self::TAG, $summary, $matches, PREG_SET_ORDER ) < 1 ) {
			return null;
		}
		$last = $matches[count( $matches ) - 1];
		return [ 'sha256' => $last[1], 'base' => $last[2] ];
	}

	/**
	 * @return string|null the refusal reason, or null when the save may continue
	 */
	private static function refusal( ?array $tag, string $received, ?int $latest ): ?string {
		if ( $tag === null ) {
			return 'the summary has no valid publish tag';
		}
		if ( $tag['sha256'] !== $received ) {
			return 'the text to save does not match the tag hash';
		}
		$baseOk = $tag['base'] === 'new' ? $latest === null : $latest === (int)$tag['base'];
		if ( !$baseOk ) {
			return 'the page changed after the base revision';
		}
		return null;
	}
}
