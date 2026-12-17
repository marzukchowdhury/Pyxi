"""One-step commands done at once, with no model: "click Export", "turn off the metronome",
"switch to Notepad", "where is the Undo button".

Skydive (OpenAI, December 2026) clicks about a second after the last word. Pyxi sent every
one of these to the model with a screenshot, and the first move came 2 to 8 seconds later.
But the words already name the control, and the window in front knows its controls by name
(screen/control.py): when exactly one of them fits, it is pressed straight away.

What is matched is general, never a rule for one app: the verb ("click", "turn off",
"switch to", "where is") and a name looked up in the accessibility tree of the window being
read. Anything else goes to the model as before:

* more than one control fits as well as the best, or the best only has the words somewhere
  inside its name;
* the words point at something only the screen shows ("that one", "the second", "it");
* the request has more to it ("click Export and then...");
* the words or the control's name can send, delete, pay, post or close anything: those keep
  their confirm cards, and speed is only for what can be undone;
* the control is greyed out, out of view, a password field, or not there.

Nothing here decides on its own to act in a private app or in one of Pyxi's windows: the
controls layer refuses those, and then the model takes it.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pyxi.companion.instant import _LEAD
from pyxi.companion.operator import RISKY
from pyxi.companion.tabwork import RISKY_WEB
from pyxi.screen import press as presses
from pyxi.screen.control import Aim, Controls, Done, closeness, norm

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Ask:
    verb: str  # "click", "on", "off", "switch", "where"
    what: str  # the control's (or window's) name as they said it


# How long finding the control may take before the model is asked after all. A search of a
# big window (a browser page) can take a second; waiting longer than that is slower than the
# model route it was meant to beat.
FIND_S = 1.0

_KIND = (
    r"(?:\s+(?:button|tab|link|icon|switch|toggle|option|checkbox|check box|box|setting|item|"
    r"menu item|entry|row|page|section))?"
)
_END = (
    r"(?:\s+(?:for me|please|now|here|real quick|quickly|right now|"
    r"(?:on|in) (?:this|the) (?:page|screen|window|app)|on screen))*[\s.!?]*$"
)
_WHAT = r"(?:the\s+|my\s+)?(?P<what>[^,;:]{1,48}?)"
_CLICK = re.compile(_LEAD + r"(?:click|press|hit|tap|push)(?:\s+on)?\s+" + _WHAT + _KIND + _END, re.I)
_TURN = re.compile(
    _LEAD + r"(?:turn|switch|toggle|flip)\s+(?P<state>on|off)\s+" + _WHAT + _KIND + _END, re.I
)
_TURN_AFTER = re.compile(
    _LEAD + r"(?:turn|switch|toggle|flip)\s+" + _WHAT + _KIND + r"\s+(?P<state>on|off)" + _END, re.I
)
_ABLE = re.compile(_LEAD + r"(?P<verb>enable|disable|untick|uncheck|tick)\s+" + _WHAT + _KIND + _END, re.I)
_SWITCH = re.compile(
    _LEAD + r"(?:(?:switch|flip|jump|change)\s+(?:over\s+|back\s+)?|go\s+back\s+)to\s+" + _WHAT
    + r"(?:\s+(?:window|app|program))?" + _KIND + _END,
    re.I,
)  # fmt: skip
_WHERE = re.compile(
    _LEAD + r"(?:where(?:'s|\s+is|\s+are)|show me where(?:'s|\s+is)?)\s+" + _WHAT + _KIND
    + r"(?:\s+(?:is|are))?" + _END,
    re.I,
)  # fmt: skip

# Words that need the screen (or the conversation) to say which control is meant, and words
# that mean there is more to the request than one step.
_VAGUE = re.compile(
    r"(?i)\b(?:it|that|this|these|those|them|one|ones|first|second|third|fourth|last|next|"
    r"previous|other|another|here|there|all|everything|something|anything|same|"
    r"and|then|but|after|before|until|while|if)\b"
)
# Not undoable, or not a control at all: these keep the model (and its confirm cards).
_NOT_FAST = re.compile(
    r"(?i)\b(?:close|quit|exit|discard|don'?t save|reset|clear|shut ?down|restart|reboot|"
    r"hang up|end call|leave|wipe|format|overwrite|replace)\b"
)
# Asked for, these are the PC itself or the room, not a control in the window (a Settings
# row may still have the word in it: "Display. Monitors, brightness, night light").
_NOT_A_CONTROL = re.compile(r"(?i)\b(?:computer|pc|laptop|wi-?fi|internet|bluetooth|lights?|tv|heating)\b")
_KEYS = re.compile(
    r"(?i)^(?:enter|return|escape|esc|tab|space|spacebar|backspace|delete|del|home|end|"
    r"page ?up|page ?down|ctrl|control|alt|shift|win|windows key|f\d{1,2}|up|down|left|right)(?: key)?$"
)
_TAB_WORD = re.compile(r"(?i)\s+(?:tab|window)$")


def parse(text: str) -> Ask | None:
    """The one-step command these words are, or None when they are anything else."""
    t = " ".join((text or "").split())
    if not t or len(t) > 90:
        return None
    ask: Ask | None = None
    if m := _TURN.match(t) or _TURN_AFTER.match(t):
        ask = Ask(m.group("state").lower(), m.group("what"))
    elif m := _ABLE.match(t):
        verb = m.group("verb").lower()
        ask = Ask("on" if verb in ("enable", "tick") else "off", m.group("what"))
    elif m := _SWITCH.match(t):
        ask = Ask("switch", m.group("what"))
    elif m := _WHERE.match(t):
        ask = Ask("where", m.group("what"))
    elif m := _CLICK.match(t):
        ask = Ask("click", m.group("what"))
    if ask is None:
        return None
    what = ask.what.strip(" '\".!?")
    # "Help and support" is the menu's "Help & support": one "and" inside a name is read as
    # its "&" (and only a control with that whole name will do), never as a second step.
    if len(re.findall(r"(?i)\band\b", what)) == 1 and not what.lower().startswith("and "):
        what = re.sub(r"(?i)\s+and\s+", " & ", what)
    if (
        not what
        or len(what.split()) > 6
        or _VAGUE.search(what)
        or _NOT_FAST.search(what)
        or _NOT_A_CONTROL.search(what)
        or _KEYS.match(what)
    ):
        return None
    if RISKY.search(what) or RISKY_WEB.search(what):
        return None
    return Ask(ask.verb, what)


@dataclass
class Desk:
    """What the fast path may touch: the window being read and its controls, and the other
    windows that are open (for "switch to"). The real one, or a pretend one in tests and the
    scenario replays."""

    hwnd: int
    controls: Controls
    list_windows: Callable[[], list[tuple[int, str, str]]] | None = None
    focus: Callable[[int], bool] | None = None


@dataclass(frozen=True)
class Outcome:
    line: str  # what Pyxi says; empty: nothing
    tool: str  # what it is recorded as ("click", "toggle", "focus", "point")
    arguments: dict[str, Any]
    mark: tuple[int, int, int, int] | None = None  # "where is": the control's place


def _safe(name: str) -> bool:
    return bool(name) and not (RISKY.search(name) or RISKY_WEB.search(name) or _NOT_FAST.search(name))


def _one(desk: Desk, what: str, kinds: frozenset[str] | None) -> Done | None:
    """The one control that answers to these words, or None: not there, more than one as good,
    only a part of a longer name, or not to be used."""
    found = desk.controls.where(Aim(desk.hwnd, name=what), kinds=kinds)
    if not found.ok and "&" in what:  # said "and", spelled "and": "Sounds and devices"
        what = what.replace("&", "and")
        found = desk.controls.where(Aim(desk.hwnd, name=what), kinds=kinds)
    if not found.ok or found.others or found.why or found.offscreen or found.password:
        return None
    near = closeness(what, found.name)
    if near is None or near > 1:  # the same name, or one that starts with the words
        return None
    if not _safe(found.name):
        return None
    if kinds is not None and found.role not in kinds:
        return None
    return found


def _short(name: str) -> str:
    """A control's name as said back: "Display" for "Display. Monitors, brightness, ..."."""
    first = re.split(r"[.\n\t]|\s{2,}", (name or "").strip())[0].strip()
    return (first or name)[:40]


