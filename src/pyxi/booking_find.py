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
    r"cnn\.com|forbes\.com|glassdoor\.[a-z.]+|indeed\.[a-z.]+|"
    # Bookshops and libraries (what a search engine hears in "book ..."), places that only
    # explain a thing, and places a film is watched rather than a seat bought.
    r"books\.google\.[a-z.]+|openlibrary\.org|bookoutlet\.[a-z.]+|goodreads\.com|amazon\.[a-z.]+|"
    r"indigo\.ca|barnesandnoble\.com|archive\.org|clevelandclinic\.org|mayoclinic\.org|webmd\.com|"
    r"healthline\.com|nature\.com|aao\.org|nih\.gov|britannica\.com|oilprice\.com|"
    r"tradingeconomics\.com|tradingview\.com|plex\.tv|tubitv\.com|justwatch\.com|netflix\.com|"
    r"primevideo\.com|disneyplus\.com|crackle\.com|autotrader\.[a-z.]+|kijiji\.ca|craigslist\.org)$"
)
# Words that say a page takes bookings, or sells seats.
_BOOKABLE = re.compile(
    r"(?i)\b(book(?:ing|ings|s)?|appointments?|schedul\w+|reserv\w+|tickets?|showtimes?|"
    r"availability|walk[- ]ins?|open now|hours)\b"
)
# When, and how many: part of the booking, no help in finding the place.
_WHEN = re.compile(
    r"(?i)\b(for|at|on|this|next)?\s*(tonight|today|tomorrow|morning|afternoon|evening|weekend|"
    r"mon(day)?|tue(sday)?|wed(nesday)?|thu(rsday)?|fri(day)?|sat(urday)?|sun(day)?|"
    r"\d{1,2}(:\d{2})?\s*(am|pm)|noon|midnight)\b|\bfor\s+(two|three|four|five|six|\d+)(\s+(people|of us))?\b"
)
# Kinds of booking a plain search puts badly: what to ask for instead ({near} is the town,
# or "near me").
_KINDS: list[tuple[re.Pattern[str], list[str]]] = [
    (re.compile(r"(?i)\b(movie|film|cinema|showtime)s?\b"), ["movie theatre {near} showtimes tickets", "cinema {near} buy tickets online"]),
    (re.compile(r"(?i)\b(table|dinner|lunch|brunch|restaurant)\b"), ["restaurant reservations {near}", "restaurants {near} reserve a table online"]),
]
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


_NO_TITLE = frozenset(
    ["movie", "movies", "film", "films", "cinema", "theatre", "theater", "ticket", "tickets", "seat", "seats", "show", "showing", "showtime", "two", "three", "four", "five", "six", "seven", "eight", "good", "best", "nice", "any", "some", "something", "new", "see", "watch", "go", "going", "please", "people", "adults", "kids", "together", "tonight", "around", "about"]
)


def film_unnamed(what: str) -> bool:
    """"Two seats for a movie": tickets for a film, and no film. Live, 24 December: that went off
    to book "2 movie tickets"."""
    if not re.search(r"(?i)\b(movies?|films?|cinema)\b", what or ""):
        return False
    return not [w for w in _words(topic(what)) if w not in _NO_TITLE and not w.isdigit()]


_PART = r"(?:downtown|midtown|uptown|central|east|west|north|south|(?:city|town) cent(?:re|er)|old town)"


def area_in(where: str, said: str = "", city: str = "") -> str:
    """The part of town they said, when ``where`` is one and not a business. Live, 24 December:
    "a haircut near downtown Vancouver" went looking for a place called Downtown Vancouver, and
    offered to book it on the neighbourhood association's site.

    It is an area when they said it as one ("near", "around", "in" it), when it says so itself
    ("near me", "downtown"), or when it is only their own town. '' for a place's name."""
    where = " ".join((where or "").split()).strip(" ,.")
    bare = re.sub(r"(?i)^(?:somewhere\s+)?(?:near(?:by)?|around|close to|in|within)\s+(?:the\s+)?", "", where)
    if not where:
        return ""
    if re.fullmatch(r"(?i)(?:near(?:by| me)?|me|here|around here|close by|my area|anywhere|any)", bare):
        return city or "near me"
    rest = re.sub(rf"(?i)\b{_PART}\b", " ", bare)
    alone = {w for w in _words(rest)} <= {w for w in _words(city)}
    spoken = re.search(
        rf"(?i)\b(?:near|around|in|close to|within)\s+(?:the\s+)?{re.escape(bare)}\b", said or ""
    )
    if bare == where and not alone and not spoken:
        return ""
    return f"{bare} {city}".strip() if alone and city and city.lower() not in bare.lower() else bare


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _SMALL and len(w) > 1]


