"""Label lint for one page and its sidecar (LR-56, Issue #86).

lint_page(title, text, sources) returns the reason codes that refuse a page, in RULE_ORDER, each code
at most once. An empty list means only that these machine-decidable rules found nothing. It is not a
fact check, not a style review and not an approval, and no caller may describe it as one.

The rules read the template forms of the LR-52 interface only: {{Provenance|status=...}},
{{Provenance|tier=...}} and {{AI-drafted}} / {{AI-drafted|type=lore}}. A literal banner line such as
"Page status: <label>" is not recognised (D-56c). HTML comments are removed before any rule runs, so
commented-out text has no effect and an exemption written in a page has no effect (D-56b). An unterminated
comment runs to the end of the page. Elements nowiki, pre, syntaxhighlight and includeonly are removed whole,
so a label inside them does not count.

Sentences are split on ". ", "? ", "! " and line ends outside template calls and <ref> blocks. That
split is a heuristic. A template call that follows a split point stays with the sentence before it,
so a label belongs to the sentence it follows. A single newline does not end a sentence.

The word rules (seed wording, hedges, the lore heading) match normalised text: entities decoded, inline tags
and quote markup removed, format characters dropped, look-alike letters folded. Only Provenance and
AI-drafted calls are hidden from those rules; other templates stay visible.

Cost: every scan is linear in the page length (no backtracking patterns over page text). Template nesting
deeper than MAX_TEMPLATE_DEPTH refuses the page as unlabelled.

Pure functions only: no network, no file access, no writes.
"""

from __future__ import annotations

import bisect
import html
import re
import unicodedata
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass

# Label lists. tests/unit/test_label_lint.py pins them to docs/style/labels.md.
TIER_LABELS = ("2009 design", "Client data", "RE finding", "Emulator behaviour", "Seed data")
STATUS_LABELS = ("Historical SGW evidence", "Cimmeria reconstruction", "Current development",
                 "Released and validated")
SEED_TIER = "Seed data"
EMULATOR_TIER = "Emulator behaviour"
LORE_TITLE_PREFIX = "lore:"
LORE_HEADING = "community or agent synthesis"
RULE_ORDER = ("status", "notice", "unlabelled", "uncited", "seed-wording", "undated", "lore")
FIX_NOTES = {
    "status": "style section 9",
    "notice": "style section 8",
    "unlabelled": "unlabelled tier",
    "uncited": "uncited",
    "seed-wording": "seed called game data",
    "undated": "undated emulator claim",
    "lore": "agent lore as canon",
}

_TEMPLATE_TOKEN = re.compile(r"\{\{|\}\}")
# Template calls nested deeper than this refuse the page (as unlabelled), so the spans stay small.
MAX_TEMPLATE_DEPTH = 40
_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?>")
_QUOTES = re.compile(r"'{2,}")
# Cyrillic and Greek letters that look like Latin ones; folded before the word rules run.
_LOOKALIKES = {
    "а": "a", "А": "A", "е": "e", "Е": "E", "о": "o", "О": "O",
    "р": "p", "Р": "P", "с": "c", "С": "C", "у": "y", "У": "Y",
    "х": "x", "Х": "X", "і": "i", "І": "I", "ј": "j", "Ј": "J",
    "ѕ": "s", "Ѕ": "S", "Т": "T", "К": "K", "М": "M", "Н": "H",
    "α": "a", "Α": "A", "ο": "o", "Ο": "O", "ι": "i", "Ι": "I",
}
_CONFUSABLES = str.maketrans(_LOOKALIKES)
_GAP = re.compile(r"[ \t]*")
_HTML_HEADING = re.compile(r"<h[1-6]\b[^>\n]{0,200}>", re.I)
_HTML_HEADING_CLOSE = re.compile(r"</h[1-6]", re.I)
_HEADING_TEXT_LIMIT = 300
_LINK = re.compile(r"\[\[(?:[^\[\]|\n]*\|)?([^\[\]|\n]*)\]\]")
# ASCII digits only: a date written in other digits is not a date for the undated rule.
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b", re.ASCII)
_RELEASE = re.compile(r"\bv\d+(?:\.\d+)+\b|\brelease\s+v?\d[\w.\-]*", re.I | re.ASCII)
_HEDGE = re.compile(r"\b(?:currently|recently)\b", re.I)
_SEED_WORDS = re.compile(r"\b(?:original|retail|shipped|2009)\b|\bgame['’]s own data\b", re.I)
_BLOCK_START = frozenset("*#:;=!|")
_ABBREVIATIONS = frozenset({"i.e", "e.g", "etc", "vs", "cf", "approx", "ca", "no", "fig", "dr", "mr", "mrs", "ms", "st"})
_NAMED_LABEL = re.compile(r"provenance|ai-drafted", re.I)
_SENTENCE_END = re.compile(r"[.?!] ")
_TAIL_WORD = re.compile(r"[A-Za-z](?:\.?[A-Za-z])*$")


