---
name: ship-pr
description: 'Take a change in the SGW wiki repository from a branch to a reviewed pull request, the way this repo ships. Use when committing, pushing, opening a PR, or checking CI on a PR. Triggers include "open a PR", "ship it", "is CI green".'
---

# Ship a PR

This repository has no build lane. The checks are `tools/ci/check-repo.ps1` and `tools/ci/test-hooks.ps1`, and both must print `status=pass` before a commit.

## Steps

1. Work on a branch created from `main`, never on `main` itself. Use PowerShell only.
2. Run both checks from the repository root:
   `pwsh -NoProfile -File tools/ci/check-repo.ps1` and `pwsh -NoProfile -File tools/ci/test-hooks.ps1`.
3. Stage only the files of the change (`git add <paths>`). Never `git add -A` over a folder with local state.
4. Commit with a subject that names the change, then a blank line and the attribution lines from the session.
5. Push the branch and open the PR with `gh pr create`. The body states what changed, which checks ran and their `status=` lines, and anything left open.
6. Wait for CI by checking the PR's status, not by a polling loop. Address review notes in new commits; do not amend a commit that others have reviewed.
7. Merge only when the owner says so. Agents never change branch protection, rulesets or repository secrets.

## Never

- `git stash`, `git worktree prune`, `git push --force`.
- Any step that publishes to the live wiki. Publishing is the publisher script's job, against the base revision.
- Committing a secret, a token, an IP address other than loopback, or an account name. Run the scan in `check-repo.ps1` first.
