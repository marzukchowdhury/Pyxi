"""The places a booking could be made, as cards at the side: each with its picture, where it is,
and its own buttons (Book here, Website, Map). Founder, 24 December, of the list they came as
before: "if the user misses that and wants to go to it, how will they click the link?" The hub
keeps the card (hub.py), so it can be opened again from Chat or by asking for it.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from typing import TYPE_CHECKING, Any
from urllib.parse import quote_plus

if TYPE_CHECKING:
    from pyxi.booking_find import Option
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

PHOTOS_S = 12.0
LOOKED_AT = 5  # pictures of one site tried


def ask_of(what: str, when: str, people: str, name: str, address: str) -> str:
    """What Book here says for them, in words: it stands in the conversation as their request."""
    many = f" for {people} people" if people.isdigit() and people != "1" else ""
    when = re.sub(r",\s*[^\W\d_][^\d,]* time\s*$", "", re.sub(r"\s*\([^)]*\)", "", when), flags=re.I)
    when = " ".join(when.split()).rstrip(" .,")
    return f"Book {what or 'an appointment'} at {', '.join(x for x in (name, address) if x)}{many}{f', {when}' if when else ''}."


def card_of(what: str, when: str, people: str, area: str, options: list[Option]) -> dict[str, Any]:
    items = []
    for n, o in enumerate(options, 1):
        where = o.address or area
        item = {
            "id": f"b{n}", "name": o.name, "site": o.site, "address": o.address, "distance": o.away, "phone": o.phone,
            "ask": ask_of(what, when, people, o.name, o.address), "how": o.how, "book_url": o.url, "site_url": f"https://{o.site}/" if o.site else o.url,
            "maps_url": f"https://www.google.com/maps/search/?api=1&query={quote_plus(' '.join(x for x in (o.name, where) if x))}",
        }  # fmt: skip
        items.append({k: v for k, v in item.items() if v})
    thing = re.sub(r"^(?:an?|the|my|some)\s+", "", what, flags=re.I)
    card = {"id": "booking_" + secrets.token_hex(3), "title": f"Pick a place for your {thing}" if thing else "Pick a place to book", "what": what, "when": when, "people": people, "near": area if area != "near me" else "", "items": items}
    return {k: v for k, v in card.items() if v}


async def show(brain: Brain, args: dict[str, Any], area: str, options: list[Option]) -> None:
    card = card_of(str(args.get("what") or "").strip(), str(args.get("when") or "").strip(), str(args.get("people") or "").strip(), area, options)
    await brain.hub.emit("booking", card=card)
    brain._spawn(_pictures(brain, card, options))


def url_of(brain: Any, where: str) -> str:
    """The booking page of a place one of these cards showed, when that is the place they mean."""
    said = " ".join((where or "").casefold().split())
    if not said:
        return ""
    for card in brain.hub.kept("booking"):
        for item in card.get("items") or []:
            name = " ".join(str(item.get("name") or "").casefold().split())
            if name and (said == name or said.startswith((name + ",", name + " (", name + " at ", name + " on "))):
                return str(item.get("book_url") or item.get("site_url") or "")
    return ""


def pressed(brain: Brain, text: str) -> dict[str, Any] | None:
    """The booking a card's own Book here asked for: the place is chosen, so there is nothing to
    think over. Live, 24 December: it went to the model as a request like any other, which took
    "choose a place first" for a refusal and would not book."""
    for card in brain.hub.kept("booking"):
        for item in card.get("items") or []:
            if item.get("ask") == text:
                url = str(item.get("book_url") or item.get("site_url") or "")
                return {**{k: str(card.get(k) or "") for k in ("what", "when", "people")}, "where": item["name"], "url": url}
    return None


def after_press(where: str, note: str | None) -> str:
    """What is said once it was asked for: under way, or plainly why not."""
    note = note or ""
    if note.startswith("Started"):
        return f"Booking at {where}. I'll check with you before anything is confirmed."
    if "said no" in note:
        return "That's fine. Nothing was booked."
    if "hourly limit" in note:
        return "Okay, no more bookings this hour. Nothing was booked."
    if "booking details" in note:
        return "I need your name and a phone or email first. Add them in Settings, under Booking details, then press Book here again."
    return "I couldn't start that booking. Their website button is on the card."


async def _picture(o: Option) -> str:
    from pyxi.companion import answers, dining

    page, url = o.page, f"https://{o.site}/"
    if not page:
        raw, kind = await asyncio.wait_for(answers._get(url, 600_000), 5)
        page = raw.decode("utf-8", "replace") if raw and "html" in (kind or "html") else ""
    urls = (await asyncio.to_thread(dining.pictures_in, page, url))[:LOOKED_AT]
    for shot in await asyncio.gather(*(dining._shrunk(u) for u in urls)):
        if shot and await asyncio.to_thread(dining._photo_like, shot):
            return shot
    return ""


async def _pictures(brain: Brain, card: dict[str, Any], options: list[Option]) -> None:
    """After the card is up: each place's picture, from its own site or not at all."""

    async def one(o: Option, item: dict[str, Any]) -> None:
        if photo := await asyncio.wait_for(_picture(o), PHOTOS_S):
            item["photo"] = photo

    await asyncio.gather(*(one(o, i) for o, i in zip(options, card["items"], strict=True)), return_exceptions=True)
    if any(i.get("photo") for i in card["items"]):
        await brain.hub.emit("booking", card=card)
