"""What the first recorded first run asked of the tour (pyxi/onboarding.py), 1 December.

* a postal code on the "about you" card: checked lightly, saved with the other saved details,
  told to the model so "near me" is their neighbourhood, and deleted with the rest;
* one voice for the whole tour: before this PC can think, its lines are shown and not spoken;
* the first question ("point me at something") goes to the model with a note that keeps the
  answer to two short sentences.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from otto.storage import MemoryStore

from conftest import Recorder
from pyxi import booking, localzone, onboarding, weather
from pyxi.companion import instant
from pyxi.companion.brain import asks_long, asks_quiet, asks_told, asks_voice, only_polite
from pyxi.hub import Hub
from pyxi.onboarding import FIRST_ANSWER, Tour
from test_answer_card import Scripted, make_brain, say, settle

TODAY = date(2026, 12, 1)


@pytest.fixture
def tour(tmp_path):
    from pyxi import memory_guard

    memory_guard.install()
    data = tmp_path / ".pyxi"
    data.mkdir()
    return Tour(data, MemoryStore(data / "pyxi.db"))


# ------------------------------------------------------------------ a postal code, checked lightly
@pytest.mark.parametrize(
    ("typed", "written"),
    [
        ("V0V 0V0", "V0V 0V0"),
        ("v0v0v0", "V0V 0V0"),  # Canada: any case, with or without the space
        ("  k0a   0b0 ", "K0A 0B0"),
        ("90000", "90000"),  # a US ZIP
        ("90000-0000", "90000-0000"),  # ZIP+4
        ("zz1 1zz", "ZZ1 1ZZ"),  # a UK postcode
        ("ZZ11ZZ", "ZZ1 1ZZ"),
        ("z1a 1zz", "Z1A 1ZZ"),
        ("0000", "0000"),  # anywhere else: short, of letters, digits, spaces and hyphens
        ("00-000", "00-000"),
        ("0000 aa", "0000 AA"),
        ("000", "000"),
        ("0000000000", "0000000000"),
    ],
)
def test_a_postal_code_is_written_as_it_should_be(typed, written):
    assert onboarding.postal_code(typed) == written


@pytest.mark.parametrize(
    "typed",
    ["", "  ", None, "V0", "ab", "00000000000", "V0V_0V0", "90000!", "-9000", "9000-", "sam@example.com", "12 Example Street, Sometown"],
)
def test_what_is_not_a_postal_code_is_not_taken(typed):
    assert onboarding.postal_code(typed) == ""


# ------------------------------------------------------------------ saved with the other details
def test_the_postal_code_goes_into_the_saved_details(tour):
    tour.start()
    result = tour.save({"name": "Sam", "postal_code": " v0v0v0 "}, today=TODAY)
    assert result["ok"] and result["errors"] == {} and "postal_code" in result["saved"]
    assert booking.load(tour.data_dir) == {"first_name": "Sam", "postal_code": "V0V 0V0"}
    assert onboarding.load(tour.data_dir)["wrote"] == ["first_name", "postal_code"]
    assert "postal_code" in booking.FIELDS and booking.FIELDS["postal_code"] == "Postal code"


def test_an_odd_postal_code_is_left_out_and_holds_nothing_up(tour):
    tour.start()
    result = tour.save(
        {"name": "Sam", "email": "sam@example.com", "postal_code": "??", "use": "work"}, today=TODAY
    )
    assert result["errors"] == {"postal_code": "That doesn't look like a postal code, so I left it out."}
    assert not result["underage"] and "postal_code" not in result["saved"]
    # Everything else they told it is kept.
    assert booking.load(tour.data_dir) == {"first_name": "Sam", "email": "sam@example.com"}
    assert {"email", "name", "use"} <= set(result["saved"])


def test_no_postal_code_never_replaces_one_that_is_saved(tour):
    booking.save(tour.data_dir, {"postal_code": "90000"})
    tour.start()
    tour.save({"name": "Sam", "postal_code": ""}, today=TODAY)
    tour.save({"name": "Sam", "postal_code": "not one!"}, today=TODAY)
    assert booking.load(tour.data_dir)["postal_code"] == "90000"
    tour.save({"postal_code": "v0v 0v0"}, today=TODAY)  # a new answer does
    assert booking.load(tour.data_dir)["postal_code"] == "V0V 0V0"


def test_a_child_s_postal_code_is_not_kept_either(tour):
    tour.start()
    result = tour.save({"postal_code": "V0V 0V0", "date_of_birth": "2016-06-01"}, today=TODAY)
    assert result["underage"] and booking.load(tour.data_dir) == {}


def test_deleting_what_the_tour_was_told_takes_the_postal_code_with_it(tour):
    booking.save(tour.data_dir, {"phone": "555 0100", "city": "Sometown"})
    tour.start()
    tour.save({"name": "Sam", "email": "sam@example.com", "postal_code": "90000"}, today=TODAY)
    tour.finish("finished")
    assert booking.load(tour.data_dir)["postal_code"] == "90000"
    assert tour.forget() == 4  # one memory, and the name, email and postal code
    assert booking.load(tour.data_dir) == {"phone": "555 0100", "city": "Sometown"}
    assert onboarding.where_they_are(SimpleNamespace(settings=SimpleNamespace(data_dir=tour.data_dir))) == ""


def test_a_postal_code_they_saved_themselves_is_not_the_tour_s_to_delete(tour):
    booking.save(tour.data_dir, {"postal_code": "90000"})  # in Settings
    tour.start()
    tour.save({"name": "Sam"}, today=TODAY)
    tour.finish("finished")
    tour.forget()
    assert booking.load(tour.data_dir) == {"postal_code": "90000"}


def test_the_consent_card_names_the_postal_code_when_a_booking_would_use_it():
    assert booking.shared_labels({"first_name": "Sam", "email": "sam@example.com", "postal_code": "90000"}) == (
        "your name, email and postal code"
    )


# ------------------------------------------------------------------ used: the model is told
def _someone(data_dir: Any) -> Any:
    return SimpleNamespace(settings=SimpleNamespace(data_dir=data_dir))


def test_the_basics_say_where_they_are_from_the_postal_code(tmp_path, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "America/Vancouver")
    booking.save(tmp_path, {"first_name": "Sam", "postal_code": "v0v0v0", "email": "sam@example.com"})
    facts = onboarding.basics(_someone(tmp_path))
    assert facts == [
        ("Their first name is Sam.", "their saved details"),
        (
            "They are near postal code V0V 0V0: for 'near me', 'nearby', places, shops, weather "
            "and delivery, search near that postal code.",
            "their saved details",
        ),
        # The clock's big city is still said, as the region, after the postal code.
        (
            "Their time zone is Vancouver's, so that is the region: the postal code says where in it.",
            "this PC's clock",
        ),
    ]
    assert onboarding.where_they_are(_someone(tmp_path)) == "V0V 0V0"
    # Never the email address by this road.
    assert "sam@example.com" not in str(facts)


def test_without_a_postal_code_the_basics_are_as_they_were(tmp_path, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "America/Vancouver")
    booking.save(tmp_path, {"first_name": "Sam", "city": "Sometown"})
    assert onboarding.basics(_someone(tmp_path)) == [
        ("Their first name is Sam.", "their saved details"),
        ("They are in or near Vancouver.", "this PC's clock"),
    ]
    assert onboarding.where_they_are(_someone(tmp_path)) == ""
    # A postal code somebody typed oddly in Settings is not passed on as one.
    booking.save(tmp_path, {"postal_code": "ask me later, please"})
    assert onboarding.where_they_are(_someone(tmp_path)) == ""
    assert "postal code" not in str(onboarding.basics(_someone(tmp_path)))


def test_no_clock_city_and_a_postal_code_is_still_a_place(tmp_path, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "")
    booking.save(tmp_path, {"postal_code": "90000"})
    (fact,) = onboarding.basics(_someone(tmp_path))
    assert fact[0].startswith("They are near postal code 90000:")


def test_what_do_you_know_about_me_shows_the_postal_code_once(tmp_path, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "")
    booking.save(tmp_path, {"first_name": "Sam", "postal_code": "90000", "email": "sam@example.com"})
    brain = _someone(tmp_path)
    brain.connectors = SimpleNamespace(google=SimpleNamespace(connected=lambda: False))
    told = onboarding.known_about_them(brain)
    assert "They are near postal code 90000" in told and "(from their saved details)" in told
    # It is shown above, so it is not also listed among the details "you are not shown".
    assert "Saved details for bookings and forms: email (kept on this PC" in told


async def test_the_postal_code_is_in_every_request_to_the_model(settings, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "America/Vancouver")
    booking.save(settings.data_dir, {"first_name": "Sam", "postal_code": "V0V 0V0"})
    llm = Scripted([say("There are two close by.")])
    brain, _ = make_brain(settings, llm=llm)
    await brain.turn("Is there a good bakery near me?")
    await settle(brain)
    assert "They are near postal code V0V 0V0" in llm.prompts[0]
    assert "search near that postal code" in llm.prompts[0]
    assert "They are in or near Vancouver." not in llm.prompts[0]


# ------------------------------------------------------------------ one voice for the whole tour
class _Voice:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.warmed = 0

    async def synthesize(self, text: str, voice: str | None = None) -> Any:
        self.said.append(text)
        return SimpleNamespace(wav=b"RIFF-sound")


class _ABrain:
    """Only what the tour's messages use of the brain."""

    def __init__(self, data_dir: Any) -> None:
        self.settings = SimpleNamespace(data_dir=data_dir)
        self.tts = _Voice()
        self.tasks: list[asyncio.Task[Any]] = []

    def warm_voice(self, **_: Any) -> None:
        self.tts.warmed += 1

    def _quiet(self) -> bool:
        return False

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.ensure_future(coro)
        self.tasks.append(task)
        return task

    def memories_public(self) -> list[Any]:
        return []


