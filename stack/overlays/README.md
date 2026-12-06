# Overlays

Opt-in configuration, one file per experiment. `stack.ps1 up -Overlay <name>` copies `overlays/<name>.php` into `stack/state/overlays-active/`, and `LocalSettings.php` loads every overlay last.

Overlays added so far:

p1-bucket.php: WB-16 Bucket write isolation (Record 3022 only, schema namespace fence).
p0-fence-off.php: WB-12 switches $wgCimWikiFenceEnabled off to measure the core-only rights result.
p0-log-autopatrol.php: WB-13 log autopatrol entries so the review mirror's autopatrol rule is tested live.
p0-upload-a.php: WB-14 upload queue configuration (a). Moderation on; text edits bypass it through the ModerationIntercept handler unless the breaker flag is set; uploads stay queued.
p0-upload-b.php: WB-15 upload queue configuration (b). Moderation scoped to NS_File; uploads and File description edits queue, other text edits are live; the breaker flag moderates every namespace.
p0-guard-delay.php: WB-11 publish guard sleep after its read (race cases at 300 ms).

Later packets add one line per overlay here, in the form `<name>.php: <packet> <one-line purpose>`.
