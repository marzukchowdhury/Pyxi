"""Alarms and timers, understood straight from the words: no model, no mouse, about a second.

"Set an alarm for 7am", "wake me up at 6:30 tomorrow", "set a timer for 10 minutes". An alarm
is one of Pyxi's routines (kind "alarm"), so it survives a restart; a timer is a short wait in
the brain. Both ring through Pyxi: a chime, a spoken line and a card. Like Windows' own Clock
alarms, they ring only while the PC is awake.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

_LEAD = (
    r"^\W*(?:(?:hey|ok|okay|so|um|uh|now|and|just|alright|please)[,.]?\s+)*(?:(?:pyxi|pixie|pixi|pixy|pixey|pixig)[,.]?\s+)?"
    r"(?:(?:can|could|would|will) you\s+|please\s+|i (?:want|need) you to\s+|go ahead and\s+)?"
    r"(?:please\s+|just\s+)?"
)
_TIME = r"(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ampm>a\.?\s?m\.?|p\.?\s?m\.?)?"
_WHEN = (
    r"(?:\s+(?P<day>tomorrow|today|tonight)(?:\s+(?:morning|evening|night))?)?"
    r"(?:\s+(?:in the\s+)?(?P<part>morning|evening|night|afternoon))?"
    r"(?:\s+(?P<day2>tomorrow|today|tonight))?"  # "7am in the morning tomorrow"
)
_ALARM = re.compile(
    _LEAD
    # "sit on alarm", "said an alarm": how speech recognition often hears "set an alarm"
    + r"(?:(?:set|sit|sat|said|make|create|put|add|start)\s+(?:up\s+)?(?:an?|on|my|the)?\s*alarm|alarm|wake me(?: up)?)"
    + r"\s+(?:for|at|to|on)?\s*(?:exactly\s+)?(?P<pre>tomorrow\s+(?:at\s+)?)?"
    + _TIME
    + r"(?:\s+exactly)?"
    + _WHEN
    + r"(?:\s+(?:for|to)\s+(?P<label>[^.?!]{2,60}))?"
    + r"(?:\s+(?:please|for me))?[\s.!?]*$",
    re.I,
)
_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20, "twenty-five": 25, "thirty": 30,
    "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90,
}
_NUMS = "|".join(sorted(_NUM_WORDS, key=len, reverse=True))
_KIND = r"(?:focus|study|work|revision|reading|homework|writing|exam|break|pomodoro|tea|egg|cooking|workout|nap|countdown)"
_POMODORO = re.compile(_LEAD + r"(?:(?:set|start|do|begin|run)\s+)?(?:a\s+|the\s+)?pomodoro(?:\s+timer|\s+session)?(?:\s+(?:please|for me|now))?[\s.!?]*$", re.I)
_TIMER = re.compile(
    _LEAD
    + r"(?:(?:set|start|make|put|run|begin|give me)\s+(?:a|an|the|my)?\s*(?:new\s+)?)?"
    + r"(?:(?:" + _KIND + r"\s+)?(?:timer|session)\s+(?:for\s+|of\s+)?(?P<n>\d+(?:\.\d+)?|an?|half an?|" + _NUMS + r")\s*(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)"
    + r"|(?P<n2>\d+|" + _NUMS + r")[\s-]*(?P<unit2>second|minute|min|hour)s?[\s-]+(?:(?P<kind>" + _KIND + r")\s+)?(?:timer|(?<=[a-z] )session))"
    + r"(?:\s+(?:for|to)\s+(?P<label>[^.?!]{2,60}))?"
    + r"(?:\s+(?:please|for me))?[\s.!?]*$",
    re.I,
)


# A length of time as people say it: "10 minutes", "ten-minute", "1 hour and 30 minutes", "an hour
# and a half", "1h 20m", "half an hour", "three quarters of an hour".
_AMOUNT = (
    r"(?:(?:three\s+)?quarters?\s+of\s+an?|half\s+an?|(?:(?:twenty|thirty|forty|fifty)[\s-]+(?:one|two|three|four|five|six|seven|eight|nine)|\d+(?:\.\d+)?|an?|couple of|a couple of|" + _NUMS + r")(?:\s+and\s+a\s+half)?)"
    r"[\s-]*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|(?<=\d)[hms]|(?<=\d )[hms])(?![A-Za-z])(?:\s+and\s+a\s+half)?"
)
_LENGTH = re.compile(rf"(?<![\w.:]){_AMOUNT}(?:\s*(?:,\s*and|and|,)?\s*{_AMOUNT})*", re.I)


def _one_amount(text: str) -> float:
    t = text.lower().replace("-", " ")
    unit = re.search(r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|[hms])(?:\s+and\s+a\s+half)?$", t)
    assert unit is not None
    scale = {"s": 1, "m": 60, "h": 3600}[unit[1][0]]
    if "quarter" in t:
        n = 0.75 if "three" in t else 0.25
    elif t.startswith("half"):
        n = 0.5
    else:
        word = re.match(r"a couple of|couple of|[\d.]+|(?:twenty|thirty|forty|fifty) [a-z]+|[a-z]+", t)[0]  # type: ignore[index]
        tens, _, ones = word.partition(" ")
        if "couple" in word:
            n = 2.0
        elif word in ("a", "an"):
            n = 1.0
        else:
            n = float(_NUM_WORDS.get(tens, tens)) + _NUM_WORDS.get(ones, 0)
        if "and a half" in t:
            n += 0.5
    return n * scale


def lengths(text: str) -> list[tuple[int, int, int]]:
    """Every length of time in ``text``: (where it starts, where it ends, its seconds)."""
    out = []
    for m in _LENGTH.finditer(text):
        try:
            seconds = sum(_one_amount(p[0]) for p in re.finditer(_AMOUNT, m[0], re.I))
        except (ValueError, AssertionError):
            continue
        out.append((m.start(), m.end(), round(seconds)))
    return out


def seconds_from_now(value: object) -> int | None:
    """"in 10 minutes", "10m", "+90 seconds" -> how long from now; None for a time of day."""
    text = " ".join(str(value or "").split())
    m = re.match(r"(?i)^(?:in|after|\+)?\s*(.+?)(?:\s+(?:from now|time|later))?[.!]?$", text)
    found = lengths(m[1]) if m else []
    return found[0][2] if m and len(found) == 1 and found[0][:2] == (0, len(m[1])) else None


_NAMED_TIMER = re.compile(
    _LEAD
    + r"(?:(?:set|start|make|put on|run|begin|create|give me)\s+)?(?:(?:me\s+)?(?:a|an|the|my)\s+)?(?:new\s+)?(?:\x00[\s-]+)?"
    + r"(?P<pre>[A-Za-z][\w' -]{1,30}?\s+)??timer(?:\s+(?:for|of|at)\s+\x00)?"
    + r"(?:\s*,?\s*(?:and\s+)?(?:called|named|labell?ed|call it|name it|for|to)\s+(?:the\s+|my\s+)?(?P<label>[^.?!,\x00]{2,60}?))?"
    + r"(?:\s*,?\s*(?:for|of)?\s*\x00)?(?:\s*,?\s*(?:please|for me|now))*[\s.!?]*$",
    re.I,
)
_THEN_MORE = re.compile(r"(?i)\b(?:and|then)\s+(?:then\s+)?(?:open|play|tell|start|set|remind|send|write|make|turn|close|show|find|check|read|go)\b")


@dataclass(frozen=True)
class Alarm:
    at: datetime
    label: str = ""
    passed_today: bool = False  # they said today, but that time had gone: it's tomorrow
    small_hours: bool = False  # "tomorrow" said after midnight: the morning that's coming

    def line(self, now: datetime) -> str:
        if self.passed_today:
            return f"{spoken_time(self.at)} has already gone today, so it's set for tomorrow."
        if self.small_hours:
            hours = round((self.at - now).total_seconds() / 3600)
            return f"Alarm set for {spoken_time(self.at)} this morning, in about {hours} hour{'s' if hours != 1 else ''}."
        day = "today" if self.at.date() == now.date() else "tomorrow" if self.at.date() == (now + timedelta(days=1)).date() else self.at.strftime("%A")
        return f"Alarm set for {spoken_time(self.at)} {day}."


@dataclass(frozen=True)
class Timer:
    seconds: int
    label: str = ""
    reminder: bool = False  # "remind me in 10 minutes to stretch"

    def line(self) -> str:
        if self.reminder:
            return f"I'll remind you in {spoken_span(self.seconds)}."
        return f"Timer set: {spoken_span(self.seconds)}."


def spoken_time(at: datetime) -> str:
    return at.strftime("%I:%M %p").lstrip("0")


def spoken_span(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if mins:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    if secs and not hours:
        parts.append(f"{secs} second{'s' if secs != 1 else ''}")
    return " and ".join(parts)


def alarm_request(text: str, now: datetime | None = None) -> Alarm | None:
    """When to ring for "set an alarm for 7am tomorrow", else None (anything more goes to the model)."""
    now = now or datetime.now()
    m = _ALARM.match(" ".join(text.split()))
    if not m:
        return None
    h, mins = int(m.group("h")), int(m.group("m") or 0)
    ampm = (m.group("ampm") or "").replace(".", "").replace(" ", "").lower()
    part = (m.group("part") or "").lower()
    day = (m.group("day") or m.group("day2") or ("tomorrow" if m.group("pre") else "")).lower()
    if day == "tonight" and not ampm:
        ampm = "pm"
    if not ampm and part:
        ampm = "am" if part == "morning" else "pm"
    if not (0 <= h <= 23 and 0 <= mins <= 59) or (ampm and not 1 <= h <= 12):
        return None
    if ampm == "pm" and h < 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    choices = [h] if ampm or h > 12 or h == 0 else [h, h + 12 if h < 12 else h - 12]
    # Past midnight, "tomorrow at 6:30" means the morning that's coming, not the day after.
    small_hours = day == "tomorrow" and now.hour < 5 and (ampm == "am" or (not ampm and h < 12))
    if small_hours:
        day = "today"
    base = now.date() + timedelta(days=1) if day == "tomorrow" else now.date()
    candidates = []
    for hour in choices:
        at = datetime.combine(base, datetime.min.time()).replace(hour=hour % 24, minute=mins)
        if day != "tomorrow" and at <= now:
            at += timedelta(days=1)
        candidates.append(at)
    # "Alarm for 7" with no am/pm: the next 7 o'clock, morning first when it's tomorrow.
    at = min(candidates) if day != "tomorrow" else candidates[0]
    passed = day == "today" and at.date() != now.date() and not small_hours
    if small_hours and at.date() != now.date():
        small_hours = False  # that time has already gone this morning too: it really is tomorrow
    return Alarm(at=at, label=(m.group("label") or "").strip(), passed_today=passed, small_hours=small_hours)


_SPAN = r"(?P<n>\d+(?:\.\d+)?|an?|half an?|" + _NUMS + r")\s*(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)"
_WORDS = _NUM_WORDS
_REMIND_IN = re.compile(
    _LEAD
    + r"remind me\s+(?:(?:in|after)\s+" + _SPAN + r"\s+(?:to|that|about)\s+(?P<label>[^?!]{2,80}?)"
    + r"|(?:to|that|about)\s+(?P<label2>[^?!]{2,80}?)\s+(?:in|after)\s+" + _SPAN.replace("?P<n>", "?P<n2>").replace("?P<unit>", "?P<unit2>") + r")"
    + r"[\s.!?]*$",
    re.I,
)
_REMIND_AT = re.compile(
    _LEAD + r"remind me\s+(?:at\s+)?(?P<when>.+?)\s+(?:to|that|about)\s+(?P<label>[^?!]{2,80}?)[\s.!?]*$", re.I
)


def _seconds(raw: str, unit: str) -> int:
    raw, unit = raw.lower(), unit.lower()
    n = 0.5 if raw.startswith("half") else 1.0 if raw in ("a", "an") else float(_WORDS.get(raw, raw))
    return int(n * (1 if unit.startswith("s") else 3600 if unit.startswith("h") else 60))


def reminder_request(text: str, now: datetime | None = None) -> Timer | Alarm | None:
    """'Remind me in 10 minutes to stretch' -> a Timer; 'remind me at 5pm to call mum' -> an
    Alarm with that label. Each rings once."""
    t = " ".join(text.split())
    if m := _REMIND_IN.match(t):
        raw, unit = (m.group("n"), m.group("unit")) if m.group("n") else (m.group("n2"), m.group("unit2"))
        seconds = _seconds(raw, unit)
        label = (m.group("label") or m.group("label2") or "").strip()
        if 1 <= seconds <= 24 * 3600 and label:
            return Timer(seconds=seconds, label=label, reminder=True)
        return None
    if m := _REMIND_AT.match(t):
        a = alarm_request(f"set an alarm for {m.group('when')}", now)
        if a is not None:
            return Alarm(at=a.at, label=m.group("label").strip(), passed_today=a.passed_today)
    return None


_CANCEL = re.compile(
    _LEAD + r"(?:cancel|delete|remove|turn off|stop|get rid of)\s+(?:my\s+|the\s+)?" + _TIME
    + r"\s+alarm(?:\s+(?:for\s+)?(?:tomorrow|today|this morning))?[\s.!?]*$",
    re.I,
)


_LIST = re.compile(
    _LEAD + r"(?:what|which|list|show me|tell me)?\s*(?:are\s+)?(?:my\s+)?(?:alarms|timers)(?:\s+(?:do i have|have i got|are set|are on))?"
    r"|(?:do i have|have i got|are there) (?:any )?(?:alarms|timers)(?: set| on)?" + r"[\s.!?]*$",
    re.I,
)


def list_request(text: str) -> bool:
    """'What alarms do I have?', 'list my alarms', 'do I have any timers?'"""
    t = " ".join(text.split())
    return bool(_LIST.match(t)) or bool(re.match(r"(?i)^\W*(?:pyxi,?\s+)?what alarms do i have\b", t))


def cancel_request(text: str) -> str | None:
    """'Cancel my 6:30 alarm' -> '06:30' (24-hour, or '6:30' with no am/pm: either half of the day)."""
    m = _CANCEL.match(" ".join(text.split()))
    if not m:
        return None
    h, mins = int(m.group("h")), int(m.group("m") or 0)
    ampm = (m.group("ampm") or "").replace(".", "").replace(" ", "").lower()
    if ampm == "pm" and h < 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    if not (0 <= h <= 23 and 0 <= mins <= 59):
        return None
    return f"{h:02d}:{mins:02d}" if ampm or h > 12 else f"{h}:{mins:02d}"


def _named_timer(said: str) -> Timer | None:
    """"Set a ten minute timer called pasta", "start a pasta timer for 1 hour and 20 minutes".
    Live, 25 December: the first went to the model, which said "Setting a 10 minute timer" and
    saved an alarm for nine in the morning."""
    found = lengths(said)
    if len(found) != 1:
        return None
    at, end, seconds = found[0]
    # ("set a ten minute timer": the "a" is the timer's, not the length's)
    m = _NAMED_TIMER.match(said[:at] + "\x00" + said[end:])
    if not m or not 1 <= seconds <= 24 * 3600:
        return None
    pre = (m["pre"] or "").strip()
    if re.fullmatch(r"(?i)(?:good|better|best|what|which|how|is|does|long|other|count\w*)(?:\s.*)?", pre):
        pre = ""
    label = (m["label"] or "").strip(" '\"") or pre
    return Timer(seconds=seconds, label=label[:1].upper() + label[1:])


def timer_request(text: str) -> Timer | None:
    said = " ".join(text.split())
    if _POMODORO.match(said):
        return Timer(seconds=25 * 60, label="Pomodoro, take a 5 minute break")
    if _THEN_MORE.search(said):
        return None  # a timer and something else: the model does both
    m = _TIMER.match(said)
    if not m:
        return _named_timer(said)
    raw = (m.group("n") or m.group("n2") or "").lower()
    unit = (m.group("unit") or m.group("unit2") or "").lower()
    n = 0.5 if raw.startswith("half") else 1.0 if raw in ("a", "an") else float(_NUM_WORDS.get(raw, raw))
    scale = 1 if unit.startswith("s") else 3600 if unit.startswith("h") else 60
    seconds = int(n * scale)
    if not 1 <= seconds <= 24 * 3600:
        return None
    # "Start a 25 minute focus timer": live, 24 December, it was not taken for a timer, and Pyxi
    # said it doesn't run them.
    kind = re.search(_KIND, said, re.I)
    label = (m.group("label") or "").strip() or (f"{kind.group(0).capitalize()} time" if kind and kind.group(0).lower() != "countdown" else "")
    return Timer(seconds=seconds, label=label)
