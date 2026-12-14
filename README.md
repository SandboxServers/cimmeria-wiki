# SGW wiki

The public wiki for Stargate Worlds (SGW), kept as a repository: the page sources, the templates and Lua modules, the house style guide, the import and publishing harness, and the runbooks. Agents draft and review pages; a deterministic publisher script is the only path to the live wiki; humans patrol what is published.

**Status: harness and first drafts.** What is on `main`:

- The agent harness (`.claude/`), the house style guide with the provenance label vocabulary, and the per-type page layouts.
- The page drafting contract: page files under `pages/` with `.json` sidecars, described in [pages/README.md](pages/README.md), and checked by `wikilib/page_files.py`.
- The publisher (`wikilib/publisher.py`) and the publisher runner (`wikilib/publish_runner.py`), with the runbook [docs/runbooks/publish-page.md](docs/runbooks/publish-page.md).
- The provenance templates and Lua modules under `bundle/`, and the bundle build (`wikilib/bundle.py`).
- The test stack, the `CimWikiGuard` MediaWiki extension, and the release and deploy templates.

The live wiki runs from a separate deployment, not from this repository. The launch gates (the checks that must pass before public launch) and the proofs they need are tracked in [the design documents](https://github.com/SandboxServers/Cimmeria/tree/main/docs/analysis/sgw-wiki) in the Cimmeria repository. Work items and campaigns are tracked in [GitHub Issues](https://github.com/SandboxServers/cimmeria-wiki/issues) for this repository.

## Layout

```text
.gitattributes .gitignore README.md CLAUDE.md AGENTS.md .mcp.json requirements-dev.txt
.claude/               agents/ skills/ hooks/ settings.json agent-pages.lock
.github/workflows/     ci.yml image.yml launch-gate.yml release.yml uptime.yml
pages/                 page files (.wiki) and sidecars (.json); see pages/README.md
  Project/             the first Project: pages and their README
bundle/                what the sync bot installs, built into bundle.json
  Template/            AI-drafted Provenance Reviewed (.wikitext)
  Module/              Provenance.lua ReviewMark.lua
docs/
  style/               README.md labels.md; types/ (per-article-type layouts)
  runbooks/            README.md publish-page.md host-settings.md
  campaigns/           README.md
tools/dev/             bootstrap.ps1 test.ps1
tools/ci/              check_layout.py check_workflows.py check_evidence.py check_gates.py check_labels.py
                       check-repo.ps1 test-hooks.ps1 test-check-repo.ps1
tools/release/         check_promote.py
wikilib/               page_files.py publish_runner.py publisher.py bundle.py mwapi.py label_lint.py
                       manifest.py canonical.py signing.py evidence.py stack.py review_mirror.py
stack/                 compose.yaml compose.bucket.yaml versions.lock.json stack.ps1
  mediawiki/           Dockerfile LocalSettings.php LocalSettings.prod.php
  extensions/CimWikiGuard/  extension.json includes/ i18n/ maintenance/ sql/
  overlays/            opt-in config, one file per experiment
  release/             Dockerfile.release hooks/ release.ps1 registry.yaml watchtower.yaml
  p1/ mariadb/ files/  prototype bucket records, account script, nginx config
deploy/colo/           compose.yaml env.example README.md and templates (never run by an agent)
tests/                 unit/ contract/ fixtures/ visual/
evidence/gates/        README.md (prototype evidence goes to evidence/p0/ and evidence/p1/)
```

`AGENTS.md` holds the rules for non-Claude agent tools and points to `CLAUDE.md`. `.mcp.json` is the MCP server configuration, currently empty.

## Commands

| Purpose | Command |
|---|---|
| Create the venv | `pwsh -NoProfile -File tools/dev/bootstrap.ps1` |
| Unit tests | `pwsh -NoProfile -File tools/dev/test.ps1 [-Pattern test_x*.py]` |
| Lint (every `tools/ci/check_*.py`, `php -l` in Docker, `docker compose config -q`) | `pwsh -NoProfile -File tools/dev/test.ps1 -Lint` |
| Label lint over `pages/`, offline (a heuristic floor, not a fact check or an approval) | `python tools/ci/check_labels.py [--pages DIR]` |
| Contract tests (stack must be up; fails, never skips, if it is down) | `pwsh -NoProfile -File tools/dev/test.ps1 -Contract [-Pattern ...]` |
| Stack, main commands | `pwsh -NoProfile -File stack/stack.ps1 fetch\|up\|accounts\|status\|down\|checkpoint <dir>\|restore <path> [-Overlay a,b] [-ComposeOverride <file>]` |
| Runner: check pages, offline | `.venv\Scripts\python.exe -m wikilib.publish_runner check pages --pages pages` |
| Runner: print a page's normalized SHA-256, offline | `.venv\Scripts\python.exe -m wikilib.publish_runner hash <page> --pages pages` |

`test.ps1` prints a last line `test.ps1 status=<pass|fail> suite=<unit|lint|contract> ran=<n> failed=<n>` and exits non-zero on failure.

The runner's `check` and `hash` commands run offline. Its `publish` command calls the publisher script (`wikilib/publisher.py`). Before any login or network call, `publish` runs the label lint (`wikilib/label_lint.py`) on the page; a refusal is `labels:<code>`, and the lint is a floor, not a fact check or an approval. Only a human runs `publish`, on the wiki host, with credentials from the host secret store. No agent runs it. See [docs/runbooks/publish-page.md](docs/runbooks/publish-page.md) before using any runner command.

## Checks

Run before any change is committed:

```powershell
pwsh -NoProfile -File tools/ci/check-repo.ps1
pwsh -NoProfile -File tools/ci/test-hooks.ps1
pwsh -NoProfile -File tools/ci/test-check-repo.ps1
```

Each prints one `status=` line and exits 0 on pass.

CI (`.github/workflows/ci.yml`) runs on pull requests and on pushes to `main`. It installs `requirements-dev.txt`, runs the unit tests (`python -m unittest discover -s tests/unit -t .`), then every `tools/ci/check_*.py`, then `tools/ci/check-repo.ps1` under PowerShell 7. It also runs `php -l` on every PHP file under `stack/` in a `php:8.3-cli` container, and `docker compose -f stack/compose.yaml config -q`. Locally, `tools/dev/test.ps1 -Lint` runs the `tools/ci/check_*.py` checks, `php -l` and the compose config check.

## License

As of 2026-12-14, nothing has been published from this repository. The text is licensed under CC BY-SA 4.0 (owner decision). Images made for the wiki are licensed separately; third-party game material is not stored here.
