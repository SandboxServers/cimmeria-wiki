# Runbook: host settings stub

Packet LR-31. Status: nothing in this runbook has been applied to the live host. The owner or a human operator runs it. Agents never run it.

Placeholders: `<host>` is the colo host, `<stack-dir>` is the folder on the host that holds `compose.yaml`, `<http-port>` is the value of `CIMWIKI_HTTP_PORT`. Use them as written in tickets and logs.

Paths: `state/` means `<stack-dir>/state`. Every `cp`, `ls` and `sha256sum` command below runs from `<stack-dir>`, and so do the `docker compose` commands.

## What the stub is and why

The production settings file, `stack/mediawiki/LocalSettings.prod.php`, is baked into the web image at `/var/www/html/LocalSettings.prod.php` (`deploy/colo/README.md`, "Host settings stub"). The image digest fixes its bytes. The host holds only a three-line stub, `deploy/colo/LocalSettings.stub.php`, which `compose.yaml` mounts read-only at `/var/www/html/LocalSettings.php`:

```
<?php
// cimwiki host stub: every setting is in the image. Do not edit; see docs/runbooks/host-settings.md.
require '/var/www/html/LocalSettings.prod.php';
```

It uses `require`, so a missing production file fails the page instead of running with defaults. The stub holds no secret. Secrets reach the container only as `CIMWIKI_*` environment names set by compose from the root-only host `.env`. The production settings refuse to load if `CIMWIKI_SERVER`, `CIMWIKI_SECRET_KEY` or `CIMWIKI_DB_PASSWORD` is missing, or if `CIMWIKI_SERVER` is not an `https://` URL (`stack/mediawiki/LocalSettings.prod.php`).

Because the file is a bind mount, never delete or move `state/LocalSettings.php` while the stack is defined to mount it. A missing source makes Docker create a directory in its place.

## Approved hash

The sha256 of `deploy/colo/LocalSettings.stub.php` (LF line endings, one final newline), as stated in `deploy/colo/README.md`:

```
90d5ccd1cbe5a0380a4db23b1c2a31ed4baf7062a5894c42a1434396d0f90405
```

The owner approves this hash at apply time. If the value the owner approves differs from the one above, stop and do not install.

## Apply

Run on `<host>` in `<stack-dir>`. Each step has an expected result and a rollback. Stop at the first step that does not match.

1. Check the secret names are present, by name only, without printing values. If `web` is running:

   ```
   docker compose exec web sh -c 'for n in CIMWIKI_SERVER CIMWIKI_SECRET_KEY CIMWIKI_DB_PASSWORD; do if [ -n "$(printenv $n)" ]; then echo "$n present"; else echo "$n MISSING"; fi; done'
   ```

   If `web` is not running, either start it first (`docker compose up -d web`) or run the same check in a throwaway container:

   ```
   docker compose run --rm --no-deps --entrypoint sh web -c 'for n in CIMWIKI_SERVER CIMWIKI_SECRET_KEY CIMWIKI_DB_PASSWORD; do if [ -n "$(printenv $n)" ]; then echo "$n present"; else echo "$n MISSING"; fi; done'
   ```

   The `--entrypoint sh` form is used because the plain form (`run ... web sh -c ...`) may be intercepted by the image entrypoint (unverified).

   Expected: three lines, each `<NAME> present`. Never run `env`, `printenv` without a name, or `docker compose config` here, because they print values. ROLLBACK: nothing changed yet. Fix the secret store and `.env`, then start again.

