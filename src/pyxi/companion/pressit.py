"""Asked to go to something that is right there on screen: it is pressed, not pointed at.

Live, 27 December: "Can you go to my Facebook profile?" got a pointer on the name in the sidebar
and "Clicking it for you", twice, and nothing was clicked. There was no way to press one thing the
model had found: `point` only draws, and `use_computer` is a whole job with a card of its own. And a
pointer counted as the job done, so the check on what Pyxi says it will do let the line pass.

So a `point` that stands for a press is one, by the rules one-step commands have (fastpath.py):
their own words ask for it, it is one thing on the screen, and nothing that sends, pays, deletes,
posts or closes goes without its card.

And it goes all the way. Live, the same evening: "open Settings of my account" pressed the account
menu, said "Settings should be in there" and stopped. A press that only opened the way there says
so, and the next one follows after a fresh look. The same turn, a new window had opened over the
page between the look and the press, and the click landed on whatever was there: so the window, and
the spot, must still be what was looked at.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Any

from pyxi.companion.fastpath import _NOT_FAST
from pyxi.companion.noted import Worked
from pyxi.companion.operator import RISKY
from pyxi.companion.tabwork import RISKY_LINK, RISKY_SOCIAL, RISKY_WEB
from pyxi.screen.press import PRESSABLE

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain
    from pyxi.screen import ScreenContext

log = logging.getLogger(__name__)

# "Go to my profile", "can you open Dana's email", "take me to Settings", "click on Reels".
_GO = re.compile(
    r"(?i)^\W*(?:(?:hey|hi|yo|okay|ok|so|um+|uh+|now|then|and|pyxi)\W+)*"
    r"(?:(?:can|could|would|will)\s+you\s+|please\s+|just\s+|now\s+|go\s+ahead\s+and\s+|i\s+(?:want|need)\s+(?:you\s+)?to\s+|let'?s\s+)*"
    r"(?:(?:go|get|head|jump|navigate|switch|move)\s+(?:back\s+|over\s+|in)?to|(?:take|bring|get)\s+me\s+(?:back\s+|over\s+)?to|visit|enter|"
    r"(?:open|click|press|tap|hit|push|select|launch)(?:\s+(?:up|on|onto))?|(?:pull|bring)\s+up)\s+(?P<what>\S.{0,90})$"
)
# Asked where it is, or to be taught: showing it is the answer.
_SHOWN = re.compile(
    r"(?i)\b(?:how|where(?:'s)?|which|show me|guide me|walk me|teach me|point (?:at|to|it)|don'?t (?:click|press|open|tap|touch))\b"
)
_MORE = re.compile(r"(?i)\b(?:and|then|after that|so (?:that )?(?:i|you|we)|to (?:see|find|check|change|get|read|send|write))\b|,\s*(?!please|thanks?|pyxi|bro|man|now)\w+")
# "Clicking it for you.", "I'll open it." (Not "Clicking it opens the menu.")
_SAYS = re.compile(
    r"(?i)(?:^|[,.;:!]\s*|\b(?:so|and|now|i'?m|i am|just)\s+)(?:clicking|pressing|tapping|opening|selecting)\b"
    r"(?!\s+(?:on\s+)?(?:it|that|this|the\s+\w+|\w+)\s+(?:\w+s|will|would|can|may)\b(?!\s+(?:for you|now)))"
    r"|\b(?:i'?ll|i will|let me|i'?m going to)\s+(?:just\s+|now\s+|go ahead and\s+)?(?:click|press|tap|open|select)\b"
)
_NOT_SAID = re.compile(r"(?i)\?\s*$|\b(?:if you|want me to|shall i|should i|would you like|you can|when you|once you|can'?t|cannot|won'?t|unable)\b")


# "Settings of my account", "my profile, please", "the inbox for me": the place is what comes first.
_ABOUT = re.compile(r"(?i)\s*(?:[,.;:!?]|\b(?:of|on|in|for|from|at|with|under|please|thanks?|now|again)\b).*$")
_KIND = re.compile(r"(?i)\W+(?:page|tab|button|link|section|screen|icon|site|website|app)s?$")
_WAY = re.compile(r"(?i)\b(?:menu|more|options|see all|show all|navigation|hamburger)\b")
_LOOKED = "this is the screen now"  # what look_again answers when it did look
MOST = 4  # presses in one request; more than that is a job for use_tab or use_computer


def _plain(words: str) -> str:
    """On one line, and a word said twice in a row ("can can you") said once."""
    return re.sub(r"(?i)\b(\w+)(?: \1\b)+", r"\1", " ".join((words or "").split()))


def _place(words: str) -> str:
    """The word for where they asked to be: "settings", "profile", "home". '' when it can't be told."""
    m = _GO.match(_plain(words))
    what = _KIND.sub("", _ABOUT.sub("", m["what"])) if m else ""
    found = re.findall(r"\w+", what.lower())
    return found[-1] if found else ""


