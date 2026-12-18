"""Things an app does at one keystroke, done at one keystroke.

"Zoom in a bit", "save this", "undo that", "scroll to the bottom", "go back", "make this full
screen", "snap this window to the left". Each of those went to the mouse: a look at the screen,
a model answer, a click, another look. Live, "zoom in on this page a bit" took 48 seconds. The
app already has a key for it, the same in nearly every app, and a key press takes a fifth of a
second.

Only what is on this list is pressed. Nothing here closes a window, deletes, sends, or signs
out: those stay with the mouse and its cards (companion/operator.py).

Two kinds. A key that only changes what they are LOOKING at (zoom, scroll, back, full screen,
where a window sits) is pressed at once. A key that CHANGES something (save, paste, cut,
undo, bold, rename, print) is the keyboard being used on their work, and Pyxi's promise is
that this happens only after Allow: it gets the same card the mouse gets, the same "Always
allow", and a fresh card after Pyxi has read a page, a mail or a document, since the idea may
have come from there. Neither kind is pressed in a window they keep private.
"""

from __future__ import annotations

import re

# What they may say -> the keys, in order. More than one entry is pressed one after another.
KEYS: dict[str, list[str]] = {
    # looking at a page or a document
    "zoom in": ["ctrl+="],
    "zoom out": ["ctrl+-"],
    "zoom reset": ["ctrl+0"],
    "fullscreen": ["f11"],
    "refresh": ["f5"],
    "find": ["ctrl+f"],
    "top": ["ctrl+home"],
    "bottom": ["ctrl+end"],
    "page down": ["pagedown"],
    "page up": ["pageup"],
    "back": ["alt+left"],
    "forward": ["alt+right"],
    # working in one
    "save": ["ctrl+s"],
    "undo": ["ctrl+z"],
    "redo": ["ctrl+y"],
    "select all": ["ctrl+a"],
    "copy": ["ctrl+c"],
    "cut": ["ctrl+x"],
    "paste": ["ctrl+v"],
    "bold": ["ctrl+b"],
    "italic": ["ctrl+i"],
    "underline": ["ctrl+u"],
    "print": ["ctrl+p"],  # opens the print box; nothing prints until they press Print
    "new window": ["ctrl+n"],
    "rename": ["f2"],
    # the window itself
    "maximize": ["win+up"],
    "minimize": ["win+down"],
    "snap left": ["win+left"],
    "snap right": ["win+right"],
    "show desktop": ["win+d"],
    "screenshot": ["win+shift+s"],  # Windows' own snipping bar: they pick the area
    # in a browser
    "address bar": ["ctrl+l"],
    "downloads": ["ctrl+j"],
    "history": ["ctrl+h"],
    "bookmark": ["ctrl+d"],
    # in a video (YouTube, Netflix, any player): the arrow keys seek; YouTube moves 5 s a press.
    # Live, "skip ahead 30 seconds" pressed Page Down, which scrolls the page under the video.
    "skip ahead": ["right"],
    "skip back": ["left"],
}
# These change their work or what is on the clipboard: asked about first (see above).
CHANGES = {
    "save", "undo", "redo", "select all", "copy", "cut", "paste", "bold", "italic",
    "underline", "print", "new window", "rename", "bookmark", "screenshot",
}  # fmt: skip
# These repeat sensibly ("zoom in 3", "page down twice", "undo the last two").
REPEATS = {"zoom in", "zoom out", "page down", "page up", "undo", "redo", "back", "forward", "skip ahead", "skip back"}
MAX_REPEAT = 8
SEEK_S = 5  # seconds one arrow press moves a YouTube video
MAX_SEEK = 36  # three minutes of presses at most; longer is a click on the bar
# The Windows key acts on whatever is in front and on the desktop: no window needs the focus.
ANYWHERE = {"show desktop", "screenshot"}