async def _say(tour: Tour, brain: _ABrain, hub: Hub, line: str, text: str) -> None:
    await onboarding.handle(tour, brain, hub, {"type": "onboarding", "action": "say", "line": line, "text": text})
    await asyncio.gather(*brain.tasks)


async def test_before_the_sign_in_the_lines_are_shown_and_not_spoken(tour):
    signed_in = {"yes": False}
    tour.needs_code = lambda: not signed_in["yes"]
    hub = Hub()
    rec = Recorder(hub)
    brain = _ABrain(tour.data_dir)
    await onboarding.handle(tour, brain, hub, {"type": "onboarding", "action": "start", "code": True})
    assert tour.active and tour.step == "code" and not tour.speaks()
    assert brain.tts.warmed == 0  # no voice is got ready that will not be used
    await _say(tour, brain, hub, "signin", "First, sign in. Your 7-day trial starts when you do.")
    await _say(tour, brain, hub, "lights", "I turned the lights down.")
    voiced = [e for e in rec.of("onboarding") if e.get("event") == "voice"]
    # The overlay still hears of each line (it gives the words their time), with no sound.
    assert [(e["line"], e["audio"]) for e in voiced] == [("signin", None), ("lights", None)]
    assert brain.tts.said == []  # no voice was asked for at all

    # "Not now": the tour goes on as a demo, and stays silent text until an account exists.
    tour.enter("arrival")
    await _say(tour, brain, hub, "hello", "Hi. I'm Pyxi.")
    assert brain.tts.said == []

    # Signed in (the brain is back on the account): from the next line on, it speaks.
    signed_in["yes"] = True
    await _say(tour, brain, hub, "ask-name", "What should I call you?")
    last = [e for e in rec.of("onboarding") if e.get("event") == "voice"][-1]
    assert brain.tts.said == ["What should I call you?"]
    assert last["line"] == "ask-name" and last["audio"] == base64.b64encode(b"RIFF-sound").decode()


