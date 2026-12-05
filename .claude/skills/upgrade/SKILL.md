---
name: upgrade
description: Plan and verify a MediaWiki point or LTS upgrade, an extension bump or a security advisory fix. Load for any upgrade or dependency change to the wiki stack.
---

# Upgrade

Status: stub, filled by the campaign that builds W4.

1. The upgrade-steward reads the release notes and lists the extensions affected.
2. Write the checkpoint step: a backup and a restore check before anything changes.
3. Apply the change on a branch and run the verify step against the test stack.
4. The LTS go-live is the owner's decision, after the plan.

Dossier: harness-design.md section 3 (care roster) and security-design.md section 3.
