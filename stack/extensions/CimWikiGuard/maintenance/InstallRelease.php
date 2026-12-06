<?php
// WB-18b release install (contract C10, Further rulings). Run by post-update.sh as www-data:
//   php maintenance/run.php CimWikiGuard:InstallRelease
// Reads /cimwiki/release/bundle.json and data-export.json. Each file must match the SHA-256 that the
// image carries in CIMWIKI_BUNDLE_SHA256 / CIMWIKI_DATA_SHA256. Every page is permission-checked and
// validated before the first write, so a preflight refusal writes nothing. A refusal after the first
// write (a save that does not read back) leaves the pages saved before it in place. Then the pages that differ are
// written: bundle pages as the sync bot, Record: pages as the import bot, and last the release page
// MediaWiki:Cimwiki-release.json as the sync bot. Pages already equal to the baked text are skipped.
// Exit 1 on any refusal.

require_once __DIR__ . '/../../../maintenance/Maintenance.php';

use MediaWiki\CommentStore\CommentStoreComment;
use MediaWiki\MediaWikiServices;
use MediaWiki\Revision\SlotRecord;
use MediaWiki\User\User;

class InstallRelease extends Maintenance {
	private const BUNDLE_PATH = '/cimwiki/release/bundle.json';
	private const DATA_PATH = '/cimwiki/release/data-export.json';
	private const RELEASE_PAGE = 'MediaWiki:Cimwiki-release.json';
	private const BUNDLE_NAMESPACES = [ 'Template', 'Module', 'MediaWiki' ];
	private const DATA_NAMESPACES = [ 'Record' ];

	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Installs the baked release bundle and data export (WB-18b).' );
	}

	public function execute() {
		$services = MediaWikiServices::getInstance();
		$syncUser = $this->botUser( 'CIMWIKI_SYNC_BOT_USER' );
		$importUser = $this->botUser( 'CIMWIKI_IMPORT_BOT_USER' );

		$bundleRaw = $this->readVerified( self::BUNDLE_PATH, (string)getenv( 'CIMWIKI_BUNDLE_SHA256' ), 'bundle' );
		$dataRaw = $this->readVerified( self::DATA_PATH, (string)getenv( 'CIMWIKI_DATA_SHA256' ), 'data' );
		$bundle = $this->decode( $bundleRaw, 'bundle' );
		$data = $this->decode( $dataRaw, 'data' );

		$dataVersion = (string)getenv( 'CIMWIKI_DATA_VERSION' );
		if ( !isset( $data['version'] ) || !is_string( $data['version'] ) || $data['version'] !== $dataVersion ) {
			$this->refuse( 'data-export version does not match CIMWIKI_DATA_VERSION' );
		}
		if ( !isset( $bundle['pages'] ) || !is_array( $bundle['pages'] ) ) {
			$this->refuse( 'bundle has no pages object' );
		}
		if ( !isset( $data['records'] ) || !is_array( $data['records'] ) ) {
			$this->refuse( 'data-export has no records object' );
		}

		// Preflight: every page is validated and permission-checked before the first write.
		$writes = [];
		foreach ( $bundle['pages'] as $name => $text ) {
			$writes[] = $this->plan( (string)$name, $text, self::BUNDLE_NAMESPACES, $syncUser, 'bundle' );
		}
		foreach ( $data['records'] as $name => $text ) {
			$writes[] = $this->plan( (string)$name, $text, self::DATA_NAMESPACES, $importUser, 'data' );
		}
		$writes[] = $this->plan( self::RELEASE_PAGE, $this->releaseText(), [ 'MediaWiki' ], $syncUser, 'release' );

		$changed = 0;
		foreach ( $writes as $item ) {
			if ( $this->save( $services, $item ) ) {
				$changed++;
			}
		}
		$this->output( "InstallRelease status=ok pages=" . count( $writes ) . " changed=$changed\n" );
	}

	private function botUser( string $envName ): User {
		$name = (string)getenv( $envName );
		if ( $name === '' ) {
			$this->refuse( "$envName is not set" );
		}
		$user = MediaWikiServices::getInstance()->getUserFactory()->newFromName( $name );
		if ( !$user || !$user->isRegistered() ) {
			$this->refuse( "$envName names no registered user" );
		}
		return $user;
	}

	private function readVerified( string $path, string $expected, string $what ): string {
		if ( !preg_match( '/^[0-9a-f]{64}$/', $expected ) ) {
			$this->refuse( "the label hash for $what is not a lowercase SHA-256" );
		}
		$raw = @file_get_contents( $path );
		if ( $raw === false ) {
			$this->refuse( "cannot read $path" );
		}
		if ( !hash_equals( $expected, hash( 'sha256', $raw ) ) ) {
			$this->refuse( "$what file does not match its label SHA-256" );
		}
		return $raw;
	}

	private function decode( string $raw, string $what ): array {
		$data = json_decode( $raw, true );
		if ( !is_array( $data ) ) {
			$this->refuse( "$what file is not a JSON object" );
		}
		return $data;
	}

	/**
	 * Validates one page and checks the user may edit it. Returns the write plan.
	 *
	 * @return array{title: Title, text: string, user: User, summary: string}
	 */
	private function plan( string $name, $text, array $namespaces, User $user, string $what ): array {
		$services = MediaWikiServices::getInstance();
		$title = $services->getTitleFactory()->newFromText( $name );
		if ( $title === null || !in_array( $title->getNsText(), $namespaces, true ) ) {
			$this->refuse( "$what page '$name' is not in an allowed namespace" );
		}
		if ( !is_string( $text ) ) {
			$this->refuse( "$what page '$name' has no text" );
		}
		if ( !$services->getPermissionManager()->userCan( 'edit', $user, $title ) ) {
			$this->refuse( "$what page '$name' is not editable by the bot user" );
		}
		return [ 'title' => $title, 'text' => $text, 'user' => $user, 'summary' => "P0 release install ($what)" ];
	}

	/**
	 * @return bool true when a revision was saved, false when the page already matched
	 */
	private function save( MediaWikiServices $services, array $item ): bool {
		$title = $item['title'];
		$page = $services->getWikiPageFactory()->newFromTitle( $title );
		$new = $item['text'];
		$existing = $page->getContent();
		if ( $existing !== null && self::same( $existing->getText(), $new ) ) {
			return false;
		}
		$updater = $page->newPageUpdater( $item['user'] );
		$updater->setContent( SlotRecord::MAIN, ContentHandler::makeContent( $new, $title ) );
		$updater->saveRevision( CommentStoreComment::newUnsavedComment( $item['summary'] ) );
		// MediaWiki 1.47 has no save-status method on PageUpdater that this code can rely on. The save is
		// confirmed by reading the page back.
		$after = $services->getWikiPageFactory()->newFromTitle( $title )->getContent();
		if ( $after === null || !self::same( $after->getText(), $new ) ) {
			$this->refuse( 'save failed for ' . $title->getPrefixedText() );
		}
		return true;
	}

	/**
	 * MediaWiki keeps a page's text after its own normalisation: trailing whitespace is trimmed, CRLF becomes LF,
	 * and a JSON page is re-encoded on save (the release page comes back beautified). The stored and the baked
	 * text are the same when they match after that, or when both decode to the same JSON value.
	 *
	 * The JSON rule (WB-19a): objects are decoded as objects, so {} and [] stay different. A number that is integral
	 * and within the 64-bit int range compares as that int, so 1.0, 1, 1e3 and 1000 are equal, and -0.0 equals 0.
	 * Other numbers compare exactly as PHP decodes them. Strings, booleans and null compare exactly, so "1000" and
	 * 1000 differ, and 0 and false differ. Object keys are sorted at every depth, so key order does not matter.
	 */
	private static function same( ?string $stored, string $baked ): bool {
		$a = rtrim( str_replace( "\r\n", "\n", (string)$stored ) );
		$b = rtrim( str_replace( "\r\n", "\n", $baked ) );
		if ( $a === $b ) {
			return true;
		}
		$x = json_decode( $a );
		$y = json_decode( $b );
		return ( is_array( $x ) || is_object( $x ) ) && ( is_array( $y ) || is_object( $y ) )
			&& self::canonical( $x ) === self::canonical( $y );
	}

	/**
	 * The canonical text of a decoded JSON value, used only for the comparison in same().
	 */
	private static function canonical( $value ): string {
		return (string)json_encode( self::normal( $value ), JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE );
	}

	/**
	 * Applies the number and key rule of same() at every depth. Returns a value with the same JSON shape.
	 *
	 * @return mixed
	 */
	private static function normal( $value ) {
		if ( is_float( $value ) && floor( $value ) === $value && $value >= (float)PHP_INT_MIN && $value < (float)PHP_INT_MAX ) {
			return (int)$value;
		}
		if ( is_array( $value ) ) {
			return array_map( static fn ( $item ) => self::normal( $item ), $value );
		}
		if ( $value instanceof stdClass ) {
			$vars = get_object_vars( $value );
			ksort( $vars, SORT_STRING );
			$out = new stdClass();
			foreach ( $vars as $key => $item ) {
				$out->{(string)$key} = self::normal( $item );
			}
			return $out;
		}
		return $value;
	}

	private function releaseText(): string {
		$commit = (string)getenv( 'CIMWIKI_SOURCE_COMMIT' );
		if ( !preg_match( '/^[0-9a-f]{40}$/', $commit ) ) {
			$this->refuse( 'CIMWIKI_SOURCE_COMMIT is not a commit' );
		}
		$needs = (string)getenv( 'CIMWIKI_NEEDS_UPDATE_PHP' );
		if ( $needs !== 'true' && $needs !== 'false' ) {
			$this->refuse( 'CIMWIKI_NEEDS_UPDATE_PHP is not true or false' );
		}
		$json = json_encode( [
			'source_commit' => $commit,
			'bundle_sha256' => (string)getenv( 'CIMWIKI_BUNDLE_SHA256' ),
			'data_sha256' => (string)getenv( 'CIMWIKI_DATA_SHA256' ),
			'data_version' => (string)getenv( 'CIMWIKI_DATA_VERSION' ),
			'needs_update_php' => $needs === 'true',
		], JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE );
		return $json . "\n";
	}

	private function refuse( string $reason ): void {
		$this->fatalError( "InstallRelease refused: $reason" );
	}
}

// maintenance/run.php loads a script by path and needs the class name back (MaintenanceRunner).
return InstallRelease::class;
