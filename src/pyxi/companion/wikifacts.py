"""Figures from Wikipedia, read whole, for a search that asks for statistics or records.

Live, 6 December: "write Messi and Ronaldo's stats all over their career and give a
comparison in the sheet" was answered from one web search's snippets. Snippets hold a figure
or two, so the sheet said "not found" for international assists, Ballon d'Or wins and more,
and five follow-ups ("that's really not found? everyone knows how many Ballon d'Ors Ronaldo
has") each ran one more snippet search. A page read through the usual reader stops long
before its statistics tables.

This finds the subject's Wikipedia articles and reads only the sections that hold figures
(career statistics, honours, records, awards, results) as compact text: one read, two or
three seconds, every table row in it. Wikipedia is used because it is the most complete
single source with its own cited figures, free, and needs no key.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from pyxi import web

log = logging.getLogger(__name__)

API = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "PyxiDesktop/0.1 (https://www.heypyxi.com) httpx"}
# Sections that hold figures, by their heading.
WANT = re.compile(
    r"statistic|honou?rs|records?\b|awards|achievements|results|summary|"
    r"head.to.head|comparison|by season|by year|financ|demograph|economy|population",
    re.I,
)
SKIP = re.compile(r"personal life|early life|legacy|in popular|references|notes|see also|external|further|club career|international career|history", re.I)
# The words of a search that ask for figures, not name what they are of: Wikipedia's own
# search finds the article on the two players' rivalry for "Messi Ronaldo", and lists of trophies for
# "Messi Ronaldo career stats goals assists".
_STAT_WORDS = re.compile(
    r"\b(stats?|statistics|career|careers|total|totals|all|time|ever|club|international|goals?|"
    r"assists?|appearances|apps|caps|trophies|titles|records?|count|number|numbers|figures|"
    r"how|many|much|compare|comparison|vs\.?|versus|and|the|of|their|his|her|in|by|year|"
    r"years|season|seasons|data|latest|current|2\d{3}|wins?|population|gdp|economy|"
    r"demographics|grand|slams?|head|to|medals?|championships)\b",
    re.I,
)
PER_PAGE = 9000  # each row names its club, and each column its competition
# A request for a person's, team's or place's figures. Narrow on purpose: every search that
# matches waits two or three seconds more, and a price or a product is read from its page.
ASKS_FIGURES = re.compile(
    r"\b(stats|statistics|career|goals|assists|appearances|caps|trophies|titles won|"
    r"ballon d'?or|medals|grand slams?|championships|population|gdp|head.to.head|"
    r"all.time record|world record)\b",
    re.I,
)


async def _get(client: Any, **params: str) -> dict[str, Any]:
    r = await client.get(API, params={"format": "json", "formatversion": "2", **params})
    r.raise_for_status()
    return r.json()


def _plain(wikitext: str) -> str:
    """Wikitext made short enough to read: no references, comments, files or styling, and a
    table's cells kept in their rows."""
    t = re.sub(r"<!--.*?-->", "", wikitext, flags=re.S)
    t = re.sub(r"<ref[^>]*/>", "", t)
    t = re.sub(r"<ref[^>]*>.*?</ref>", "", t, flags=re.S)
    t = re.sub(r"\[\[(?:File|Image):[^\]]*\]\]", "", t)
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", t)  # [[link|words]] -> words
    t = re.sub(r"\{\{(?:efn|refn|sfn|cn|citation needed|nowrap)[^{}]*\}\}", "", t, flags=re.I)
    t = re.sub(r"\{\{(?:sort|nts|ntsh)\|([^|{}]*)(?:\|[^{}]*)?\}\}", r"\1", t, flags=re.I)
    t = re.sub(r"\{\{(?:flagicon|fb|fbu|flag|flagu)\|([^|{}]*)[^{}]*\}\}", r"\1", t, flags=re.I)
    # [ \t], never \s: \s runs across line ends, and a row's end is a blank line.
    t = re.sub(r"(?m)^[ \t]*\{\|.*$", "", t)  # a table's opening line, all its styling
    t = re.sub(r"(?:style|class|rowspan|colspan|align|width|scope|valign)[ \t]*=[ \t]*(?:\"[^\"\n]*\"|[\w%#-]+)[ \t]*\|?(?!\|)", "", t)
    t = re.sub(r"'{2,}", "", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"(?m)^\|-.*$", "", t)  # a new row: the blank line it leaves ends the row
    t = re.sub(r"(?m)^[ \t]*\|[ \t]*[—–-]{5,}[ \t]*$", "", t)  # a ruled line
    t = re.sub(r"(?m)^[ \t]*[|!][ \t]*", "", t)
    t = re.sub(r"\s*(\|\||!!)\s*", " | ", t)
    t = re.sub(r"[ \t]+", " ", t)
    lines = [ln.strip() for ln in t.split("\n")]
    out: list[str] = []
    row: list[str] = []
    for ln in lines:
        if not ln or ln == "|}":
            if row:
                out.append(" | ".join(row))
                row = []
            continue
        if ln.startswith("="):
            if row:
                out.append(" | ".join(row))
                row = []
            out.append(ln)
            continue
        row.append(ln)
    if row:
        out.append(" | ".join(row))
    return "\n".join(x for x in out if len(x) < 600)