2. Back up the current host settings under a time-stamped name. The backup must never be overwritten.

   Precondition: `state/LocalSettings.php` exists and is non-empty. If it is absent or empty, stop and ask the owner. Do not continue.

   ```
   test -s state/LocalSettings.php || echo "ABSENT OR EMPTY: stop and ask the owner"
   test ! -e state/LocalSettings.php.bak-YYYYMMDD-HHMM
   cp -pn state/LocalSettings.php state/LocalSettings.php.bak-YYYYMMDD-HHMM
   ls -l state/LocalSettings.php.bak-YYYYMMDD-HHMM
   test -s state/LocalSettings.php.bak-YYYYMMDD-HHMM && echo "backup non-empty"
   ```

   If the first command printed ABSENT or the file is empty, STOP and ask the owner; do not continue. Replace `YYYYMMDD-HHMM` with the current date and time. The `test ! -e` line must succeed (exit status 0) before the `cp`. If the name already exists it fails: stop, pick a new name and start the step again, so an old backup can never pass for the new one. Never reuse a name; `cp -pn` also does nothing if the name exists. Expected: the backup exists, is non-empty and prints `backup non-empty`. Record the exact backup file name in the ticket, because Rollback needs it. ROLLBACK: nothing installed yet. Leave the backup in place.

3. Install the stub. The source on the host is a checkout of this repository at the release being deployed, or a copy of `deploy/colo/LocalSettings.stub.php` taken from the repository at that release. The exact location of that copy on `<host>` is UNVERIFIED: the owner records it in the ticket. In the commands below it is written `<stub-source>`.

   First check the source against the approved hash, before copying:

   ```
   sha256sum <stub-source>/LocalSettings.stub.php
   ```

   Expected: `90d5ccd1cbe5a0380a4db23b1c2a31ed4baf7062a5894c42a1434396d0f90405` followed by the path. Any other value: do not copy. Then copy:

   ```
   cp <stub-source>/LocalSettings.stub.php state/LocalSettings.php
   ```

   Expected: no output. The copy lands in the running container immediately (same inode), so the stub is live before the step 5 restart; this is contained because the stub requires the production file. ROLLBACK: see "Rollback".

4. Verify the installed file against the owner-approved hash.

   ```
   sha256sum state/LocalSettings.php
   ```

   Expected: `90d5ccd1cbe5a0380a4db23b1c2a31ed4baf7062a5894c42a1434396d0f90405  state/LocalSettings.php`. Any other value means the wrong bytes (for example CRLF endings): do not restart. ROLLBACK: see "Rollback".

5. Restart web and wait for it to become healthy.

   ```
   docker compose restart web
   docker compose ps web
   ```

   Repeat `docker compose ps web` about every 10 seconds, for at most about 3 minutes, until it shows `healthy`. The healthcheck start period is 60 seconds in `compose.yaml`, then up to three 30-second checks. If `web` is not healthy after about 3 minutes, go to "Rollback". ROLLBACK: see "Rollback".

6. Check the siteinfo API returns 200 through the local port.

   ```
   curl -s -o /dev/null -w '%{http_code}\n' "http://localhost:<http-port>/api.php?action=query&meta=siteinfo&format=json"
   ```

   Expected: `200`. `<http-port>` is bound to loopback (`compose.yaml`). ROLLBACK: see "Rollback".

7. Check anonymous edit and sign-up are still refused. All of these must pass.

   a. Rights list. Fetch it and check it is valid JSON:

   ```
   curl -s "http://localhost:<http-port>/api.php?action=query&meta=userinfo&uiprop=rights&format=json"
   ```

   Expected: valid JSON; the anonymous rights list contains `read`; it contains neither `edit` nor `createaccount`. The production settings set both to false for `*` (`stack/mediawiki/LocalSettings.prod.php`, "Containment"). Invalid JSON, a missing `read`, or either forbidden right present is a failure. The `read` check relies on the MediaWiki default of anonymous read, because the production settings do not set it.

   b. Refusal proof. An anonymous token request alone proves nothing about edit. Attempt an anonymous edit and expect a permission error:

   ```
   curl -s "http://localhost:<http-port>/api.php?action=query&meta=tokens&format=json"
   curl -s --data-urlencode "title=Sandbox" --data-urlencode "appendtext=x" --data-urlencode "token=+\\" "http://localhost:<http-port>/api.php?action=edit&format=json"
   ```

   Expected: the edit response is an `error` object with a permission code (a permission-denied style code, not a success), and no `edit` result of `Success`. If the edit succeeds, treat it as a failure and revert that edit through the normal tools.

   c. Sign-up page status. Record the observed value, do not guess it:

   ```
   curl -s -o /dev/null -w '%{http_code}' "http://localhost:<http-port>/index.php?title=Special:CreateAccount"
   ```

   Write the observed status in the ticket. The repository does not state what it should be. A `200` with a sign-up form in the body is a failure; confirm by looking at the page in a private browser window on the public URL, which should show a permission error, not a form.

   ROLLBACK: if any check fails, follow "Rollback" and report to the owner.

