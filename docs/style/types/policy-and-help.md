# Layout: Policy and help

Pilot layout for the Policy and help article type (IA 2.8). A drafter, an enricher or a reviewer reads this page before touching a page of this type. The names here are an interface; see [README.md](README.md). This page states no fact about the game, the client, the emulator or the seed.

## 1. Purpose and namespace

Policy and help pages describe the wiki itself: rights, retention, accounts, editing and how to use the site. They are reader-facing prose.

- Namespace `Project` holds policy pages, including the LR-40 legal pages. Namespace `Help` holds help pages, including the LR-97 pages.
- Both are prose namespaces. Agents write them only through the publisher runner (`docs/runbooks/publish-page.md`).
- A subpage is written with `/` in its title (section 2).
- Not this type: game content (see [game-system.md](game-system.md)). Templates, modules, MediaWiki messages and Record pages are not written by agents.

## 2. Title rule

- The title is the subject in sentence case after the namespace prefix, singular, with no full stop at the end, for example `Project:Privacy policy`. No link appears in a title or a heading.
- The file is `pages/<Namespace>/<Title>.wiki`, with the sidecar `pages/<Namespace>/<Title>.json` beside it. The directory names are exactly `Project` and `Help`.
- A space in the title is `_` in the file name. `Project:Privacy policy` maps to `pages/Project/Privacy_policy.wiki`.
- A subpage `/` is a subdirectory. `Project:Help/Rules` maps to `pages/Project/Help/Rules.wiki`.
- In a file name, `: ? * " < > | %` are written as `%3A %3F %2A %22 %3C %3E %7C %25` in uppercase. A raw `: ? * " < > |` or `# [ ] { }` in a file name is refused.
- The sidecar `title` is the full title with its prefix. It must match the title mapped from the path (`title_from_parts` in `wikilib/page_files.py`).

## 3. Page status label

- Allowed: `Current development`.
- Default: `Current development`.
- The other three labels are not used on this type.

`Current development` names a commit (labels.md). The commit is the repository state the page was checked against (owner ruling D-74a-2). It is written into the status call in section 6 and never left as a placeholder.

## 4. Allowed tiers and citations

- Tiers: none. A policy or help page carries no tier label, and its sidecar `sources` list is empty. The Project and Help namespaces are tier-free unless a tier label appears (LR-56).
- A claim about wiki configuration (rights, retention, accounts, editing) cites the repository file that states it, at a commit. The citation is a plain `<ref>` after the punctuation. It names the repository, the file path and the 40-hex commit. No tier label is added (owner ruling D-51c).
- Example form, inside a `<ref>`: repository file `pages/Project/Privacy_policy.wiki` at commit `<40 hex>`.
- Plans are written as "Planned per <issue>" (style section 4).

## 5. Infobox

The template is `Infobox/Policy and help`. This layout names it; LR-54p builds it.

| Parameter | Required | Allowed values | Carries (labels.md field) |
|---|---|---|---|
| `status` | required | `Current development` (section 3) | Page status label, shown in the banner |
| `commit` | required | 40 lowercase hex characters, the commit named in section 3 | The commit that the Current development label names |

- There is no `evidence` parameter, because this type carries no tier (section 4).
- The status call in section 6 is the only status call on the page. The `status` parameter must agree with it. LR-54p must not add a second status call, which the Provenance template flags as "More than one page status".

## 6. Provenance and notice calls

Template forms only. A literal banner line is refused by the LR-56 lint (owner ruling D-56c). The interface names are `AI-drafted` and `Provenance` (LR-52).

```wikitext
{{AI-drafted}}
{{Provenance|status=Current development|commit=<40 hex>}}
```

- `{{AI-drafted}}` appears once per page, in the status banner group (section 7).
- `{{Provenance|status=...}}` appears once per page. Its `commit=` is the 40-hex commit from section 3.
- No `{{Provenance|tier=...}}` call is used on this type.

## 7. Section skeleton

The order follows the style guide, section 9.

1. Hatnote. Optional; omit when empty.
2. Status banner group: the `{{AI-drafted}}` line, then the `{{Provenance|status=...}}` line (section 6). Required.
3. Infobox `Infobox/Policy and help`. Required.
4. Lead. Bolds the title once, says what the page is, and names no tier because this type has none. Required.
5. Body, with `==` headings in sentence case and no level skipped. Required.
6. See also. Optional.
7. References: `<references />`. Required when the page has a `<ref>`.
8. Navbox. Optional.
9. Categories. Optional.

## 8. Worked example

Everything in this example is a placeholder marked as an example. It is not a statement of wiki policy.

File: `pages/Project/Example_policy_page.wiki`
Sidecar: `pages/Project/Example_policy_page.json`

```wikitext
{{AI-drafted}}
{{Provenance|status=Current development|commit=0123456789abcdef0123456789abcdef01234567}}
{{Infobox/Policy and help|status=Current development|commit=0123456789abcdef0123456789abcdef01234567}}

'''Example policy page''' is a placeholder that shows the frame of this type. It states no wiki policy.

== Example section ==
This placeholder sentence states no policy.<ref>Example placeholder: repository file pages/Project/README.md at commit 0123456789abcdef0123456789abcdef01234567.</ref>

== References ==
<references />
```

```json
{
  "title": "Project:Example policy page",
  "base_revid": null,
  "sources": []
}
```

The example commit is a placeholder, not a pinned commit.

## 9. Drafter don'ts

- No `~~~`, `subst:` or `safesubst:` anywhere in the text. The publisher refuses the page (`pst`).
- No fact taken from an existing wiki page. Cite the repository file at a commit (section 4).
- No literal banner line in place of a template call (section 6).
- No second status call, and no missing status call (sections 5 and 6).
- No placeholder such as `<40 hex>` left in a page at publish time. The commit is named first (section 3).
- No claim about the game, the client, the emulator or the seed. That text belongs to the Game system type.
- No plan in the future tense. Write "Planned per <issue>".
- No credential, address, host or account name in the text.
