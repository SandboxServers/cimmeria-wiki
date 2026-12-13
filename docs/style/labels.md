# Label vocabulary

Status: approved under D17 on 2026-12-12; changes need owner approval.

Every factual statement on a page belongs to exactly one of five provenance tiers. The tier is shown as a label. A sentence that mixes tiers is split, or each part is labelled.

## The five tiers

| Tier | Label (exact text) | What it covers | Required citation |
|---|---|---|---|
| 1 | 2009 design | What the game as designed before its cancellation, its design documents, press, interviews, dev blogs and beta reports said | Archived source: the archive page key and the capture date. Never a copy of the source |
| 2 | Client data | What the shipped client files define: cooked data, strings, definition files, assets | File and entry or key, plus the client build |
| 3 | RE finding | Behaviour inferred from disassembly or wire traces of the client | Finding page, with the binary and version, address or trace, and method |
| 4 | Emulator behaviour | What the Cimmeria emulator does, as of a stated date or release | Code path at a commit, or a test name, or the release tag |
| 5 | Seed data | Values in the Cimmeria seed database, whatever their ancestry | Seed table and key at a commit |

### Rules for the tiers

- **Seed data is its own tier.** The seed is the emulator's database. A seed value is never called the game's own data, shipped data, original data, retail data or 2009 design. Its lineage is not asserted here; a page states lineage only with a cited code path or seed export key. It may be described as matching the client's cooked data only where the import record for that field is marked `matched`. Until a field is compared, it stays `inferred` (see Verification below).
- **Client data is not 2009 design.** The client files are a build artifact. They show what the client could load. They do not show what was playable or intended. A page that says a thing was playable in the 2009 beta needs a tier 1 source.
- **RE finding is not emulator behaviour.** An RE finding says what the client as shipped does. Emulator behaviour says what Cimmeria does today. A page that states both labels both.
- **Emulator behaviour carries a date.** Write "as of 2026-12-05" or name the release. Do not write "currently".
- **Agent-written lore is never official canon.** Prose written by an agent is labelled as such and is never shown as 2009 design, franchise canon or an official statement. Lore pages separate "In Stargate Worlds (tier 1 sources only)", "In the Stargate franchise" and "Community or agent synthesis".

## Where each tier is displayed

- Infobox field `evidence`, one value per record, or per field where a value was edited.
- Inline label: a short bracketed or styled tag after the sentence, for example "(Client data)". Colour is never the only signal; the label text is always present.
- Banners from the status vocabulary below, set by the infobox `status` field.

## Provenance fields the import bot writes

Generated blocks carry these fields next to the tier. They refine the tier; they do not replace it.

| Field | Values |
|---|---|
| Origin | `CME`, `Giza`, `Cimmeria` (import-record enum values, not lineage claims; their meaning is defined by the import record) |
| Evidence | Archive key, pak entry, seed key at a commit, binary observation, or test name |
| Verification | `matched` (compared and agrees), `inferred` (not compared), `unresolved` |
| Applicability | Client build, server release, content revision |
| Playability | `defined`, `implemented`, `tested`, `released`, `deployed`, `observed in play` |

A mismatch is marked with an Origin other than the one it disagrees with, or `unresolved`, as the import record defines. Present in the client files is `defined`, which is not playable.

## Page status labels

Exactly one per page. Approved under D17 on 2026-12-12; changes need owner approval. These describe the page, not a single sentence, and they sit beside the tiers rather than replacing them.

| Label | Meaning |
|---|---|
| Historical SGW evidence | Records what the game, design or archive said. Not a claim about today's server |
| Cimmeria reconstruction | What the emulator rebuilds from the seed, client data or RE |
| Current development | Work on the default branch, not in a tagged release, with the commit named |
| Released and validated | In a tagged release, with the tag and the validation evidence and date named |

## Lifecycle banners (history pages)

- Present in the client files: tier 2 only; says nothing about play.
- Playable in the 2009 beta: needs a tier 1 archive source.
- Cut: in the files, with evidence that it never shipped.
- Speculative: RE pages only, in an "Open questions" section.

## Fix notes

Reviewers use these exact phrases: "unlabelled tier", "uncited", "mixed tiers", "seed called game data", "agent lore as canon", "undated emulator claim".
