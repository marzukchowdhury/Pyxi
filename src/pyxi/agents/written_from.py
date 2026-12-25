"""A report, a letter or a memo written from somebody's figures, every figure held to them.

Live, 25 December: "Write a one page report for my manager from my Bakery sales autumn spreadsheet"
went out as an edit of the spreadsheet, and two seconds later came back "I can't write the Word
report from here". Quill, who writes, could open no spreadsheet at all. Now the file is read the way
a deck reads it (deck_build.read_source: the rows cleaned, what they come to worked out with no
model), the shares are worked out here too, and a figure in the piece that the file doesn't bear out
goes back once, and is left out if it comes again.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pyxi.agents.deck_build import Source, SrcTable

FIGURES = {".xlsx", ".xlsm", ".csv"}
MOST_CHARS = 40_000

_KINDS = (
    r"(?:reports?|letters?|memos?|memorandum|e-?mails?|briefs?|briefings?|one-?pagers?|proposals?|newsletters?|articles?|"
    r"blog(?: post)?s?|press release|case stud(?:y|ies)|hand-?outs?|write-?ups?|speech|word (?:document|file|doc)s?|docx)"
)
_PAGES = r"(?:one|two|three|half|single|[123])(?: a)?[- ]?page\w*\s+(?:\w+\s+){0,2}?(?:summary|overview|update|document|\w+)"
_WRITTEN = re.compile(
    rf"(?i)\b(?:write|draft|make|create|prepare|produce|put together|do|give|need|want|build|get|turn|type up)\b[^.?!\n]{{0,70}}?\b(?P<kind>{_KINDS}|{_PAGES})\b"
)
# It is to go in the sheet itself: a tab, a pivot, a chart.
_IN_IT = re.compile(
    r"(?i)\b(?:in|into|on|to|inside)\s+(?:my|this|that|the same|the|a new|a separate|another)\s+(?:\w+\s+){0,2}?(?:sheet|tab|workbook|spreadsheet|excel(?: file)?)\b|"
    r"\b(?:pivot|dashboard)\b|\breport (?:tab|sheet)\b|\badd\b[^.?!\n]{0,30}\breport\b"
)
_NEW_WORD = re.compile(r"(?i)\b(?:as|in|to|create|make|write)\s+(?:an?\s+)?(?:new\s+|separate\s+)+(?:one-page\s+)?(?:word|\.?docx|document)\b")
# "Make the report bold": one they have already. "Write the report" is still to be written.
_THEIRS = re.compile(rf"(?i)^(?:make|do|get|turn|need|want|give)\b.*\b(?:the|this|that|these|my|our)\s+(?:\w+\s+){{0,2}}?{_KINDS}$")
_FROM_IT = re.compile(r"(?i)\b(?:from|out of|based on|using|about|with the (?:numbers|figures))\b")


def a_piece_from(files: list[str], said: str, task: str) -> str:
    """The kind of thing they want written from these files ("report"), "" when what they ask is a
    change to the files themselves."""
    kinds = {Path(f).suffix.lower() for f in files}
    if not kinds or not kinds & FIGURES or not kinds <= FIGURES | {".pdf", ".docx", ".txt", ".md"}:
        return ""
    if _IN_IT.search(said):
        return ""
    m = _WRITTEN.search(said)
    if m and not (_FROM_IT.search(said) or re.search(r"(?i)\bfor\b|\binto\b", said)):
        m = None
    if m and _THEIRS.search(m[0]):
        m = None
    if m is None and _NEW_WORD.search(task):
        m = _WRITTEN.search(task)
    if m is None:
        return ""
    kind = m["kind"].lower()
    return "report" if re.search(r"page|word|docx", kind) else kind.split()[0].rstrip("s") if not kind.startswith(("press", "case", "blog")) else kind


# ------------------------------------------------------------------ what the figures come to
def _splits(src: Source) -> list[SrcTable]:
    """The small tables: a figure for each name."""
    return [t for t in src.tables if 2 <= len(t.rows) <= 40]


def shares(src: Source) -> str:
    """Each name's share of the whole, worked out here and not by the writer."""
    from pyxi.agents.deck_build import _is_total, _number, _shown
    from pyxi.agents.sheet_facts import not_added

    out = []
    for t in _splits(src):
        rows = [r for r in t.rows if not _is_total(r)]
        for c in range(1, len(t.header)):
            if not_added(t.header[c]) or re.fullmatch(r"(?i)count", t.header[c]):
                continue
            got = [(_shown(r[0]), _number(r[c]) if c < len(r) else None) for r in rows]
            if not got or any(v is None or v < 0 for _, v in got) or not all(re.search(r"[^\W\d_]", n) for n, _ in got):
                continue
            whole = sum(v for _, v in got if v is not None)
            if whole > 0 and len(got) > 1:
                out.append(f"{t.header[c]} by {t.header[0].lower()}, share of the whole: " + ", ".join(f"{n} {100 * (v or 0) / whole:.1f}%" for n, v in got))
    return "\n".join(dict.fromkeys(out))