def _arrived(words: str, *names: Any) -> bool:
    """Is what was pressed the place itself, not a menu on the way to it?"""
    place = _place(words)
    if not place:
        return True
    pressed = " ".join(str(n) for n in names if n).lower()
    if _WAY.search(pressed) and not _WAY.search(words):
        return False
    return place.rstrip("s") in pressed


def asks(words: str) -> bool:
    """Do their own words ask to get to one thing (go to it, open it, click it)?"""
    said = _plain(words)
    return bool(said) and not _SHOWN.search(said) and _GO.match(said) is not None


def says(lines: list[str]) -> str:
    """The sentence in which Pyxi says it is pressing something, or ''."""
    from pyxi.companion.brain import split_sentences

    return next((s for text in lines for s in split_sentences(text or "") if _SAYS.search(s) and not _NOT_SAID.search(s)), "")


def meant(brain: Brain, args: dict[str, Any], marks: set[str], lookups: Any) -> bool:
    """Is this `point` a press? Only in a turn of their own, and never when they want to be shown."""
    words = str(getattr(brain, "_user_text", "") or "")
    if getattr(brain, "_synthetic", False) or brain._guide is not None or brain.guide_mode.on or _SHOWN.search(words):
        return False
    calls = brain._calls
    presses = [i for i, c in enumerate(calls) if c.get("tool") == "click"]
    if presses:
        # One press a turn, unless the last only opened the way there and was looked at since.
        since = calls[presses[-1] + 1 :]
        looked = any(c.get("tool") == "look_again" and _LOOKED in str(c.get("note") or _LOOKED) for c in since)
        if not calls[presses[-1]].get("on_the_way") or not looked or len(presses) >= MOST:
            return False
        calls = since
    done = [c for c in calls if not c.get("outcome") and c.get("tool") != "say" and c.get("tool") not in lookups]
    if sum(c.get("tool") == "point" for c in done) > 1:
        return False  # several things pointed out are an explanation
    if asks(words) and all(c.get("tool") in marks for c in done):
        return True  # (not when the turn has opened something already: then it is marked there)
    from pyxi.companion.brain import _ASKED_TO_DO

    if not _ASKED_TO_DO.search(words):
        return False  # "what is this?": a page can't talk Pyxi into a press
    return bool(args.get("press")) or bool(says([*brain._said, getattr(brain, "_round_say", "") or ""]))


def opens(brain: Brain, args: dict[str, Any], ctx: ScreenContext | None) -> bool:
    """"Open my profile", and the link is there: pressing it opens it, no app is meant. (An icon on
    the desktop isn't opened by one press, and a file or an app is: those are opened by name.)"""
    if not args.get("press") or ctx is None or ctx.window.process.lower() == "explorer.exe":
        return False
    return asks(str(getattr(brain, "_user_text", "") or ""))


def not_again(brain: Brain) -> str | None:
    """`press` was asked for a second time with nothing to say it may be: they hear no claim of it."""
    last = next((c for c in reversed(brain._calls) if c.get("tool") == "click"), None)
    if last is None:
        return None
    name = (last.get("arguments") or {}).get("name", "it")
    return (
        f"point: shown, NOT pressed: {name!r} was pressed a moment ago in this turn, and a page takes a moment. "
        "look_again before you press anything more. Never say you pressed it twice."
    )


def _same_spot(a: Any, b: Any) -> bool:
    """Is it the same thing there? Loosely: a hover tint or a badge is; another page isn't."""
    import numpy as np

    size = (24, 24)
    x, y = (np.asarray(i.convert("L").resize(size), dtype=np.int16) for i in (a, b))
    return float(np.abs(x - y).mean()) < 30


def _on(ctx: ScreenContext, args: dict[str, Any], rect: tuple[int, int, int, int]) -> Any:
    """The control that is meant: the one of that id, or the smallest pressable one round the words."""
    from pyxi.screen import UIElement

    given = ctx.element(int(args["element_id"])) if str(args.get("element_id") or "").isdigit() and not args.get("quote") else None
    if given is not None and given.role in PRESSABLE:
        return given
    x, y = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
    held = [
        e for e in ctx.elements
        if e.role in PRESSABLE and e.rect[0] <= x <= e.rect[0] + e.rect[2] and e.rect[1] <= y <= e.rect[1] + e.rect[3]
    ]  # fmt: skip
    if held:
        return min(held, key=lambda e: e.rect[2] * e.rect[3])
    return given or UIElement(0, str(args.get("quote") or args.get("label") or ""), "ScreenText", rect)