def topic(what: str) -> str:
    """What is being booked, without the article, the time and the head count: "a haircut for
    Saturday morning" is "haircut"."""
    said = _WHEN.sub(" ", " ".join(str(what or "").split()))
    said = re.sub(r"(?i)^(an?|the|some|my|our)\s+", "", said.strip())
    return " ".join(said.split()) or " ".join(str(what or "").split())


def queries(what: str, where: str = "", city: str = "") -> list[str]:
    """The search, put up to three ways, best first. None of them is led with "book": asked
    that way, a search engine answers with bookshops and libraries (measured: nine requests
    in fifteen came back with nothing a booking could be made on). Each starts with the thing
    itself: an engine that is being asked a lot answers for the first word alone ("best
    haircut Toronto" came back as Best Buy and a dictionary's entry for "best").

    With the place named, it is the place's own page that is wanted. Without one, it is
    places in their town that take this booking online."""
    where, city = (" ".join(str(x or "").split()) for x in (where, city))
    thing = topic(what)
    near = city or "near me"
    if where:
        town = f" {city}" if city and city.lower() not in where.lower() else ""
        return [f"{where}{town} {thing} online booking".strip(), f"{where}{town}".strip()]
    for kind, asks in _KINDS:
        if kind.search(thing):
            return [a.format(near=near) for a in asks]
    return [f"{thing} {near} online booking", f"{thing} {near}", f"{thing} {near} book an appointment"]


def query_for(what: str, where: str = "", city: str = "") -> str:
    """The first of ``queries``."""
    return queries(what, where, city)[0]


def second_query(what: str, city: str = "") -> str:
    """The second of ``queries``, for when the first finds too little."""
    return queries(what, "", city)[1]


def _ranked(hits: list[Any], city: str) -> list[Any]:
    """Results a booking could be made on, the likeliest first. One that names their town and
    talks of booking leads; one that does neither is an article or a shop somewhere else, and
    is left out. When enough results name the town, the ones that don't are left out too (a
    search engine with no cookies answers for wherever it thinks the PC is)."""
    town = " ".join(re.sub(rf"\b{_PART}\b", " ", city.lower()).split())
    scored = []
    for i, h in enumerate(hits):
        text = f"{h.title} {h.snippet} {h.url}".lower()
        local = bool(town) and town in text
        bookable = bool(_BOOKABLE.search(text))
        if not local and not bookable:
            continue
        scored.append((-(2 * local + bookable), i, h, local))
    scored.sort(key=lambda s: (s[0], s[1]))
    if sum(1 for s in scored if s[3]) >= 2:
        scored = [s for s in scored if s[3]]
    return [s[2] for s in scored]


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


ENOUGH = 3  # places to choose from before another way of asking isn't worth its second


async def find(what: str, where: str = "", city: str = "", search: Any = None) -> Found:
    """A search or three, never an error: an empty Found when they fail or find nothing."""
    from pyxi import web

    asks = queries(what, where, city)
    thing = topic(what)
    kind = any(k.search(thing) for k, _ in _KINDS)
    found = Found()
    kept: list[Any] = []
    for q in asks:
        try:
            hits = list(await (search or web.search)(q, 8) or [])
        except Exception:
            hits = []
        if where:
            # The place's own page: results about the place, and failing that whatever came.
            about = web.on_topic(f"{thing} {where}", hits)
            got = pick(about or hits, where)
            if got.direct or len(got.options) > len(found.options):
                found = got
            if found.direct:
                break
            continue
        # Only results about what was asked: a search engine sometimes answers another
        # question. (A kind's own search asks in other words, so it is judged by them.)
        kept += web.on_topic(q if kind else thing, hits)
        got = pick(_ranked(kept, city))
        if len(got.options) > len(found.options):
            found = got
        if len(found.options) >= ENOUGH:
            break
    found.query = asks[0]
    return found


def together(mapped: list[Option], searched: list[Option]) -> list[Option]:
    """The map's places first (they are certainly there, and near), then what the search added."""
    out: list[Option] = []
    for o in [*mapped, *searched]:
        if not any(o.site == x.site or o.name.casefold() == x.name.casefold() for x in out):
            out.append(o)
    return out[:MAX_OPTIONS]


def lines(found: Found) -> list[str]:
    """The options for the card: "1. Name (site)", with what is known of where it is."""
    return [f"{i}. {o.name} ({o.site})" + (f": {o.about}" if o.about and "km from" in o.about else "") for i, o in enumerate(found.options, start=1)]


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