@dataclass(frozen=True)
class Call:
    """One template call: its name, its named parameters and its span in the text."""
    name: str
    params: Mapping[str, str]
    start: int
    end: int


class NestingTooDeep(ValueError):
    """Raised when template calls nest deeper than MAX_TEMPLATE_DEPTH. lint_page refuses such a page."""


def _spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every {{...}} pair, nested pairs included. Unmatched closing braces are ignored; an
    unmatched opening brace counts toward the depth cap. Bodies are sliced only where a call is read."""
    spans: list[tuple[int, int]] = []
    stack: list[int] = []
    for token in _TEMPLATE_TOKEN.finditer(text):
        if token.group() == "{{":
            if len(stack) >= MAX_TEMPLATE_DEPTH:
                raise NestingTooDeep(f"template nesting deeper than {MAX_TEMPLATE_DEPTH}")
            stack.append(token.start())
        elif stack:
            spans.append((stack.pop(), token.end()))
    return spans


def _split_top(body: str) -> list[str]:
    """Split a template body on | where no link or template is open."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    i = 0
    while i < len(body):
        pair = body[i:i + 2]
        if pair in ("{{", "[["):
            depth += 1
            current.append(pair)
            i += 2
            continue
        if pair in ("}}", "]]") and depth > 0:
            depth -= 1
            current.append(pair)
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(body[i])
        i += 1
    parts.append("".join(current))
    return parts


def _same_name(name: str, canonical: str) -> bool:
    """Template name match as MediaWiki makes it: first letter either case, the rest exact."""
    text = name.strip()
    if text.lower().startswith("template:"):
        text = text[len("template:"):].strip()
    text = text.replace("_", " ")
    return text[:1].upper() == canonical[:1] and text[1:] == canonical[1:]


def calls(text: str) -> list[Call]:
    """Every template call in text, nested calls included, with named parameters."""
    found: list[Call] = []
    for start, end in _spans(text):
        parts = _split_top(text[start + 2:end - 2])
        params: dict[str, str] = {}
        for part in parts[1:]:
            key, sep, value = part.partition("=")
            key = key.strip()
            if sep and key and not re.search(r"[{}\[\]]", key):
                params[key] = value.strip()
        found.append(Call(parts[0].strip(), params, start, end))
    return found


def normalise(text: str) -> str:
    """Text as a reader sees it, for the word rules: entities decoded, inline tags and bold or italic quotes
    removed, compatibility forms folded (fullwidth digits), format characters dropped, look-alikes folded."""
    text = html.unescape(text)
    text = _TAG.sub("", text)
    text = _QUOTES.sub("", text)
    text = unicodedata.normalize("NFKC", text)
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")
    return text.translate(_CONFUSABLES)


