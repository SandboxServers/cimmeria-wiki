---
name: restore-drill
description: Run the scheduled restore drill on a scratch target and report the result. Load for backup checks and restore drills.
---

# Restore drill

Status: stub, filled by the campaign that builds W4.

1. The backup-warden confirms the last scheduled backup ran.
2. Restore it to the scratch target named in the runbook.
3. Run the verify checks and record pass or fail with the evidence file names.
4. A failed drill is recorded as a finding and raised to the owner.

Dossier: harness-design.md section 3 (backup-warden) and section 9 (what is not tested).
