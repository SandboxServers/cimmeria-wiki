# SGW wiki

The public wiki for Stargate Worlds (SGW), kept as a repository: the page sources, the templates and Lua modules, the house style guide, the import and publishing harness, and the runbooks. Agents draft and review pages; a deterministic publisher script is the only path to the live wiki; humans patrol what is published.

**Status: harness and first drafts; nothing published from here yet.** What exists on `main` now:

- The agent harness (`.claude/`), the house style guide with the provenance label vocabulary, and the per-type page layouts.
- The page drafting contract: page files under `pages/` with `.json` sidecars, described in [pages/README.md](pages/README.md), and checked by `wikilib/page_files.py`.
- The publisher (`wikilib/publisher.py`) and the publisher runner (`wikilib/publish_runner.py`), with the runbook [docs/runbooks/publish-page.md](docs/runbooks/publish-page.md).
- The provenance templates and Lua modules under `bundle/`, and the bundle build (`wikilib/bundle.py`).
- The test stack, the guard extension and the release and deploy templates.

The live wiki is run from a separate deployment, not from this repository. No page has been published from this repository yet. Label lint before publish is in an open pull request and is not on `main`. The launch gates and the proofs they need are tracked in [the design dossier](https://github.com/SandboxServers/Cimmeria/tree/main/docs/analysis/sgw-wiki) in the Cimmeria repository, not here. Packets and campaigns are tracked in [this repository's GitHub Issues](https://github.com/SandboxServers/cimmeria-wiki/issues), the ledger.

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
tools/ci/              check_layout.py check_workflows.py check_evidence.py check_gates.py
                       check-repo.ps1 test-hooks.ps1 test-check-repo.ps1
tools/release/         check_promote.py
wikilib/               page_files.py publish_runner.py publisher.py bundle.py mwapi.py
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

## Commands

| Purpose | Command |
|---|---|
| Create the venv | `pwsh -NoProfile -File tools/dev/bootstrap.ps1` |
| Unit tests | `pwsh -NoProfile -File tools/dev/test.ps1 [-Pattern test_x*.py]` |
| Lint (every `tools/ci/check_*.py`, `php -l` in Docker, `docker compose config -q`) | `pwsh -NoProfile -File tools/dev/test.ps1 -Lint` |
| Contract tests (stack must be up; fails, never skips, if it is down) | `pwsh -NoProfile -File tools/dev/test.ps1 -Contract [-Pattern ...]` |
| Stack | `pwsh -NoProfile -File stack/stack.ps1 fetch\|up\|accounts\|status\|down [-Overlay a,b] [-ComposeOverride <file>]` |
| Runner: check pages, offline | `.venv\Scripts\python.exe -m wikilib.publish_runner check pages --pages pages` |
| Runner: print a page's normalized SHA-256, offline | `.venv\Scripts\python.exe -m wikilib.publish_runner hash <page> --pages pages` |

`test.ps1` prints a last line `test.ps1 status=<pass|fail> suite=<unit|lint|contract> ran=<n> failed=<n>` and exits non-zero on failure.

The runner also has a `publish` command. Only a human runs `publish`, on the wiki host, with credentials from the host secret store. No agent runs it. See [docs/runbooks/publish-page.md](docs/runbooks/publish-page.md) before using any runner command.

## Checks

Run before any change is committed:

```powershell
pwsh -NoProfile -File tools/ci/check-repo.ps1
pwsh -NoProfile -File tools/ci/test-hooks.ps1
pwsh -NoProfile -File tools/ci/test-check-repo.ps1
```

Each prints one `status=` line and exits 0 on pass.

CI (`.github/workflows/ci.yml`) installs `requirements-dev.txt`, runs the unit tests (`python -m unittest discover -s tests/unit -t .`) and then every `tools/ci/check_*.py` in turn. Locally, `tools/dev/test.ps1 -Lint` does the same for the Python checks.

## Licence

Text is published under CC BY-SA 4.0 (owner decision). Images made for the wiki are licensed separately; third-party game material is not stored here.
