"""Which window "here" means: the one they last worked in, on any screen.

Live, 19 December, on two screens: "insert it by organizing over here with a table", with
their Google Doc open on the other screen. Pyxi took "here" for the window under the mouse
and pasted into Notepad, twice, and the third time made a new spreadsheet. "Here", for
something to put in, is the document they last used: Windows keeps the windows in the order
they were last used, so the first document window in that order is it, wherever it is.

When two windows could both be meant (a text file last, a Google Doc open too), Pyxi asks
which one, in one line, rather than guessing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# "here", "over here", "right here", "in this doc", "into this sheet", "on this page".
_HERE = re.compile(
    r"(?i)\b(?:over |right |in |into |on )?here\b(?!'s| is| are| you go| we go)"
    r"|\b(?:in|into|on|to) (?:this|the open|my open) (?:doc|document|sheet|spreadsheet|file|page|deck|"
    r"slides?|presentation|workbook|table)\b"
)
_GOOGLE = re.compile(r"(?i) - Google (Docs|Sheets|Slides)\b")
# A window holding a document: its title names the file or the app that edits one.
_DOCUMENT = re.compile(
    r"(?i) - Google (?:Docs|Sheets|Slides)\b|\.(?:docx?|xlsx?|xlsm|csv|pptx?|txt|md|odt|ods|odp|rtf)\b"
    r"| - (?:Word|Excel|PowerPoint|Notepad\+*|LibreOffice \w+|WPS \w+|OneNote|GenOffice)\b"
    r"|^GenOffice\b|^Untitled - Notepad"
)
_OWN = re.compile(r"(?i)^(?:Pyxi\b|NVIDIA GeForce Overlay|Program Manager|Windows Input Experience)")


@dataclass
class Here:
    """``window`` (hwnd, title) when it is plain; ``choices`` when it isn't; neither when no
    document window is open."""

    window: tuple[int, str] | None = None
    choices: list[tuple[int, str]] | None = None

    @property
    def google(self) -> str:
        """'this doc', 'this sheet', 'this deck' when the window is a Google file, else ''."""
        m = _GOOGLE.search(self.window[1]) if self.window else None
        return {"docs": "this doc", "sheets": "this sheet", "slides": "this deck"}[m.group(1).lower()] if m else ""


def asks_here(words: str) -> bool:
    return bool(_HERE.search(words or ""))


def is_document(title: str) -> bool:
    return bool(_DOCUMENT.search(title or ""))


def _short(title: str) -> str:
    """'Untitled document - Google Docs' of 'Untitled document - Google Docs — Mozilla Firefox'."""
    return re.split(r"\s+[\u2014-]\s+(?:Mozilla Firefox|Google Chrome|Microsoft\u200b? Edge|Brave|Opera)\b", title)[0][:70]


def find(open_windows: list[tuple[int, str, str]]) -> Here:
    """``open_windows``: (hwnd, title, exe), last used first (windows.open_windows())."""
    shown = [(h, t) for h, t, _ in open_windows if t and not _OWN.match(t)]
    docs = [(h, t) for h, t in shown if is_document(t)]
    if not docs:
        return Here()
    last = shown[0]
    if is_document(last[1]):
        if _GOOGLE.search(last[1]):
            return Here(window=last)
        # A text file or office file last, and a Google file open too: either could be meant.
        other = next((d for d in docs if _GOOGLE.search(d[1])), None)
        return Here(choices=[last, other]) if other else Here(window=last)
    # The window last used holds no document (a browser on another page, a chat): the one
    # document open is meant; of several, they are asked.
    distinct = list({_short(t): (h, t) for h, t in docs}.values())
    return Here(window=docs[0]) if len(distinct) == 1 else Here(choices=distinct[:3])


def here(brain: Any) -> Here | None:
    """What "here" means in their words this turn, or None when they didn't say it. Never
    raises."""
    if not asks_here(str(getattr(brain, "_user_text", "") or "")):
        return None
    try:
        from pyxi import windows

        if not windows.available():
            return None
        return find(windows.open_windows())
    except Exception:
        return None


def ask_which(tool: str, choices: list[tuple[int, str]]) -> str:
    names = " or ".join(f"'{_short(t)}'" for _, t in choices)
    return (
        f"{tool}: not started. They said 'here', and two windows could be meant: {names}. "
        "Ask them which one in one short line naming both, and do nothing else in this reply: "
        "no new file, no paste."
    )
