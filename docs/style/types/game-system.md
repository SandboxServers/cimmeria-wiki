# Layout: Game system

Pilot layout for the Game system article type (Main, IA 2.6). Facts come from the Cimmeria code and the seed export, each cited at a pinned commit. This page states no fact about the game, the client or the emulator. The names here are an interface; see [README.md](README.md).

## 1. Purpose and namespace

A Game system page describes one game system for readers, from the Cimmeria code and the seed export. It is written in the Main namespace.

- Facts come from the Cimmeria code and from the seed (`db/resources/**/Seed`), at a pinned commit of Cimmeria origin/main (owner ruling D-51d).
- The directory `db/sgw` holds runtime state and test fixtures. It is never content, and no claim is taken from it.
- The type carries no generated block and no `Record:` render. It needs neither the Bucket schema nor the LR-60 to LR-62 work.
- Not this type: policy and help pages (see [policy-and-help.md](policy-and-help.md)), and pages in the `Dev:`, `RE:` and `Update:` namespaces.

## 2. Title rule

- The title is the in-game label of the system, singular, sentence case otherwise (style section 5). It holds no colon. A lowercase type suffix in parentheses is added only when the label alone is ambiguous.
- The file is `pages/Main/<Title>.wiki`, with the sidecar `pages/Main/<Title>.json` beside it. The `Main` directory has no prefix.
- A space in the title is `_` in the file name. `Example game system` maps to `pages/Main/Example_game_system.wiki`.
- In a file name, `: ? * " < > | %` are written as `%3A %3F %2A %22 %3C %3E %7C %25` in uppercase. A raw `: ? * " < > |` or `# [ ] { }` in a file name is refused.
- A subpage `/` is a subdirectory.
- The sidecar `title` must match the title mapped from the path (`title_from_parts` in `wikilib/page_files.py`).

## 3. Page status label

- Allowed: `Cimmeria reconstruction` and `Current development`.
- Default: `Cimmeria reconstruction`, for what the emulator rebuilds from the seed.
- `Current development` (work on the default branch, not in a tagged release) names the commit (labels.md). The status call then carries `commit=`.
- The other two labels are not used on this type.

## 4. Allowed tiers and citations

- The tiers used are `Emulator behaviour` and `Seed data`. The other three tiers are not used on this type.
- `Emulator behaviour`: each claim cites a code path at a pinned commit and carries an "as of" date, for example "as of 2026-12-05". A test name or a release tag may be cited instead of a code path (labels.md). Hand-written prose is allowed for the pilot (owner ruling D-51b).
- `Seed data`: each claim cites the seed table and key at a pinned commit. The path is under `db/resources/**/Seed`.
- Pinned commits: every commit is a 40-hex commit on Cimmeria origin/main and is recorded in the sidecar. A local-only commit is never pinned (owner ruling D-51d).
- Sidecar mapping: each citation has one entry in `sources`, `{repo, commit, path, tier}`. `repo` names the Cimmeria repository, `commit` is the pinned commit, `path` is the code path or the seed file, and `tier` is the exact label text above.
- Use a plain `<ref>` after the punctuation. A claim without a citation is left out. A gap is marked as style section 3 says; this type adds no template of its own.
- No Open questions section. Speculation belongs only to RE pages (style section 4).

## 5. Infobox

The template is `Infobox/Game system`. This layout names it; LR-54p builds it.

| Parameter | Required | Allowed values | Carries (labels.md field) |
|---|---|---|---|
| `status` | required | `Cimmeria reconstruction` or `Current development` (section 3) | Page status label, shown in the banner |
| `commit` | required when `status` is `Current development`, otherwise optional | 40 lowercase hex characters | The commit that the Current development label names |
| `evidence` | optional | `Emulator behaviour` or `Seed data` (section 4), one value per record or per edited field | Infobox field `evidence` (labels.md, where each tier is displayed) |

- The Provenance fields that the import bot writes (Origin, Verification, Playability) are not used on this type.
- The status call in section 6 is the only status call on the page. The `status` parameter must agree with it. LR-54p must not add a second status call.

## 6. Provenance and notice calls

Template forms only. A literal banner line is refused by the LR-56 lint (owner ruling D-56c). The interface names are `AI-drafted` and `Provenance` (LR-52).

- `{{AI-drafted}}` appears once per page, in the status banner group (section 7).
- `{{Provenance|status=Cimmeria reconstruction}}` appears once per page. Where the status is `Current development`, the call carries `commit=` with the 40-hex commit from section 3.
- An inline tier tag follows the sentence it labels: `{{Provenance|tier=Emulator behaviour}}` or `{{Provenance|tier=Seed data}}`. The tag comes after the punctuation and before the `<ref>`.

## 7. Section skeleton

The order follows the style guide, section 9.

1. Hatnote. Optional; omit when empty.
2. Status banner group: the `{{AI-drafted}}` line, then the status call (section 6). Required.
3. Infobox `Infobox/Game system`. Required.
4. Lead. Bolds the title once, says what the system is, and names the tiers the page uses (Emulator behaviour and Seed data). Required.
5. Body, with `==` headings in sentence case and no level skipped. Required.
6. See also. Optional.
7. References: `<references />`. Required when the page has a `<ref>`.
8. Navbox. Optional.
9. Categories. Optional.

## 8. Worked example

Everything in this example is a placeholder marked as an example. It is not a fact about the game, the client, the emulator or the seed.

File: `pages/Main/Example_game_system.wiki`
Sidecar: `pages/Main/Example_game_system.json`

```wikitext
{{AI-drafted}}
{{Provenance|status=Cimmeria reconstruction}}
{{Infobox/Game system|status=Cimmeria reconstruction|evidence=Emulator behaviour}}

'''Example game system''' is a placeholder page. It shows the frame of this type and states no fact about the game.

== Example behaviour ==
This placeholder sentence describes no game content.{{Provenance|tier=Emulator behaviour}}<ref>Example placeholder: code path example/path/for/illustration.cs at commit 0123456789abcdef0123456789abcdef01234567, as of 2026-12-14.</ref>

== Example data ==
This placeholder sentence describes no seed value.{{Provenance|tier=Seed data}}<ref>Example placeholder: seed table and key at commit 0123456789abcdef0123456789abcdef01234567. Not a real key.</ref>

== References ==
<references />
```

```json
{
  "title": "Example game system",
  "base_revid": null,
  "sources": [
    {
      "repo": "cimmeria",
      "commit": "0123456789abcdef0123456789abcdef01234567",
      "path": "example/path/for/illustration.cs",
      "tier": "Emulator behaviour"
    },
    {
      "repo": "cimmeria",
      "commit": "0123456789abcdef0123456789abcdef01234567",
      "path": "db/resources/example/Seed/placeholder",
      "tier": "Seed data"
    }
  ]
}
```

The example commit is a placeholder, not a pinned commit.

## 9. Drafter don'ts

- No `~~~`, `subst:` or `safesubst:` anywhere in the text. The publisher refuses the page (`pst`).
- No claim taken from `db/sgw`, which holds runtime state and test fixtures.
- No fact taken from an existing wiki page.
- No seed value described as the game's own data. The seed is `Seed data` only; the lineage rules are in labels.md.
- No claim without a citation to a pinned commit and a date. No commit that is not on Cimmeria origin/main, and no local-only commit.
- No generated block and no `Record:` render on this type.
- No tier other than the two in section 4. The other three tier labels in labels.md are not used on this type.
- No Open questions section, and no placeholder commit left in a page at publish time.
