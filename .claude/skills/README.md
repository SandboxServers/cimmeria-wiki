# Skills

Each folder holds one `SKILL.md` whose front-matter `name` equals the folder name. A skill is a recipe: load it when the work matches its description. Most skills here are stubs until the campaign that builds their subject fills them in; `ship-pr` is live.

`.claude/agent-pages.lock` pins the revision ids of each agent's `Agent:` pages by SHA-256 for the loader. Agents read their lessons and advice only from pinned revisions, so an edit that lands on the wiki is not loaded until it is pinned through a reviewed pull request. The file starts empty: `{"schema": "cimwiki-agent-pages-lock/1", "pages": {}}`.
