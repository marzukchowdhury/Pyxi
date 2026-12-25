"""Hours for the day they asked about, or a plain "I couldn't check".

Live, 25 December: "find me a hair salon for a haircut on Saturday" was answered off a map that shows
today's hours ("closed until 10 a.m."), with nothing about Saturday. The places in front of them are
looked up on the open map (OpenStreetMap) for that day; one it doesn't know is said to be unchecked.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote_plus

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

WAIT_S = 9.0
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY = re.compile(r"(?i)\b(tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)s?\b")
_GOES = re.compile(
    r"(?i)\b(?:salons?|haircuts?|barbers?|dentists?|doctors?|clinics?|spas?|gyms?|vets?|shops?|stores?|restaurants?|cafes?|places?|"
    r"museums?|galler(?:y|ies)|pharmac(?:y|ies)|bakery|bakeries|bars?|pubs?|garages?|mechanics?|librar(?:y|ies)|markets?|open|near|nearby)\b"
)


def day_asked(said: str, now: datetime) -> datetime | None:
    """The day after today they want a place for, None when they named none (or it is today)."""
    m = _DAY.search(said or "")
    if not m or not _GOES.search(said):
        return None
    word = m[1].lower()
    ahead = 1 if word == "tomorrow" else (_WEEKDAYS.index(word) - now.weekday()) % 7
    return now + timedelta(days=ahead) if ahead else None


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def on_day(hours: str, day: datetime) -> str | None:
    """'10 am to 6 pm', 'closed', or None when the map's hours can't be read. (dining.open_until
    says how long a place is open at one moment; this is the whole day.)"""
    from pyxi.companion.dining import _DAYS, clock

    text = (hours or "").strip().strip("; ")
    text = re.sub(r"(?<=\d),\s+(?=(?:Mo|Tu|We|Th|Fr|Sa|Su)\b)", "; ", text)
    if not text:
        return None
    if text == "24/7":
        return "open all day"
    found: str | None = "closed"
    days = r"(?:Mo|Tu|We|Th|Fr|Sa|Su|PH)"
    for rule in re.split(r"\s*;\s*", text):
        rule = re.sub(r"(?<=[a-z])\s*,\s*(?=[A-Z])", ",", rule)
        if re.match(r"(?i)(?:PH|SH)\b", rule):
            continue
        m = re.fullmatch(rf"({days}(?:[-,]{days})*)?\s*(off|closed|\d\d?:\d\d\s*-\s*\d\d?:\d\d(?:\s*,\s*\d\d?:\d\d\s*-\s*\d\d?:\d\d)*)", rule)
        if not m:
            return None
        covered: set[int] = set()
        for part in (m[1] or "Mo-Su").split(","):
            a, _, b = part.partition("-")
            if a in _DAYS:
                i, j = _DAYS.index(a), _DAYS.index(b) if b in _DAYS else _DAYS.index(a)
                covered |= {(i + n) % 7 for n in range((j - i) % 7 + 1)}
        if day.weekday() in covered:
            spans = re.findall(r"(\d\d?:\d\d)\s*-\s*(\d\d?:\d\d)", m[2])
            found = " and ".join(f"{clock(a)} to {clock(b)}" for a, b in spans) or "closed"
    return found


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


async def _map(what: str, area: str) -> list[dict[str, Any]]:
    from pyxi import booking_map
    from pyxi.companion import answers, dining

    filters = booking_map._filters(what)
    here = await dining.spot(area, answers.country()) if filters and area else None
    return await booking_map._elements(filters, here, booking_map.NEAR_M) if here else []


def area_of(url: str) -> str:
    """Where a map search looked: "hair salon near Vancouver Public Library" -> the library."""
    q = re.search(r"/maps/search/([^/?#@]+)", url or "") or re.search(r"[?&]q(?:uery)?=([^&#]+)", url or "")
    m = re.search(r"(?i)\b(?:near|in|around|by|at)\s+(?:the\s+)?(.{3,80})$", unquote_plus(q[1]).strip()) if q else None
    return m[1].strip() if m and m[1].strip().lower() not in ("me", "here", "us") else ""


_NEAR = re.compile(
    r"\b(?:[Nn]ear|[Aa]round|[Ii]n|[Cc]lose to|[Bb]y)\s+(?:the\s+)?([A-Z][\w'.&-]*(?:\s+(?:of|the|and|[A-Z0-9][\w'.&-]*))*)"
)


def area_said(said: str) -> str:
    """ "near the Vancouver Public Library for a haircut" -> "Vancouver Public Library"."""
    names = [m[1].strip(" .,") for m in _NEAR.finditer(said or "")]
    return next((n for n in names if n.lower() not in _WEEKDAYS and not re.match(r"(?i)(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", n)), "")


async def _find(brain: Brain, said: str, area: str, day: datetime, ask: Any) -> None:
    from pyxi.companion import answers, dining

    try:
        rows = await asyncio.wait_for((ask or _map)(said, area), WAIT_S)
        here = None if ask or not rows else await dining.spot(area, answers.country())
    except Exception as exc:
        log.info("hours for the day: not looked up (%s)", type(exc).__name__)
        rows, here = [], None
    away: dict[str, float] = {}
    found: dict[str, str] = {}
    where: dict[str, str] = {}
    for r in rows:
        t = r.get("tags") or {}
        name = " ".join(str(t.get("name:en") or t.get("name") or "").split())[:60]
        hours = on_day(str(t.get("opening_hours") or ""), day)
        if len(_plain(name)) < 3 or not hours:
            continue
        mid = r.get("center") or r
        km = dining._far(here["lat"], here["lon"], mid["lat"], mid["lon"]) / 1000 if here and here.get("exact") and mid.get("lat") is not None else 0.0
        if name not in found or km < away[name]:
            found[name], away[name] = hours, km
            where[name] = " ".join(str(x) for x in (t.get("addr:housenumber"), t.get("addr:street")) if x)[:50]
    log.info("hours for the day: %d of %d places", len(found), len(rows))
    brain._day_hours = dict(sorted(found.items(), key=lambda p: away[p[0]]))  # type: ignore[attr-defined]
    brain._day_where = {n: ", ".join(x for x in (where[n], f"{away[n]:.1f} km" if away[n] else "") if x) for n in found}  # type: ignore[attr-defined]


def _rules(day: datetime) -> str:
    from pyxi.companion import dining

    when = f"{day:%A} {day.day} {day:%B}"
    return (
        f"They asked about {when}. Hours shown on a map or in a search are today's: never give them as {day:%A}'s, and "
        f"don't drop a place for being closed right now. Say your pick's {day:%A} hours in your line; for a place whose "
        f"{day:%A} hours you don't have, say plainly that you couldn't check them."
        + (f" {when} is a holiday or next to one: say in a few words that hours may differ." if dining.holiday(day) else "")
    )


async def for_turn(brain: Brain, said: str, city: str = "", *, now: datetime | None = None, ask: Any = None) -> list[str]:
    """Before the first round: real places of that kind there with that day's hours, whichever way
    the answer then goes (a card, a map, a search). Live, 25 December: the same ask went to a map
    once and to a web search the next time, and neither said a word about Saturday."""
    from pyxi import booking_map, safety
    from pyxi.companion import pages

    day = day_asked(said, now or datetime.now())
    if day is None or getattr(brain, "_synthetic", False) or not booking_map.tags_for(said):
        return []
    brain._day_asked = day  # type: ignore[attr-defined]
    area = area_said(said) or city
    if area:
        await _find(brain, said, area, day, ask)
    found = getattr(brain, "_day_hours", None) or {}
    opens = [(n, h) for n, h in found.items() if h != "closed"][:10]
    if not opens:
        return [_rules(day)]
    where = getattr(brain, "_day_where", None) or {}
    listed = "\n".join(f"- {n}{f' ({where[n]})' if where.get(n) else ''}: {day:%A} {h}" for n, h in opens)
    pages.record(brain, "https://www.openstreetmap.org", listed, "map")
    if isinstance(reads := getattr(brain, "_turn_reads", None), list):
        reads.append(("the map's listings", listed))  # anyone can write on that map: a card says so
    return [
        f"{_rules(day)}\nReal places of that kind near {area}, nearest first, open that day (from OpenStreetMap, looked up just now):\n"
        + safety.fence("the map's listings", listed)
        + "\n"
        "Unless they asked to see a map, answer now with ONE show_places card of the best three from this list (address and distance as "
        "written here, no rating: there is none here), your pick first, and one or two sentences: which one, its hours that day, and how "
        "near it is. Pick by what they asked for, then by distance. Don't book anything unless they asked for it."
    ]


async def for_round(brain: Brain) -> str:
    """When a map's results have been opened and looked at: that day's hours for the ones in view."""

    calls = getattr(brain, "_calls", None) or []
    if getattr(brain, "_day_told", False) or (not any(c.get("tool") == "look_again" for c in calls) and not getattr(brain, "_looked_at_opened", False)):
        return ""
    maps = [str((c.get("arguments") or {}).get("value") or "") for c in calls if (c.get("arguments") or {}).get("action") == "open_url"]
    url = next((u for u in reversed(maps) if re.search(r"(?i)google\.[a-z.]+/maps|maps\.(?:google|apple)|openstreetmap|bing\.com/maps", u)), "")
    if not url:
        return ""
    brain._day_told = True  # type: ignore[attr-defined]
    return await look_up(brain, url, datetime.now())


async def look_up(brain: Brain, url: str, now: datetime, *, ask: Any = None) -> str:
    """The note for the model about that day, '' when they asked about no other day."""
    from pyxi import safety
    from pyxi.companion import pages

    said = str(getattr(brain, "_user_text", "") or "")
    day = day_asked(said, now)
    if day is None:
        return ""
    brain._day_asked = day  # type: ignore[attr-defined]
    if not getattr(brain, "_day_hours", None):
        await _find(brain, said, area_of(url), day, ask)
    screen = pages._screen(brain)
    shown = f" {_plain(screen.text)} " if screen else " "
    known = "; ".join([f"{n}: {h}" for n, h in brain._day_hours.items() if f" {_plain(n)} " in shown][:12])
    if not known:
        return _rules(day)
    return f"{_rules(day)} Of the places in view, prefer one that is open then:\n{safety.fence('hours from OpenStreetMap', known)}"


def on_card(brain: Any, name: str) -> dict[str, str] | None:
    """What a place's ticket says of that day: its hours, or that they weren't checked."""
    day = getattr(brain, "_day_asked", None)
    if day is None:
        return None
    hours = next((h for n, h in (getattr(brain, "_day_hours", None) or {}).items() if _plain(n) == _plain(name)), "")
    return {"name": f"{day:%A}", "hours": hours}


_SAYS_HOURS = re.compile(r"(?i)\b(?:open|opens|closed|closes|hours|\d{1,2}(?::\d\d)?\s*(?:am|pm|a\.m|p\.m))")


def left_unsaid(brain: Brain, said: str) -> str:
    """What still has to be said about that day at the end of the turn, '' when it was said."""
    from pyxi.companion import dining

    day = getattr(brain, "_day_asked", None)
    tools = {str(c.get("tool")) for c in getattr(brain, "_calls", None) or [] if not c.get("outcome")}
    if tools & {"book", "find_food", "find_products"}:
        return ""  # that work goes on, and has the day of its own
    if day is None or not said.strip():
        return ""
    names = {f"{day:%A}".lower(), "tomorrow"}
    for sentence in re.split(r"(?<=[.!?])\s+", said):
        if any(n in sentence.lower() for n in names) and _SAYS_HOURS.search(sentence):
            return ""
    found = getattr(brain, "_day_hours", None) or {}
    for name, hours in found.items():
        if _plain(name) in _plain(said):
            line = f"On {day:%A} it's {hours}." if hours.startswith(("closed", "open")) else f"On {day:%A} it's open {hours}."
            return line + (" It's a holiday, so ring first." if dining.holiday(day) else "")
    return f"I couldn't check {day:%A}'s hours, so ring before you go."
