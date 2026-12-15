"""Did the final click go through? Read off the page itself, not the model's account of it.

Live, 6 December: Scout sent a dental appointment request on the clinic's form, the click the
user approved. The page answered "Thanks for contacting us! We will get in touch with you
shortly." Scout's own reading of the page even called it "a confirmation message, not an
error", yet it went on as if the send had failed, reloaded the page (the thank-you went with
it), and reported "nothing is booked yet; both times the page showed an error". The request
had gone in. Told it hadn't, they could send it again, or count on an appointment request
that does not exist in their head but does at the clinic.

After a click the user approved, the screens that follow are read here (Windows' own text
recognition), with what Scout's tools reported. A thank-you or a confirmation there means it
went in, whatever the model concluded.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

CONFIRMED = re.compile(
    r"(thank(?:s| you)\b[^.!\n]{0,60}\b(?:contact|request|submi|booking|appointment|message|reaching|order|applying|application)"
    r"|we(?:'ll| will| shall)\s+(?:be in touch|get in touch|get back to you|contact you|call you|email you|confirm)"
    r"|(?:request|booking|appointment|reservation|submission|message|application|order)\s+(?:has been\s+|was\s+|is\s+)?"
    r"(?:received|sent|submitted|confirmed|booked)"
    r"|successfully\s+(?:submitted|sent|booked|reserved|scheduled)"
    r"|confirmation\s+(?:number|code|#)\s*:?\s*[A-Z0-9-]{4,})",
    re.I,
)
# A page that still holds the form's own complaint did not take the send.
STILL_WRONG = re.compile(r"there was a problem with your submission|please correct the errors|this field is required", re.I)


def sentence(text: str) -> str:
    """The words that confirm it, as a short quote, or ""."""
    if STILL_WRONG.search(text or ""):
        return ""
    m = CONFIRMED.search(text or "")
    if not m:
        return ""
    start = max(text.rfind("\n", 0, m.start()), text.rfind(". ", 0, m.start()) + 1, 0)
    end = min(x for x in (text.find("\n", m.end()), len(text)) if x >= 0)
    return " ".join(text[start:end].split())[:160]


def _read(path: Path) -> str:
    from PIL import Image

    from pyxi.screen import ocr

    if not ocr.available() or not path.is_file():
        return ""
    with Image.open(path) as img:
        return "\n".join(line.text for line in ocr.read_lines(img.convert("RGB")))


async def went_in(screens: list[Path], reports: list[str]) -> str:
    """The page's own words that the send went through, or "". Screens first: they are the
    page itself; a tool's report is the model's account of it.

    Several screens, not just the first: on the dental run the first screen after the click
    still showed the form's old "This field is required" while the page caught up; the
    thank-you was on the next one."""
    for path in screens[:3]:
        try:
            text = await asyncio.to_thread(_read, path)
        except Exception as exc:
            log.info("sent check: couldn't read %s: %s", path.name, type(exc).__name__)
            continue
        if said := sentence(text):
            return said
    for report in reports:
        quoted = re.findall(r"['\"‘“]([^'\"’”]{12,200})['\"’”]", report)
        for q in quoted:
            if said := sentence(q):
                return said
    return ""
