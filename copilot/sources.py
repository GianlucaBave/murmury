"""Check whether a source tag points to a place that actually exists in a loaded document.

Reuses the parsing helpers in viewer.py (after_name, page_from_tag, headings, heading_index, words)
so every tag that passes check_tag() opens the right page or heading in SourceViewer, and tags that
point nowhere stay plain text.

Adapted and combined from the earlier draft PRs #163 and #231.
"""

from __future__ import annotations

import html
import re

from .material import Source
from .viewer import after_name, heading_index, headings, page_from_tag, words

_PDF_PAGE = re.compile(r"^\[page (\d+)\]$", re.MULTILINE)
_SHEET_HEADER = re.compile(r"^\[sheet ([^\]]+)\]$", re.MULTILINE)
_SLIDE_HEADER = re.compile(r"^\[slide (\d+)\]$", re.MULTILINE)
_TRANSCRIPT_STAMP = re.compile(r"^\[(\d{2}:\d{2}(?::\d{2})?)\]", re.MULTILINE)

_SHEET_PREFIX = re.compile(r"^sheets?\s+", re.IGNORECASE)
_SHEET_CELL = re.compile(r"^(.+?)\s*!\s*\$?([A-Za-z]+)\$?(\d+)$")
_CELL = re.compile(r"^\$?([A-Za-z]+)\$?(\d+)$")
_SLIDE_TAG = re.compile(r"^slides?\s*(\d+)\b", re.IGNORECASE)
_TIMESTAMP_TAG = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b")
_OTHER_FILE = re.compile(r"^[^\[]*\S\.[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*(?=[ ,:!#\[]|$)")

_HEADING_KINDS = frozenset({"text", "docx", "odt", "rtf", "html"})


def pdf_pages(text: str) -> set[int]:
    """The 1-based page numbers that material.py extracted from a PDF."""
    return {int(n) for n in _PDF_PAGE.findall(text)}


def sheets(text: str) -> dict[str, str]:
    """Map each sheet name (casefolded) to its extracted rows."""
    matches = list(_SHEET_HEADER.finditer(text))
    found: dict[str, str] = {}
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        found[match.group(1).strip().casefold()] = text[start:end]
    return found


def slide_numbers(text: str) -> set[int]:
    """The 1-based slide numbers present in an extracted presentation."""
    return {int(n) for n in _SLIDE_HEADER.findall(text)}


def timestamps(text: str) -> set[str]:
    """The [mm:ss] or [hh:mm:ss] timestamps present in an extracted transcript."""
    return set(_TRANSCRIPT_STAMP.findall(text))


def _cell_exists(body: str, col: str, row: str) -> bool:
    coord = f"{col.upper()}{row}"
    return re.search(rf"(?:^|\|\s*){re.escape(coord)}=", body, re.MULTILINE) is not None


def _strip_file_name(tag: str, name: str) -> str | None:
    """Return the part of `tag` after `name` (handling HTML-escaped names), or None if absent."""
    rest = after_name(tag, name)
    if rest is not None:
        return rest
    unescaped = html.unescape(tag)
    if unescaped != tag:
        return after_name(unescaped, name)
    return None


def check_tag(tag: str, source: Source) -> bool:
    """True only when `tag` points to a real page, heading, sheet, cell, slide, or timestamp in `source`."""
    cleaned = tag.strip()
    if not cleaned:
        return False

    rest = _strip_file_name(cleaned, source.name)
    if rest == "":
        return bool(source.text.strip())
    kind = source.kind
    if rest is None and kind not in _HEADING_KINDS and _OTHER_FILE.match(html.unescape(cleaned)):
        return False
    target = cleaned if rest is None else rest
    if not target:
        return False

    if kind == "pdf":
        page = page_from_tag(target)
        return page is not None and page in pdf_pages(source.text)

    if kind in ("xlsx", "ods"):
        available = sheets(source.text)
        cell_match = _SHEET_CELL.match(target)
        if cell_match:
            sheet_key = _SHEET_PREFIX.sub("", cell_match.group(1).strip()).strip().casefold()
            body = available.get(sheet_key)
            return body is not None and _cell_exists(body, cell_match.group(2), cell_match.group(3))
        bare_cell = _CELL.match(target)
        if bare_cell:
            return any(_cell_exists(body, bare_cell.group(1), bare_cell.group(2)) for body in available.values())
        sheet_key = _SHEET_PREFIX.sub("", target).strip().casefold()
        return sheet_key in available

    if kind == "csv":
        cell_match = _CELL.match(target)
        return cell_match is not None and _cell_exists(source.text, cell_match.group(1), cell_match.group(2))

    if kind == "pptx":
        slide_match = _SLIDE_TAG.match(target)
        return slide_match is not None and int(slide_match.group(1)) in slide_numbers(source.text)

    if kind == "transcript":
        stamp_match = _TIMESTAMP_TAG.search(target)
        if not stamp_match:
            return False
        raw = stamp_match.group(1)
        normalized = ":".join(part.zfill(2) for part in raw.split(":"))
        stamps = timestamps(source.text)
        return raw in stamps or normalized in stamps

    if kind in _HEADING_KINDS:
        wanted = words(target)
        if not wanted:
            return False
        return heading_index(headings(source.text), wanted) is not None

    # Formats without a dedicated rule (e.g. email, icalendar) fall back to the
    # legacy behaviour: non-empty source text stays clickable; mismatched
    # filenames were already rejected by _OTHER_FILE above.
    return bool(source.text.strip())
