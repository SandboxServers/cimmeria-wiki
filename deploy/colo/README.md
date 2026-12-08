# Colo deploy template

This folder is a template for the colo host. Nothing in this repository deploys it, and agents never run the steps below. The owner or a human operator runs them after the release and drill work is merged.

## What runs

Four services: `db` (MariaDB 11.4), `web` (the GHCR image `ghcr.io/sandboxservers/cimmeria-wiki:live`), `files` (nginx) and `watchtower`. `nginx.conf` sits next to `compose.yaml`, so the folder is self-contained: it is a copy of `stack/files/nginx.conf` and must be kept in step with it.

Watchtower polls every 300 seconds (five minutes), runs with `--scope cimwiki` and `--enable-lifecycle-hooks`, and does not run `--cleanup`, so the previous image stays on the host for a fast rollback pull. It does not run `--label-enable`.

## Networks and the public proxy

The public proxy, `board-proxy` (Caddy), runs on the Docker host network. A container on the host network cannot join a Docker network, so this stack does not use an external network and needs no network name from the environment.

- `web` joins `public` (a normal bridge network) and `wiki` (internal, used for the database). It publishes one port, bound to loopback only, from `CIMWIKI_HTTP_PORT`. The public proxy forwards every request to that port. Container port 80 is Apache in the web image.
- `files` joins `public` only. It publishes one port, bound to loopback only, from `CIMWIKI_FILES_PORT`. Container port 80 is the nginx listen port. The public proxy forwards only `/images/` to that port. It is not on `wiki`, so it cannot reach `db`.
- `db` joins `wiki` only and publishes nothing.
- The public proxy reaches `web` for everything and `files` for `/images/` only. Check after the first install that a file under `/images/` is served by `files` and that a request for any other path on the `files` port does not return a file.

## Watchtower on this host

The host runs a global Watchtower that is not scoped, with its label-enable option turned on. It acts on any container whose `com.centurylinklabs.watchtower.enable` label is set to true, and it would bypass the lifecycle hooks this stack depends on. The template is built so that it never sees a container it should act on:

- No service in this file carries the enable label. `web` carries only the scope label `cimwiki`.
- `db`, `files` and `watchtower` carry the enable label set to `false`. That opts them out of the global Watchtower and does no harm to this stack's Watchtower.
- This stack's Watchtower updates only containers with the scope label `cimwiki`, which is `web`.

The fork's `--scope` flag was read from its help output in the pinned image. The help text describes it as the monitoring scope. It does not say how containers with no scope label are treated, so that behaviour is unverified until GATE 1 in the operator steps has passed on the host.

## Where the guarantee comes from

The release workflow verifies the image signature with cosign in CI before it moves `:live`. Nothing signs on the colo host. The host checks the baked files against the SHA-256 values recorded in the image. The host holds no registry credential: the GHCR package is public, so no `config.json` is mounted and no registry user or password is set on Watchtower.

The scope is the real limit on what Watchtower touches. The docker socket is mounted read-only, but read-only does not limit the Docker API.

## State on the host

The state lives under `./state` next to the compose file:

- `./state/flags` holds the stop flags. `read-only` stops every update. `deploy-mode` is set while a deploy is in progress or has failed.
- `./state/checkpoints` holds the database dumps taken before each update. The newest 3 are kept.
- `./state/logs` holds `deploy.log`, one line per failed deploy step.
- `./state/LocalSettings.php` is the host stub described in "Host settings stub" below. It is mounted read-only. The production settings are in the image, not on the host.

Keep room for three database dumps.

## Host settings stub

This supersedes the earlier ruling that production settings are not shipped in the image (LR-03 ADR, owner ruling D1). The production settings file, `stack/mediawiki/LocalSettings.prod.php`, is baked into the web image at `/var/www/html/LocalSettings.prod.php`. Its bytes are fixed by the image digest. The host file `state/LocalSettings.php` holds only the stub below. The stub holds no secret. Secrets reach the container only through compose `environment`, from the root-only host `.env`.

The stub is `deploy/colo/LocalSettings.stub.php`. Its content is exactly these three lines:

```
<?php
// cimwiki host stub: every setting is in the image. Do not edit; see docs/runbooks/host-settings.md.
require '/var/www/html/LocalSettings.prod.php';
```

`require`, not `include`: if the image lacks the production file, the page fails instead of running with defaults.

