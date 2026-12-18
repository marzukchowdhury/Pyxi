"""Notes for one app or site, from them: "remember that in Excel I always use the Sales sheet",
"on GitHub, my main repo is pyxi". Each is brought up whenever that app is in front, and
never anywhere else.

Freefall (December 2026) keeps a few notes per app and sends them only when that app is the
one being worked in. Pyxi remembered such things as facts about the person, found again only
when the words of a request happened to match them, so "make a chart of this" in Excel never
saw "I always use the Sales sheet". Pyxi's hands already keep notes of their own about how an
app works (companion/learned.py); these are what the person tells it.

They are memories like any other (the same store, the same refusals for passwords and card
numbers, the same "forget"), kept under the scope ``app:<name>``.
"""

from __future__ import annotations

import re
from typing import Any

PER_APP = 8  # the most notes said for one app
_WORD = re.compile(r"[a-z0-9]+")
# Words in an app's name that say nothing about which app it is.
_FILLER = {"microsoft", "google", "app", "the", "desktop", "online", "web", "com", "www", "net", "org", "io", "exe"}


def key(app: str) -> str:
    """The name a note is kept under: "Microsoft Excel" -> "excel", "github.com" -> "github"."""
    words = [w for w in _WORD.findall(str(app or "").lower()) if w not in _FILLER]
    return " ".join(words[:3])


def scope(app: str) -> str:
    return f"app:{key(app)}"


def in_front(name: str, window: Any) -> bool:
    """Is the app this key names the one in this window (by its program or its title)?"""
    words = name.split()
    if not words or window is None:
        return False
    seen = set(_WORD.findall(f"{getattr(window, 'process', '')} {getattr(window, 'title', '')}".lower()))
    return all(w in seen for w in words)


def notes_for(store: Any, window: Any) -> tuple[str, list[str]]:
    """(the app's name, what they told Pyxi about it) for the app in this window."""
    if window is None:
        return "", []
    found: dict[str, list[str]] = {}
    for m in store.all(None, 400):
        if not str(m.scope).startswith("app:"):
            continue
        name = str(m.scope)[4:]
        if in_front(name, window):
            found.setdefault(name, []).append(str(m.content))
    if not found:
        return "", []
    name = max(found, key=lambda n: len(n))  # "google sheets" over "sheets"
    return name, found[name][:PER_APP]  # newest first


def note(name: str, notes: list[str]) -> str:
    return (
        f"What they told you about {name}, which is in front now (use it where it fits, without "
        "saying you remembered it): " + " ".join(n.rstrip(".") + "." for n in notes)
    )
