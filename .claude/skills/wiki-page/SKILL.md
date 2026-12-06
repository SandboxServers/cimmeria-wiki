---
name: wiki-page
description: Draft, enrich, check and publish one wiki page batch, from article-type template to the publisher. Load when a page or page batch is being written.
---

# Wiki page

Status: stub, filled by the campaign that builds W3.

1. The architect writes the page batch spec: article type, sources, data blocks.
2. The page-drafter writes draft 1, then draft 2 against the style checklist.
3. The page-enricher adds the enrichment pass; it adds no claim without a citation.
4. The fact-checker and the style-reviewer run in parallel; a fix verdict sends the notes to a fresh page-drafter, at most three passes.
5. Visual QA runs as a script on the review wiki.
6. Reviewers record the artifact's SHA-256, the page and its base revision. The pipeline may pass that SHA-256 to the publisher as an optional expected hash; it is not an approval.
7. The publisher script publishes exactly that content with the base revision; nothing else publishes.

Dossier: harness-design.md section 4 (content pipeline) and section 5 (live wiki powers).