async def test_a_pc_that_can_already_think_hears_the_tour_from_its_first_line(tour):
    hub = Hub()
    rec = Recorder(hub)
    brain = _ABrain(tour.data_dir)  # an invite code or a key of its own: nothing to sign in to
    await onboarding.handle(tour, brain, hub, {"type": "onboarding", "action": "start"})
    assert tour.speaks() and brain.tts.warmed == 1
    await _say(tour, brain, hub, "lights", "I turned the lights down.")
    assert brain.tts.said == ["I turned the lights down."]
    assert [e["audio"] is not None for e in rec.of("onboarding") if e.get("event") == "voice"] == [True]


async def test_the_start_says_which_postal_code_is_already_saved(tour):
    booking.save(tour.data_dir, {"first_name": "Sam", "postal_code": "90000", "phone": "555 0100"})
    hub = Hub()
    rec = Recorder(hub)
    await onboarding.handle(tour, _ABrain(tour.data_dir), hub, {"type": "onboarding", "action": "replay"})
    (started,) = [e for e in rec.of("onboarding") if e.get("event") == "start"]
    assert started["have"] == {"first_name": "Sam", "postal_code": "90000"}  # so it is not asked twice


# ------------------------------------------------------------------ the first answer is short
def test_the_first_question_is_taken_once_and_only_in_its_step(tour):
    assert tour.first_question("What is this?") is None  # no tour
    tour.start()
    assert tour.first_question("What is this?") is None  # not that step yet
    tour.enter("talk")
    assert tour.first_question("hello") is None
    tour.enter("screen")
    assert tour.first_question("   ") is None  # nothing heard: still waiting
    asked = tour.first_question("  What is\nthis? ")
    assert asked == f"What is this?\n\n{FIRST_ANSWER}"
    assert tour.first_question("And that?") is None  # only the first: the next is an ordinary request
    # A replay asks again; a step nobody finished stops taking their words after a while.
    tour.finish("finished")
    tour.start(replay=True)
    tour.enter("screen")
    tour.step_at -= onboarding.SCREEN_STEP_S + 1
    assert tour.first_question("What is this?") is None
    tour.enter("about")
    assert tour.first_question("What is this?") is None


