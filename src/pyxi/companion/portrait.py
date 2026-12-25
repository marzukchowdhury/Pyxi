"""The photo a sketch is drawn from: theirs (chat box, screen or a file), or for somebody
well known a freely licensed one from Wikipedia. The sketching needs no model: the photo itself
is worked on here, on their PC."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx

from pyxi.companion import photomodel, wikifacts
from pyxi.scenes import photo

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)
_MOST = 20 * 1024 * 1024
_OF_IT = re.compile(r"\b(this|that|photo|picture|image|selfie|portrait|sketch|me|us)\b", re.I)
_ASK = "Ask them for a photo in one short line: dropped into the chat box, or open on the screen."


async def of_person(name: str) -> tuple[photo.Picture, str] | str:
    """A free photo of somebody well known and who to credit, or a note saying why not."""
    none = f"draw_picture: nothing was drawn. There's no free photo of {name} to draw from. {_ASK}"
    try:
        async with httpx.AsyncClient(timeout=12, headers=wikifacts.HEADERS, follow_redirects=True) as client:
            found = await wikifacts._get(
                client, action="query", titles=name, redirects="1", prop="pageimages|pageprops|description",
                piprop="thumbnail|name", pithumbsize="1200", pilicense="free", ppprop="disambiguation",
            )
            page = (found.get("query", {}).get("pages") or [{}])[0]
            if "disambiguation" in (page.get("pageprops") or {}):
                return f"draw_picture: nothing was drawn. {name} is the name of several people: ask which one they mean."
            src, file = str((page.get("thumbnail") or {}).get("source") or ""), str(page.get("pageimage") or "")
            host = urlsplit(src).hostname or ""
            if not file or not (host == "wikimedia.org" or host.endswith(".wikimedia.org")):
                return none
            about, got = await asyncio.gather(
                wikifacts._get(client, action="query", titles=f"File:{file}", prop="imageinfo", iiprop="extmetadata"),
                client.get(src),
            )
            got.raise_for_status()
            if len(got.content) > _MOST:
                return none
        info = (((about.get("query", {}).get("pages") or [{}])[0].get("imageinfo") or [{}])[0]).get("extmetadata") or {}
        by, licence = (
            " ".join(re.sub(r"<[^>]+>", " ", str((info.get(k) or {}).get("value") or "")).split())[:80] for k in ("Artist", "LicenseShortName")
        )
        credit = "Drawn from a photo on Wikimedia Commons" + (f" by {by}" if by else "") + (f" ({licence})" if licence else "") + "."
        return await asyncio.to_thread(photo.load_picture, got.content), credit
    except photo.PictureError:
        return none
    except (httpx.HTTPError, ValueError) as exc:
        log.info("portrait: no photo of %r (%s)", name, type(exc).__name__)
        return f"draw_picture: nothing was drawn. The photo of {name} couldn't be fetched just now. {_ASK}"


async def source(brain: Brain, args: dict[str, Any]) -> tuple[photo.Picture, str] | str | None:
    """What to draw from and the credit it needs; a note for the model when there is a problem;
    None when this drawing isn't from a photo at all."""
    kind = str(args.get("photo") or "").strip().lower()
    file, person = str(args.get("file") or "").strip(), " ".join(str(args.get("person") or "").split())[:80]
    asked = photomodel.state(brain)
    attached = getattr(brain, "_attached", None)
    try:
        if attached is not None and not file and (kind == "attached" or (kind != "screen" and _OF_IT.search(str(args.get("what") or "")))):
            picture = attached  # it came with these very words
        elif file or kind == "file":
            got = await photomodel.from_file(brain, {"path" if re.search(r"[\\/]", file) else "name": file})
            if isinstance(got, str):
                return got.replace("model_from_photo:", "draw_picture: nothing was drawn.", 1)
            picture = got
        elif kind == "screen":
            picture = await asyncio.to_thread(photomodel.from_screen, brain._ctx, {})
        elif kind == "attached":
            again = asked.recent()
            if again is None:
                return f"draw_picture: nothing was drawn. There's no picture in the chat box. {_ASK}"
            picture = again
        elif person:
            return await of_person(person)
        else:
            return None
    except photo.PictureError as exc:
        return f"draw_picture: nothing was drawn. Tell them this, in your own short words: {exc.say}"
    asked.keep(picture)
    return picture, ""
