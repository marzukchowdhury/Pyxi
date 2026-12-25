"""The first-run tour: the firefly shows a new user around, once, on their own desktop.

The overlay plays it (desktop/src/renderer/src/overlay/onboarding); this is the brain's half:

* **when it runs**: a marker file, ``onboarding.json``, in the data folder. No marker means the
  tour has never been seen, which is true of a new install and of anyone updating from a
  version that had no tour. Finished, skipped or ended for age: never again by itself. A tour
  that broke off (an error, the app closed) is tried again on the next start, twice at most.
  Someone who needs an invite code is asked for it first, before any of that: the brain
  restarts when the code works, so that step is not yet a try, and the tour starts when the
  brain is back (joined now, so the code is not asked for again).
  "Replay the tour" in Settings plays it again without touching the marker.
* **what it keeps**: the name, email, date of birth and postal code go into the saved details
  Pyxi already keeps for forms and bookings (booking.py, ``profile.json``). What to call them,
  what they like and what they mostly use the PC for become memories, worded for the chat
  model ("Call them Sam.") and always in its prompt (:func:`memories_for`). The postal code is
  in its prompt too (:func:`basics`), so "near me" is their own neighbourhood. All of it stays
  on this PC; nothing here talks to any server.
* **a look around, if they say so**: before they are asked to tick anything, the tour offers
  to look at this PC instead (:mod:`pyxi.knowthem`: the same look, the same rules). What it
  picked up is on the "about you" card, each with a tick, and only what is left ticked is kept.
* **Google and the browser**: connecting Google shows at once what is left of their day, on
  this PC only. Pyxi's browser extension is one press and one paste (browsersetup.quick).
* **one voice**: the tour's lines are spoken only once this PC has what it needs to think
  (an account, an invite code or a key of its own). Before that they are shown, not spoken:
  the voice on this PC would say the first lines and another voice the rest
  (:func:`handle`, ``say``).
* **the first question**: what they ask in the "point me at something" step goes to the model
  with a note (:data:`FIRST_ANSWER`): two short sentences, one mark at most.
* **children**: Pyxi is for people of :data:`MIN_AGE` and over (docs/PRIVACY.md, Children). A
  date of birth below that stores nothing at all and ends the tour.

The messages (``{"type": "onboarding", "action": ...}`` in, ``{"type": "onboarding",
"event": ...}`` out) are typed in desktop/src/renderer/src/shared/protocol.ts.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from pyxi import booking

log = logging.getLogger(__name__)

FILE = "onboarding.json"
VERSION = 1
MAX_RETRIES = 2  # a tour that broke off is offered again on the next two starts
MIN_AGE = 13  # docs/PRIVACY.md, "Children"
CODE_STEP = "code"  # before the tour, for someone who needs an invite code: not yet a try
STEPS = (CODE_STEP, "arrival", "talk", "screen", "about", "google", "browser", "demos", "landing")
ENDED = ("finished", "skipped", "underage")  # never shown again by itself
TALK_STEP_S = 120.0  # how long the "say hello" step may take their words for itself
SCREEN_STEP_S = 180.0  # how long the "point me at something" step waits for their question
# Goes to the model after their first question, in brackets as Pyxi's other guided requests
# are. Live, 1 December: "What is this?" over a browser's start page got a five-point cue
# card and 35 seconds of speech, in the middle of the tour. (Its words are chosen so that
# none of the brain's own readings of a request fire on them: tests/test_onboarding.py.)
FIRST_ANSWER = (
    "(The welcome tour: this is the first thing they have ever asked you, and the tour moves "
    "to its next step after your answer. Answer in two short sentences, about 25 words in "
    "all: what it is, then one thing worth knowing about it. You may point at it once. No cue "
    "card, no drawing, no list, no search. End on a statement: no question and no offer of "
    "more.)"
)

SCOPE = "agent:pyxi"
CALL_KEY = "what to call them"
LIKES_KEY = "things they like"
USE_KEY = "main use of this PC"
KEYS = (CALL_KEY, LIKES_KEY, USE_KEY)
# What Pyxi picked up by itself, with their OK (pyxi/knowthem.py): these keys, or numbered ones.
PICKED_UP = ("busy with", "apps they use most", "what opens their files", "languages they use")
MOST_PICKED_UP = 8
USES = {
    "study": "Mostly uses this PC for study.",
    "work": "Mostly uses this PC for work.",
    "creating": "Mostly uses this PC for creating things.",
    "everything": "Uses this PC for a bit of everything.",
}
# The fields of the saved details the tour may fill in.
PROFILE_FIELDS = ("first_name", "last_name", "email", "date_of_birth", "postal_code")

_EMAIL = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")
_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
# Postal codes, checked lightly (validate.ts has the same four): Canada's "A1A 1A1", a US ZIP
# or ZIP+4, a UK postcode, and otherwise anything short made of letters, digits, spaces and
# hyphens, since every country writes its own.
_POSTAL_CA = re.compile(r"^([A-Z]\d[A-Z]) ?(\d[A-Z]\d)$")
_POSTAL_US = re.compile(r"^\d{5}(-\d{4})?$")
_POSTAL_UK = re.compile(r"^([A-Z]{1,2}\d[A-Z\d]?) ?(\d[A-Z]{2})$")
_POSTAL_ANY = re.compile(r"^[A-Z0-9](?:[A-Z0-9 -]{1,8})[A-Z0-9]$")


# ------------------------------------------------------------------ small checks
def clean_text(value: Any, limit: int) -> str:
    """One line of plain text: no line breaks or control characters, no runs of spaces."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(value or ""))
    return " ".join(text.split())[:limit].strip()


