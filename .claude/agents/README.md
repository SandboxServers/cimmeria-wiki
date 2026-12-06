# Agents

Each agent is one file here with a fixed tool set and model. No agent holds a wiki credential; output reaches the live wiki only through the publisher script.

| Agent | Model | One line |
|---|---|---|
| `orchestrator` | sonnet | Routes requests, asks the owner, dispatches; no shell |
| `architect` | opus | Designs campaigns, page batches and the packet table |
| `page-drafter` | haiku | Drafts pages from templates and cited sources |
| `page-enricher` | sonnet | Adds lead, context, links and structure without new claims |
| `fact-checker` | sonnet | Read-only check of claims, citations and provenance labels |
| `style-reviewer` | sonnet | Read-only check against the house style guide |
| `page-designer` | sonnet | Templates, Lua modules, skin CSS and theme tokens |
| `design-reviewer` | sonnet | Read-only review of design PRs |
| `data-steward` | haiku | Import dry-run on seed changes; opens the diff PR |
| `ops` | haiku | git, gh and the allowlisted scripts |
| `infra-dev` | sonnet | Compose, image, proxy, baseline and CI by PR |
| `upgrade-steward` | sonnet | Upgrade plans and checkpoint-then-verify steps |
| `security-reviewer` | opus | Read-only security review against the design and gates |
| `backup-warden` | haiku | Backup checks and restore drills |
| `patrol-assistant` | haiku | Patrol digest; never patrols |
| `incident-watcher` | sonnet | Detects incidents and pages; holds no block, revert or switch power |
| `docs-writer` | sonnet | Repository docs, runbooks, Help and Project drafts |
| `memory-curator` | sonnet | Drafts Agent Lessons and Advice entries |
| `packet-coder` | haiku | Implements one work packet and commits locally |
| `packet-reviewer` | sonnet | Read-only review of packets; writes fix notes |

`packet-coder` and `packet-reviewer` are workflow agents outside the roster: a packet is dispatched to them one at a time, and the orchestrator does not route to them.

Scripts that are not agents (a script, no model):

| Script | Role |
|---|---|
| `publisher` | The only path for agent output to the live wiki: saves the exact bytes, refused on a stale base revision, every edit tagged `cimwiki-ai` |
| `sync-bot` | Installs the signed template and module bundle in a release |
| `import-bot` | Imports the signed data export into `Record:` |
| `visual-qa` | Renders the viewport matrix and inspections |