def _visible(text: str) -> str:
    """The normalised text with only the Provenance and AI-drafted calls removed, since those are labels, not
    prose. Every other template stays, so {{#if:1|original}} and {{lc:ORIGINAL}} are still seen."""
    hidden = sorted((call.start, call.end) for call in calls(text)
                    if _same_name(call.name, "Provenance") or _same_name(call.name, "AI-drafted"))
    kept: list[str] = []
    position = 0
    for start, end in hidden:
        if start < position:
            continue
        kept.append(text[position:start])
        position = end
    kept.append(text[position:])
    return normalise("".join(kept))


class _Covered:
    """Disjoint character intervals (template calls and ref blocks) for logarithmic membership tests."""

    def __init__(self, intervals: Sequence[tuple[int, int]]) -> None:
        merged: list[list[int]] = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        self._starts = [start for start, _ in merged]
        self._ends = [end for _, end in merged]

    def __contains__(self, index: int) -> bool:
        k = bisect.bisect_right(self._starts, index) - 1
        return k >= 0 and index < self._ends[k]


def _strip_comments(text: str) -> str:
    """Text with each <!-- ... --> removed. Linear: a comment is closed by the first --> after its opener, and
    no closer is searched for twice. An unterminated comment runs to the end of the page, as MediaWiki renders
    it, so labels after it do not count."""
    parts: list[str] = []
    pos = 0
    while True:
        start = text.find("<!--", pos)
        if start < 0:
            break
        parts.append(text[pos:start])
        end = text.find("-->", start + 4)
        if end < 0:
            return "".join(parts)
        pos = end + 3
    parts.append(text[pos:])
    return "".join(parts)


# Elements whose contents are not page prose: a banner inside them does not label the page.
MASKED_ELEMENTS = ("nowiki", "pre", "syntaxhighlight", "includeonly")


def _without_masked(text: str) -> str:
    """Text with each complete MASKED_ELEMENTS element removed, tags included. An opening tag with no closing
    tag stays as text, as MediaWiki renders it, so the text after it still counts."""
    parts: list[str] = []
    pos = 0
    for start, end in _element_spans(text, MASKED_ELEMENTS):
        parts.append(text[pos:start])
        pos = end
    parts.append(text[pos:])
    return "".join(parts)


def _element_spans(text: str, names: tuple[str, ...]) -> list[tuple[int, int]]:
    """(start, end) of each <name ...>...</name> element for the lowercase names, in order and disjoint. Linear:
    an opening tag with no '>' after it, or with no closing tag of its name, is not an element; a self-closing
    opening tag is not an element; the body of an element is not searched for further elements."""
    alternatives = "|".join(names)
    closes: dict[str, list[tuple[int, int]]] = {name: [] for name in names}
    for match in re.finditer(rf"</({alternatives})\s*>", text, re.I):
        closes[match.group(1).lower()].append((match.start(), match.end()))
    close_starts = {name: [start for start, _ in found] for name, found in closes.items()}
    spans: list[tuple[int, int]] = []
    last_end = 0
    gt = -1
    for match in re.finditer(rf"<({alternatives})\b", text, re.I):
        if match.start() < last_end:
            continue
        if gt < match.end():
            # The first '>' at or after an opener also ends every opener before it, so it is found once.
            gt = text.find(">", match.end())
            if gt < 0:
                break
        if text[gt - 1] == "/":
            continue
        name = match.group(1).lower()
        index = bisect.bisect_left(close_starts[name], gt + 1)
        if index == len(close_starts[name]):
            continue
        last_end = closes[name][index][1]
        spans.append((match.start(), last_end))
    return spans


def _after_labels(text: str, cut: int, spans: Mapping[int, int]) -> int:
    """Move a cut past any template calls that follow it, so a label stays with the sentence before."""
    while True:
        pos = _GAP.match(text, cut).end()
        if pos not in spans:
            return cut
        cut = spans[pos]