8. Check pages linked with the old `CimWiki:` prefix. The meta namespace is now `Project` (`$wgMetaNamespace` in `stack/mediawiki/LocalSettings.prod.php`; owner decision D14, `deploy/colo/README.md`). Without CirrusSearch, `insource:` is ignored by the default search, so a query with it would silently match something else. Use these instead.

   Titles that start with the old prefix:

   ```
   curl -s "http://localhost:<http-port>/api.php?action=query&list=allpages&apprefix=CimWiki:&aplimit=50&format=json"
   ```

   The literal text in page bodies:

   ```
   curl -s "http://localhost:<http-port>/api.php?action=query&list=search&srsearch=%22CimWiki:%22&srwhat=text&srlimit=50&format=json"
   ```

   Reading results: `query.allpages` and `query.search` are lists. An empty list means no hit from that query. Each entry has a `title` to open and fix. The default search indexes only after the search table is updated, so an empty `list=search` is weak evidence: also use `Special:WhatLinksHere` on a known old title. Fix each hit before the wiki is announced. ROLLBACK: page fixes are ordinary edits and have their own history. Nothing to undo in the settings.

## Rollback

Use this if any apply step fails after step 3, or if step 5 does not reach `healthy`.

1. Restore the backup recorded in the ticket at step 2. Use the exact name.

   ```
   cp -p state/LocalSettings.php.bak-YYYYMMDD-HHMM state/LocalSettings.php
   ```

   This overwrites the file contents in place, so the bind mount keeps its source. Never remove `state/LocalSettings.php`.

2. Restart web and wait for health, as in step 5.

   ```
   docker compose restart web
   docker compose ps web
   ```

   Expected: `web` returns to `healthy` within about 3 minutes.

3. Repeat step 6 and expect `200`. Then repeat all of step 7. Record in the ticket which step failed. Do not paste any environment values.

4. The old host file is UNVERIFIED. It was never checked and may not contain the containment. If step 7 now shows anonymous `edit` or `createaccount` allowed, run `docker compose stop web` and contact the owner. Do not leave it serving.

If there is no usable backup (the host file was absent or empty before the apply, or the backup name is lost), do not delete the host file. Run `docker compose stop web` and report to the owner.

## What must never appear

- No secret value (`CIMWIKI_SECRET_KEY`, `CIMWIKI_DB_PASSWORD`, `CIMWIKI_DB_ROOT_PASSWORD`, bot user names, notification URL) in the image, the stub, `state/`, shell history, logs or tickets. Names only.
- No IP address, private hostname or account name in a ticket, log excerpt or commit. Write `<host>` and `<stack-dir>`.
- No output of `env`, `docker inspect` on `web`, or `docker compose config` pasted anywhere, since each prints environment values.
- No edit to the stub on the host. A change is a reviewed diff in the repository, a new hash, and a new owner approval.
- No removal, move or overwrite of an existing backup file.

## Not verified from the repository

- The HTTP status of `Special:CreateAccount` for an anonymous reader. Step 7c records it.
- The exact error code an anonymous edit returns. Step 7b requires a permission error, not a specific string.
- Whether CirrusSearch is installed (the search backend is not stated in the files read). Step 8 avoids `insource:`.
- Where the stub source copy lives on `<host>`. The owner records it.
- The contents of the old host file `state/LocalSettings.php`, including whether it holds the containment.
- That the proxy sends `X-Forwarded-Proto: https`. The repository does not hold the live proxy config (`deploy/colo/README.md`).