_ALIASES = {
    "zoom in": ("zoomin", "bigger", "enlarge", "magnify", "zoom in a bit", "make it bigger"),
    "zoom out": ("zoomout", "smaller", "shrink", "zoom out a bit", "make it smaller"),
    "zoom reset": ("reset zoom", "normal zoom", "actual size", "zoom 100", "100%", "default zoom"),
    "fullscreen": ("full screen", "full-screen", "exit fullscreen", "exit full screen"),
    "refresh": ("reload", "refresh page", "reload page"),
    "find": ("search in page", "find in page", "find on page"),
    "top": ("scroll to top", "scroll to the top", "go to top", "go to the top", "start"),
    "bottom": ("scroll to bottom", "scroll to the bottom", "go to bottom", "go to the bottom", "end"),
    "page down": ("scroll down", "pagedown", "down"),
    "page up": ("scroll up", "pageup", "up"),
    "back": ("go back", "previous page"),
    "forward": ("go forward", "next page"),
    "select all": ("selectall",),
    "maximize": ("maximise", "maximize window", "maximise window"),
    "minimize": ("minimise", "minimize window", "minimise window"),
    "snap left": ("left half", "window left", "snap to the left", "snap to left"),
    "snap right": ("right half", "window right", "snap to the right", "snap to right"),
    "show desktop": ("desktop", "minimize everything", "minimise everything"),
    "screenshot": ("snip", "screen snip", "take a screenshot"),
    "address bar": ("url bar", "focus address bar"),
    "bookmark": ("bookmark this", "add bookmark"),
    "skip ahead": ("skip forward", "fast forward", "seek forward", "jump ahead", "forward the video", "skip"),
    "skip back": ("rewind", "skip backward", "seek back", "jump back", "go back in the video"),
}
_BY_ALIAS = {alias: name for name, aliases in _ALIASES.items() for alias in aliases}
_WORDS = {"once": 1, "twice": 2, "two": 2, "three": 3, "thrice": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "a few": 3, "a couple": 2, "a lot": 5, "a bit": 1, "a little": 1}  # fmt: skip


