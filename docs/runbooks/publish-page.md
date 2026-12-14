# Publish a page with the publisher runner (LR-74)

The runner (`wikilib/publish_runner.py`) takes one committed page file under `pages/`, with its `.json` sidecar, and makes one call to the existing `publish()`. It adds no publishing rules of its own. Run it on the wiki host only, against a checkout of a merged commit. The orchestrator never runs it, and no model holds the publisher credential.

Commands below use `<checkout>` for the merged checkout and `.venv\Scripts\python.exe` for the repository virtual environment.

## Who runs publish

Only a human runs the `publish` subcommand. No agent runs it, sets, reads or inherits the three publisher variables, and no skill or agent definition names it. Until a wrapper that loads the credential for a human exists (LR-94b), the human loads the values in their own session from the host secret store, by name, without typing a value on a command line. Never type a secret value, for example as `$env:NAME = '...'`: PowerShell's history (PSReadLine) records that line in plain text. The offline commands (`check` and `hash`) need no credential and make no network call.

## Before you start

1. The owner reviews the page text in the pull request before merge. The runner neither checks nor records this review, and it is not an approval record.
2. Merge the page change to `main` by pull request. Record the merged commit.
3. Fill every placeholder in the page by that pull request, for example the commit reference in a status line. The runner does not substitute placeholders or strip markers. A page that still contains one publishes exactly as written, so do not run it until the text is final.
4. On the wiki host, check out the merged commit into a clean directory. Do not publish from a tree with local edits.

## Offline checks (no credential, no network)

5. Check the whole tree: `.venv\Scripts\python.exe -m wikilib.publish_runner check <checkout>\pages --pages <checkout>\pages`
6. Check the one page you will publish. The same command takes the page path in place of the directory.
7. Optional: `hash <page> --pages <checkout>\pages` prints the normalized SHA-256 for a reviewer to copy into `expected_sha256`. A matching hash is a check on the bytes, not an approval.

## Publish (human only)

8. [HUMAN] Load the three variables for the publisher account, `CIMWIKI_PUBLISH_URL`, `CIMWIKI_PUBLISHER_LOGIN` and `CIMWIKI_PUBLISHER_BOT_PASSWORD`, from the host secret store as described in "Who runs publish". Only the names appear in this runbook. Never pass a secret on the command line; the runner refuses secret-looking arguments.
9. [HUMAN] Run: `.venv\Scripts\python.exe -m wikilib.publish_runner publish <checkout>\pages\Project\<Title>.wiki --pages <checkout>\pages`
10. Read the single JSON line on stdout. Exit 0 means `published` or `already-published`. Exit 2 means `refused`, with a `reason`. Exit 1 means an unexpected error.
11. Check recent changes for the page. The revision carries the `cimwiki-ai` tag.

## Reasons and what to do

- `base`: the page changed after the base revision in the sidecar. Stop. A human decides the next step. Never change the sidecar base to the live revision.
- `hash`: the expected hash differs from the normalized text. Stop and check the page file.
- `account`: the credential is not the `ai-agent` publisher account, or that account is also in an admin or bot group, or holds the bot, autopatrol or patrol right. Stop and check the environment values.
- `args`: a flag does not match the sidecar, or a secret-looking argument was given. Flags only confirm the sidecar; they cannot change it. See the known limitation below.
- `title`, `namespace`, `path`, `encoding`, `size`, `sidecar`: fix the page or the sidecar by pull request, then start again from step 1. A `path` refusal also covers a non-lowercase percent escape, a raw reserved character (`: ? * " < > |`) or a MediaWiki-illegal character (`# [ ] { }`) in a file name.
- `config`: the URL or the environment names are unusable. The URL must be https, or http on loopback.
- `timeout`: the save may or may not have happened. Rerun the same command. The publisher's retry scan returns `already-published` when the save went through.
- `unexpected`: an error outside the page checks, such as a refused link under `pages/` or an OS error. Exit 1. Do not retry in a loop; a human reads the cause.
- `api:<code>`: MediaWiki refused the save. Read the code. Do not retry in a loop.
- `labels:<code>`: the label lint (LR-56, `wikilib/label_lint.py`) refused the page before any network call. `<code>` is one of `status`, `notice`, `unlabelled`, `uncited`, `seed-wording`, `undated` or `lore`, and the matching fix note is in `docs/style/labels.md`. Fix the page text by pull request (reword the sentence; an exemption marker in the page is ignored) and start again from step 1. The lint is a floor: a pass is not a fact check, a style review or an approval.

The label lint reads at most 40 levels of nested templates. A page nested deeper than that is refused as `labels:unlabelled`, because its labels cannot be read reliably; reduce the nesting in the page and start again from step 1. An element that is opened and never closed, such as `<nowiki>` or `<pre>`, is treated as literal text, as MediaWiki does, so the text after it is checked as prose. An unterminated `<!--` comment runs to the end of the page, so labels after it do not count.

## Known limitation: secret-shaped names

The runner refuses any argument whose text contains `passw`, `secret`, `cookie`, `token`, `api_key` or `bot_pass` (case-insensitive; `-` or nothing may replace `_`). The check runs on every argument, including the page path. So this runner cannot publish a page whose file name contains one of those words, for example `Password_reset` or `Login_tokens`. Such a page is refused with `args` before any network call. This is a known limitation, not a bug to work around: do not rename the page to get past it without an owner decision, and do not weaken the check.

## What the runner will not do

- Retry with a new base, look up the live revision, or loop over pages to work around a refusal.
- Substitute a placeholder, add a commit reference or strip a marker.
- Treat an expected hash, a sidecar or a passing check as approval. No approval record exists.
- Publish Template, Module, MediaWiki, Record or skin pages. Those change by pull request and the sync bot, or through the import bot.
- Publish for an account that holds the bot, autopatrol or patrol right, or an admin or bot group.
- Apply a rate limit, budget or kill switch. Those are not part of the runner.
