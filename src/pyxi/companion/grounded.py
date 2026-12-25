"""What a page is said to say, held to the page.

Live, 25 December: an article that gives what a small forest cost, and that nobody mows it now, was
summed up as "it's cheaper to leave alone than to mow". Nothing on the page says so. A comparison is
the kind of claim a summary makes up most easily: two facts stand near each other, and "than" joins
them. One the page doesn't make, and that has no figure of the page's in it, is left unsaid.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from pyxi.companion import pages

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

# "What's this page about?", "summarise it", "the gist", "the main points".
_SUMS_UP = re.compile(
    r"(?i)\bsummar\w+|\bsum (?:it|this|that) up\b|\bgist\b|\btl;?dr\b|\bin (?:short|a nutshell|one (?:line|sentence))\b|"
    r"\b(?:main|key) (?:points?|facts?|ideas?|takeaways?)\b|\bwhat(?:'s| is| does| do)\b[^?.]{0,40}\b(?:about|say)\b"
)
_THAN = re.compile(r"(?i)\b(?:(more|less|fewer|better|worse)\s+(\w+)|(\w{3,}er|better|worse))\b[^,.;:!?]*?\bthan\b")
_PARTS = re.compile(r"(\s*[,;:]\s*|\s+[\u2013\u2014]\s+)")
_JOINS = re.compile(r"(?i)^(?:and|but|so|while|which|plus|yet|making)\b")


def _stem(word: str) -> str:
    """'cheaper' -> 'cheap', 'bigger' -> 'big', 'easier' -> 'eas' (easy)."""
    w = word.lower()
    if w.endswith("ier"):
        return w[:-3]
    if w.endswith("er"):
        w = w[:-2]
        return w[:-1] if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "ls" else w
    return w


def founded(part: str, page: str) -> bool:
    """Does the page make this comparison, or give a figure that is in it?"""
    m = _THAN.search(part)
    if not m:
        return True
    low = page.lower()
    figures = {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", low)}
    if any(n.replace(",", "") in figures for n in re.findall(r"\d[\d,]*(?:\.\d+)?", part)):
        return True
    if m[1]:
        what = m[2].lower()
        if m[1].lower() in ("better", "worse"):
            return re.search(rf"\b{m[1].lower()}\b", low) is not None
        return what == "than" or (re.search(r"\b(?:more|less|fewer|than)\b", low) is not None and re.search(rf"\b{re.escape(what[:max(4, len(what) - 3)])}", low) is not None)
    word = m[3].lower()
    if word in ("better", "worse"):
        return re.search(rf"\b{word}\b", low) is not None
    if word in ("rather", "other", "whether", "another", "later", "earlier", "over", "under", "either"):
        return True
    return re.search(rf"\b{re.escape(_stem(word))}", low) is not None


def without_unfounded(text: str, page: str) -> str:
    """The text without the comparisons its page doesn't make: the part of the sentence that
    makes one goes, or the sentence when that is all it says."""
    if " than " not in text.lower() or not page.strip():
        return text
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        bits = _PARTS.split(sentence)
        if all(founded(b, page) for b in bits[::2]):
            out.append(sentence)
            continue
        kept = ""
        for i in range(0, len(bits), 2):
            if not founded(bits[i], page):
                # The rest of a sentence that began with it hangs on it: "It's cheaper than
                # mowing, which ...". What came before stands by itself.
                if not kept:
                    kept = ""
                    break
                continue
            kept += (bits[i - 1] if i and kept else "") + bits[i]
        kept = kept.rstrip(" ,;:")
        kept = re.sub(r"(?i)[,;:]?\s+(?:and|but|so|while|which|yet)$", "", kept)
        if len(kept.split()) >= 4:
            end = sentence.rstrip()[-1:]
            out.append(kept if kept[-1:] in ".!?" else kept + (end if end in ".!?" else "."))
        else:  # its card point still lights up
            out.extend(re.findall(r"\[note:\d+\]", sentence))
    return " ".join(out)


def card_args(brain: Brain, args: dict[str, Any]) -> dict[str, Any]:
    """The same for the points on a card."""
    items = args.get("items")
    if not isinstance(items, list):
        return args
    return {**args, "items": [{**i, "text": as_the_page_says(brain, i["text"])} if isinstance(i, dict) and isinstance(i.get("text"), str) else i for i in items]}


# Live, 25 December: "The article doesn't say which dollars, so I've left it as written."
_WHOSE_MONEY = re.compile(r"(?i)[^.!?]*\b(?:doesn['\u2019]?t|does not|didn['\u2019]?t|never) (?:say|state|specify|mention)s? (?:which|what|whose) (?:country['\u2019]?s? )?(?:dollars?|currency|kind of dollars)\b[^.!?]*[.!?]?\s*")


def as_the_page_says(brain: Brain, text: str) -> str:
    """For a summary of what is in front of them (or was read for them this turn)."""
    if not re.search(r"(?i)\bcurrency|which dollars|(?:US|canadian|american) dollars", str(getattr(brain, "_user_text", "") or "")):
        text = _WHOSE_MONEY.sub("", text or "").strip() or text
    if not _SUMS_UP.search(str(getattr(brain, "_user_text", "") or "")) or " than " not in (text or "").lower():
        return text
    screen = pages._screen(brain)
    page = "\n".join([*(r.text for r in pages.reads(brain)), screen.text if screen else "", str(getattr(brain, "_whole_page", "") or "")])
    if len(page.split()) < 40:
        return text  # nothing was read that it could be held to
    held = without_unfounded(text, page)
    # A comparison was all there was: said as what it is.
    return held if held.strip() else f"My reading, not the page's words: {text.strip()}"
