# Page files for the publisher runner

This is the contract the publisher runner enforces (LR-74). It is stated once, here. Each rule names the function that checks it in `wikilib/page_files.py` or `wikilib/publish_runner.py`. A rule with no code is not a rule. If this file and the code differ, the code is right and this file is a defect to fix by pull request.

Drafters write text under `pages/`. A human publishes it through the runner, as `docs/runbooks/publish-page.md` describes. No agent runs the runner's publish command. The runner's offline commands (check and hash) need no credential and make no network call.

## Layout

- A page is `pages/<Namespace>/<Title>.wiki` with a sidecar `pages/<Namespace>/<Title>.json` beside it. Under `pages/`, the check examines only a name ending in `.json` (checked as a sidecar; refused as `sidecar` when no `.wiki` sits beside it) or a name containing `.wiki`. A name that contains `.wiki` but does not end in it, such as `Foo.wiki.bak`, is refused (`path`). Other files, such as this README, are ignored. (`check_tree`, `title_from_parts`)
- The namespace directory is the namespace name. Only the exact name `Main` is the main namespace and has no prefix; a colon in a `Main` title is refused (`namespace`). Any other namespace directory must start with a letter, then letters or underscores only (`path`), so a lower-case `main` is an ordinary namespace name. (`title_from_parts`, `_NS_DIR`)
- `_` in a file name stands for a space. (`decode_component`)
- A subpage is a directory: `pages/Project/Help/Rules.wiki` is the title `Project:Help/Rules`. (`title_from_parts`)
- In a file name, `: ? * " < > | %` are written as `%3A %3F %2A %22 %3C %3E %7C %25`, in uppercase. Any other percent escape is refused, and so is a raw `: ? * " < > |`, or a raw `# [ ] { }` (MediaWiki-illegal, no escape exists). All of these give `path`. (`decode_component`)
- A component that is empty, all spaces, or holds a control character is refused (`path`). (`title_from_parts`)
- A `..` component, or a symbolic link or junction anywhere from the pages root down to the file (the root included), is refused (`path`). (`_inside`, `_refuse_links`)
- Namespaces the runner never writes are refused (`namespace`) before any network call: Template, Module, MediaWiki, Record, User, File (Image), Category, Special, and their talk namespaces. (`DENIED_NAMESPACES`, `is_denied`) Any other namespace, for example Project, Help, Agent or Review, passes these checks. The server fence (LR-11) is the real control over what an account may edit.

## Page file (`.wiki`)

- At most 2,097,152 bytes (`size`). (`MAX_PAGE_BYTES`, `read_page`)
- UTF-8, with no byte-order mark and no NUL byte (`encoding`). (`_decode`)
- Line endings: the repository stores `.wiki` files with LF (`.gitattributes`). The runner's normalization converts CRLF to LF and strips trailing whitespace from the end of the text before it hashes and saves; a CRLF file is therefore accepted. (`normalize`, `check_content`)
- No `~~~`, `subst:` or `safesubst:` anywhere in the text (`pst`). (`PST_MARKERS`, `check_content`)
- The runner changes no text except the normalization above. It fills no placeholder, strips no marker and adds no commit reference. A page that still holds a placeholder publishes exactly as written, so every placeholder is replaced by pull request before the page is published.

## Sidecar (`.json`)

- Strict JSON, UTF-8, at most 65,536 bytes (`sidecar`). (`MAX_SIDECAR_BYTES`, `read_sidecar`)
- All three required keys, `title`, `base_revid` and `sources`, must be present (`sidecar`). `expected_sha256` is optional. Any other key is refused (`sidecar`), including any approval, sign-off, reviewer or signature field. None exists. (`ALLOWED_KEYS`, `parse_sidecar`)
- `title`: a non-empty string, and authoritative. It must match the title mapped from the path, after spaces and underscores are treated alike, runs of spacing are collapsed, and the first letter of the namespace and of the title is upper case (`title`). (`normalize_title`, `load_page`)
- `base_revid`: an integer greater than 0, or `null` for a page that does not yet exist (`sidecar`). A boolean is not an integer here. (`parse_sidecar`)
- `sources`: a list, which may be empty. Each entry has exactly the keys `repo`, `commit`, `path` and `tier` (`sidecar`). `repo` and `path` are non-empty strings. `commit` is 40 lowercase hex characters. `tier` is exactly one of the five tier labels in `docs/style/labels.md`, spelled as there. The label text is not repeated here. (`_check_source`, `TIERS`)
- `expected_sha256`, when present, is 64 lowercase hex characters (`sidecar`). When it is present the runner refuses (`hash`) a file whose normalized text hashes to another value. (`check_content`)

## Hash and base revision

- The hash is the SHA-256 of the normalized text (CRLF to LF, then trailing whitespace stripped). The runner's `hash` command prints it, so a reviewer can copy it into `expected_sha256`. (`text_hash`, `run_hash`)
- A matching hash checks the bytes. It is not an approval.
- `base_revid` is the live revision the text was drafted against. If the page has changed since, the publisher refuses (`base`). (`publish` in `wikilib/publisher.py`)
- The base revision is never looked up, replaced or edited to get past a `base` refusal. The `--base-revid` flag only confirms the sidecar value; a different value is refused with `args`. (`confirm`)

## Known limitation: secret-shaped names

- Any argument, including the page path, whose text contains `passw`, `secret`, `cookie`, `token`, `api_key` or `bot_pass` (case-insensitive; `-` or nothing may replace `_`) is refused with `args` before any network call. A page whose file name contains one of these words cannot be published by the runner. Do not rename the page to get past this without an owner decision. (`BLOCKED_SHAPE`, `parse_args`)

## Reason codes

The runner's reason codes are `path`, `namespace`, `encoding`, `size`, `sidecar`, `title`, `pst`, `hash`, `base`, `args`, `config`, `account`, `timeout`, `unexpected` and `api:<code>`. Their meaning and the next step for each are in `docs/runbooks/publish-page.md`.