def _is_abbreviation(text: str, index: int) -> bool:
    """True when the word ending just before text[index] is an abbreviation such as "i.e" or a lone initial."""
    tail = _TAIL_WORD.search(text, max(0, index - 16), index)
    if tail is None:
        return False
    word = tail.group()
    return word.lower() in _ABBREVIATIONS or (len(word) == 1 and word.isupper())


def _paragraphs(text: str) -> list[list[str]]:
    """Paragraphs of heuristic sentence pieces. A blank line or a list, heading or table line starts a
    paragraph; a single newline does not. Cuts never fall inside a template call or a ref block."""
    spans = _spans(text)
    covered = _Covered([*spans, *_element_spans(text, ("ref",))])
    ends = dict(spans)
    block: set[int] = set()
    cuts: set[int] = set()
    line_start = 0
    while True:
        line_end = text.find("\n", line_start)
        line_end = len(text) if line_end < 0 else line_end
        line = text[line_start:line_end]
        if line_start not in covered:
            if not line.strip() or line[:1] in _BLOCK_START or line.startswith("{|"):
                block.add(line_start)
            stripped = line.rstrip()
            if line.startswith("=") and len(stripped) > 1 and stripped.endswith("="):
                block.add(min(line_end + 1, len(text)))
        if line_end >= len(text):
            break
        line_start = line_end + 1
    for match in _SENTENCE_END.finditer(text):
        if match.start() in covered or _is_abbreviation(text, match.start()):
            continue
        cuts.add(_after_labels(text, match.end(), ends))
    paragraphs: list[list[str]] = [[]]
    start = 0
    for point in [*sorted(cuts | block), len(text)]:
        if point <= start:
            continue
        if start in block and start:
            paragraphs.append([])
        piece = text[start:point]
        if piece.strip():
            paragraphs[-1].append(piece)
        start = point
    return paragraphs


def sentences(text: str) -> list[str]:
    """The heuristic sentence pieces of a page body, paragraph by paragraph (see the module docstring)."""
    return [piece for paragraph in _paragraphs(text) for piece in paragraph]


def _groups(text: str) -> list[str]:
    """Each labelled group: the unlabelled pieces of a paragraph plus the piece that carries a tier label.
    Unlabelled pieces are attributed to the next label in their paragraph; trailing ones are not checked."""
    groups: list[str] = []
    for paragraph in _paragraphs(text):
        pending: list[str] = []
        for piece in paragraph:
            pending.append(piece)
            if _tiers(calls(piece)):
                groups.append("".join(pending))
                pending = []
    return groups


def _tiers(found: Sequence[Call]) -> list[str]:
    """The tier labels carried by Provenance tier calls (exact label text; a status call is not a tier)."""
    return [call.params["tier"] for call in found
            if _same_name(call.name, "Provenance") and "tier" in call.params and "status" not in call.params
            and call.params["tier"] in TIER_LABELS]


def _status_ok(found: Sequence[Call], first_heading: int | None) -> bool:
    status_calls = [call for call in found if _same_name(call.name, "Provenance") and "status" in call.params]
    if len(status_calls) != 1:
        return False
    call = status_calls[0]
    if call.params["status"] not in STATUS_LABELS or "tier" in call.params:
        return False
    return first_heading is None or call.start < first_heading


def _notice_ok(found: Sequence[Call], first_heading: int | None) -> bool:
    notices = [call for call in found if _same_name(call.name, "AI-drafted")]
    return len(notices) == 1 and (first_heading is None or notices[0].start < first_heading)


def _heading_key(raw: str) -> str:
    """The heading text as a reader sees it, for the lore check: normalised, wiki links reduced to their label,
    spaces collapsed, the extra '=' of an asymmetric heading removed, casefolded. Empty when there is no text."""
    text = _LINK.sub(r"\1", normalise(raw))
    return " ".join(text.split()).strip(" =").casefold()