The sha256 of `deploy/colo/LocalSettings.stub.php` (LF line endings, one final newline) is:

```
90d5ccd1cbe5a0380a4db23b1c2a31ed4baf7062a5894c42a1434396d0f90405
```

Verify sha256 before install: the hash of the file on the host must equal the value above. Any change to the stub is a reviewed diff, and the unit test pins this value.

HTTPS is enforced at the public proxy, not by MediaWiki. The proxy terminates TLS and must send `X-Forwarded-Proto: https` on every request. That header is a requirement of the proxy site file; this repository does not hold the live proxy config, so the operator confirms it there. `CIMWIKI_SERVER` must be an `https://` URL, and the production settings check it, so `$wgServer` and every canonical link are https. `$wgCookieSecure` is set to true in the production settings, so cookies go only over TLS and do not depend on `detect`, which relies on X-Forwarded-Proto. `$wgForceHTTPS` is deliberately off. With it on, MediaWiki would redirect every plain-HTTP request to `CIMWIKI_SERVER`, including the in-container health checks: the `web` healthcheck in `compose.yaml` and `http_ok` in `post-update.sh` call `http://localhost` and accept only HTTP 200. Those checks would fail and the deploy would stop in deploy-mode.

The runbook `docs/runbooks/host-settings.md` named in the stub's header comment does not exist yet. LR-31 creates it. The stub is pinned by hash, so its comment is not changed here.

## CAPTCHA names

The production settings read two secret-store names, `CIMWIKI_CAPTCHA_QUESTION` and `CIMWIKI_CAPTCHA_ANSWER`. They load ConfirmEdit with QuestyCaptcha only when both are non-empty. While either is unset, no captcha runs and account opening stays blocked. `compose.yaml` passes both names to `web` with an empty default, and `env.example` lists them with empty values. An unset name stays empty, so the captcha stays off until both values are set in the secret store.

## Health and logs

The `web` and `files` services have healthchecks. `web` sends a local request for the wiki's siteinfo API with php and reports healthy on an HTTP 200. `files` sends a local request to `/`. nginx answers `/` with 404 by design, so any HTTP response counts as healthy. `db` keeps its own check.

All four services write logs with the Docker json-file driver, capped at 10 MB per file with five files kept. The files under `state/logs` are rotated by the logrotate file in operator step 7: weekly, or sooner at 10 MB, with eight rotated copies kept, compressed.

## What a failed deploy looks like

A failed pre-update or post-update leaves `deploy-mode` in place and writes one line to `state/logs/deploy.log`. Watchtower logs an error, and the notification URL receives it. Nothing rolls back by itself. A pre-update that exits with status 75 under `read-only` skips the update for that poll, and nothing is written.

## Public proxy site block

`deploy/colo/wiki.caddy.template` is the Caddy site block for the public proxy, `board-proxy`. It is a template. Nothing in this repository applies it, and agents never run the steps in this section.

Three placeholders are filled in on the proxy host. The filled file is never committed.

- `<domain>`: the public host name of the wiki, the host part of the `https://` URL in `CIMWIKI_SERVER`.
- `<web-port>`: the loopback port of the web container, the value of `CIMWIKI_HTTP_PORT`.
- `<files-port>`: the loopback port of the files container, the value of `CIMWIKI_FILES_PORT`.

What the block does:

- Client-supplied copies of `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Real-IP`, `Forwarded`, `X-Forwarded-Host`, `X-Forwarded-Port` and `X-Forwarded-Server` are removed first, at site level, before any handler runs. The proxy then sets `X-Forwarded-For` from the TCP peer (the real client) and `X-Forwarded-Proto` to `https`. `X-Real-IP` is removed from every upstream request as well. The template sets no explicit `X-Forwarded-For`: Caddy's reverse proxy adds the TCP peer by itself, and `caddy adapt` warns that an explicit `header_up X-Forwarded-For` is unnecessary. The site-level strip is what stops a client value from passing, so it must stay. `X-Forwarded-For` is the header MediaWiki reads for the client address. The wiki honours it only from a proxy it is configured to trust (see the open question below).
- Caddy's `trusted_proxies` must stay unset, in the global options and in the site block. The template relies on the strip above, not on trust. A trusted range would let Caddy treat a client-supplied header as real.
- `/images/` goes to the files port. Every other path goes to the web port. A path that is not a MediaWiki entry point is rewritten to `index.php` with the title, as `LocalSettings.prod.php` expects. The query string is kept, and the `&` before it is added only when there is a query string. Titles with `%26`, `%3F` and `%23` keep their escapes. This was checked with `caddy adapt` and a loopback echo listener in a network-less Caddy 2 container, not on the live proxy.
- `/mw-config` (the installer) returns 404. `/maintenance`, `/includes`, `/languages`, `/vendor`, `/cache`, `/.git` and `/.env` return 403. Any other dotfile, meaning any path segment that starts with a dot, returns 403, except `/.well-known/*`, which is still passed on. Paths that start with `LocalSettings` (the settings files, at any depth) return 403. That rule also refuses an article whose title starts with `LocalSettings`, so do not name such a page. There is no /install path in this stack: the MediaWiki installer is `/mw-config`, and that is the path blocked here. The installer is blocked here as well as in the image, because a missing settings mount would otherwise expose it.
- Request bodies over 10 MB are refused before they reach the wiki. The 10 MB cap is meant for uploads, which are images only, but it applies to every request body. It must not be larger than `$wgMaxUploadSize`. `stack/mediawiki/LocalSettings.prod.php` does not set `$wgMaxUploadSize`, so the MediaWiki core default applies. The core default is not checked in this repository, so the owner confirms the value in the image. The proxy cap is the tighter limit when that default is larger than 10 MB. The owner may change the cap, but not above `$wgMaxUploadSize`.
- Transport timeouts: 5 s to connect, and 60 s (files) or 120 s (web) for the response, read and write.
- Headers: HSTS with a one-year max-age, without includeSubDomains or preload (the owner decides those), `X-Content-Type-Options nosniff`, `Referrer-Policy strict-origin-when-cross-origin`, and the Server header removed. Content-Security-Policy, X-Frame-Options, Permissions-Policy and the PHP version header belong to LR-17 and are not set here.

Owner apply and rollback commands (for the owner to confirm; nothing applied by agents). The placeholders are `<config-path>`, the main Caddyfile that imports the site file, `<site-file>`, the filled site block, and `<yyyymmdd>`, the date of the backup. Nothing here is run by an agent.

1. Fill in the three placeholders on the proxy host, and keep the filled file out of the repository.
2. Back up the current files first: `cp <config-path> <config-path>.bak-<yyyymmdd>` and `cp <site-file> <site-file>.bak-<yyyymmdd>`. Keep the backups until the apply is confirmed.
3. Validate the new config: `caddy validate --config <config-path>`. Expected: exit status 0 and the line `Valid configuration`. Any other output stops the apply.
4. Apply it: `caddy reload --config <config-path>`. Expected: exit status 0. Caddy may print a reload log line.
5. Smoke-check through the public https site: `/mw-config/` returns 404, `/maintenance/` returns 403, `/.env` and `/LocalSettings.php` return 403, an article path renders, a file under `/images/` is served. Check the rewrite on an article title with a special character too. The client address check is LR-04 gate 2a.

Rollback, for the owner to confirm (nothing applied by agents): restore the previous Caddyfile backup, then reload.

1. Restore the backups: `cp <config-path>.bak-<yyyymmdd> <config-path>` and `cp <site-file>.bak-<yyyymmdd> <site-file>`.
2. Validate the restored config: `caddy validate --config <config-path>`. Expected: exit status 0 and `Valid configuration`.
3. Reload: `caddy reload --config <config-path>`. Expected: exit status 0.

## Open question: real client address (LR-16)

Not decided here. `stack/mediawiki/LocalSettings.prod.php` has an empty include point for the client address, and it sets no trusted proxy. MediaWiki therefore takes the TCP peer as the client. Every visitor arrives from the same docker gateway address of the public network, so an IP block would hit every user at once, and a second address would not be able to edit either. Until the wiring lands, the template's `X-Forwarded-For` is ignored by the wiki. A spoofed `X-Forwarded-For` is also ignored, so the state is safe but wrong for blocks.

The safe wiring needs three things, and LR-16 does not make them:

- A settings name that carries the proxy hop address. The value comes from the host `.env` and is never committed. The name must be added to `compose.yaml` and `env.example`, which are outside this packet.
- `$wgCdnServersNoPurge` set to that single address. A wider range, such as a private network, would also trust other containers on the same network, so the owner must rule on that trade-off. `$wgUsePrivateIPs` stays false.
- A check on the host that the address is the one the public network actually uses.