def _window(desk: Desk, what: str) -> int | None:
    if desk.list_windows is None:
        return None
    from pyxi import windows

    try:
        open_now = desk.list_windows()
    except Exception:
        log.debug("fast path: couldn't list windows", exc_info=True)
        return None
    return windows.named_window(_TAB_WORD.sub("", what), open_now)


@dataclass(frozen=True)
class Step:
    """What was found to do: the control (or the window) and the verb."""

    verb: str  # "click", "on", "off", "focus", "where"
    found: Done | None = None
    hwnd: int = 0
    what: str = ""


def find(desk: Desk, ask: Ask) -> Step | None:
    """What to do, found but not done yet (a thread's work: the controls layer blocks). None
    when it is the model's to do. Only reads: it may be given up on part-way."""
    if ask.verb == "switch":
        hwnd = _window(desk, ask.what)
        if hwnd and desk.focus is not None:
            return Step("focus", hwnd=hwnd, what=ask.what)
        ask = Ask("click", ask.what)  # not a window: a tab or a page of this one ("the Sound tab")
    found = _one(desk, ask.what, None if ask.verb == "where" else presses.PRESSABLE)
    if found is None or (ask.verb == "where" and found.rect is None):
        return None
    return Step(ask.verb, found=found, what=ask.what)


