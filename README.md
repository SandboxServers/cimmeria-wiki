# SGW wiki

The public wiki for Stargate Worlds (SGW), kept as a repository: the page sources, the templates and Lua modules, the house style guide, the import and publishing harness, and the runbooks. Agents draft and review pages; a deterministic publisher script is the only path to the live wiki; humans patrol what is published.

**Status: design and harness only.** No MediaWiki instance is deployed from this repository yet, and no page is published. The launch gates and the proofs they need are tracked in [the plan](https://github.com/SandboxServers/Cimmeria/tree/main/docs/analysis/sgw-wiki), not here. Campaigns are tracked as GitHub Issues.

## Layout

```text
CLAUDE.md                 core rules for Claude Code sessions
AGENTS.md                 the same rules for other tools
.mcp.json                 MCP servers (none wired yet)
.gitattributes .gitignore
.claude/
  settings.json           default agent: orchestrator; session hooks and permissions
  agents/                 one file per agent, plus the roster README
  skills/                 recipes for recurring work (stubs until their campaign lands)
  hooks/                  shell_guard, orchestrator_guard, resume_card (PowerShell)
  agent-pages.lock        pinned revision ids of Agent: pages
docs/
  style/                  house style guide and article-type layouts
  runbooks/               operational runbooks
evidence/
  p0/ p1/                 prototype results (never satisfy a gate)
  gates/                  gate evidence, written only against a real release
tools/ci/
  check-repo.ps1          layout, JSON, hook parse, links, CRLF, length, wording, secret and address scan
  test-hooks.ps1          behaviour tests for the three hooks and their settings.json commands
  test-check-repo.ps1     injects one violation at a time into a copy and expects one problem line each
tests/visual/             visual QA projects (placeholder)
```

## Checks

```powershell
pwsh -NoProfile -File tools/ci/check-repo.ps1
pwsh -NoProfile -File tools/ci/test-hooks.ps1
pwsh -NoProfile -File tools/ci/test-check-repo.ps1
```

Each prints one `status=` line and exits 0 on pass.

## Licence

Text is published under CC BY-SA 4.0 (owner decision). Images made for the wiki are licensed separately; third-party game material is not stored here.
