# Pinned MediaWiki 1.47 image (digest from docker buildx imagetools inspect mediawiki:1.47).
FROM mediawiki:1.47@sha256:88b61b3a523c170d60fd8770c632da393bf00d959c9fc4fb52ebf53bd8aaa115

# Fetched by stack.ps1 fetch at the commits recorded in versions.lock.json.
# Bundled in the pinned image above (versions.lock.json bundled_extensions, true): AbuseFilter, ConfirmEdit,
# Nuke, SpamBlacklist, TitleBlacklist. They are not copied; their version is the image digest.
COPY vendor/Moderation /var/www/html/extensions/Moderation
COPY vendor/Bucket /var/www/html/extensions/Bucket
COPY extensions/CimWikiGuard /var/www/html/extensions/CimWikiGuard

# Build guard: the build fails if the pinned image no longer ships a bundled anti-abuse extension.
RUN test -d /var/www/html/extensions/AbuseFilter \
 && test -d /var/www/html/extensions/ConfirmEdit \
 && test -d /var/www/html/extensions/Nuke \
 && test -d /var/www/html/extensions/SpamBlacklist \
 && test -d /var/www/html/extensions/TitleBlacklist

# Production settings (LR-03). The colo host stub requires this file; secrets come from the environment only.
# The P0 test stack still mounts its own LocalSettings.php and does not use this file.
COPY mediawiki/LocalSettings.prod.php /var/www/html/LocalSettings.prod.php
