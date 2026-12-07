# Runbook: host settings stub

Packet LR-31. Status: nothing in this runbook has been applied to the live host. The owner or a human operator runs it. Agents never run it.

Placeholders: `<host>` is the colo host, `<stack-dir>` is the folder on the host that holds `compose.yaml`. Use them as written in tickets and logs.

## What the stub is and why

The production settings file, `stack/mediawiki/LocalSettings.prod.php`, is baked into the web image at `/var/www/html/LocalSettings.prod.php` (`deploy/colo/README.md`, "Host settings stub"). The image digest fixes its bytes. The host holds only a three-line stub, `deploy/colo/LocalSettings.stub.php`, which `compose.yaml` mounts read-only at `/var/www/html/LocalSettings.php`:

```
<?php
// cimwiki host stub: every setting is in the image. Do not edit; see docs/runbooks/host-settings.md.
require '/var/www/html/LocalSettings.prod.php';
```

It uses `require`, so a missing production file fails the page instead of running with defaults. The stub holds no secret. Secrets reach the container only as `CIMWIKI_*` environment names set by compose from the root-only host `.env`. The production settings refuse to load if `CIMWIKI_SERVER`, `CIMWIKI_SECRET_KEY` or `CIMWIKI_DB_PASSWORD` is missing, or if `CIMWIKI_SERVER` is not an `https://` URL (`stack/mediawiki/LocalSettings.prod.php`).

## Approved hash

The sha256 of `deploy/colo/LocalSettings.stub.php` (LF line endings, one final newline), as stated in `deploy/colo/README.md`:

```
90d5ccd1cbe5a0380a4db23b1c2a31ed4baf7062a5894c42a1434396d0f90405
```

The owner approves this hash at apply time. If the value the owner approves differs from the one above, stop and do not install.

## Apply

Run on `<host>` in `<stack-dir>`. Each step has an expected result and a rollback. Stop at the first step that does not match.

1. Check the secret names are present, by name only, without printing values.

   ```
   docker compose exec web sh -c 'for n in CIMWIKI_SERVER CIMWIKI_SECRET_KEY CIMWIKI_DB_PASSWORD; do if [ -n "$(printenv $n)" ]; then echo "$n present"; else echo "$n MISSING"; fi; done'
   ```

   Expected: three lines, each `<NAME> present`. Never run `env`, `printenv` without a name, or `docker compose config` here, because they print values. ROLLBACK: nothing changed yet. Fix the secret store and `.env`, then start again.

2. Back up the current host settings as a dated copy.

   ```
   cp -p state/LocalSettings.php state/LocalSettings.php.bak-YYYYMMDD
   ls -l state/LocalSettings.php.bak-YYYYMMDD
   ```

   Expected: the backup exists with a non-zero size. If the host file is absent, note that in the ticket and skip the backup. ROLLBACK: delete the backup copy only if nothing was installed yet.

3. Install the stub from the repository copy at the release being deployed.

   ```
   cp deploy/colo/LocalSettings.stub.php state/LocalSettings.php
   ```

   Expected: no output. ROLLBACK: restore the backup (see "Rollback").

4. Verify the installed file against the owner-approved hash.

   ```
   sha256sum state/LocalSettings.php
   ```

   Expected: `90d5ccd1cbe5a0380a4db23b1c2a31ed4baf7062a5894c42a1434396d0f90405  state/LocalSettings.php`. Any other value means the wrong bytes (for example CRLF endings): do not restart. ROLLBACK: restore the backup.

5. Restart web.

   ```
   docker compose restart web
   docker compose ps web
   ```

   Expected: `web` returns to `healthy` within the healthcheck start period (60 seconds in `compose.yaml`, then up to three 30-second checks). ROLLBACK: restore the backup and restart.

6. Check the siteinfo API returns 200 through the local port.

   ```
   curl -s -o /dev/null -w '%{http_code}\n' "http://localhost:<http-port>/api.php?action=query&meta=siteinfo&format=json"
   ```

   Expected: `200`. `<http-port>` is the value of `CIMWIKI_HTTP_PORT`, which is bound to loopback (`compose.yaml`). ROLLBACK: restore the backup and restart.

7. Check anonymous edit and sign-up are still refused.

   ```
   curl -s "http://localhost:<http-port>/api.php?action=query&meta=userinfo&uiprop=rights&format=json"
   ```

   Expected: the anonymous rights list contains neither `edit` nor `createaccount`. The production settings set both to false for `*` (`stack/mediawiki/LocalSettings.prod.php`, "Containment"). Then open `Special:CreateAccount` on the public URL in a private browser window. Expected: a permission error, not a form. The exact HTTP status for that page was not verified from the repository. ROLLBACK: if either right is present, restore the backup, restart, and report to the owner.

8. Check pages linked with the old `CimWiki:` prefix. The meta namespace is now `Project` (`$wgMetaNamespace` in `stack/mediawiki/LocalSettings.prod.php`; owner decision D14, `deploy/colo/README.md`). Search for them with the web UI or the API.

   ```
   curl -s "http://localhost:<http-port>/api.php?action=query&list=search&srsearch=insource:%22CimWiki:%22&srnamespace=*&srlimit=50&format=json"
   ```

   Expected: an empty list, or a list of pages to fix. Plain search may not support `insource:`; if it returns an error, use `Special:WhatLinksHere` on a known old title instead. Fix each hit before the wiki is announced. ROLLBACK: page fixes are ordinary edits and have their own history. Nothing to undo in the settings.

## Rollback

Use this if any apply step fails after step 3.

1. Restore the backup.

   ```
   cp -p state/LocalSettings.php.bak-YYYYMMDD state/LocalSettings.php
   ```

2. Restart web.

   ```
   docker compose restart web
   docker compose ps web
   ```

   Expected: `web` returns to `healthy`.

3. Repeat step 6 and expect `200`. Record in the ticket which step failed. Do not paste any environment values.

If `state/LocalSettings.php` did not exist before the apply, there is nothing to restore. Stop `web`, remove the file and report to the owner.

## What must never appear

- No secret value (`CIMWIKI_SECRET_KEY`, `CIMWIKI_DB_PASSWORD`, `CIMWIKI_DB_ROOT_PASSWORD`, bot user names, notification URL) in the image, the stub, `state/`, shell history, logs or tickets. Names only.
- No IP address, private hostname or account name in a ticket, log excerpt or commit. Write `<host>` and `<stack-dir>`.
- No output of `env`, `docker inspect` on `web`, or `docker compose config` pasted anywhere, since each prints environment values.
- No edit to the stub on the host. A change is a reviewed diff in the repository, a new hash, and a new owner approval.

## Not verified from the repository

- The HTTP status of `Special:CreateAccount` for an anonymous reader.
- Whether `insource:` search works on this wiki (the search backend is not stated in the files read).
- That the proxy sends `X-Forwarded-Proto: https`. The repository does not hold the live proxy config (`deploy/colo/README.md`).
