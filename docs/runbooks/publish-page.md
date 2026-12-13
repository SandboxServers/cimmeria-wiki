# Publish a page with the publisher runner (LR-74)

The runner (`wikilib/publish_runner.py`) takes one committed page file under `pages/`, with its `.json` sidecar, and makes one call to the existing `publish()`. It adds no publishing rules of its own. Run it on the wiki host only, against a checkout of a merged commit. The orchestrator never runs it, and no model holds the publisher credential.

Commands below use `<checkout>` for the merged checkout and `.venv\Scripts\python.exe` for the repository virtual environment.

## Before you start

1. [OWNER STEP] Approve the text of the page. Nothing publishes without the owner's approval of the text.
2. Merge the page change to `main` by pull request. Record the merged commit.
3. Fill every placeholder in the page by that pull request, for example the commit reference in a status line. The runner does not substitute placeholders or strip markers. A page that still contains one publishes exactly as written, so do not run it until the text is final.
4. On the wiki host, check out the merged commit into a clean directory. Do not publish from a tree with local edits.

## Offline checks (no credential, no network)

5. Check the whole tree: `.venv\Scripts\python.exe -m wikilib.publish_runner check <checkout>\pages --pages <checkout>\pages`
6. Check the one page you will publish. The same command takes the page path in place of the directory.
7. Optional: `hash <page> --pages <checkout>\pages` prints the normalized SHA-256 for a reviewer to copy into `expected_sha256`. A matching hash is a check on the bytes, not an approval.

## Publish

8. Set the three environment variables for the publisher account. Only the names are used here; the values come from the host secret store: `CIMWIKI_PUBLISH_URL`, `CIMWIKI_PUBLISHER_LOGIN`, `CIMWIKI_PUBLISHER_BOT_PASSWORD`. Never pass a secret on the command line. The runner refuses secret-looking arguments.
9. Run: `.venv\Scripts\python.exe -m wikilib.publish_runner publish <checkout>\pages\Project\<Title>.wiki --pages <checkout>\pages`
10. Read the single JSON line on stdout. Exit 0 means `published` or `already-published`. Exit 2 means `refused`, with a `reason`. Exit 1 means an unexpected error.
11. Check recent changes for the page. The revision carries the `cimwiki-ai` tag.

## Reasons and what to do

- `base`: the page changed after the base revision in the sidecar. Stop. A human decides the next step. Never change the sidecar base to the live revision.
- `hash`: the expected hash differs from the normalized text. Stop and check the page file.
- `account`: the credential is not the `ai-agent` publisher account, or that account is also in an admin or bot group. Stop and check the environment values.
- `args`: a flag does not match the sidecar, or a secret-looking argument was given. Flags only confirm the sidecar; they cannot change it.
- `title`, `namespace`, `path`, `encoding`, `size`, `sidecar`: fix the page or the sidecar by pull request, then start again from step 1.
- `config`: the URL or the environment names are unusable. The URL must be https, or http on loopback.
- `timeout`: the save may or may not have happened. Rerun the same command. The publisher's retry scan returns `already-published` when the save went through.
- `api:<code>`: MediaWiki refused the save. Read the code. Do not retry in a loop.

## What the runner will not do

- Retry with a new base, look up the live revision, or loop over pages to work around a refusal.
- Substitute a placeholder, add a commit reference or strip a marker.
- Treat an expected hash, a sidecar or a passing check as approval. No approval record exists.
- Publish Template, Module, MediaWiki, Record or skin pages. Those change by pull request and the sync bot, or through the import bot.
- Apply a rate limit, budget or kill switch. Those are not part of the runner.
