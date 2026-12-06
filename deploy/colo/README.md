# Colo deploy template

This folder is a template for the colo host. Nothing in this repository deploys it, and agents never run the steps below. The owner or a human operator runs them after the release and drill work is merged.

## What runs

Four services: `db` (MariaDB 11.4), `web` (the GHCR image `ghcr.io/sandboxservers/cimmeria-wiki:live`), `files` (nginx) and `watchtower`. Only `web` carries the Watchtower enable label. `db`, `files`, `web` and `watchtower` carry the scope label `cimwiki`. Watchtower polls every 300 seconds (five minutes), runs with `--label-enable`, and runs with `--enable-lifecycle-hooks`. It does not run `--cleanup`, so the previous image stays on the host for a fast rollback pull.

No port is published. Caddy on the colo reaches `web` and `files` over the external network named by `CIMWIKI_EDGE_NETWORK`. The service names `web` and `files` are shared on that external network, so if another project on the host already uses those names, give this stack a project-prefixed alias or a dedicated edge network.

## Where the guarantee comes from

The release workflow verifies the image signature with cosign in CI before it moves `:live`. Nothing signs on the colo host. The host checks the baked files against the SHA-256 values recorded in the image. The host holds no registry credential: the GHCR package is public, so no `config.json` is mounted and no registry user or password is set on Watchtower.

The scope and `--label-enable` are the real limit on what Watchtower touches. The docker socket is mounted read-only, but read-only does not limit the Docker API.

## State on the host

The state lives under `./state` next to the compose file:

- `./state/flags` holds the stop flags. `read-only` stops every update. `deploy-mode` is set while a deploy is in progress or has failed.
- `./state/checkpoints` holds the database dumps taken before each update. The newest 3 are kept.
- `./state/logs` holds `deploy.log`, one line per failed deploy step.
- `./state/LocalSettings.php` is the production MediaWiki settings file, supplied by the owner. It is mounted read-only and is not in the image.

Keep room for three database dumps.

## What a failed deploy looks like

A failed pre-update or post-update leaves `deploy-mode` in place and writes one line to `state/logs/deploy.log`. Watchtower logs an error, and the notification URL receives it. Nothing rolls back by itself. A pre-update that exits with status 75 under `read-only` skips the update for that poll, and nothing is written.

## Operator steps

These steps are for the owner or a human operator. Agents never run them.

1. First install: name the Watchtower image and digest the colo runs, and check that no other Watchtower on the host covers the wiki's `web` container. Confirm the host is `linux/amd64` and the GHCR package is public with no cleanup policy that deletes untagged versions. Create `state/flags`, `state/checkpoints` and `state/logs`, and make `state/logs` writable by the web server user. Copy `compose.yaml`, an `nginx.conf` taken from the release commit, and the production `LocalSettings.php` to `state/LocalSettings.php`. Put a value for every name in `env.example` in the secret store, and expose them to compose. Run `docker compose pull`, then `docker compose up -d db files web`. Install MediaWiki on the first start. Then run `docker compose up -d watchtower`. Send one test notification and confirm it arrives.
2. Rollback: dispatch the release workflow with the rollback mode and the earlier tag. Watchtower picks up the new `:live` within five minutes.
3. Restore across a schema change: stop `watchtower` and `web`. In `db`, drop and recreate the `wiki` database and load the chosen `state/checkpoints` dump as the root user, with the password taken from the container environment and never on a command line. Start `web`, remove `deploy-mode` (and `read-only`, if set) by hand, then start `watchtower`.
4. Clearing a failed deploy: read `state/logs/deploy.log`, fix the cause, then remove `state/flags/deploy-mode` by hand.
