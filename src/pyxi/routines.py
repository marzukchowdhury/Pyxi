"""Routines: things Pyxi does on a schedule while it's running ("every weekday at 9, check my
email for anything from my professor and tell me").

A routine is a task and a schedule. When it's due and Pyxi isn't busy, Pyxi runs the task as
an ordinary turn, so it uses the same tools, approvals and daily budget as anything you ask.
A routine can also be a one-off on a date (``on``), a plain reminder that shows a notification
without a model call (``kind="remind"``), or one of Pyxi's own quiet checks (``kind="returns"``,
the daily look for new orders). Routines are saved in ``.pyxi/routines.json``. They only run while Pyxi is open; this is not a
cloud service.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Days = Literal["every day", "weekdays", "weekends", "mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def new_id() -> str:
    """A routine's id. Made before the routine when the plan has to be asked first whether one
    more may be made (pyxi/tastes.py), so the same id is the one that is asked about and kept."""
    return "rt_" + secrets.token_hex(3)


_FILLER = frozenset(
    ("a", "an", "the", "my", "to", "for", "about", "of", "on", "at", *tuple(f"{w}{s}" for w in ("reminder", "alarm", "routine") for s in ("", "s")))
)

_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_A_DAY = re.compile(
    r"(?i)\b(tomorrow|(?:day|days|week|weeks) before|the (?:day|night|week) before|in (?:a|\w+) (?:days?|weeks?|months?)|"
    r"(?:next|this) (?:week|month|mon|tue|wed|thu|fri|sat|sun)\w*|on (?:the )?\d{1,2}(?:st|nd|rd|th)?\b|"
    rf"\d{{1,2}}(?:st|nd|rd|th)? (?:of )?{_MONTHS}\b|{_MONTHS} \d{{1,2}}\b|\d{{4}}-\d\d-\d\d)"
)
_REPEATS = re.compile(
    r"(?i)\b(every|each|daily|weekly|weekdays?|weekends?|mornings|evenings|nights|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)days)\b"
)


def names_a_day(words: str) -> bool:
    """Does it name one day ("two days before", "tomorrow", "14 January")?"""
    return bool(_A_DAY.search(words)) and not _REPEATS.search(words)


_DATED_DAY = re.compile(
    rf"(?i)\b((?:mon|tues|wednes|thurs|fri|satur|sun)day)(,? (?:the )?)(\d{{1,2}})((?:st|nd|rd|th)? (?:of )?)({_MONTHS})\b(,? \d{{4}}\b)?"
)


def right_weekdays(text: str, now: datetime | None = None) -> str:
    """ "Wednesday 14 January" as the calendar has it. Live, 24 December: a reminder was saved
    and read out with the wrong day, for a date that was right."""
    now = now or datetime.now()

    def fix(m: re.Match[str]) -> str:
        month = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec").index(m.group(5)[:3].lower()) + 1
        try:
            year = int(m.group(6).strip(" ,")) if m.group(6) else now.year
            day = datetime(year, month, int(m.group(3)))
            if not m.group(6) and day.date() < now.date():
                day = day.replace(year=year + 1)
        except ValueError:
            return m.group(0)
        return f"{day:%A}" + m.group(0)[len(m.group(1)) :]

    return _DATED_DAY.sub(fix, text)


def asked_once(words: str) -> bool:
    """ "Remind me at 6 to call mum" is one reminder, not one every day."""
    return bool(re.search(r"(?i)\bremind", words)) and not _REPEATS.search(words)


class Routine(BaseModel):
    id: str = Field(default_factory=new_id)
    task: str
    days: list[str] = Field(default_factory=lambda: ["every day"])
    time: str | None = None  # "HH:MM", local time
    every_minutes: int | None = None  # instead of a time of day
    enabled: bool = True
    created_at: float = Field(default_factory=lambda: datetime.now().timestamp())
    last_run: float | None = None
    next_run: float = 0.0
    on: str | None = None  # "YYYY-MM-DD": runs once on that day, then goes away
    kind: Literal["turn", "remind", "returns", "job", "alarm"] = "turn"
    message: str | None = None  # what a "remind" routine shows
    key: str | None = None  # so the same reminder is never set twice
    # kind="job": a teammate's job started straight away when due, with no model turn in
    # between ({"agent": "scout", "task": ..., "kind": "checkin", "start_url": ...}).
    job: dict[str, Any] | None = None

    def day_set(self) -> set[int]:
        out: set[int] = set()
        for d in self.days:
            d = d.lower().strip()
            if d == "every day":
                out |= set(range(7))
            elif d == "weekdays":
                out |= set(range(5))
            elif d == "weekends":
                out |= {5, 6}
            elif d[:3] in DAY_NAMES:
                out.add(DAY_NAMES.index(d[:3]))
        return out or set(range(7))

    def describe(self) -> str:
        if self.on:
            day = datetime.fromisoformat(self.on)
            year = f" {day.year}" if day.year != datetime.now().year else ""
            return f"on {day:%a} {day.day} {day:%b}{year} at {self.time or '09:00'}"
        if self.every_minutes:
            m = self.every_minutes
            when = (
                f"every {m // 60} hours"
                if m % 60 == 0 and m >= 120
                else "every hour"
                if m == 60
                else f"every {m} minutes"
            )
        else:
            days = ", ".join(self.days) if self.days != ["every day"] else "every day"
            when = f"{days} at {self.time}"
        return when

    def compute_next(self, now: datetime) -> float:
        if self.every_minutes:
            base = datetime.fromtimestamp(self.last_run) if self.last_run else now
            nxt = base + timedelta(minutes=self.every_minutes)
            return max(nxt, now + timedelta(seconds=30)).timestamp()
        hh, mm = (int(x) for x in (self.time or "09:00").split(":"))
        if self.on:
            at = datetime.fromisoformat(self.on).replace(hour=hh, minute=mm)
            return max(at, now + timedelta(seconds=30)).timestamp()
        days = self.day_set()
        for offset in range(0, 8):
            day = (now + timedelta(days=offset)).replace(
                hour=hh, minute=mm, second=0, microsecond=0
            )
            if day.weekday() in days and day > now:
                return day.timestamp()
        return (now + timedelta(days=1)).timestamp()


def split_when(date: object, time: object) -> tuple[str | None, str | None]:
    """The one day something is for and its time, however they were written: a date of its own,
    or both in one ("2027-01-14T09:00"). Raises ValueError for a date that isn't one."""
    day, clock = str(date or "").strip(), str(time or "").strip()
    for text in (day, clock):
        if m := re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T ]+(\d{1,2}:\d{2})(?::\d{2})?.*)?$", text):
            on = datetime.fromisoformat(m.group(1)).date().isoformat()
            return on, m.group(2) or (clock if clock != text else None)
    if day:
        raise ValueError(day)
    return None, clock or None


