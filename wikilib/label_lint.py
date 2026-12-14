"""Label lint for one page and its sidecar (LR-56, Issue #86).

lint_page(title, text, sources) returns the reason codes that refuse a page, in RULE_ORDER, each code
at most once. An empty list means only that these machine-decidable rules found nothing. It is not a
fact check, not a style review and not an approval, and no caller may describe it as one.

The rules read the template forms of the LR-52 interface only: {{Provenance|status=...}},
{{Provenance|tier=...}} and {{AI-drafted}} / {{AI-drafted|type=lore}}. A literal banner line such as
"Page status: <label>" is not recognised (D-56c). HTML comments are removed before any rule runs, so
commented-out text has no effect and an exemption written in a page has no effect (D-56b).

Sentences are split on ". ", "? ", "! " and line ends outside template calls and <ref> blocks. That
split is a heuristic. A template call that follows a split point stays with the sentence before it,
so a label belongs to the sentence it follows.

Pure functions only: no network, no file access, no writes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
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

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_TEMPLATE_TOKEN = re.compile(r"\{\{|\}\}")
_REF = re.compile(r"<ref\b[^>]*?(?<!/)>.*?</ref\s*>", re.S | re.I)
_INNER_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
_GAP = re.compile(r"[ \t]*")
_HEADING = re.compile(r"^(={1,6})[ \t]*(.+?)[ \t]*\1[ \t]*$", re.M)
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_RELEASE = re.compile(r"\bv\d+(?:\.\d+)+\b|\brelease\s+v?\d[\w.\-]*", re.I)
_HEDGE = re.compile(r"\b(?:currently|recently)\b", re.I)
_SEED_WORDS = re.compile(r"\b(?:original|retail|shipped|2009)\b|\bgame['’]s own data\b", re.I)
_SPLIT_MARKS = (".", "?", "!")


@dataclass(frozen=True)
class Call:
    """One template call: its name, its named parameters and its span in the text."""
    name: str
    params: Mapping[str, str]
    start: int
    end: int


def _spans(text: str) -> list[tuple[int, int, str]]:
    """(start, end, body) of every {{...}} pair, nested pairs included. Unmatched braces are ignored."""
    spans: list[tuple[int, int, str]] = []
    stack: list[int] = []
    for token in _TEMPLATE_TOKEN.finditer(text):
        if token.group() == "{{":
            stack.append(token.start())
        elif stack:
            start = stack.pop()
            spans.append((start, token.end(), text[start + 2:token.start()]))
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
    for start, end, body in _spans(text):
        parts = _split_top(body)
        params: dict[str, str] = {}
        for part in parts[1:]:
            key, sep, value = part.partition("=")
            key = key.strip()
            if sep and key and not re.search(r"[{}\[\]]", key):
                params[key] = value.strip()
        found.append(Call(parts[0].strip(), params, start, end))
    return found


def _without_templates(text: str) -> str:
    previous = None
    while previous != text:
        previous, text = text, _INNER_TEMPLATE.sub(" ", text)
    return text


def _protected(text: str) -> list[bool]:
    """True for each index inside a template call or a ref block. Sentences are never split there."""
    mask = [False] * len(text)
    for start, end, _ in _spans(text):
        for index in range(start, end):
            mask[index] = True
    for match in _REF.finditer(text):
        for index in range(match.start(), match.end()):
            mask[index] = True
    return mask


def _after_labels(text: str, cut: int, spans: Mapping[int, int]) -> int:
    """Move a cut past any template calls that follow it, so a label stays with the sentence before."""
    while True:
        pos = _GAP.match(text, cut).end()
        if pos not in spans:
            return cut
        cut = spans[pos]


def sentences(text: str) -> list[str]:
    """The heuristic sentence pieces of a page body (see the module docstring)."""
    mask = _protected(text)
    spans = {start: end for start, end, _ in _spans(text)}
    cuts: list[int] = []
    for i, char in enumerate(text):
        if mask[i]:
            continue
        if char == "\n":
            cut = i + 1
        elif char in _SPLIT_MARKS and text[i + 1:i + 2] == " " and not mask[i + 1]:
            cut = i + 2
        else:
            continue
        cuts.append(_after_labels(text, cut, spans))
    pieces: list[str] = []
    start = 0
    for cut in [*cuts, len(text)]:
        pieces.append(text[start:cut])
        start = cut
    return [piece for piece in pieces if piece.strip()]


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


def _lore_ok(title: str, headings: Sequence[str], found: Sequence[Call]) -> bool:
    is_lore = title.strip().casefold().startswith(LORE_TITLE_PREFIX)
    if not (is_lore or LORE_HEADING in headings):
        return True
    return any(_same_name(call.name, "AI-drafted") and call.params.get("type") == "lore" for call in found)


def lint_page(title: str, text: str, sources: Sequence[Mapping[str, object]] = ()) -> list[str]:
    """Reason codes that refuse the page, in RULE_ORDER. title and sources come from the sidecar."""
    body = _COMMENT.sub("", text.replace("\r\n", "\n"))
    found = calls(body)
    heading_matches = list(_HEADING.finditer(body))
    first_heading = heading_matches[0].start() if heading_matches else None
    headings = [match.group(2).strip().casefold() for match in heading_matches]
    failed: set[str] = set()
    if not _status_ok(found, first_heading):
        failed.add("status")
    if not _notice_ok(found, first_heading):
        failed.add("notice")
    source_tiers = {str(source.get("tier")) for source in sources}
    text_tiers = set(_tiers(found))
    if source_tiers - text_tiers:
        failed.add("unlabelled")
    if text_tiers - source_tiers:
        failed.add("uncited")
    for sentence in sentences(body):
        tiers = _tiers(calls(sentence))
        plain = _without_templates(sentence)
        if SEED_TIER in tiers and _SEED_WORDS.search(plain):
            failed.add("seed-wording")
        if EMULATOR_TIER in tiers:
            dated = _DATE.search(sentence) or _RELEASE.search(sentence)
            if _HEDGE.search(plain) or not dated:
                failed.add("undated")
    if not _lore_ok(title, headings, found):
        failed.add("lore")
    return [code for code in RULE_ORDER if code in failed]
