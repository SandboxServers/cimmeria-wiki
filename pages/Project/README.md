# Legal page drafts (LR-40, Issue #74)

These are drafts. They are not legal advice and have not been reviewed by counsel. The owner reviews the text in the pull request before merge; the publisher runner neither checks nor records that review. Nothing here is live.

Files: `Privacy_policy`, `Copyrights`, `Terms_of_use`, `DMCA_notice`, `DMCA_counter-notice`, `Contact`, each as `.wiki` plus a `.json` sidecar (`base_revid` null, empty `sources`, no `expected_sha256`). Target titles are `Project:<Title>` (site name Cimmeria Wiki, meta namespace Project).

## Publishing

The agent fence includes Project (4) and Help (12) since LR-11. The text is published by a human through the publisher runner (`docs/runbooks/publish-page.md`) after the owner's review in the pull request (D16); the runner neither checks nor records this review. Footer links for Terms need a `MediaWiki:` message in `bundle/`, not here.

Publish step: each page carries "Page status: Current development (commit to be added at publication)". Under owner ruling D-74a-2, the commit named on a policy page is the commit of the repository state the page was checked against. The page pull request fills it in, as `docs/style/labels.md` requires the commit to be named: replace the parenthetical with that commit in the `.wiki` file and merge that change first. The publisher and the runner add and substitute nothing at save time, so a page still holding the parenthetical must not be published.

## Page notice and status label (owner ruling)

Every page opens with two banner lines: the AI-assisted notice, then one page status label from `docs/style/labels.md`. The style guide (section 8) requires the notice but gives no exact wording; the drafts use "AI-assisted page: drafted by an AI agent; not official canon." Confirm or supply the standard wording.

The pages carry the LR-52 templates: the notice is `{{AI-drafted}}` and the status is `{{Provenance|status=...|commit=...}}`. The notice wording lives in `Template:AI-drafted`, not in the pages.

Label chosen: **Current development**, because these are draft policy pages for work on the default branch, not in a tagged release.

## Markers

Four forms only:

- `[OWNER STEP]`: an action only the owner can do.
- `[COUNSEL TO CONFIRM]`: placed directly after the sentence it covers.
- `(planned)`: a prefix on a practice that is not in force. The pages say "Practices marked (planned) are not in force." A bare `(planned)` without an issue number is a documented deviation from the style rule "Planned per <issue>", until an issue exists. Add the issue number when one is opened.
- `[OWNER TO FILL: short label]`: a value the owner supplies. Examples: trademark notice; governing law and liability wording; effective date; account-deletion offer (for example, renaming an account and removing it from public lists; page history cannot be erased); waiting period before restoration and lawsuit wording; further public contact (such as a community channel).

Some practice statements are written as policy with a `Policy:` prefix and `[COUNSEL TO CONFIRM]`. The pages do not claim enforcement.

## Owner-only snippet: designated agent (add after registration)

[OWNER STEP] Register the designated agent with the US Copyright Office. Then add this section to `Project:DMCA notice`, after the lead:

```
== Designated agent ==
Designated agent for notices of claimed infringement:
* Contact: [mailto:ADDRESS ADDRESS]
* US Copyright Office registration number: [registration number]
```

Use the approved legal contact address for ADDRESS and the real registration number for the `[registration number]` placeholder. This snippet is the only place the ADDRESS placeholder appears. Do not publish the section before registration.

## Dated statements

"As of 2026-12-12, account creation is closed" and the Terms statement that edits go live at once and are patrolled afterwards ("As of 2026-12-12 this is the intended policy (planned)") are dated statements. Update them when accounts open or the owner decision changes.

## Follow-ups

- Category: `Category:Project pages` does not exist in the repository, so the category line is dropped from all six pages. Create the category and add the line back.
- Footer license setting (LR-10): prod settings set no rights URL or text, so the license footer is missing (layout note, unverified).
- CSAM procedure (owner decisions) is only mentioned in Terms; a written procedure is separate.

## Notes

- License: CC BY-SA 4.0 is the owner's decision (repo README, owner decisions). Copyrights links the public license text.
- Plain language: the pages use "you" in plain-language legal text by owner exception, to be confirmed.
- Retention and sign-in: the 90-day access-tool retention, 30-day log IPs, 90-day account age gate plus verified email, Discord/GitHub sign-in, image metadata removal and email-feature-off are design only (owner decisions). The drafts mark each "(planned)"; CheckUser is not loaded and none is configured. Update the pages as each goes live.
- Hosting: the wiki hosts screenshots and Transcript text per the owner decisions. CLAUDE.md bans only committing third-party material to this repository, so there is no conflict.
- The Privacy policy states design from the owner decisions of 2026-12-05 (nothing deployed then). Confirm each statement against the deployed settings before publishing; the drafts cite no code.
- Sidecar `sources` are empty because the pages state policy, not emulator facts.
- The approved legal contact address (owner-approved) is live as a `mailto:` link on the Contact, DMCA notice and DMCA counter-notice pages. Do not copy it elsewhere.

## Open for owner and counsel

1. Counsel review of every page, at each `[COUNSEL TO CONFIRM]`.
2. Status of text decoded from cooked client data, and the trademark notice: not covered by the owner decisions.
3. Confirm the notice wording and the "you" exception.
4. Registration of the designated agent.
