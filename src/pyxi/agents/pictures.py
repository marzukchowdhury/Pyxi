"""Pictures for documents and decks, found on Wikimedia Commons.

Ledger never makes up a picture's web address: a guessed one is usually wrong, and an address
the model writes is also a way words planted in a document could send its contents out. An
edit asks for a picture by what it shows ({"op": "add_image", "find": "Lionel Messi"}), this
finds a real one, and only an address found here is let through (ledger.fetched_from).

Commons is used because its pictures are free to reuse (Creative Commons or public domain),
it needs no key, and its addresses can be opened by anyone, which Google needs to place them.
Each picture carries its credit, which goes with it into the deck or document.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

API = "https://commons.wikimedia.org/w/api.php"
# Wikimedia asks automated clients to say what they are; nothing about the user goes in it.
# Without a way to reach the app's makers it is refused (403).
HEADERS = {"User-Agent": "PyxiDesktop/0.1 (https://www.heypyxi.com) httpx"}
_KINDS = {"image/jpeg": ".jpg", "image/png": ".png"}
_SKIP = re.compile(r"\b(logo|icon|map|flag|coat of arms|signature|diagram|chart|graph|plot|scheme|schematic|infographic|screenshot|svg)\b", re.I)


class PictureError(Exception):
    pass


class Busy(Exception):
    """The photo search is there but has no time just now."""


@dataclass
class Picture:
    url: str  # a 1600 px wide copy anyone can open
    title: str
    credit: str  # "Photo: <who>, <licence>, Wikimedia Commons"
    width: int
    height: int
    mime: str
    about: str = ""  # what its page says it shows

    @property
    def host(self) -> str:
        return re.sub(r"^https?://", "", self.url).split("/")[0].lower()


def _plain(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value or ""))).strip()


def _query(what: str) -> str:
    """What to search for: short, one line, no addresses. A search goes out to Commons, so it
    is held to a few words of what the picture shows, never a document's text."""
    text = re.sub(r"https?://\S+", " ", str(what or ""))
    text = re.sub(r"[^\w\s'&-]", " ", text)
    return " ".join(text.split()[:8])[:80]


def _pick(pages: list[dict[str, Any]], wide: bool | None) -> list[Picture]:
    out: list[Picture] = []
    for page in sorted(pages, key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        mime = str(info.get("mime") or "")
        width, height = int(info.get("width") or 0), int(info.get("height") or 0)
        title = str(page.get("title") or "").removeprefix("File:")
        url = str(info.get("thumburl") or info.get("url") or "")
        if mime not in _KINDS or min(width, height) < 400 or not url.startswith("https://"):
            continue
        if _SKIP.search(title):
            continue
        meta = info.get("extmetadata") or {}
        who = _plain(str((meta.get("Artist") or {}).get("value") or ""))[:60] or "unknown"
        licence = _plain(str((meta.get("LicenseShortName") or {}).get("value") or "")) or "free licence"
        out.append(Picture(url, title, f"Photo: {who}, {licence}, Wikimedia Commons", width, height, mime, _plain(str((meta.get("ImageDescription") or {}).get("value") or ""))[:160]))
    if wide is not None:  # the shape the slide wants first, the rest after
        out.sort(key=lambda p: (p.width >= p.height) != wide)
    return out


async def find(what: str, *, n: int = 1, wide: bool | None = None) -> list[Picture]:
    """Up to n photos of what, best first. [] when Commons has none or can't be reached."""
    q = _query(what)
    if not q:
        return []
    # Commons matches every word: "stadium at night during a rivalry match" finds nothing,
    # "stadium night" plenty. Shorter forms are tried until one finds something.
    words = [w for w in q.split() if w.lower() not in _SMALL]
    tries = list(dict.fromkeys([q, " ".join(words[:3]), " ".join(words[:2])]))
    for attempt in tries:
        if attempt and (found := await _search(attempt, wide)):
            return found[: max(1, n)]
    return []


_SMALL = {"a", "an", "the", "of", "at", "in", "on", "during", "with", "and", "for", "to", "from", "by", "their", "his", "her"}


async def _search(q: str, wide: bool | None) -> list[Picture]:
    import httpx

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"{q} filetype:bitmap",
        "gsrlimit": "12",
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": "1600",
        "iiextmetadatafilter": "LicenseShortName|Artist|ImageDescription",
    }
    for wait in (0.8, 1.5, 2.5, 3.5, 0):  # several searches at once are now and then turned away
        try:
            async with httpx.AsyncClient(timeout=15, headers=HEADERS) as client:
                r = await client.get(API, params=params)
                r.raise_for_status()
                said = r.json()
                if "busy" in str((said.get("error") or {}).get("code") or ""):
                    # Said in an answer that looks fine (200): it was read as "no such photo", and
                    # a deck about volcanoes came without one.
                    raise Busy(q)
                pages = list(((said.get("query") or {}).get("pages") or {}).values())
            return _pick(pages, wide)
        except Exception as exc:  # no network, Commons down: the edit says so, nothing breaks
            busy = isinstance(exc, Busy) or (isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (429, 503))
            log.info("pictures: the search for %r failed: %s%s", q, type(exc).__name__, ", trying again" if busy and wait else "")
            if not busy or not wait:
                return []
            await asyncio.sleep(wait)
    return []


async def fetch(pic: Picture) -> bytes:
    """The picture itself."""
    import httpx

    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        r = await client.get(pic.url)
        r.raise_for_status()
    if len(r.content) > 20_000_000:
        raise PictureError("That picture is too big to place.")
    if not r.content.startswith((b"\xff\xd8", b"\x89PNG")):
        raise PictureError("That wasn't a picture.")
    return r.content


async def download(pic: Picture, folder: Path | None = None) -> Path:
    """The picture saved as a file, for a document on this PC."""
    raw = await fetch(pic)
    folder = folder or Path(tempfile.mkdtemp(prefix="pyxi-pictures-"))
    name = re.sub(r"[^\w.-]+", "_", Path(pic.title).stem)[:60] or "picture"
    path = folder / f"{name}{_KINDS.get(pic.mime, '.jpg')}"
    path.write_bytes(raw)
    return path


_ASKS = {"add_image": "url", "background": "image"}


def wants(edit: dict[str, Any]) -> str:
    """What an edit asks a picture of, when it asks by subject rather than by address."""
    key = _ASKS.get(str(edit.get("op") or ""))
    if not key or edit.get(key) or edit.get("path"):
        return ""
    return str(edit.get("find") or "").strip()


async def fill(edit: dict[str, Any], *, local: bool) -> tuple[dict[str, Any], Picture | None]:
    """The edit with a real picture in place of its "find": a web address for Google, a file
    for a document on this PC. Raises PictureError when none is found."""
    what = wants(edit)
    if not what:
        return edit, None
    w, h = edit.get("w"), edit.get("h")
    wide = None if not (w and h) else float(w) >= float(h)
    if edit.get("op") == "background":
        wide = True
    found = await find(what, n=3, wide=wide)
    if not found:
        raise PictureError(f"I couldn't find a free-to-use picture of {_query(what)}.")
    pic = found[0]
    out = {k: v for k, v in edit.items() if k != "find"}
    if local:
        out["path"] = str(await download(pic))
    else:
        out[_ASKS[str(edit["op"])]] = pic.url
    return out, pic
