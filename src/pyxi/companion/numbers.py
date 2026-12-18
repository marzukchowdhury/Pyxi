"""'Show numbers', then 'click 3': every control you can press gets a number on screen, and
saying the number presses it, with no model.

Opensky (December 2026) does this for controls whose names are long, missing or the same as
another's ("the second Edit button", an icon with no label). Pyxi's fast path needs a name
that fits one control; a number always fits one.

The numbers come from the same accessibility read Pyxi's look uses (screen/context.py): the
buttons, links, tabs, menu items, list rows, boxes and fields of the window being read, in
reading order (top to bottom, left to right), one number per control. A private app, a
password field or a greyed-out control gets none. A number whose control can send, delete,
pay, post or close anything is not pressed here: the model takes it, by the control's name,
with its confirm card.

The numbers stay on (and are read afresh after each press, since the screen changes) until
"hide numbers", or five minutes with no number said.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from pyxi.companion.instant import _LEAD

KEEP_S = 300.0  # numbers on screen this long after the last one was used
MAX = 99
ROLES = frozenset(
    {
        "Button", "CheckBox", "ComboBox", "Hyperlink", "ListItem", "MenuItem", "RadioButton",
        "TabItem", "TreeItem", "SplitButton", "Edit", "Document", "DataItem", "MenuBarItem",
    }
)  # fmt: skip
_ROW = 14  # controls whose tops are this close are one row, read left to right

_NUMS = {
    "one": 1, "two": 2, "to": 2, "too": 2, "three": 3, "four": 4, "for": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
_NUM = r"(?P<n>\d{1,2}|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?|" + "|".join(
    sorted((k for k in _NUMS if not k.endswith("ty") or k in ("twenty",)), key=len, reverse=True)
) + ")"
_END = r"(?:[,.!]?\s+(?:please|now|for me|pyxi))*[\s.!?]*$"
_SHOW = re.compile(
    _LEAD
    + r"(?:(?:show|put|turn on|add|give me|bring up|label)\s+(?:me\s+)?(?:the\s+)?(?:numbers|number labels|labels|badges)"
    + r"(?:\s+(?:on|for)\s+(?:it|everything|(?:this|the) (?:buttons|screen|page|window|controls|app|site)|this))?"
    + r"|(?:number|label)\s+(?:the|all the|every|each)\s+(?:buttons?|controls?|things?|links?)"
    + r"|numbers\s+(?:on|please))"
    + _END,
    re.I,
)
_HIDE = re.compile(
    _LEAD + r"(?:(?:hide|clear|remove|turn off|take away|get rid of)\s+(?:the\s+)?(?:numbers|labels|badges)|no more numbers|numbers off)" + _END,
    re.I,
)
_PICK = re.compile(
    _LEAD
    + r"(?P<verb>double[- ]click|right[- ]click|click|press|tap|hit|open|select|choose|pick|go to)?"
    + r"(?:\s+on)?\s*(?:(?:the\s+)?(?:number|no\.?|#)\s*)?"
    + _NUM
    + _END,
    re.I,
)


def _number(word: str) -> int | None:
    w = word.lower().replace("-", " ").strip()
    if w.isdigit():
        return int(w)
    parts = w.split()
    if not parts or any(p not in _NUMS for p in parts):
        return None
    return sum(_NUMS[p] for p in parts)


@dataclass(frozen=True)
class Ask:
    kind: str  # "show", "hide", "pick"
    n: int = 0
    verb: str = "click"  # "click", "double", "right"


def parse(text: str, showing: bool) -> Ask | None:
    """What these words ask of the numbers. A bare number ("3", "click 3") is only a pick
    while numbers are on screen (``showing``)."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 60:
        return None
    if _SHOW.match(t):
        return Ask("show")
    if _HIDE.match(t):
        return Ask("hide") if showing else None
    if not showing or not (m := _PICK.match(t)):
        return None
    n = _number(m.group("n"))
    if n is None or not 1 <= n <= MAX:
        return None
    if not m.group("verb") and m.group("n").lower() in ("to", "too", "for"):
        return None  # "for" on its own is a word, not 4
    verb = (m.group("verb") or "click").lower()
    return Ask("pick", n, "double" if verb.startswith("double") else "right" if verb.startswith("right") else "click")


def numbered(elements: list[Any], window: tuple[int, int, int, int] | None = None) -> list[Any]:
    """The controls that get a number, in reading order: pressable, enabled, not a password
    field, of a size to see, inside the window when its place is known, one per spot."""
    kept: list[Any] = []
    spots: list[tuple[float, float]] = []
    for e in elements:
        x, y, w, h = e.rect
        if e.role not in ROLES or not getattr(e, "enabled", True) or getattr(e, "is_password", False):
            continue
        if w < 6 or h < 6 or w * h > 900 * 700:  # a speck, or a whole pane (a document's body)
            continue
        if window is not None:
            wx, wy, ww, wh = window
            cx, cy = x + w // 2, y + h // 2
            if not (wx <= cx <= wx + ww and wy <= cy <= wy + wh):
                continue
        cx, cy = x + w / 2, y + h / 2
        if any(abs(cx - sx) <= 8 and abs(cy - sy) <= 8 for sx, sy in spots):
            continue  # a button and the text inside it: one number
        spots.append((cx, cy))
        kept.append(e)
    kept.sort(key=lambda e: (e.rect[1] // _ROW, e.rect[0]))
    return kept[:MAX]


@dataclass
class Shown:
    """The numbers on screen now: number -> control, the window they are for, and when."""

    hwnd: int
    items: dict[int, Any] = field(default_factory=dict)
    at: float = field(default_factory=time.monotonic)

    def live(self) -> bool:
        return bool(self.items) and time.monotonic() - self.at < KEEP_S