def test_the_note_asks_for_two_short_sentences_and_one_mark():
    note = FIRST_ANSWER.lower()
    assert FIRST_ANSWER.startswith("(") and FIRST_ANSWER.endswith(")")  # as Pyxi's other guided requests
    for must in ("two short sentences", "point at it once", "no cue card", "no list", "no question", "no offer"):
        assert must in note
    assert "—" not in FIRST_ANSWER and "–" not in FIRST_ANSWER


def test_the_note_is_never_itself_read_as_a_request():
    """The brain reads a request's words in several ways before the model does. None of them
    may fire on the note: only their own words decide."""
    assert not asks_long(FIRST_ANSWER)  # it would allow five sentences, and read a cue card out
    assert not asks_quiet(FIRST_ANSWER) and not asks_voice(FIRST_ANSWER) and not asks_told(FIRST_ANSWER)
    assert instant.match(FIRST_ANSWER) is None and instant.play_request(FIRST_ANSWER) is None
    assert weather.simple_question(FIRST_ANSWER) is None
    with_words = f"Thanks!\n\n{FIRST_ANSWER}"
    assert only_polite(with_words) is None  # so "thanks" in that step still gets an answer
    assert instant.match(f"What is this?\n\n{FIRST_ANSWER}") is None


async def test_their_first_question_reaches_the_model_with_the_note_and_shows_only_their_words(settings):
    llm = Scripted([say("That's your browser's start page. The box in the middle searches the web.")])
    brain, rec = make_brain(settings, llm=llm)
    tour = Tour(settings.data_dir, brain.memory)

    async def transcribe(audio, language="en"):
        return "What is this?", 0.1, "en"

    brain.stt.transcribe = transcribe  # type: ignore[method-assign]
    brain.heard_hook = lambda text: onboarding.spoken(tour, brain, brain.hub, text)
    tour.start()
    tour.enter("screen")
    await brain.hear(b"sound")
    await settle(brain)
    assert len(llm.prompts) == 1
    assert "What is this?" in llm.prompts[0] and FIRST_ANSWER in llm.prompts[0]
    # On screen (and in the tour's voice bar) they see their own words, never the note.
    (asked,) = rec.of("user")
    assert asked["text"] == "What is this?"
    assert "welcome tour" not in str(rec.of("user")) and brain.state == "idle"

    # The note was for that one answer: it is not kept in the conversation, where it would
    # keep the next answers short too.
    assert brain.history and brain.history[-1][0] == "What is this?"
    assert all(FIRST_ANSWER not in said for said, _ in brain.history)

    # The next thing they say is an ordinary request: no note anywhere in it.
    await brain.hear(b"sound")
    await settle(brain)
    assert len(llm.prompts) == 2 and "welcome tour" not in llm.prompts[1]


async def test_a_scripted_brain_gets_no_note(settings):
    brain, _ = make_brain(settings)
    tour = Tour(settings.data_dir, brain.memory)
    tour.start()
    tour.enter("screen")
    assert not await onboarding.spoken(tour, brain, brain.hub, "What is this?", notes=False)
    assert not tour.asked
