---
name: data-import
description: Run the import dry-run when the Cimmeria seed export changes, and summarise the diff. Load when the seed export changes or a Record page type changes.
---

# Data import

Status: stub, filled by the campaign that builds W3.

1. The data-steward sees the seed export change and runs the import dry-run.
2. Summarise the diff by page type with counts, never record contents.
3. Open a PR with the summary; a schema change goes to the architect.
4. The import bot performs the real import as step 5 of a signed release, with provenance per block.

Dossier: harness-design.md section 3 (data roster) and data-provenance-and-credits.md section 5.