def parse(value: str) -> tuple[str, list[str]] | None:
    """(what it is called, the keys to press) for what the model asked for, or None when it
    isn't one of the shortcuts here. "zoom in 3" and "undo twice" repeat."""
    said = " ".join(str(value or "").lower().replace("_", " ").split()).strip(" .!")
    if not said:
        return None
    count, seconds = 1, None
    if m := re.search(r"\s*(?:by\s+)?(\d{1,3})\s*(?:s|secs?|seconds?)$", said):
        seconds, said = int(m.group(1)), said[: m.start()].strip()  # "skip ahead 30 seconds"
    elif m := re.search(r"(?:\s+|^)(?:x\s*)?(\d{1,2})(?:\s*(?:times|x))?$", said):
        count, said = int(m.group(1)), said[: m.start()].strip()
    else:
        for word, n in sorted(_WORDS.items(), key=lambda kv: -len(kv[0])):
            if said.endswith(" " + word):
                count, said = n, said[: -len(word)].strip()
                break
    name = said if said in KEYS else _BY_ALIAS.get(said)
    if name is None:
        return None
    if name in ("skip ahead", "skip back"):
        presses = -(-seconds // SEEK_S) if seconds else count
        return name, KEYS[name] * max(1, min(presses, MAX_SEEK))
    if seconds is not None:
        return None  # seconds only mean something in a video
    if name not in REPEATS:
        count = 1
    return name, KEYS[name] * max(1, min(count, MAX_REPEAT))


def offered() -> str:
    """The names, for the tool's description and for a "not that one" note."""
    return ", ".join(KEYS)


# ---------------------------------------------------------------------- said, with no model
# "Again", "a bit more", "twice more", "the other way": the shortcut just pressed, pressed
# again (or its opposite), at once. Freefall (December 2026) does "again" and "a little
# more" in a millisecond; Pyxi sent each one to the model, which looked at the screen first.
OPPOSITE = {
    "zoom in": "zoom out", "zoom out": "zoom in", "page down": "page up", "page up": "page down",
    "skip ahead": "skip back", "skip back": "skip ahead", "back": "forward", "forward": "back",
    "undo": "redo", "redo": "undo", "top": "bottom", "bottom": "top",
}  # fmt: skip
AGAIN_S = 120.0  # an "again" this long after the shortcut still means that shortcut

_POLITE = r"^\W*(?:(?:ok|okay|yeah|yes|now|and|just|hey|um|uh|pyxi|pixie|pixi)[,.!]?\s+)*(?:(?:can|could|would) you\s+|please\s+)?"
_AFTER = r"(?:[,.!]?\s+(?:please|pyxi|now|for me|then))*[\s.!?]*$"
_COUNT = r"once|twice|two|three|four|five|a couple(?: of)?|a few|\d{1,2}"
_MORE = re.compile(
    _POLITE
    + r"(?:(?:do (?:it|that|this)|press (?:it|that)|same)\s+)?"
    + rf"(?:(?P<a>{_COUNT})\s+more(?:\s+times?)?"
    + r"|(?:a (?:bit|little|tiny bit|touch|little bit)|some|even|just a (?:bit|little))\s+(?:more|further|farther)"
    + r"|(?:again|once more|one more(?: time)?|more|further|keep going|keep scrolling|keep zooming|go on)"
    + rf"(?:\s+(?P<b>{_COUNT})(?:\s+times?)?)?)"
    + r"(?:\s+(?:again|more))?"
    + _AFTER,
    re.I,
)
_LESS = re.compile(
    _POLITE
    + r"(?:no[,.]?\s+)?(?:(?:go\s+)?(?:back\s+)?(?:a (?:bit|little|touch)|slightly)\s+(?:less|back)"
    + r"|(?:the )?other way|too (?:much|far)|(?:go )?back a (?:bit|little|touch)|less)"
    + _AFTER,
    re.I,
)
_N = {"once": 1, "twice": 2, "two": 2, "three": 3, "four": 4, "five": 5, "a couple": 2, "a couple of": 2, "a few": 3}


def again(text: str) -> tuple[int, bool] | None:
    """For words that only ask for the last shortcut once more: (how many times, the opposite
    way). None for anything else ("again" with more words is a request of its own)."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 40:
        return None
    if m := _MORE.match(t):
        n = (m.group("a") or m.group("b") or "").lower()
        return max(1, min(int(n) if n.isdigit() else _N.get(n, 1), MAX_REPEAT)), False
    if _LESS.match(t):
        return 1, True
    return None


# Whole requests that are only a shortcut: "scroll down", "zoom in twice", "go back". A single
# word is taken only when it can't be anything else ("start", "end", "up", "find", "skip",
# "desktop" and the like are left to the model, which sees what they mean).
_ONE_WORD = {"refresh", "reload", "bigger", "smaller", "rewind", "maximize", "maximise", "minimize", "minimise", "fullscreen"}  # fmt: skip
_ASKED = re.compile(
    _POLITE
    + r"(?:(?:i (?:want|need) (?:you )?to|let'?s|go ahead and)\s+)?"
    + r"(?P<what>[a-z0-9% '-]+?)"
    + r"(?:\s+(?:on|in) (?:this|the) (?:page|window|screen|tab|app|video|document|doc))?"
    + _AFTER,
    re.I,
)


def said(text: str) -> tuple[str, list[str]] | None:
    """The shortcut a whole request is, when it is only one that just changes the view
    (never one that changes their work, and never one for the whole desktop)."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 50:
        return None
    m = _ASKED.match(t)
    if m is None:
        return None
    what = m.group("what").strip().lower()
    # A PDF's "next page" is a page down, a browser's is Forward: the model sees which.
    if (" " not in what and what not in _ONE_WORD) or what in ("next page", "previous page"):
        return None
    got = parse(what)
    if got is None or got[0] in CHANGES or got[0] in ANYWHERE:
        return None
    return got
