"""Places to book, off the map: real ones, in the part of town they said, open to the public.

Live, 24 December: "book me a haircut near downtown Vancouver" listed no salons at all. The web
search it leaned on answers with articles and directories, and sometimes with nothing. The map
knows every hairdresser, dentist and garage around a spot, with its site and its hours; each
one's own front page then says whether it takes bookings online, and where. Only the area is
ever sent (as for dinner, companion/dining.py), never an address or a name.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from pyxi.booking_find import Option

log = logging.getLogger(__name__)

NEAR_M, WIDE_M = 2000, 7000
ENOUGH = 8
READ = 14  # front pages looked at
PAGE_BYTES = 600_000
MAP_S, PAGES_S = 14.0, 4.5

# What people book, and what the map files it under. The first that fits.
_KINDS: list[tuple[str, str]] = [
    (r"\bnails?\b|mani(?:cure)?|pedi(?:cure)?", '["shop"="beauty"]["beauty"~"nails"]|["shop"="nails"]|["shop"="beauty"]["name"~"nail",i]'),
    (r"\b(?:dog|cat|pet)s? (?:groom\w*|haircut|wash)|groom\w* (?:my|the|our) (?:dog|cat)", '["shop"="pet_grooming"]'),
    (r"\bbarbers?\b|\bbeard\b|\bshave\b", '["shop"="hairdresser"]["name"~"barber",i]|["shop"="hairdresser"]["hairdresser"="barber"]|["shop"="hairdresser"]["male"="yes"]'),
    (r"\bhair\w*|\bsalons?\b|\bblow ?(?:out|dry)\b|\bhighlights\b", '["shop"="hairdresser"]'),
    (r"\bmassages?\b", '["shop"="massage"]|["healthcare"="massage_therapist"]'),
    (r"\bspas?\b|\bfacials?\b", '["leisure"="spa"]|["shop"="beauty"]'),
    (r"\bwax\w*|\beyebrows?\b|\blash\w*|\bbeauty\b|\bmakeup\b", '["shop"="beauty"]'),
    (r"\btattoos?\b|\bpiercings?\b", '["shop"="tattoo"]|["shop"="piercing"]'),
    (r"\bdent\w+|\bteeth\b|\btooth\b", '["amenity"="dentist"]'),
    (r"\bphysio\w*|\bphysical therap\w+", '["healthcare"="physiotherapist"]'),
    (r"\bchiro\w*", '["healthcare"~"chiropract"]|["healthcare:speciality"~"chiropractic"]'),
    (r"\beye (?:exam|test|doctor)|\boptomet\w+|\boptician\w*|\bglasses\b", '["shop"="optician"]|["healthcare"="optometrist"]'),
    (r"\bvets?\b|\bveterinar\w+", '["amenity"="veterinary"]'),
    (r"\bdoctor\w*|\bclinics?\b|\bcheck-?up\b|\bphysician\b", '["amenity"~"^(clinic|doctors)$"]'),
    (r"\boil change\b|\bmechanic\b|\b(?:car|brake|auto)\b.*\b(?:service|repair|inspection|check)\b|\btires?\b|\btyres?\b", '["shop"~"^(car_repair|tyres)$"]'),
    (r"\byoga\b|\bpilates\b|\bgyms?\b|\bfitness\b", '["leisure"="fitness_centre"]'),
    (r"\bbowling\b", '["leisure"="bowling_alley"]'),
    (r"\bescape rooms?\b", '["leisure"="escape_game"]'),
    (r"\bkaraoke\b", '["amenity"="karaoke_box"]'),
]  # fmt: skip

# Booking services whose page is the booking itself, and the words other links to one use.
_SERVICES = re.compile(
    r"(?i)(?:^|\.)(?:fresha\.com|booksy\.com|vagaro\.com|janeapp\.com|square\.site|squareup\.com|schedulicity\.com|"
    r"acuityscheduling\.com|as\.me|calendly\.com|setmore\.com|mindbodyonline\.com|glossgenius\.com|styleseat\.com|"
    r"treatwell\.[a-z.]+|phorest\.com|mangomint\.com|zenoti\.com|boulevard\.io|joinblvd\.com|getsquire\.com|"
    r"thecut\.co|nexhealth\.com|localmed\.com|zocdoc\.com|simplybook\.[a-z]+|resurva\.com|noona\.app|gettimely\.com)$"
)
_BOOK_WORDS = re.compile(
    r"(?i)^\W*(?:book(?: (?:now|online|here|an? (?:appointment|visit|cut|service)|appointments?|your \w+(?: \w+)?|today))?|"
    r"(?:make|request|schedule|book) (?:an? |your )?(?:appointment|visit|booking)s?(?: online| now)?|schedule (?:now|online)|online booking|"
    r"appointments?|reserve(?: (?:now|online))?)\W*$"
)
_ONLY_ASKS = re.compile(r"(?i)/(?:contact|location|product|about|find)[\w-]*/?(?:[?#].*)?$")  # a page to ask on, not to book on
_NOT_FOR = re.compile(r"(?i)\b(?:glass|collision|auto ?body|upholster\w*|detailing)\b")  # garages that don't do a service
_LINK = re.compile(r"(?is)<a\b([^>]*)>(.*?)</a>")
_HREF = re.compile(r"""(?i)\bhref\s*=\s*["']([^"']+)""")


def tags_for(what: str) -> list[str]:
    """The map's filters for what is being booked; none when it isn't a kind the map knows."""
    return next((f.split("|[") for p, f in _KINDS if re.search(p, what or "", re.I)), [])


def _filters(what: str) -> list[str]:
    return [f if f.startswith("[") else "[" + f for f in tags_for(what)]


def booking_link(page: str, url: str) -> str:
    """Where a place's own page sends people to book, '' when it doesn't. A booking service's
    address first, then a link that says so."""
    said = ""
    for attrs, inner in _LINK.findall(page):
        m = _HREF.search(attrs)
        if not m:
            continue
        to = urljoin(url, html.unescape(m.group(1).strip()))
        if not to.startswith(("https://", "http://")):
            continue
        host = (urlparse(to).hostname or "").removeprefix("www.")
        if _SERVICES.search(host):
            return to
        words = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", inner)).split())
        if not said and _BOOK_WORDS.match(words) and to.split("#")[0].rstrip("/") != url.split("#")[0].rstrip("/"):
            said = to
    return said


async def _elements(filters: list[str], here: dict[str, Any], radius: int) -> list[dict[str, Any]]:
    from pyxi.companion import dining

    around = f"(around:{radius},{here['lat']:.4f},{here['lon']:.4f})"
    q = "[out:json][timeout:12];(" + "".join(f'nwr{f}["name"]{around};' for f in filters) + ");out center tags 200;"
    for server in dining.OVERPASS:
        try:
            async with httpx.AsyncClient(headers=dining.AGENT, timeout=9) as c:
                r = await c.post(server, data={"data": q})
            if r.status_code == 200:
                return r.json().get("elements") or []
        except (httpx.HTTPError, ValueError) as exc:
            log.info("booking map: %s: %s", urlparse(server).netloc, type(exc).__name__)
    return []


def _site(tags: dict[str, Any], *names: str) -> str:
    for k in names:
        u = str(tags.get(k) or "").split(";")[0].strip()
        if re.match(r"https?://\S+$", u):
            return u
        if re.match(r"[\w-]+(\.[\w-]+)+(/\S*)?$", u):
            return f"https://{u}"
    return ""


async def places(what: str, area: str, *, get: Any = None, elements: Any = None, spot: Any = None, most: int = 4) -> list[Option]:
    """Places of this kind around there, nearest first, the ones that take a booking on their own
    site before the rest. Never raises; [] when the map has nothing to say."""
    from pyxi.companion import answers, dining

    filters = _filters(what)
    if not filters or not area or area == "near me":
        return []
    try:
        async with asyncio.timeout(MAP_S):
            here = await (spot or dining.spot)(area, answers.country())
            if here is None:
                return []
            ask = elements or _elements
            rows = await ask(filters, here, NEAR_M)
            if len(rows) < ENOUGH:
                rows = await ask(filters, here, WIDE_M) or rows
    except Exception as exc:
        log.info("booking map: nothing (%s)", type(exc).__name__)
        return []
    found: dict[str, tuple[float, str, str, str, str, str]] = {}
    for r in rows:
        t = r.get("tags") or {}
        name = " ".join(str(t.get("name:en") or t.get("name") or "").split())[:60]
        mid = r.get("center") or r
        site = _site(t, "website", "contact:website", "url")
        direct = _site(t, "website:booking", "booking", "reservation:website")
        if _NOT_FOR.search(name) and not _NOT_FOR.search(what):
            continue
        if not name or mid.get("lat") is None or not (site or direct) or t.get("opening_hours") in ("closed", "off"):
            continue
        if re.search(r"(?i)facebook\.|instagram\.|yelp\.", urlparse(site).netloc) and not direct:
            continue
        away = dining._far(here["lat"], here["lon"], mid["lat"], mid["lon"])
        key = (urlparse(site or direct).hostname or name).lower()
        if key not in found or found[key][0] > away:
            street = " ".join(str(x) for x in (t.get("addr:housenumber"), t.get("addr:street")) if x)[:50]
            phone = str(t.get("phone") or t.get("contact:phone") or "").split(";")[0].strip()[:24]
            found[key] = (away, name, site, direct, street, phone)
    near = sorted(found.values())[:READ]
    get = get or answers._get

    pages: dict[str, str] = {}

    async def link(site: str, direct: str) -> str:
        if direct:
            return direct
        try:
            raw, kind = await asyncio.wait_for(get(site, PAGE_BYTES), PAGES_S)
        except Exception:
            return "?"
        if not raw or "html" not in (kind or "html"):
            return "?"
        pages[site] = raw.decode("utf-8", "replace")
        return await asyncio.to_thread(booking_link, pages[site], site)

    links = await asyncio.gather(*(link(site, direct) for _, _, site, direct, *_ in near))
    ranked = sorted(zip(near, links, strict=True), key=lambda p: (1 if p[1] in ("", "?") or _ONLY_ASKS.search(p[1]) else 0, p[0][0]))
    out = []
    for (away, name, site, _, street, phone), to in ranked:
        online = to not in ("", "?")
        if to == "?" and len(out) >= 2:
            continue  # its site didn't answer: not one to send anyone to while others do
        url = to if online else site
        how = "" if not online else "Takes requests on its site" if _ONLY_ASKS.search(to) else "Books online"
        km = f"{away / 1000:.1f} km" if here.get("exact") else ""
        bits = [street, f"{km} from the middle of {area}" if km else "", how.lower()]
        host = (urlparse(site or url).hostname or "").removeprefix("www.")
        out.append(Option(name, host, url, ", ".join(b for b in bits if b), address=street, away=km, phone=phone, how=how, page=pages.get(site, "")))
    log.info("booking map: %d places, %d with a site, %d book online (%s)", len(rows), len(found), sum(x not in ("", "?") for x in links), datetime.now().strftime("%H:%M"))
    return out[:most]
