# SGW wiki

The public wiki for Stargate Worlds (SGW), kept as a repository: the page sources, the templates and Lua modules, the house style guide, the import and publishing harness, and the runbooks. Agents draft and review pages; a deterministic publisher script is the only path to the live wiki; humans patrol what is published. This is the repository root of that harness (WB-01).

**Status: design and harness only.** No MediaWiki instance is deployed from this repository yet, and no page is published. The launch gates and the proofs they need are tracked in [the design dossier](https://github.com/SandboxServers/Cimmeria/tree/main/docs/analysis/sgw-wiki) in the Cimmeria repository, not here. Packets and campaigns are tracked in [this repository's GitHub Issues](https://github.com/SandboxServers/cimmeria-wiki/issues), the ledger.

## Layout (C1)

```text
.gitattributes .gitignore README.md CLAUDE.md AGENTS.md requirements-dev.txt
.claude/            (the harness; no state fallbacks)
  agents/ skills/ hooks/ settings.json agent-pages.lock
.github/workflows/     ci.yml image.yml release.yml
docs/style/ docs/runbooks/ docs/campaigns/
tools/dev/             bootstrap.ps1 test.ps1
tools/ci/              check_layout.py check_workflows.py check_evidence.py
wikilib/               __init__.py evidence.py canonical.py manifest.py signing.py
                       mwapi.py stack.py publisher.py review_mirror.py (wave 3)
stack/                 compose.yaml versions.lock.json stack.ps1
  mediawiki/           Dockerfile LocalSettings.php
  overlays/            *.php (opt-in config, one file per experiment)
  extensions/CimWikiGuard/  extension.json includes/*.php i18n/en.json
  files/nginx.conf
  release/             Dockerfile.release hooks/ release.ps1 registry.yaml watchtower.yaml (WB-18b, WB-18c)
  vendor/ state/       (gitignored: fetched extensions; generated secrets, ports, flags, logs)
deploy/colo/           compose.yaml env.example README.md (template; never run by an agent)
tests/                 __init__.py unit/__init__.py contract/__init__.py visual/README.md
evidence/              p0/.gitkeep p1/.gitkeep gates/README.md
```

Entries for later waves (`.github/workflows/`, `stack/`, most of `wikilib/`) do not exist yet. `tools/ci/` also holds PowerShell checks (`check-repo.ps1`, `test-hooks.ps1`, `test-check-repo.ps1`) that are run separately.

## Commands (C2)

| Purpose | Command |
|---|---|
| Create the venv | `pwsh -NoProfile -File tools/dev/bootstrap.ps1` |
| Unit tests | `pwsh -NoProfile -File tools/dev/test.ps1 [-Pattern test_x*.py]` |
| Lint (every `tools/ci/check_*.py`, `php -l` in Docker, `docker compose config -q`) | `pwsh -NoProfile -File tools/dev/test.ps1 -Lint` |
| Contract tests (stack must be up; fails, never skips, if it is down) | `pwsh -NoProfile -File tools/dev/test.ps1 -Contract [-Pattern ...]` |
| Stack | `pwsh -NoProfile -File stack/stack.ps1 fetch\|up\|accounts\|status\|down [-Overlay a,b] [-ComposeOverride <file>]` |

`test.ps1` prints a last line `test.ps1 status=<pass|fail> suite=<unit|lint|contract> ran=<n> failed=<n>` and exits non-zero on failure.

## Checks

Run before any change is committed:

```powershell
pwsh -NoProfile -File tools/ci/check-repo.ps1
pwsh -NoProfile -File tools/ci/test-hooks.ps1
pwsh -NoProfile -File tools/ci/test-check-repo.ps1
```

Each prints one `status=` line and exits 0 on pass.

## Licence

Text is published under CC BY-SA 4.0 (owner decision). Images made for the wiki are licensed separately; third-party game material is not stored here.