def do(desk: Desk, step: Step) -> Outcome | None:
    """Do what was found (a thread's work). None: it didn't take, and the model takes over."""
    if step.verb == "focus":
        if step.hwnd == desk.hwnd or (desk.focus is not None and desk.focus(step.hwnd)):
            name = step.what if step.what[:1].isupper() else step.what.title()
            return Outcome(f"Back to {name}.", "focus", {"window": step.what})
        return None
    found = step.found
    assert found is not None
    name = _short(found.name)
    if step.verb == "where":
        return Outcome(f"There's {name}.", "point", {"name": found.name}, mark=found.rect)
    aim = Aim(desk.hwnd, name=found.name, role=found.role, rect=found.rect)
    if step.verb in ("on", "off"):
        want = step.verb == "on"
        done = desk.controls.toggle(aim, want)
        if not done.ok:
            return None
        if done.how == "already":
            return Outcome(f"{name} was already {step.verb}.", "toggle", {"name": found.name, "on": want})
        return Outcome(f"{name}'s {step.verb}.", "toggle", {"name": found.name, "on": want})
    pressed = desk.controls.click(aim)
    if pressed is None or not pressed.how:
        return None
    return Outcome(f"Pressed {name}.", "click", {"name": found.name})


async def run(desk: Desk, ask: Ask) -> Outcome | None:
    """Find it (given up on after FIND_S, when the model is quicker), then do it. A press
    that has begun is never called off or done twice: if it doesn't come back, the controls
    layer's own time limit ends it, and it counts as done or not by what that says."""
    try:
        step = await asyncio.wait_for(asyncio.to_thread(find, desk, ask), FIND_S)
    except TimeoutError:
        log.info("fast path: finding %r took too long; asking the model", ask.what)
        return None
    except Exception:
        log.warning("fast path: finding failed", exc_info=True)
        return None
    if step is None:
        return None
    try:
        return await asyncio.to_thread(do, desk, step)
    except Exception:
        log.warning("fast path: doing failed", exc_info=True)
        return None


__all__ = ["Ask", "Desk", "Outcome", "Step", "do", "find", "norm", "parse", "run"]