def valid_email(text: str) -> bool:
    return bool(_EMAIL.match(text)) and len(text) <= 200


def postal_code(text: Any) -> str:
    """A postal code as it is written ('v3j1x1' -> 'V3J 1X1'), or '' when it isn't one."""
    code = " ".join(str(text or "").upper().split())
    if m := _POSTAL_CA.match(code) or _POSTAL_UK.match(code):
        return f"{m.group(1)} {m.group(2)}"
    if _POSTAL_US.match(code):
        return code
    return code if _POSTAL_ANY.match(code) else ""


def parse_birthday(text: str) -> date | None:
    """'2001-04-23' (as the tour sends it) to a date; None when it isn't a real one."""
    m = _DATE.match(str(text or "").strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def age_on(born: date, today: date) -> int:
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def birthday_problem(text: str, today: date) -> str | None:
    """Why this date of birth can't be right, or None."""
    born = parse_birthday(text)
    if born is None:
        return "That date doesn't look right."
    if born >= today:
        return "A date of birth is in the past."
    if born.year < 1900:
        return "That year looks too far back."
    return None


def join_words(words: list[str]) -> str:
    """'football', 'football and cooking', 'football, cooking and films'."""
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def memories_for(store: Any, query: str, k: int = 6) -> list[Any]:
    """What goes under "Things you remember about the user" for this request: what they told
    Pyxi in the tour (their name, what they like, what the PC is for), always, then whatever
    else matches their words. A search alone left "Call them Sam." out of every request that
    didn't happen to share a word with it."""
    basics = [m for m in store.all(SCOPE, 200) if m.key in KEYS]
    basics.sort(key=lambda m: KEYS.index(m.key))
    picked = [m for m in store.all(SCOPE, 200) if m.key.startswith(PICKED_UP)]
    picked.sort(key=lambda m: (next(i for i, k in enumerate(PICKED_UP) if m.key.startswith(k)), m.key))
    basics += picked[:MOST_PICKED_UP]
    have = {m.key for m in basics}
    return basics + [m for m in store.search(SCOPE, query, k) if m.key not in have]


def basics(brain: Any) -> list[tuple[str, str]]:
    """What Pyxi already knows about the person outside its memories, each with where it
    came from: (the fact, the place). Their first name from the details they saved (the tour
    writes it there too), and where they are and what money they use from this PC's clock.

    Live, 1 December: "do you know my name?" got "Not yet. I don't have your name saved",
    after a lookup of the memories alone, which were empty. The name was in the saved
    details all along. Never the email address or the date of birth: those are said to be
    saved, and are given to a model only by the task that needs them."""
    from pyxi import booking, localzone, weather

    out: list[tuple[str, str]] = []
    try:
        profile = booking.load(brain.settings.data_dir)
    except Exception:
        profile = {}
    if first := str(profile.get("first_name") or "").strip():
        out.append((f"Their first name is {first}.", "their saved details"))
    code = postal_code(profile.get("postal_code"))
    if code:
        # Their own neighbourhood, where the clock only knows the time zone's big city (all of
        # British Columbia is "Vancouver" to it).
        out.append(
            (
                f"They are near postal code {code}: for 'near me', 'nearby', places, shops, "
                "weather and delivery, search near that postal code.",
                "their saved details",
            )
        )
    try:
        city = weather.city_of(localzone.local_zone())
    except Exception:
        city = ""
    if city and code:
        out.append(
            (
                f"Their time zone is {city}'s, so that is the region: the postal code says where in it.",
                "this PC's clock",
            )
        )
    elif city:
        out.append((f"They are in or near {city}.", "this PC's clock"))
    return out


def where_they_are(brain: Any) -> str:
    """Their postal code, when they saved one: the closest thing Pyxi knows to where they
    are, for a search "near me". '' when there is none (the time zone's city is all there is)."""
    from pyxi import booking

    try:
        return postal_code(booking.load(brain.settings.data_dir).get("postal_code"))
    except Exception:
        return ""


def known_about_them(brain: Any) -> str:
    """Everything Pyxi keeps about the person, by where it is kept, for "what do you know
    about me?". The email address and date of birth are named as saved, never shown."""
    from pyxi import booking

    lines = [f"- {fact} (from {where})" for fact, where in basics(brain)]
    try:
        profile = booking.load(brain.settings.data_dir)
    except Exception:
        profile = {}
    shown = ("first_name", "postal_code")  # said above, in the basics
    kept = [booking.FIELDS[k].lower() for k in profile if k not in shown and k in booking.FIELDS]
    if kept:
        lines.append(f"- Saved details for bookings and forms: {join_words(kept)} (kept on this PC; you are not shown them here).")
    try:
        if brain.connectors.google.connected():
            lines.append("- Their Google account is connected (calendar, docs and sheets).")
    except Exception:
        pass
    return "\n".join(lines)


# ------------------------------------------------------------------ the marker
def load(data_dir: Path) -> dict[str, Any]:
    try:
        raw = json.loads((data_dir / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write(data_dir: Path, state: dict[str, Any]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / FILE).write_text(json.dumps(state, indent=2), encoding="utf-8")


def due(data_dir: Path) -> bool:
    """Should the tour play by itself at this start? Never with PYXI_TOUR=0 (checks and
    recordings that start Pyxi on an empty data folder); "Replay the tour" still plays it."""
    if os.environ.get("PYXI_TOUR", "1") == "0":
        return False
    state = load(data_dir)
    if state.get("status") in ENDED:
        return False
    try:
        attempts = int(state.get("attempts") or 0)
    except (TypeError, ValueError):
        attempts = 0
    return attempts <= MAX_RETRIES


class Tour:
    """One brain's tour: the marker, the step it is on, and what it saves."""

    def __init__(
        self, data_dir: Path, memory: Any, needs_code: Callable[[], bool] | None = None
    ) -> None:
        self.data_dir = Path(data_dir)
        self.memory = memory
        # Does this install need an invite code (not in the beta, no AI key of its own)?
        self.needs_code = needs_code or (lambda: False)
        self.counted = False  # this run has been written to the marker as a try
        self.active = False
        self.replay = False
        self.step: str | None = None
        self.step_at = 0.0  # when the overlay last said which step it is on
        self.asked = False  # the "point me at something" step has had its question
        self.found: list[Any] = []  # what the look around picked up, until they decide

    # -------------------------------------------------------------- when it runs
    def due(self) -> bool:
        return due(self.data_dir)

    def speaks(self) -> bool:
        """Are the tour's lines spoken? Not before this PC can think (no account, no invite
        code, no key of its own): until then only the voice on this PC could say them, and
        after the sign-in the voice would change in the middle of the tour. Shown, not
        spoken, keeps it to one voice. Someone who goes on without signing in gets a silent
        tour, until an account exists."""
        return not self.needs_code()

    def first_question(self, text: Any) -> str | None:
        """Their question in the "point me at something" step, once: their words with the
        note that keeps the answer short (:data:`FIRST_ANSWER`). None: not that moment, so
        the words are an ordinary request."""
        words = clean_text(text, 400)
        waiting = self.active and self.step == "screen" and not self.asked
        if not words or not waiting or time.monotonic() - self.step_at > SCREEN_STEP_S:
            return None
        self.asked = True
        return f"{words}\n\n{FIRST_ANSWER}"

    def listening_for_hello(self) -> bool:
        """In the "say hello" step, and recently: an overlay that went away mid-tour must not
        leave every later question answered by a tour nobody is watching."""
        return self.active and self.step == "talk" and time.monotonic() - self.step_at < TALK_STEP_S

    def start(self, *, replay: bool = False, code: bool = False) -> bool:
        """The overlay is about to play it. False: not this time (it has been seen). Asked for
        again while it plays (the overlay was rebuilt: a monitor plugged in), it starts over
        and counts as the same try.

        ``code``: the overlay would ask for the invite code first. Only when this install
        needs one; then the tour opens on that step and is not a try yet. A code that works
        restarts the brain, and that must not look like a tour that broke off: the marker is
        written when the tour itself begins (:meth:`enter`), or when it ends."""
        code = code and not replay and self.needs_code()
        if replay:
            self.counted = True  # a replay never counts
        else:
            if not self.active:
                if not self.due():
                    return False
                self.counted = False
            if not code:
                self._count()
        self.active, self.replay, self.asked = True, replay, False
        self.step = CODE_STEP if code else STEPS[1]
        self.step_at = time.monotonic()
        return True

    def start_sign_in(self) -> bool:
        """Only the sign-in step, for someone who signed out (or whose sign-in ran out) after
        the tour was over. Like a replay, it never touches the marker. False: this install
        does not need to sign in, or the tour itself is playing."""
        if self.active or not self.needs_code():
            return False
        self.counted = True
        self.active, self.replay = True, True
        self.step, self.step_at = CODE_STEP, time.monotonic()
        return True

    def _count(self) -> None:
        """Write this run to the marker as a try, once."""
        if self.counted:
            return
        self.counted = True
        state = load(self.data_dir)
        state.update(
            version=VERSION,
            status="started",
            attempts=int(state.get("attempts") or 0) + 1,
            at=time.time(),
        )
        _write(self.data_dir, state)

    def enter(self, step: str) -> None:
        if self.active and step in STEPS:
            if step != CODE_STEP:
                self._count()  # past the invite code: the tour itself has begun
            if step != self.step:
                self.asked = False
            self.step, self.step_at = step, time.monotonic()

    def finish(self, how: str) -> None:
        """``finished`` or ``skipped`` (never again), ``underage`` (never again, nothing kept),
        anything else is a tour that broke off: it stays due for the next start."""
        was_active, replay = self.active, self.replay
        self.active, self.replay, self.step = False, False, None
        self.found = []
        if not was_active:
            return
        state = load(self.data_dir)
        if replay and state.get("status") in ENDED and how != "underage":
            return  # a replay never changes how the first tour ended
        if how not in ENDED:
            self._count()  # it broke off in the invite code step: that is a try too
            state = load(self.data_dir)
        state.update(version=VERSION, status=how if how in ENDED else "failed", at=time.time())
        _write(self.data_dir, state)

    # -------------------------------------------------------------- what it keeps
    def save(self, details: dict[str, Any], *, today: date | None = None) -> dict[str, Any]:
        """Keep what they told the tour. Returns what the overlay needs to say: ``underage``
        (nothing was kept and the tour is over), ``errors`` per field that was left out, and
        ``saved``, the names of what was kept."""
        today = today or date.today()
        name = clean_text(details.get("name"), 40)
        email = clean_text(details.get("email"), 200)
        birthday = clean_text(details.get("date_of_birth"), 12)
        typed_code = clean_text(details.get("postal_code"), 20)
        raw_likes = details.get("likes")
        likes: list[str] = []
        for item in raw_likes if isinstance(raw_likes, list) else []:
            word = clean_text(item, 40).strip(".,;")
            if word and word.lower() not in {w.lower() for w in likes}:
                likes.append(word)
        likes = likes[:12]
        use = str(details.get("use") or "")

        errors: dict[str, str] = {}
        if birthday:
            problem = birthday_problem(birthday, today)
            born = parse_birthday(birthday)
            if problem or born is None:
                errors["date_of_birth"] = problem or "That date doesn't look right."
                birthday = ""
            elif age_on(born, today) < MIN_AGE:
                # A child: nothing they typed is kept, and the tour is over for good. (What an
                # earlier tour kept is left alone: on a shared PC that is somebody else's.)
                self.finish("underage")
                return {"ok": False, "underage": True, "errors": {}, "saved": []}
            else:
                birthday = born.isoformat()
        if email and not valid_email(email):
            errors["email"] = "That doesn't look like an email address."
            email = ""
        code = postal_code(typed_code)
        if typed_code and not code:  # left out, and nothing else is held up by it
            errors["postal_code"] = "That doesn't look like a postal code, so I left it out."

        saved: list[str] = []
        profile = booking.load(self.data_dir)
        wrote: list[str] = []
        if name and not (profile.get("first_name") or profile.get("last_name")):
            # What they asked to be called is the name on forms too, until they save another
            # in Settings. A name that is already saved there is never replaced by it.
            first, _, last = name.partition(" ")
            profile["first_name"] = first
            wrote.append("first_name")
            if last:
                profile["last_name"] = last
                wrote.append("last_name")
        typed = (("email", email), ("date_of_birth", birthday), ("postal_code", code))
        for key, value in typed:
            if value:  # an empty answer never replaces what is already there
                profile[key] = value
                wrote.append(key)
        if wrote:
            booking.save(self.data_dir, profile)
            saved += [k for k, _ in typed if k in wrote]

        from pyxi.memory_guard import why_sensitive

        likes = [w for w in likes if why_sensitive(f"{LIKES_KEY}: Likes {w}.") is None]
        notes = [
            (CALL_KEY, f"Call them {name}." if name else "", "name"),
            (LIKES_KEY, f"Likes {join_words(likes)}." if likes else "", "likes"),
            (USE_KEY, USES.get(use, ""), "use"),
        ]
        for key, content, label in notes:
            if not content:
                continue
            try:
                self.memory.remember(SCOPE, key, content)
                saved.append(label)
            except ValueError as exc:  # the memory guard: it looked like a secret
                log.info("the tour did not remember %s: %s", label, exc)
        if wrote:
            state = load(self.data_dir)
            state["wrote"] = sorted({*state.get("wrote", []), *wrote})
            _write(self.data_dir, state)
        return {"ok": not errors, "underage": False, "errors": errors, "saved": saved}

    def forget(self) -> int:
        """Delete what the tour kept: its three memories, and the saved details it filled in,
        the postal code among them (never a detail they saved themselves). Returns how many
        things went."""
        gone = sum(self.memory.forget(SCOPE, key) for key in KEYS)
        state = load(self.data_dir)
        wrote = [k for k in state.get("wrote", []) if k in PROFILE_FIELDS]
        if wrote:
            profile = booking.load(self.data_dir)
            kept = {k: v for k, v in profile.items() if k not in wrote}
            gone += len(profile) - len(kept)
            booking.save(self.data_dir, kept)
            state.pop("wrote", None)
            _write(self.data_dir, state)
        return gone

    def public(self) -> dict[str, Any]:
        return {"due": self.due(), "active": self.active}


# ------------------------------------------------------------------ the messages
async def _voice(brain: Any, hub: Any, line: str, text: str, *, speak: bool = True) -> None:
    """One of the tour's lines in Pyxi's own voice. The caption is drawn by the overlay either
    way, so no voice (they asked for quiet, the voice isn't ready, it failed) is just silence.
    ``speak`` False: the tour is not speaking yet (:meth:`Tour.speaks`), so no voice is asked
    for at all; the overlay holds the line for as long as it would have taken to say."""
    audio = None
    try:
        if speak and not brain._quiet():
            speech = await brain.tts.synthesize(text, None)
            audio = base64.b64encode(speech.wav).decode() if speech.wav else None
    except Exception as exc:  # the caption carries it
        log.info("the tour's voice failed: %s", exc)
    await hub.emit("onboarding", event="voice", line=line, text=text, audio=audio)


async def heard(tour: Tour, hub: Any, text: str, *, typed: bool = False) -> bool:
    """Their first words to Pyxi, in the tour's "say hello" step: the tour answers them (by
    name, at once), so they never become a question for the model. True when taken. ``typed``:
    they wrote it, so the tour does not say it can hear them."""
    if not tour.listening_for_hello():
        return False
    await hub.emit("onboarding", event="heard", text=clean_text(text, 200), **({"typed": True} if typed else {}))
    return True


async def spoken(tour: Tour, brain: Any, hub: Any, text: str, *, notes: bool = True) -> bool:
    """What the brain hands over when it has heard them (its ``heard_hook``). True: the tour
    took the words. In the "say hello" step it answers them itself (:func:`heard`). In the
    "point me at something" step they are their first question: it goes to the model with
    the note that keeps the answer short, and the turn runs here, inside the brain's own
    hearing, so the look at the screen that began when the keys went down is still the one
    it answers from. ``notes`` False: a scripted brain, which reads no notes."""
    if await heard(tour, hub, text):
        return True
    asked = tour.first_question(text) if notes else None
    if asked is None:
        return False
    brain._heard_text = text  # said, not typed (the brain's own hearing sets the same)
    await first_turn(brain, asked, clean_text(text, 400))
    return True


def own_words(text: str) -> str:
    """A request without the tour's note: what they themselves said."""
    return str(text or "").replace(FIRST_ANSWER, "").strip()


async def first_turn(brain: Any, asked: str, words: str, **more: Any) -> None:
    """The turn for their first question (``asked``: their ``words`` and the note). Afterwards
    the note is taken out of what the brain remembers of the conversation: it was for that
    one answer, and left there it would keep the next few answers short too."""
    try:
        await brain.turn(asked, shown=words, **more)
    finally:
        try:
            brain.history = [
                (own_words(said), reply) if isinstance(said, str) and FIRST_ANSWER in said else (said, reply)
                for said, reply in brain.history
            ]
        except (TypeError, ValueError):  # a history kept some other way: left as it is
            log.debug("the tour's note stays in the history", exc_info=True)


async def first_step(brain: Any) -> dict[str, bool]:
    """What the step before the tour offers, from the server's ``/api/config``: sign in with
    Google (``sign_in``), an invite code (``invite_codes``), or neither for now because the
    server could not be reached (``offline``). No account on this brain: the invite code."""
    account = getattr(brain, "account", None)
    if account is None:
        return {"sign_in": False, "invite_codes": True, "offline": False}
    reached = await account.config()
    return {
        "sign_in": bool(account.offered),
        "invite_codes": bool(account.invite_codes),
        "offline": not reached,
    }


def signed_in_as(brain: Any) -> dict[str, str]:
    """Their first name and email, when they signed in to Pyxi with Google."""
    who = getattr(getattr(brain, "account", None), "who", None)
    try:
        return dict(who()) if callable(who) else {}
    except Exception:
        return {}


async def _look_around(tour: Tour, brain: Any, hub: Any) -> None:
    """They pressed "Have a look" in the tour: look, and show what was picked up on its card.
    Whatever happens the card gets an answer, so the tour never waits on it."""
    from pyxi import knowthem

    knowthem.mark_offered(tour.data_dir)  # asked now: not offered again by itself after the tour
    try:
        found = await knowthem.look(brain)
    except Exception:
        log.info("the tour's look around failed", exc_info=True)
        found = []
    if tour.active:
        tour.found = found
        await hub.emit("onboarding", event="found", facts=[f.text for f in found])


async def _glimpse(brain: Any, hub: Any) -> None:
    """Google has just been connected: what is left of today, for the tour's card. It goes
    from Google to this PC and no further (no model, no voice)."""
    try:
        today = await brain.connectors.google.today()
    except Exception:
        log.info("the tour could not look at today's calendar", exc_info=True)
        return
    await hub.emit("onboarding", event="glimpse", today=today)


async def _browser(brain: Any, hub: Any, add: bool, key: str = "") -> None:
    from pyxi.companion import browsersetup

    if add and not await browsersetup.quick(brain, key):
        await hub.emit("onboarding", event="browser", connected=False, browsers=[])
    elif not add:
        await hub.emit("onboarding", event="browser", **await browsersetup.ways(brain))


def _leave_browser(brain: Any) -> None:
    from pyxi.companion import browsersetup

    browsersetup.end_quick(brain)


async def _know_them(brain: Any, after: float = 4.0) -> None:
    """Once the tour is over and the notch has settled, the offer to get to know them, once."""
    from pyxi import knowthem

    await asyncio.sleep(after)
    if line := await knowthem.get_to_know(brain, first=True):
        brain._speak(line)


async def handle(tour: Tour, brain: Any, hub: Any, msg: dict[str, Any]) -> None:
    """Everything the overlay (and Settings) sends about the tour."""
    from pyxi import knowthem

    action = msg.get("action")
    if action in ("start", "replay", "signin"):
        replay = action == "replay"
        only = action == "signin"  # signed out: the sign-in step by itself, not the tour
        if tour.start_sign_in() if only else tour.start(replay=replay, code=bool(msg.get("code"))):
            if tour.speaks():
                brain.warm_voice()  # so the first line can be spoken, if the voice is on this PC
            profile = booking.load(tour.data_dir)
            await hub.emit(
                "onboarding",
                event="start",
                replay=replay,
                code=tour.step == CODE_STEP,  # it opens by asking them to sign in (or for a code)
                only=only,
                # What the first step offers: "Continue with Google" when the server has
                # sign-in on, else the invite code, as before.
                **(await first_step(brain) if tour.step == CODE_STEP else {}),
                # What is already saved, so someone updating isn't asked for it twice.
                have={
                    **signed_in_as(brain),
                    **{
                        k: profile[k]
                        for k in ("first_name", "email", "date_of_birth", "postal_code")
                        if k in profile
                    },
                },
                # May the tour offer to look around this PC? Not before there is a model to
                # guess with, and not once they have been asked (a replay may ask again).
                look=tour.speaks() and (replay or not knowthem.offered(tour.data_dir)),
            )
    elif action == "step" and msg.get("step") in STEPS and tour.active:
        if tour.step == "browser" and msg["step"] != "browser":
            _leave_browser(brain)
        if tour.step == "about" and msg["step"] != "about" and tour.speaks():
            # They had the offer there and answered it, or passed it by. Live, the same
            # question came back on a card four seconds after the tour.
            await asyncio.to_thread(knowthem.mark_offered, tour.data_dir)
        tour.enter(str(msg["step"]))
        # To every screen: the tour plays on one, the notch and the firefly live on another.
        await hub.emit("onboarding", event="step", step=tour.step)
    elif action == "say" and tour.active and clean_text(msg.get("text"), 240):
        # Before the sign-in the line is on screen and nothing is said (one voice for the whole
        # tour): the overlay still hears of it, and gives the words the time they take to read.
        brain._spawn(
            _voice(
                brain,
                hub,
                clean_text(msg.get("line"), 40),
                clean_text(msg["text"], 240),
                speak=tour.speaks(),
            )
        )
    elif action == "save" and tour.active and isinstance(msg.get("details"), dict):
        found, tour.found = tour.found, []
        result = tour.save(msg["details"])
        ticked = msg["details"].get("facts")
        if found and isinstance(ticked, list) and not result["underage"]:
            texts = [str(t) for t in ticked]
            if await asyncio.to_thread(knowthem.keep, brain.memory, found, texts):
                await hub.emit("memories", memories=brain.memories_public())
        await hub.emit("onboarding", event="saved", **result)
        if result["underage"]:
            await hub.emit("onboarding", event="ended", how="underage")
    elif action == "look" and tour.active:
        brain._spawn(_look_around(tour, brain, hub))
    elif action == "glimpse" and tour.active:
        brain._spawn(_glimpse(brain, hub))
    elif action in ("browser", "browser_add") and tour.active:
        brain._spawn(_browser(brain, hub, action == "browser_add", str(msg.get("browser") or "")))
    elif action == "finish" and tour.active:
        _leave_browser(brain)
        how = str(msg.get("how") or "failed")
        how = how if how in (*ENDED, "failed") else "failed"
        replay = tour.replay
        tour.finish(how)
        await hub.emit("onboarding", event="ended", how=how)
        if how == "finished" and not replay and tour.speaks():
            brain._spawn(_know_them(brain))
    elif action == "forget":
        gone = tour.forget()
        await hub.emit(
            "notice",
            message="Deleted what you told Pyxi in the tour."
            if gone
            else "There was nothing from the tour to delete.",
        )
        await hub.emit("profile", profile=booking.load(tour.data_dir))
        await hub.emit("memories", memories=brain.memories_public())