def _with_card(e: Any, args: dict[str, Any]) -> bool:
    """Can pressing this do something that can't be taken back? Those keep their card."""
    names = " | ".join(str(x) for x in (e.name, args.get("quote"), args.get("label")) if x)
    if e.role == "Hyperlink":  # a page to look at: only a few links do something
        return bool(RISKY_LINK.search(names) or re.search(r"(?i)\b(?:send|post|publish|submit|confirm|transfer)\b", names))
    return any(rule.search(names) for rule in (RISKY, RISKY_WEB, RISKY_SOCIAL, _NOT_FAST))


async def _changed_since(brain: Brain, ctx: ScreenContext, e: Any, rect: tuple[int, int, int, int], seen: tuple[int, int, int, int] | None) -> bool:
    """Is another window in front, or something else at that spot, than when Pyxi looked?"""
    looked, now = ctx.window.hwnd, brain._view_window()
    if looked and now and now != looked and not e.hwnd:
        return True
    if seen is not None and seen != rect:
        return False  # its words were found again, where they are now
    was, there = ctx.crop(rect) if ctx.screenshot is not None else None, await brain._view_of(rect)
    return was is not None and there is not None and not _same_spot(was, there)


async def press(
    brain: Brain, ctx: ScreenContext, args: dict[str, Any], rect: tuple[int, int, int, int], seen: tuple[int, int, int, int] | None = None
) -> str | None:
    """Press what was pointed at. None: pressed, and that was all they asked. Else a note.
    ``seen``: where it was in the look, when it has moved since."""
    e = _on(ctx, args, rect)
    name = " ".join(str(e.name or args.get("quote") or args.get("label") or "it").split())[:60]
    by_hand = "Do it now with use_computer (its card asks them first), or say plainly that it isn't done. Never say you clicked it."
    if e.is_password or _with_card(e, args):
        return f"point: shown, NOT pressed: {name!r} can send, delete, pay, post or close something. {by_hand}"
    if await _changed_since(brain, ctx, e, rect, seen):
        await brain.hub.emit("clear")
        return (
            f"point: NOT pressed: the screen changed after you looked, and {name!r} isn't there any more. "
            "look_again, then do what they asked from what is there now. Never say you clicked it."
        )
    hwnd = e.hwnd or ctx.window.hwnd or brain._view_window()
    if not hwnd:
        return f"point: shown, NOT pressed: pointing presses nothing, and they asked you to do it. {by_hand}"
    was = await brain._view_of(ctx.view_rect())
    if not await brain._press_numbered(hwnd, e, "click"):
        return f"point: shown, NOT pressed: {name!r} couldn't be pressed. {by_hand}"
    words = " ".join(str(brain._user_text or "").split())
    there = _arrived(words, name, args.get("label"), args.get("quote"))
    call = {"round": brain._calls[-1]["round"] if brain._calls else 1, "tool": "click", "arguments": {"name": name}}
    brain._calls.append(call if there else {**call, "on_the_way": True})
    brain._moved("click")
    if e.role in ("Hyperlink", "ListItem", "MenuItem", "TabItem") and not await _changed(brain, ctx, was):
        # Some pages take a press from the accessibility layer and do nothing with it. A
        # link, a row or a tab can be clicked again with no harm; a switch can't.
        from pyxi.screen import UIElement

        log.info("press: %s took the press and nothing changed; clicking it", e.role)
        await brain._press_numbered(hwnd, UIElement(0, name, "ScreenText", rect, hwnd=e.hwnd), "click")
    if not there:
        return Worked(
            f"point: pressed {name!r} for them. They asked for {_place(words)!r}, and this may only have opened the way there "
            "(a menu, a list). look_again with seconds 1: if it isn't open yet, point at the next thing with press true, and so on "
            "until it is. Don't stop at saying where it should be. If they are there already, say nothing more."
        )
    if _MORE.search(words):
        return Worked(
            f"point: pressed {name!r} for them, a moment ago: that part is done. If they asked for more than getting there, "
            "look (look_again) and go on with the rest now; if that was all, say nothing more."
        )
    return None


async def _changed(brain: Brain, ctx: ScreenContext, was: Any) -> bool:
    """Does the window look any different, within a second and a half of the press?"""
    from pyxi.companion.brain import _same_view

    if was is None:
        return True  # nothing to compare with: never pressed twice on a guess
    for _ in range(5):
        await asyncio.sleep(0.3)
        now = await brain._view_of(ctx.view_rect())
        if now is None or not _same_view(was, now):
            return True
    return False