def _borne_out(src: Source) -> tuple[list[float], list[float]]:
    """(the amounts, the percentages) that follow from the small tables: the difference between any
    two rows, how much one is above the other, and each one's share."""
    from pyxi.agents.deck_build import _is_total, numbers_in

    amounts, percents = [], [v for raw, v, _ in numbers_in(shares(src)) if raw.endswith("%")]
    for t in _splits(src):
        body = [r for r in t.rows if not _is_total(r)]
        for c in range(1, len(t.header)):
            col = type(t)(t.name, t.header, body).numeric(c)
            whole = sum(col)
            for a in col:
                if whole:
                    percents.append(100 * a / whole)
                for b in col:
                    if a is not b:
                        amounts += [abs(a - b), a + b]
                        if b:
                            percents.append(abs(100 * (a - b) / b))
                        if whole:
                            percents.append(100 * (a + b) / whole)
    return amounts, percents


def not_borne_out(text: str, src: Source, asked: str = "") -> list[str]:
    """The figures in this text that neither the file nor what was asked gives, as written."""
    from pyxi.agents.deck_build import known, numbers_in

    amounts, percents = _borne_out(src)
    asked_for = [v for _, v, _ in numbers_in(asked)]
    have = [*src.numbers, *amounts, *asked_for]
    given = [v for raw, v, _ in numbers_in(src.text) if raw.endswith("%")]
    out: list[str] = []
    for raw, value, places in numbers_in(re.sub(r"(?m)^\s*\d{1,2}[.)]\s", "", text)):
        percent, money = raw.endswith("%"), "$" in raw
        if percent:
            room = 0.5 * 10 ** (-places) + 1e-6
            if any(abs(abs(value) - abs(h)) <= room for h in [*percents, *given, *asked_for]):
                continue
        elif (abs(value) <= 12 and not places and not money) or known(value, places, have):
            continue
        if raw not in out:
            out.append(raw)
    return out


def without_figures(text: str, bad: list[str]) -> str:
    """The piece without the sentences, points and rows that hold these."""
    from pyxi.voice import split_sentences

    def holds(part: str) -> bool:
        return any(re.search(rf"(?<![\d.,]){re.escape(b)}(?![\d]|[.,]\d)", part) for b in bad)

    out = []
    for line in text.splitlines():
        if not holds(line):
            out.append(line)
            continue
        if re.match(r"\s*(?:\||#)", line):
            if line.lstrip().startswith("#"):  # a heading keeps its words
                out.append(re.sub(r"\s{2,}", " ", re.sub("|".join(re.escape(b) for b in bad), "", line)).rstrip(" :,-"))
            continue
        lead = re.match(r"\s*(?:[-*>]\s+|\d+[.)]\s+)?", line)
        start = lead[0] if lead else ""
        kept = " ".join(s for s in split_sentences(line[len(start) :]) if not holds(s))
        if kept.strip():
            out.append(start + kept)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def advice_right(text: str, src: Source) -> str:
    """What it advises, held to the order the figures put things in (deck_build.advice_put_right)."""
    from pyxi.agents.deck_build import advice_off, advice_put_right, rankings
    from pyxi.voice import split_sentences

    ranks = rankings(src.tables)
    if not ranks:
        return text
    out = []
    for line in text.splitlines():
        if line.lstrip().startswith(("|", "#")) or advice_off(line, ranks) is None:
            out.append(line)
            continue
        lead = re.match(r"\s*(?:[-*>]\s+|\d+[.)]\s+)?", line)
        start = lead[0] if lead else ""
        kept = " ".join(p for s in split_sentences(line[len(start) :]) if (p := advice_put_right(s, ranks) if advice_off(s, ranks) else s))
        if kept.strip():
            out.append(start + kept)
    return "\n".join(out)


# ------------------------------------------------------------------------- for the writer
RULE = (
    "\n\nThe figures are theirs, read from the file. Every figure in the piece is in what follows, or in the shares "
    "worked out under it: rounding is fine, a sum of your own is not. No target, forecast or reason the file doesn't "
    "give, and no line that says the file doesn't give one. A table that says \"by\" is what the rows come to. What to do next follows from "
    "the order the figures put things in, and names no figure that isn't there. Something the task asks for that the file "
    "doesn't have (customers, say) is left out, from the headings too. Don't list single rows, and don't name "
    "the file or its sheets unless they asked."
)


def read(files: list[Path]) -> tuple[Source, str]:
    """(the source, what the writer is shown of it)."""
    from pyxi.agents.deck_build import DeckError, read_source

    try:
        src = read_source(files)
    except DeckError as exc:
        raise ValueError(str(exc).replace("make slides from", "write from")) from None
    text = re.sub(r"\n+Build the slides on the tables[^\n]*", "", src.text).replace(" (a chart reads them all)", "")
    if worked := shares(src):
        text += f"\n\nShares, worked out:\n{worked}"
    return src, text[:MOST_CHARS]


def cents(text: str) -> str:
    """"$13,321.9" as money is written."""
    return re.sub(r"([$\u20ac\u00a3]\d[\d,]*\.\d)(?![\d.]|\s?(?:k|m|bn|thousand|million|billion)\b)", r"\g<1>0", text)


async def held_to(text: str, src: Source, asked: str, again: Callable[[str], Awaitable[str]]) -> str:
    """The piece with every figure borne out by the file: written again once, then cut."""
    if bad := not_borne_out(text, src, asked):
        second = await again(
            f"Your piece holds figures the file doesn't bear out: {', '.join(bad[:12])}. Write the whole piece again "
            "without them, or with the file's own figure. Change nothing else, and say nothing about it."
        )
        text = second or text
        if bad := not_borne_out(text, src, asked):
            text = without_figures(text, bad)
    return cents(advice_right(text, src))
