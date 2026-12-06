---
name: incident
description: Handle a live incident on the wiki - detect, summarise, page the owner and moderators, who act with core MediaWiki tools. Load when an alert fires.
---

# Incident

Status: stub, filled by the campaign that builds W4.

1. The incident-watcher reads the alerts and the wiki logs and decides whether an incident is under way.
2. It writes the summary, the evidence and the recommended switches, and pages the owner and moderators.
3. The owner or a moderator acts. No agent holds a revert, block or switch power.
4. There is no agent kill switch (owner decision, 2026-12-05). If an agent account misbehaves, the owner or a moderator blocks it with core MediaWiki block and revokes its bot password by hand. `read-only` is for maintenance, not for agents.

Dossier: harness-design.md section 5 (one-step stop) and section 7 (human decisions).