def parse_time(text: str) -> str | None:
    """'9', '9:30', '9am', '6:15 pm', '6 p.m.', '18:00:00', 'noon' -> 'HH:MM'."""
    said = re.sub(r"^\s*at\s+", "", re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", text.lower()))
    said = {"noon": "12:00", "midday": "12:00", "midnight": "0:00"}.get(said.strip(), said)
    m = re.match(r"^\s*(\d{1,2})(?::(\d{2})(?::\d{2})?)?\s*(am|pm)?\s*$", said)
    if not m:
        return None
    h, mins, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ampm == "pm" and h < 12:
        h += 12
    if ampm == "am" and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= mins < 60):
        return None
    return f"{h:02d}:{mins:02d}"


class RoutineStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.items: list[Routine] = self._load()

    def _load(self) -> list[Routine]:
        try:
            return [
                Routine.model_validate(r) for r in json.loads(self.path.read_text(encoding="utf-8"))
            ]
        except (OSError, ValueError):
            return []

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps([r.model_dump() for r in self.items], indent=2), encoding="utf-8"
        )

    def add(
        self,
        task: str,
        *,
        days: list[str] | None = None,
        time: str | None = None,
        every_minutes: int | None = None,
        now: datetime | None = None,
        on: str | None = None,
        kind: str = "turn",
        message: str | None = None,
        key: str | None = None,
        job: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> Routine:
        now = now or datetime.now()
        if every_minutes is not None:
            every_minutes = max(
                15, min(int(every_minutes), 7 * 24 * 60)
            )  # no faster than every 15 minutes
            time = None
        else:
            time = parse_time(time or "") or "09:00"
        r = Routine(
            task=task.strip()[:500],
            days=days or ["every day"],
            time=time,
            every_minutes=every_minutes,
            on=on,
            kind=kind,  # type: ignore[arg-type]
            message=message,
            key=key,
            job=job,
            **({"id": id} if id else {}),
        )
        r.next_run = r.compute_next(now)
        self.items.append(r)
        self.save()
        return r

    def remove(self, ref: str) -> Routine | None:
        ref = ref.strip().lower()
        hit = next((r for r in self.items if r.id == ref), None) or next(
            (r for r in self.items if ref and ref in r.task.lower()), None
        )
        if hit:
            self.items.remove(hit)
            self.save()
        return hit

    def matching(self, ref: str) -> list[Routine]:
        """The ones a person means: by id, by a run of words in it, else by all of their words in
        any order ("my biology reminder" is "Reminder: Biology 101 assignment due...")."""
        ref = " ".join(ref.lower().split())
        if not ref:
            return []
        if hit := [r for r in self.items if r.id == ref]:
            return hit
        if hit := [r for r in self.items if ref in r.task.lower()]:
            return hit
        words = set(re.findall(r"\w+", ref)) - _FILLER
        if not words:  # "cancel my reminder": all there are
            return list(self.items)
        return [r for r in self.items if words <= set(re.findall(r"\w+", f"{r.task} {r.describe()}".lower()))]

    def due(self, now: datetime | None = None) -> list[Routine]:
        ts = (now or datetime.now()).timestamp()
        return [r for r in self.items if r.enabled and r.next_run and r.next_run <= ts]

    def has_key(self, key: str) -> bool:
        return any(r.key == key for r in self.items)

    def mark_ran(self, r: Routine, now: datetime | None = None) -> None:
        now = now or datetime.now()
        if r.on:  # a one-off is done once it has run
            if r in self.items:
                self.items.remove(r)
            self.save()
            return
        r.last_run = now.timestamp()
        r.next_run = r.compute_next(now)
        self.save()

    def skip(self, r: Routine, now: datetime | None = None) -> None:
        """Due, but not run (the plan does not allow it): it waits for its next time, and no
        run is written down. A one-off has no next time, so it is switched off and kept."""
        now = now or datetime.now()
        if r.on:
            r.enabled = False
        elif r.every_minutes:
            r.next_run = (now + timedelta(minutes=r.every_minutes)).timestamp()
        else:
            r.next_run = r.compute_next(now)
        self.save()

    def public(self) -> list[dict]:
        return [
            {
                "id": r.id,
                "task": r.task,
                "when": r.describe(),
                "next_run": r.next_run,
                "last_run": r.last_run,
                "enabled": r.enabled,
                "kind": r.kind,
            }
            for r in sorted(self.items, key=lambda r: r.next_run)
        ]