_NOISE = re.compile(
    r"<(style|script|sup)\b.*?</\1>|<span[^>]*class=\"[^\"]*mw-editsection\b[^\"]*\".*?</span>\s*</span>|<(div|ol)[^>]*class=\"[^\"]*(?:reflist|references|hatnote|navbox)\b[^\"]*\".*?</\2>",
    re.S | re.I,
)
_PIECE = re.compile(r"</?(?:p|div|li|dt|dd|ul|ol|table|tbody|caption|tr|h[1-6])\b[^>]*>", re.I)


def _read_html(page: str) -> str:
    """A section as Wikipedia draws it: headings, lists, and every table with each figure under
    its own heading (web.grid). Its source has one cell for a dash drawn over two columns, and
    names a club once for all its seasons: read cell by cell, the columns slid."""
    t = _NOISE.sub(" ", page)
    t = re.sub(r"(?is)<h([2-6])\b[^>]*>(.*?)</h\1>", lambda m: f"<p>{'=' * int(m.group(1))} {web._text(m.group(2))} {'=' * int(m.group(1))}</p>", t)
    t = re.sub(r"(?i)<li\b[^>]*>", lambda m: m.group(0) + "* ", web._flat_rows(t))
    lines = [web._text(b).lstrip(web._ROW_MARK).strip() for b in _PIECE.split(t)]
    return "\n".join(ln for ln in lines if ln and ln != "*" and len(ln) < 600 and not ln.startswith("Cite error"))


def _section(got: dict[str, Any]) -> str:
    parse = got.get("parse") or {}
    drawn = str(parse.get("text") or "")
    return (_read_html(drawn) if drawn else "") or _plain(str(parse.get("wikitext") or ""))


async def _page(client: Any, title: str) -> str:
    data = await _get(client, action="parse", page=title, prop="sections", redirects="1")
    parse = data.get("parse") or {}
    sections = parse.get("sections") or []
    picked = [
        s for s in sections
        if int(s.get("toclevel") or 1) <= 2  # "Career statistics", not a season's story in it
        and WANT.search(str(s.get("line") or "")) and not SKIP.search(str(s.get("line") or ""))
    ]
    # A section and its sub-sections: the top ones are enough, their parts come with them.
    tops = []
    for s in picked:
        if not any(str(s.get("number", "")).startswith(str(t.get("number", "")) + ".") for t in tops):
            tops.append(s)
    texts = await asyncio.gather(
        *(_get(client, action="parse", page=parse.get("title") or title, prop="text", disableeditsection="1", section=str(s["index"])) for s in tops[:4]),
        return_exceptions=True,
    )
    lead = await _get(client, action="query", prop="extracts", exintro="1", explaintext="1", titles=parse.get("title") or title)
    pages = (lead.get("query") or {}).get("pages") or [{}]
    intro = str(pages[0].get("extract") or "")[:900]
    body = "\n\n".join(
        _section(t) for t in texts if isinstance(t, dict)
    )
    name = parse.get("title") or title
    return f"## {name} (Wikipedia, https://en.wikipedia.org/wiki/{str(name).replace(' ', '_')})\n{intro}\n\n{body}"[:PER_PAGE]


async def figures(query: str, *, pages: int = 3) -> str:
    """The figure sections of the Wikipedia articles a search names, or "" when none is found
    or Wikipedia can't be reached in time."""
    import httpx

    words = re.sub(r"[^\w\s'&.-]", " ", query)
    q = " ".join(_STAT_WORDS.sub(" ", words).split()[:6]) or " ".join(words.split()[:8])
    if not q:
        return ""
    try:
        async with httpx.AsyncClient(timeout=10, headers=HEADERS) as client:
            hits = await _get(client, action="query", list="search", srsearch=q, srlimit="8", srprop="")
            titles = [str(h.get("title")) for h in (hits.get("query") or {}).get("search") or []]
            # The main articles first ("Lionel Messi", "Cristiano Ronaldo"): they hold the
            # career tables. "List of ..." and "Career of ..." come after, in search order.
            titles.sort(key=lambda t: bool(re.match(r"(?i)(list|lists|career|timeline|outline) of\b", t)))
            got = await asyncio.gather(*(_page(client, t) for t in titles[:pages]), return_exceptions=True)
    except Exception as exc:
        log.info("wikifacts: %r failed: %s", q, type(exc).__name__)
        return ""
    return "\n\n".join(g for g in got if isinstance(g, str) and g.strip())
