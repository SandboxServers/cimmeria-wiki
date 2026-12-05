---
name: page-design
description: Change templates, Lua modules, skin CSS or theme tokens by pull request, with contrast and mobile checks. Load for any presentation-layer change.
---

# Page design

Status: stub, filled by the campaign that builds W3.

1. The page-designer makes the change on a branch, never on the live wiki.
2. Check contrast, alt text and mobile width for every changed element.
3. The design-reviewer renders the changed templates on the test wiki and checks that pages using them still render.
4. Merge is the owner's decision; the sync bot installs the signed bundle in a release.

Dossier: harness-design.md section 3 (design roster) and writing-and-design.md section 6.