def _headings(body: str) -> list[tuple[int, str]]:
    """(offset, key) for each heading with text, in page order (not sorted). A wiki heading is a line that starts
    and ends with '='; its level is the shorter run, capped at 6, and any extra '=' stay in the text, as MediaWiki
    renders them, so "== X =" is a heading. An HTML heading is an <hN> opener, and its text runs to the next
    </hN> on the same line, read at most _HEADING_TEXT_LIMIT characters on. Linear in the page length."""
    found: list[tuple[int, str]] = []
    offset = 0
    for line in body.split("\n"):
        stripped = line.rstrip(" \t")
        if len(stripped) > 1 and stripped[0] == "=" and stripped.endswith("="):
            lead = len(stripped) - len(stripped.lstrip("="))
            trail = len(stripped) - len(stripped.rstrip("="))
            level = min(lead, trail, 6)
            key = _heading_key(stripped[level:len(stripped) - level])
            if key:
                found.append((offset, key))
        for match in _HTML_HEADING.finditer(line):
            rest = line[match.end():match.end() + _HEADING_TEXT_LIMIT]
            closer = _HTML_HEADING_CLOSE.search(rest)
            key = _heading_key(rest[:closer.start()] if closer else rest)
            if key:
                found.append((offset + match.start(), key))
        offset += len(line) + 1
    return found


def _lore_ok(title: str, headings: Container[str], found: Sequence[Call]) -> bool:
    is_lore = title.strip().casefold().startswith(LORE_TITLE_PREFIX)
    if not (is_lore or LORE_HEADING in headings):
        return True
    return any(_same_name(call.name, "AI-drafted") and call.params.get("type") == "lore" for call in found)


def _malformed(found: Sequence[Call]) -> bool:
    """True when a call that could be a label cannot be read as one: a Provenance or AI-drafted name built
    from a nested call (for example {{ {{#if:1|Provenance}} |tier=...}}), or a Provenance tier or status value
    that is not exactly a label in the vocabulary (for example tier={{#if:1|Seed data}})."""
    for call in found:
        if "{{" in call.name and _NAMED_LABEL.search(call.name):
            return True
        if _same_name(call.name, "Provenance"):
            if "tier" in call.params and call.params["tier"] not in TIER_LABELS:
                return True
            if "status" in call.params and call.params["status"] not in STATUS_LABELS:
                return True
    return False


def lint_page(title: str, text: str, sources: Sequence[Mapping[str, object]] = ()) -> list[str]:
    """Reason codes that refuse the page, in RULE_ORDER. title and sources come from the sidecar. A page nested
    deeper than MAX_TEMPLATE_DEPTH is refused as unlabelled: its labels cannot be read reliably."""
    try:
        return _lint(title, text, sources)
    except NestingTooDeep:
        return ["unlabelled"]


def _lint(title: str, text: str, sources: Sequence[Mapping[str, object]]) -> list[str]:
    body = _without_masked(_strip_comments(text.replace("\r\n", "\n")))
    found = calls(body)
    heading_list = _headings(body)
    first_heading = min((offset for offset, _ in heading_list), default=None)
    headings = {key for _, key in heading_list}
    failed: set[str] = set()
    if not _status_ok(found, first_heading):
        failed.add("status")
    if not _notice_ok(found, first_heading):
        failed.add("notice")
    source_tiers = {str(source.get("tier")) for source in sources}
    text_tiers = set(_tiers(found))
    if source_tiers - text_tiers or _malformed(found):
        failed.add("unlabelled")
    if text_tiers - source_tiers:
        failed.add("uncited")
    for group in _groups(body):
        tiers = _tiers(calls(group))
        plain = _visible(group)
        if SEED_TIER in tiers and _SEED_WORDS.search(plain):
            failed.add("seed-wording")
        if EMULATOR_TIER in tiers:
            dated = _DATE.search(group) or _RELEASE.search(group)
            if _HEDGE.search(plain) or not dated:
                failed.add("undated")
    if not _lore_ok(title, headings, found):
        failed.add("lore")
    return [code for code in RULE_ORDER if code in failed]