The prod file is unchanged by LR-16, and its containment block is unchanged. The owner decides the trust scope. The LR-04 gate 2a spoof test and gate 2b block test prove the result.

## Operator steps

These steps are for the owner or a human operator. Agents never run them.

1. First install: name the Watchtower image and digest the colo runs, and confirm the host is `linux/amd64`. Run GATE 1 (step 2) before any Watchtower start. Confirm the GHCR package is public with no cleanup policy that deletes untagged versions. Create `state/flags`, `state/checkpoints` and `state/logs`, and make `state/logs` writable by the web server user. Copy `compose.yaml` and `nginx.conf` to the host. Copy `deploy/colo/LocalSettings.stub.php` to `state/LocalSettings.php`, and check its sha256 against the value in "Host settings stub" above before the first start. Do not put any other settings file there: the production settings are baked into the image. Set `CIMWIKI_SERVER` to the public `https://` URL, because the production settings refuse any other value. Put a value for every name in `env.example` in the secret store, and expose them to compose, including the loopback ports for `CIMWIKI_HTTP_PORT` and `CIMWIKI_FILES_PORT`. Configure the public proxy to forward every request to the `CIMWIKI_HTTP_PORT` port and `/images/` requests to the `CIMWIKI_FILES_PORT` port. Run `docker compose pull`, then `docker compose up -d db files web`. Install MediaWiki on the first start. At the swap from the P0 settings, the project namespace changed from `CimWiki` to `Project` (owner decision D14). Before the wiki is announced, check the pages that link with the old `CimWiki:` prefix and fix them.
2. GATE 1, Watchtower scope. Run every check here before any Watchtower start. If any check fails, stop: do not start `watchtower`, and report it to the owner.
   a. Next to `compose.yaml`, write a throwaway file `scope-test.yaml` with two services that use an image already on the host, such as the `db` image from `compose.yaml`. Both use the entrypoint `sleep` with the command `600`. Service `in` has the label `com.centurylinklabs.watchtower.scope: cimwiki`. Service `out` has no labels. Start them with `docker compose -p cimwiki-scope-test -f scope-test.yaml up -d`.
   b. Run the Watchtower image pinned in `compose.yaml`, once, in monitor-only mode, with the scope `cimwiki` and the socket mounted read-only: `docker run -d --name cimwiki-scope-wt -v /var/run/docker.sock:/var/run/docker.sock:ro` followed by that image and the flags `--run-once --monitor-only --scope cimwiki`. Then run `docker wait cimwiki-scope-wt` and `docker logs cimwiki-scope-wt`.
   c. Pass only if the summary line reports `scanned` equal to the number of scoped containers on the host, which is `web` plus `cimwiki-scope-test-in-1` (two), and the name `cimwiki-scope-test-out-1` appears nowhere in the log. Any other count means the unscoped container was counted, and the gate fails.
   d. Clean up: `docker rm -f cimwiki-scope-wt`, `docker compose -p cimwiki-scope-test -f scope-test.yaml down`, then delete `scope-test.yaml`.
3. Start Watchtower only after GATE 1 has passed: `docker compose up -d watchtower`. Send one test notification and confirm it arrives.
4. Rollback: dispatch the release workflow with the rollback mode and the earlier tag. Watchtower picks up the new `:live` within five minutes.
5. Restore across a schema change: stop `watchtower` and `web`. In `db`, drop and recreate the `wiki` database and load the chosen `state/checkpoints` dump as the root user, with the password taken from the container environment and never on a command line. Start `web`, remove `deploy-mode` (and `read-only`, if set) by hand, then start `watchtower`.
6. Clearing a failed deploy: read `state/logs/deploy.log`, fix the cause, then remove `state/flags/deploy-mode` by hand.
7. Logrotate: copy `deploy/colo/logrotate/cimwiki` to `/etc/logrotate.d/cimwiki` and change the path in it to the folder that holds `compose.yaml`. The file sets `su root root`, so rotation works when `state/logs` is not root-only, which is the case after step 1 makes it writable by the web server user. Check it with `logrotate -d /etc/logrotate.d/cimwiki` (debug mode, no change) before the first weekly run.
