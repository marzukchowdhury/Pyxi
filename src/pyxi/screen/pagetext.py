"""The whole page open in a browser window, read through the accessibility layer: every word
of it, the parts scrolled out of sight too, with no browser link and no sign-in.

Live, 17 December: "summarize everything ChatGPT wrote me here" was answered from the few
lines on screen twice ("the rest is further down"): Pyxi's page reader can't open a page
behind someone's sign-in, and no browser was linked. Firefox and Chrome hand the active
tab's document to Windows whole: on that chat, 15,777 characters, all of it, read in a
fraction of a second.
"""

from __future__ import annotations

import logging
import re
import sys

log = logging.getLogger(__name__)

# "Ranked Business Ideas 2027 - Mozilla Firefox": the page's own title, which is the name of
# its document. (Firefox puts an em dash before its name, Chrome and Edge a hyphen.)
_BROWSER_SUFFIX = re.compile(
    r"\s+[-\u2013\u2014]\s+(?:Mozilla Firefox|Google Chrome|Microsoft\u200b? Edge|Brave|Opera|Vivaldi)"
    r"(?:\s+Private Browsing)?\s*$",
    re.I,
)
MOST = 60_000


def page_title(window_title: str) -> str:
    return _BROWSER_SUFFIX.sub("", window_title or "").strip()


def read(hwnd: int, window_title: str, most: int = MOST) -> str:
    """The active tab's text, or '' when it can't be read (not Windows, no document)."""
    if sys.platform != "win32" or not hwnd:
        return ""
    from pyxi.screen.uia import frozen_window

    if frozen_window(hwnd):
        return ""
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            window = auto.ControlFromHandle(hwnd)
            if window is None:
                return ""
            doc = _active_document(window, page_title(window_title))
            if doc is None:
                return ""
            pattern = doc.GetTextPattern()
            return pattern.DocumentRange.GetText(most) if pattern else ""
    except Exception:
        log.debug("couldn't read the page through accessibility", exc_info=True)
        return ""


def _active_document(window, name: str):
    """The tab's document: named as the page, else the one on screen. Every open tab has a
    document, and a page's own tree is thousands of elements, so documents are never walked
    into (a search that did took 3.3 s on a window of eight tabs)."""
    docs = []
    level = [window]
    for _ in range(30):
        nxt = []
        for c in level:
            for ch in c.GetChildren():
                if ch.ControlTypeName == "DocumentControl":
                    docs.append(ch)
                else:
                    nxt.append(ch)
        if not nxt:
            break
        level = nxt
    named = [d for d in docs if name and (d.Name or "").strip() == name]
    shown = [d for d in docs if not d.IsOffscreen]
    for d in named + shown:
        return d
    return None
