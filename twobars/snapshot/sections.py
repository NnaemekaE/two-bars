"""Locate 10-K and 10-Q sections by their Item headings and keep short spans only.

Parser: Beautiful Soup 4 (MIT) with Python's built-in html.parser backend (no lxml). The
repository never stores section text. It keeps sentences of at most 40 words, each with the
filing's accession, section, known_at, retrieved_at, and sec.gov link.

Heading rule (regex first): a line that starts with "Item <number><letter>" (optionally after
"Part I," or "Part II,") opens a section; the next such line closes it. A table of contents
repeats every heading, so for each item the occurrence that opens the longest section wins.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, NavigableString

BLOCK_TAGS = (
    "p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section",
    "article", "ul", "ol", "dt", "dd", "blockquote", "pre", "hr",
)  # fmt: skip
CELL_TAGS = ("td", "th")
HEADING = re.compile(
    r"^\s*(?:part\s+i{1,2}\s*[,\.\-:]?\s*)?item\s*(\d{1,2}[a-c]?)\s*[\.\:\-]?\s*(.*)$",
    re.IGNORECASE,
)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])[\"\u201d\)]?\s+(?=[A-Z\"\u201c(])")
MAX_SPAN_WORDS = 40
MIN_SPAN_WORDS = 8
SPANS_PER_SECTION = 12
BOILERPLATE = re.compile(
    r"forward-looking|table of contents|incorporated (herein )?by reference|see note|"
    r"this (annual )?report on form|safe harbor",
    re.IGNORECASE,
)

TEN_K_SECTIONS = {"1": "10-K Item 1", "1A": "10-K Item 1A", "7": "10-K Item 7"}
TEN_Q_MDA = "10-Q Part I Item 2"


def html_to_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "head", "title"]):
        t.decompose()
    for t in soup.find_all(style=re.compile(r"display\s*:\s*none", re.IGNORECASE)):
        t.decompose()
    for t in soup.find_all(re.compile(r"^ix:header$", re.IGNORECASE)):
        t.decompose()
    for t in soup.find_all(BLOCK_TAGS):
        t.insert_before(NavigableString("\n"))
        t.insert_after(NavigableString("\n"))
    for t in soup.find_all(CELL_TAGS):
        t.insert_after(NavigableString(" "))
    text = soup.get_text("")
    text = text.replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in text.split("\n")]
    return [ln for ln in lines if ln]


@dataclass(frozen=True)
class Section:
    item: str
    title: str
    start: int  # line index of the heading
    end: int  # line index of the next heading (exclusive)
    text: str


def find_sections(lines: list[str]) -> dict[str, Section]:
    """Best occurrence of every Item heading: the one that opens the longest section."""
    heads = []
    for i, ln in enumerate(lines):
        if len(ln) > 200:
            continue
        m = HEADING.match(ln)
        if m:
            title = m.group(2).strip()
            skip = 1
            if not title and i + 1 < len(lines) and len(lines[i + 1]) < 120:
                title = lines[i + 1]  # heading split across two lines
                skip = 2
            heads.append((i, m.group(1).upper(), title, skip))
    best: dict[str, Section] = {}
    for n, (i, item, title, skip) in enumerate(heads):
        end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        body = " ".join(lines[i + skip : end])
        if item not in best or len(body) > len(best[item].text):
            best[item] = Section(item, title, i, end, body)
    return best


def find_mda_10q(lines: list[str]) -> Section | None:
    """Part I, Item 2 of a 10-Q: the Item 2 heading whose title names management's discussion."""
    heads = [
        (i, HEADING.match(ln)) for i, ln in enumerate(lines) if len(ln) <= 200 and HEADING.match(ln)
    ]
    best = None
    for n, (i, m) in enumerate(heads):
        assert m is not None
        title = m.group(2).strip()
        skip = 1
        if not title and i + 1 < len(lines):
            title, skip = lines[i + 1], 2
        if m.group(1).upper() != "2" or "management" not in title.lower():
            continue
        end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        body = " ".join(lines[i + skip : end])
        if best is None or len(body) > len(best.text):
            best = Section("2", title.strip(), i, end, body)
    return best


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_SPLIT.split(text) if s.strip()]


def _score(s: str) -> int:
    numbers = len(re.findall(r"\$?\d[\d,\.]*%?", s))
    proper = len(re.findall(r"(?<!^)(?<![.!?]\s)\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*", s))
    return 2 * numbers + proper


def select_spans(text: str, k: int = SPANS_PER_SECTION) -> list[tuple[int, str]]:
    """Up to k sentences of 8 to 40 words that carry numbers or names, in document order."""
    cands = []
    for idx, s in enumerate(sentences(text)):
        words = len(s.split())
        if not MIN_SPAN_WORDS <= words <= MAX_SPAN_WORDS or BOILERPLATE.search(s):
            continue
        score = _score(s)
        if score == 0:
            continue
        cands.append((score, idx, s))
    top = sorted(cands, key=lambda c: (-c[0], c[1]))[:k]
    return [(idx, s) for _, idx, s in sorted(top, key=lambda c: c[1])]


def span_id(accession: str, section: str, text: str) -> str:
    h = hashlib.sha256(f"{accession}|{section}|{text}".encode()).hexdigest()[:16]
    return f"sp_{h}"


def spans_from_html(html: str, form: str) -> tuple[dict[str, list[tuple[int, str]]], list[str]]:
    """({section label: [(sentence index, span)]}, notes about sections not found)."""
    lines = html_to_lines(html)
    out: dict[str, list[tuple[int, str]]] = {}
    notes = []
    if form.startswith("10-K"):
        secs = find_sections(lines)
        for item, label in TEN_K_SECTIONS.items():
            if item in secs:
                out[label] = select_spans(secs[item].text)
            else:
                notes.append(f"{label} heading not found")
    else:
        mda = find_mda_10q(lines)
        if mda is None:
            notes.append(f"{TEN_Q_MDA} heading not found")
        else:
            out[TEN_Q_MDA] = select_spans(mda.text)
    return out, notes
