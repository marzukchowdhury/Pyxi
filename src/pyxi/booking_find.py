"""Booking: find where to book first, in a second or two, and only then send Scout.

"Book me a haircut for Saturday" used to hand everything to Scout at once: open a browser,
search, pick a place, find its booking page, work the form. A minute or more went by before
the user heard anything, and when the search inside the browser stalled, nothing came back at
all. They never got to choose the place, either.

Now there are two steps.

1. **Find** (here, no browser): one web search for places that take this booking online.
   When they named the place and its own site is among the results, that is where Scout goes,
   straight away. When they didn't, the places found are shown as a short list and Pyxi asks
   which one: an answer in the time a search takes.
2. **Book** (Scout, as before): starts on the page that was found or chosen, so it spends
   its time on the form and not on finding it. Nothing about the cards changes: the booking
   still asks before it starts, before its final click, and never pays.

If the search finds nothing useful, booking goes on exactly as it always did.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Places a booking is never made on: an encyclopedia, a video, a forum, a news story.
_NOT_A_PLACE = re.compile(
    r"(?i)(?:^|\.)(wikipedia\.org|youtube\.com|reddit\.com|quora\.com|facebook\.com|instagram\.com|"
    r"tiktok\.com|x\.com|twitter\.com|pinterest\.[a-z.]+|linkedin\.com|medium\.com|"
    r"imdb\.com|rottentomatoes\.com|nytimes\.com|theguardian\.com|bbc\.[a-z.]+|cbc\.ca|"
    r"cnn\.com|forbes\.com|glassdoor\.[a-z.]+|indeed\.[a-z.]+)$"
)
_SMALL = frozenset(
    ["the", "a", "an", "and", "of", "for", "at", "in", "on", "to", "my", "me", "our", "your", "with", "near", "by", "from", "this", "that", "book", "booking", "reserve", "reservation", "appointment", "online", "tickets", "ticket", "table"]
)
MAX_OPTIONS = 4


@dataclass
class Option:
    name: str  # what the place is called, as its page's title has it
    site: str  # its domain
    url: str
    about: str = ""  # a line from the result, for the card


@dataclass
class Found:
    direct: Option | None = None  # the place they named: go there
    options: list[Option] = field(default_factory=list)  # places to choose from
    query: str = ""


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _SMALL and len(w) > 1]


def query_for(what: str, where: str = "", city: str = "") -> str:
    """The search: the place's own booking page when they named one, else places near them
    that take this booking online."""
    what, where, city = (" ".join(str(x or "").split()) for x in (what, where, city))
    if where:
        near = f" {city}" if city and city.lower() not in where.lower() else ""
        return f"{where}{near} book online {what}".strip()
    near = f" in {city}" if city else " near me"
    return f"book {what} online{near}"


def second_query(what: str, city: str = "") -> str:
    """The same question put another way, for when the first finds too little: led with
    "book", a search engine sometimes answers with bookshops (they are filtered out, which
    can leave nothing)."""
    what, city = (" ".join(str(x or "").split()) for x in (what, city))
    return f"{what} {city or 'near me'} online booking"


def _name(title: str, site: str) -> str:
    """A place's name from a result's title. A title is the name and some selling ("Book Your
    Haircut Online - Corner Barbers", "Blue Door Hair | Book online"): the part that reads
    like a name is kept, and when no part does, the site's own name stands in."""
    parts = [p.strip() for p in re.split(r"\s+[|\-–—:·»]\s+", title or "") if p.strip()]
    selling = re.compile(
        r"(?i)^(home|welcome|official (site|website)|book|booking|schedule|reserve|make|get|"
        r"find|request|online)\b|\b(online|appointments?|reservations?|near (me|you)|today|now)$"
    )
    names = [p for p in parts if not selling.search(p)]
    if names:
        return names[0][:60]
    label = site.split(".")[0] if site else ""
    return (label.replace("-", " ").title() or site or (parts[0] if parts else ""))[:60]


def _is_named(hit: Any, where: str) -> bool:
    """Is this result the place they named? Its distinctive words are in the page's title or
    its address, most of them, the first of them certainly ("Maple Grove Dental" is not
    matched by any dentist's page, nor by a directory that lists it among forty others)."""
    want = _words(where)
    if not want:
        return False
    site = re.sub(r"[^a-z0-9]", "", hit.site.lower())
    title = " ".join(_words(hit.title))
    hits = [w for w in want if w in title.split() or w in site]
    if want[0] not in hits:
        return False
    return len(hits) >= max(1, round(len(want) * 0.6))


def pick(hits: list[Any], where: str = "") -> Found:
    """What to do with a search's results: the named place itself, or a short list."""
    seen: set[str] = set()
    usable, opts = [], []
    for h in hits:
        if not str(h.url).startswith("https://") or _NOT_A_PLACE.search(h.site) or h.site in seen:
            continue
        name = _name(h.title, h.site)
        if name.casefold() in seen:  # the same place on a booking site's .ca and .com
            continue
        seen.update({h.site, name.casefold()})
        usable.append(h)
        opts.append(Option(name, h.site, h.url, " ".join((h.snippet or "").split())[:140]))
    if where:
        for h, o in zip(usable, opts, strict=True):
            if _is_named(h, where):
                return Found(direct=o, options=opts[:MAX_OPTIONS])
    return Found(options=opts[:MAX_OPTIONS])


async def find(what: str, where: str = "", city: str = "", search: Any = None) -> Found:
    """One search, never an error: an empty Found when it fails or finds nothing."""
    from pyxi import web

    q = query_for(what, where, city)
    try:
        hits = await (search or web.search)(q, 8)
    except Exception:
        hits = []
    hits = list(hits or [])
    # Only results about what was asked: a search engine sometimes answers another question.
    kept = web.on_topic(f"{what} {where}", hits)
    found = pick(kept if kept else ([] if not where else hits), where)
    if not where and len(found.options) < 2:
        try:
            more = list(await (search or web.search)(second_query(what, city), 8) or [])
        except Exception:
            more = []
        again = pick([*kept, *web.on_topic(what, more)], where)
        if len(again.options) > len(found.options):
            found = again
    found.query = q
    return found


def lines(found: Found) -> list[str]:
    """The options for the card: "1. Name (site)"."""
    return [f"{i}. {o.name} ({o.site})" for i, o in enumerate(found.options, start=1)]


def note(what: str, found: Found) -> str:
    """What the model is told when there is a choice to make: say the options, ask which."""
    listed = "\n".join(f"{i}. {o.name} | {o.url}" + (f" | {o.about}" if o.about else "") for i, o in enumerate(found.options, start=1))
    return (
        f"book: not started yet. These take a booking for {what} online (a card shows them):\n{listed}\n"
        "Say the first two or three by name in ONE short sentence and ask which one, or whether "
        "to go with the first. Don't read out addresses. When they choose, call book again with "
        "that option's `url` and the same what, when and people. If none fits, ask for the "
        "place's name. Nothing is booked yet: don't say it is."
    )
