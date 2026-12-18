"""Sorting what comes in: say it now, hold it for later, or stay quiet.

Pyxi says a line of her own when something finishes in the background (a teammate's result,
a mail check, a retry). Each such line passes :meth:`Triage.decide` first:

- ``"silent"``: it matches something they said they don't want to hear about ("don't tell me
  about newsletters"). The card still shows; nothing is said.
- ``"now"``: it matches something they asked to hear at once ("tell me right away when the
  invoice is paid"), or it is not quiet hours.
- ``"later"``: quiet hours (say 22:00 to 08:00). The card shows without a word, and when quiet
  hours end Pyxi says, once, what came in meanwhile.

Alarms, timers and reminders are not sorted: they were set for that time on purpose.
Everything is general: the rules are their own words, matched against any line's words.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from datetime import time as dtime
from pathlib import Path
from typing import Literal

Decision = Literal["now", "later", "silent"]

_STOP = {
    "a", "an", "the", "my", "me", "i", "it", "its", "is", "are", "was", "be", "to", "of", "on",
    "in", "for", "and", "or", "any", "anything", "about", "when", "whenever", "if", "that",
    "this", "there", "comes", "come", "new", "gets", "get", "got", "from", "with",
}

_HOUR = r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?"
_HOURS_RE = [
    re.compile(
        rf"\b(?:set\s+)?(?:my\s+)?quiet\s+hours?\s+(?:to\s+|are\s+|is\s+)?(?:from\s+)?{_HOUR}\s*"
        rf"(?:to|until|till|-|and)\s*{_HOUR}",
        re.I,
    ),
    re.compile(
        rf"\b(?:don'?t|do not|never)\s+(?:talk|speak|say anything)(?:\s+to me)?\s+"
        rf"(?:between|from)\s+{_HOUR}\s*(?:to|until|till|-|and)\s*{_HOUR}",
        re.I,
    ),
    re.compile(
        rf"\bbe\s+quiet\s+(?:every\s+night\s+|each\s+night\s+)?(?:between|from)\s+{_HOUR}\s*"
        rf"(?:to|until|till|-|and)\s*{_HOUR}",
        re.I,
    ),
]
_HOURS_OFF = re.compile(
    r"\b(?:turn\s+off|stop|cancel|remove|clear|no\s+more|disable)\s+(?:my\s+|the\s+)?quiet\s+hours?\b"
    r"|\bno\s+quiet\s+hours?\b",
    re.I,
)
_HOURS_ASK = re.compile(r"\b(?:what|when)\s+(?:are|is)\s+(?:my\s+)?(?:the\s+)?quiet\s+hours?\b", re.I)
_URGENT = re.compile(
    r"^(?:please\s+)?(?:always\s+)?(?:tell|let)\s+me\s+(?:know\s+)?(?:right\s+away|straight\s+away|"
    r"at\s+once|immediately|now|always|even\s+(?:at\s+night|in\s+quiet\s+hours))\s+"
    r"(?:when|whenever|if|about)\s+(.+)$"
    r"|^(?:please\s+)?always\s+(?:tell|let)\s+me\s+(?:know\s+)?(?:when|whenever|if|about)\s+(.+)$",
    re.I,
)
_MUTE = re.compile(
    r"^(?:please\s+)?(?:don'?t|do not|never)\s+(?:tell|let)\s+me\s+(?:know\s+)?(?:about|when|whenever|if)\s+(.+)$"
    r"|^(?:please\s+)?stop\s+telling\s+me\s+(?:about|when|whenever)\s+(.+)$",
    re.I,
)
_FORGET = re.compile(
    r"^(?:please\s+)?(?:you\s+can\s+)?(?:tell|let)\s+me\s+(?:know\s+)?(?:about|when)\s+(.+?)\s+again$",
    re.I,
)
_POLITE = re.compile(r"[\s,]*(?:please|thanks|thank you|okay|ok)[.!?]*$", re.I)


@dataclass(frozen=True)
class Ask:
    kind: Literal["hours", "hours_off", "hours_ask", "urgent", "mute", "unmute"]
    start: dtime | None = None
    end: dtime | None = None
    words: str = ""


def _clock(h: str, m: str | None, ampm: str | None, *, other: str | None = None) -> dtime | None:
    hour, minute = int(h), int(m or 0)
    mark = (ampm or other or "").lower().replace(".", "")
    if mark == "pm" and hour < 12:
        hour += 12
    elif mark == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return dtime(hour, minute)


def parse(text: str) -> Ask | None:
    """Their words, as a sorting rule or quiet hours, or None."""
    t = _POLITE.sub("", " ".join(text.split())).strip(" .!?")
    if not t:
        return None
    if _HOURS_OFF.search(t):
        return Ask("hours_off")
    if _HOURS_ASK.search(t):
        return Ask("hours_ask")
    for rx in _HOURS_RE:
        m = rx.search(t)
        if m:
            h1, m1, p1, h2, m2, p2 = m.groups()
            # "10 to 8am": a lone first hour bigger than the second is the evening.
            first_mark = p1 or ("pm" if not p1 and int(h1) <= 12 and int(h1) > int(h2) and p2 else None)
            start = _clock(h1, m1, first_mark)
            end = _clock(h2, m2, p2)
            if start is None or end is None or start == end:
                return None
            return Ask("hours", start=start, end=end)
    m = _FORGET.match(t)
    if m:
        return Ask("unmute", words=m.group(1))
    m = _URGENT.match(t)
    if m:
        return Ask("urgent", words=(m.group(1) or m.group(2)).strip())
    m = _MUTE.match(t)
    if m:
        return Ask("mute", words=(m.group(1) or m.group(2)).strip())
    return None


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9']+", text.lower()):
        w = w.strip("'")
        if w and w not in _STOP:
            out.add(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def matches(rule: str, line: str) -> bool:
    """Does a line fall under a rule in their words? Every word that matters in the rule is
    in the line ("the invoice is paid" matches "Ledger: invoice 42 was paid.")."""
    want = _words(rule)
    if not want:
        return False
    have = _words(line)
    # "paid" and "pays", "newsletter" and "newsletters": a shared stem of five letters counts.
    def near(w: str) -> bool:
        return w in have or any(len(w) >= 5 and len(h) >= 5 and h[:5] == w[:5] for h in have)

    return all(near(w) for w in want)


def spoken(t: dtime) -> str:
    h = t.hour % 12 or 12
    mark = "am" if t.hour < 12 else "pm"
    return f"{h}{mark}" if not t.minute else f"{h}:{t.minute:02d}{mark}"


@dataclass
class Triage:
    """Quiet hours and their rules, kept in ``triage.json``; held lines in memory."""

    path: Path
    start: dtime | None = None
    end: dtime | None = None
    urgent: list[str] = field(default_factory=list)
    mute: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)
    was_quiet: bool = False

    @classmethod
    def load(cls, data_dir: Path | str) -> Triage:
        path = Path(data_dir) / "triage.json"
        tri = cls(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return tri
        try:
            if raw.get("start") and raw.get("end"):
                tri.start = dtime.fromisoformat(raw["start"])
                tri.end = dtime.fromisoformat(raw["end"])
        except (TypeError, ValueError):
            tri.start = tri.end = None
        tri.urgent = [str(w) for w in raw.get("urgent", []) if str(w).strip()][:40]
        tri.mute = [str(w) for w in raw.get("mute", []) if str(w).strip()][:40]
        return tri

    def save(self) -> None:
        data = {
            "start": self.start.isoformat("minutes") if self.start else None,
            "end": self.end.isoformat("minutes") if self.end else None,
            "urgent": self.urgent,
            "mute": self.mute,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
        except OSError:
            pass

    def quiet_now(self, now: datetime | None = None) -> bool:
        if self.start is None or self.end is None:
            return False
        t = (now or datetime.now()).time()
        if self.start < self.end:
            return self.start <= t < self.end
        return t >= self.start or t < self.end  # over midnight: 22:00 to 08:00

    def decide(self, line: str, now: datetime | None = None) -> Decision:
        if any(matches(r, line) for r in self.urgent):
            return "now"
        if any(matches(r, line) for r in self.mute):
            return "silent"
        return "later" if self.quiet_now(now) else "now"

    def hold(self, line: str) -> None:
        if line and line not in self.held:
            self.held.append(line)
            del self.held[:-20]

    def due(self, now: datetime | None = None) -> str:
        """Once quiet hours are over: the one line for what came in meanwhile, else ""."""
        quiet = self.quiet_now(now)
        ended = self.was_quiet and not quiet
        self.was_quiet = quiet
        if quiet or not self.held or not (ended or self.start is None):
            return ""
        held, self.held = self.held, []
        if len(held) == 1:
            return f"While it was quiet: {held[0]}"
        return f"While it was quiet, {len(held)} things came in. They're on the cards."

    # ---------------------------------------------------------------- their words
    def apply(self, ask: Ask) -> str:
        """Do what they asked; the line to say back."""
        if ask.kind == "hours" and ask.start and ask.end:
            self.start, self.end = ask.start, ask.end
            self.save()
            return (
                f"Quiet hours set, {spoken(ask.start)} to {spoken(ask.end)}. I'll hold what comes "
                "in and tell you after. Alarms and reminders still ring."
            )
        if ask.kind == "hours_off":
            had = self.start is not None
            self.start = self.end = None
            self.save()
            return "Quiet hours are off." if had else "There were no quiet hours set."
        if ask.kind == "hours_ask":
            if self.start is None or self.end is None:
                return "You have no quiet hours set."
            return f"Your quiet hours are {spoken(self.start)} to {spoken(self.end)}."
        words = ask.words.strip(" .!?")
        if not words:
            return ""
        if ask.kind == "urgent":
            self.mute = [r for r in self.mute if not matches(r, words)]
            if words.lower() not in (r.lower() for r in self.urgent):
                self.urgent.append(words)
            self.save()
            return f"I'll tell you right away when {words}, even in quiet hours."
        if ask.kind == "mute":
            self.urgent = [r for r in self.urgent if not matches(r, words)]
            if words.lower() not in (r.lower() for r in self.mute):
                self.mute.append(words)
            self.save()
            return f"I won't say anything about {words}. It still goes on a card."
        if ask.kind == "unmute":
            before = len(self.mute)
            self.mute = [r for r in self.mute if not (matches(r, words) or matches(words, r))]
            self.save()
            return f"Okay, I'll tell you about {words} again." if len(self.mute) < before else (
                f"I wasn't keeping quiet about {words}."
            )
        return ""
