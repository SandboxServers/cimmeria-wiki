# Style guide

The house style guide. Every writer, enricher and reviewer reads it; "uncited" and "unlabelled tier" are fix notes against it. The tier names and labels are defined in [labels.md](labels.md).

## 1. Evidence model

Every factual statement carries one of five tiers: 2009 design, client data, RE finding, emulator behaviour, seed data. See [labels.md](labels.md) for exact label text and required citations. Do not merge tiers in one sentence without labels: "In the client data, X is defined; as of 2026-12-05 the emulator does Y."

Facts about the emulator come from the code, the seed export and server state, never from an existing wiki page. The `RE:` namespace is the one exception, and only after it is checked against the code and the binary.

## 2. Canon rule

- Nothing an agent writes is official canon. Agent-written lore is labelled and kept apart from sourced material.
- Only a tier 1 source supports a claim about what the game said, intended or made playable.
- A seed value is never called the game's own data, shipped data, original data, retail data or 2009 design.
- Content in the client files is not thereby playable, released in play or canon. Say which of these is meant.
- Franchise (Stargate) material is labelled as franchise, never as Stargate Worlds design.
- Lore pages separate "In Stargate Worlds (tier 1 sources only)", "In the Stargate franchise" and "Community or agent synthesis".

## 3. Citation rule

- Every claim at tiers 3 to 5 cites a code path or commit, a finding page, a test, or a seed table and key.
- Tier 1 claims cite the archived source by capture. Summarize; never copy the source text.
- Tier 2 claims cite the file and entry or key, and the client build.
- Use `<ref>` after punctuation. No bare URLs. Mark gaps with `{{citation needed}}` rather than inventing a source.
- A reviewer checks each cited claim against its source. A reference that cannot be found is a defect.
- No third-party transcripts, images or proprietary binaries are reproduced. Short verbatim game text (descriptions, dialogue) is quoted only as client data, labelled, and kept to what the page needs.

## 4. Tone and framing

- Neutral third person. "The player" in mechanics prose. No "I" or "we". "You" only on Guide pages.
- Stargate Worlds was cancelled, so top-level and real-world statements are in the past tense. Mechanics, data and lore are in the present tense as descriptions of content.
- Emulator statements are present tense with an "as of" date or release. Avoid "currently", "recently" and other time-relative words.
- No future tense for plans. Write "Planned per <issue>".
- Do not state a prediction as fact. Attribute it.
- Report contradictions between sources; do not smooth them over.
- Prefer prose to long quote dumps. No speculation outside the RE "Open questions" section. In trivia, "if in doubt, leave it out".

## 5. Titles, spelling, numbers

- Titles use the exact in-game label, singular, sentence case otherwise. Lowercase type suffixes such as "(ability)", "(item)", "(NPC)".
- Sentence-case headings with no links. Headings never skip levels.
- American English. Numerals for game values; words under ten in prose.
- Dates: `YYYY-MM-DD` in tables, "5 December 2026" in prose, UTC.
- Hex as `0x07`, lowercase x, uppercase digits, in `<code>`. State when a value is in engine units.

## 6. Quotations and dialogue

Dialogue is verbatim, double-quoted and italic, labelled as client data. `{{sic}}` follows an error. Use a `<Player>` placeholder for the player's name.

## 7. Accessibility

Alt text and caption on every image. `scope` on table headers and a caption. Never convey meaning by colour alone; every status colour has a text label. Contrast meets WCAG AA in both themes. No Unicode arrows as icons.

## 8. AI authorship

Agent-written pages carry an AI-assisted notice. Every agent edit carries the `cimwiki-ai` change tag and stays visible in recent changes; the pull request that adds an agent-drafted page names the drafting agent. No invented citations. A review mark records one human patrol of one exact revision; it is not an approval step.

## 9. Page frame

Order: hatnote, status banner, infobox, lead, body, See also, References, navbox, categories. The lead bolds the title once, says what the subject is, then gives its tier. Omit empty sections. Each page shows exactly one page status label ([labels.md](labels.md)); the labels are approved under D17 on 2026-12-12, and changes need owner approval.

Article-type layout pages for the pilot types are in [types/](types/README.md). The names in them are an interface; changes go through the LR-52 and LR-54p reviewers.

## 10. Process

Style changes are proposed in an issue or pull request to this directory and adopted by consensus. The label vocabulary was approved under D17 on 2026-12-12; changes to it need owner approval.
