---
name: incident
description: Handle a live incident on the wiki - detect, summarise, page the owner and moderators, and use the kill switch when needed. Load when an alert fires.
---

# Incident

Status: stub, filled by the campaign that builds W4.

1. The incident-watcher reads the alerts and the wiki logs and decides whether an incident is under way.
2. It writes the summary, the evidence and the recommended switches, and pages the owner and moderators.
3. The owner or a moderator acts. No agent holds a revert, block or switch power.
4. The kill-switch runbook blocks the scripted accounts and revokes their credentials, in one drilled script.

Dossier: harness-design.md section 5 (one-step stop) and section 7 (human decisions).
