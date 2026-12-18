"""Guide mode: Pyxi shows, and never does. It points, marks and teaches step by step, and its
hands stay off the mouse and keyboard until they say so.

Freefall (December 2026) has a mode that refuses every acting command. Pyxi could teach one
task with its guide tool, but nothing kept it from clicking on the next request: someone
learning an app, or watching over a parent's PC, had to say "show me, don't do it" every time.

On: "guide mode", "just show me from now on", "don't click anything, show me". Off: "guide mode
off", "you can click again", "do things for me again". It is kept across restarts (one small
file in Pyxi's data folder). While it is on:

* use_computer, a shortcut key, typing into an app and arranging windows are refused, with a
  note that sends the model to the guide tool or a mark instead;
* "click 3" and "click Export" point at the control instead of pressing it;
* "scroll down", "again" and the like go to the model, which teaches the step.

Work done away from their screen (Scout in its own browser, Ledger editing a file, a search)
is not their mouse and keyboard, and goes on as before.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from pyxi.companion.instant import _LEAD

log = logging.getLogger(__name__)

# Tools and quick actions that move the mouse, press keys or type into their apps.
HANDS_TOOLS = frozenset({"use_computer", "arrange_windows", "use_tab"})  # use_tab: Pyxi working in their own browser tab
HANDS_ACTIONS = frozenset({"keys", "insert", "insert_table", "tabs", "dictate", "dictate_keep"})

_END = r"(?:[,.!]?\s+(?:please|now|pyxi|for now|from now on|for a while|ok|okay))*[\s.!?]*$"
_ON = re.compile(
    _LEAD
    + r"(?:(?:turn on|switch on|start|use|go into|enter|put (?:yourself |it )?in(?:to)?)\s+)?(?:the\s+)?guide mode(?:\s+on)?"
    + r"|(?:from now on,?\s+)?(?:just\s+)?(?:show|teach) me(?: how)?,?\s+(?:don'?t|do not|never) (?:do it|click(?: anything)?|touch (?:anything|my (?:mouse|computer|screen)))(?:\s+for me)?(?:\s+from now on)?"
    + r"|(?:don'?t|do not|never) (?:click|touch) anything(?: for me)?,?\s+(?:just\s+)?(?:show|teach|guide) me(?: how)?(?:\s+from now on)?"
    # "Just show me" alone answers one question ("want me to do it?"); with "from now on" it
    # is the mode.
    + r"|from now on,?\s+(?:just\s+)?(?:show|teach|guide) me(?: how)?|(?:just\s+)?(?:show|teach|guide) me(?: how)? from now on"
    + _END,
    re.I,
)
_OFF = re.compile(
    _LEAD
    + r"(?:(?:turn off|switch off|stop|leave|exit|end|no more)\s+(?:the\s+)?guide mode|guide mode off"
    + r"|you can (?:click|do (?:things|it|stuff)(?: for me)?|use (?:my|the) (?:mouse|computer))(?: again)?"
    + r"|(?:go back to )?do(?:ing)? (?:things|it|stuff) for me again)"
    + _END,
    re.I,
)

NOTE = (
    "Guide mode is on: they want to be SHOWN, and Pyxi's hands stay off their mouse and keyboard. "
    "Never use_computer, a shortcut key, or typing into an app. Teach it instead: the guide tool, "
    "one step at a time, or a point/arrow at the thing with one short line. Background work away "
    "from their screen (a teammate, a search, a file) is fine. If they want it done for them, "
    'tell them to say "guide mode off".'
)
REFUSED = (
    "{tool}: guide mode is on, so Pyxi doesn't click, type or press keys on their screen. Show them "
    "instead, in this reply: the guide tool for the next step, or point at it with one short line."
)


def asks(text: str) -> bool | None:
    """True: turn guide mode on. False: off. None: these words are about something else."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 90:
        return None
    if _OFF.match(t):
        return False
    if _ON.match(t):
        return True
    return None


class GuideMode:
    """Whether guide mode is on, kept in ``guide_mode.json`` in Pyxi's data folder."""

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "guide_mode.json"
        try:
            self.on = bool(json.loads(self.path.read_text(encoding="utf-8")).get("on"))
        except (OSError, ValueError, AttributeError):
            self.on = False

    def set(self, on: bool) -> None:
        self.on = on
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"on": on}), encoding="utf-8")
        except OSError:
            log.warning("couldn't save guide mode", exc_info=True)

    def refuses(self, tool: str, action: str = "") -> str | None:
        """The note for the model when guide mode keeps this from running, else None."""
        if not self.on:
            return None
        if tool in HANDS_TOOLS or (tool == "quick_action" and action in HANDS_ACTIONS):
            return REFUSED.format(tool=tool if tool != "quick_action" else f"quick_action {action}")
        return None
