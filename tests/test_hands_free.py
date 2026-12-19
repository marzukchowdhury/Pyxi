"""A hands-free session ("Pyxi, stay with me"): the app keeps the microphone open between
turns, and only words for Pyxi start one. Talk in the room is left alone, unanswered."""

from __future__ import annotations

import time
from pathlib import Path

from pyxi.companion.brain import _SESSION_ENDS, _SESSION_STARTS
from test_answer_card import Scripted, make_brain, say

ROOT = Path(__file__).resolve().parents[1]


class Ears:
    hints: list[str] = []
    on_this_pc = False

    def __init__(self, words: str) -> None:
        self.words = words

    async def transcribe(self, audio, language="en"):
        return self.words, 0.1, "en"

    def warm(self, *a, **k) -> None:
        pass


async def heard(brain, words: str, hands_free: bool = True) -> None:
    brain.stt = Ears(words)
    await brain.hear(b"audio", hands_free=hands_free)


def test_a_session_is_asked_for_in_so_many_words():
    for ask in ("Pyxi, stay with me.", "Keep listening", "Can you go hands-free please?", "hands free mode"):
        assert _SESSION_STARTS.match(ask), ask
    for other in ("keep listening to the meeting and take notes", "stay with me on this spreadsheet and fix it"):
        assert not _SESSION_STARTS.match(other), other
    for done in ("That's all, thanks.", "Okay Pyxi, that is all", "bye", "stop listening"):
        assert _SESSION_ENDS.match(done), done
    for other in ("That's all I wanted to know about the dates", "I'm done with this photo, export it"):
        assert not _SESSION_ENDS.match(other), other


async def test_asking_for_it_starts_the_session_in_the_app(settings):
    llm = Scripted([say("Sure.")])
    brain, rec = make_brain(settings, llm)
    await heard(brain, "Pyxi, stay with me.", hands_free=False)
    assert rec.of("hands_free")[-1]["on"] is True
    assert llm.prompts == []  # no model for it
    assert "that's all" in " ".join(brain._said)


async def test_talk_in_the_room_is_left_alone(settings):
    llm = Scripted([say("Sure.")])
    brain, rec = make_brain(settings, llm)
    brain._talking_until = time.monotonic() - 60  # Pyxi last spoke a minute ago
    await heard(brain, "Yeah I'll pick up the kids at five.")
    assert llm.prompts == [] and brain._said == []
    assert rec.of("user") == []
    assert brain.state == "idle"


async def test_its_name_or_a_follow_up_is_for_it(settings):
    llm = Scripted([say("It's 21 degrees.")])
    brain, _ = make_brain(settings, llm)
    brain._talking_until = time.monotonic() - 60
    await heard(brain, "Pyxi, what's the temperature outside?")
    assert len(llm.prompts) == 1
    brain._talking_until = time.monotonic() - 2  # it has just finished talking
    await heard(brain, "and tomorrow?")
    assert len(llm.prompts) == 2


async def test_an_answer_to_its_own_question_needs_no_name(settings):
    llm = Scripted([say("Okay.")])
    brain, _ = make_brain(settings, llm)
    brain._talking_until = time.monotonic() - 60
    brain.history = [("crop it", "Square or sixteen by nine?")]
    await heard(brain, "square")
    assert len(llm.prompts) == 1


async def test_that_is_all_ends_it(settings):
    llm = Scripted([say("Sure.")])
    brain, rec = make_brain(settings, llm)
    await heard(brain, "Okay, that's all, thanks.")
    assert rec.of("hands_free")[-1]["on"] is False
    assert llm.prompts == []


async def test_nothing_heard_in_a_session_is_not_said_sorry_about(settings):
    brain, _ = make_brain(settings, Scripted([say("Sure.")]))
    await heard(brain, "   ")
    assert brain._said == []


def test_the_app_keeps_the_microphone_open_and_says_why_it_was_sent():
    overlay = (ROOT / "desktop/src/renderer/src/overlay/Overlay.tsx").read_text(encoding="utf-8")
    assert "hands_free: true" in overlay and "HANDS_FREE_WAIT_MS" in overlay
    store = (ROOT / "desktop/src/renderer/src/overlay/store.ts").read_text(encoding="utf-8")
    assert 'case "hands_free"' in store
    server = (ROOT / "src/pyxi/server.py").read_text(encoding="utf-8")
    assert 'kind == "hands_free"' in server and 'hands_free=bool(msg.get("hands_free"))' in server


async def test_the_sessions_own_microphone_holds_nothing(settings):
    brain, _ = make_brain(settings, Scripted([say("Sure.")]))
    gen = brain._speech_gen

    class Hands:
        held = False
        cancelled = False

    brain._operator = Hands()
    brain.begin_listening(hands_free=True)
    assert brain._speech_gen == gen  # nothing said is cut off
    assert brain._operator.held is False  # the hands carry on
    brain.begin_listening()  # the key itself: as before
    assert brain._operator.held is True and brain._speech_gen == gen + 1
    brain._operator = None


class PcFirstEars:
    """Ears with the PC's own words first (Transcriber.pc_heard) and the cloud's after."""

    hints: list[str] = []
    on_this_pc = False

    def __init__(self, words: str) -> None:
        self.words, self.sent = words, 0

    async def pc_heard(self, audio, language="en"):
        return self.words, True

    async def early(self, audio, language="en", heard=None):
        self.sent += 1  # the cloud listener is asked
        assert heard == (self.words, True)  # not worked out twice
        return self.words, None, 0.1, "en"

    def warm(self, *a, **k) -> None:
        pass


async def test_talk_in_the_room_is_never_sent_to_be_written_down(settings):
    llm = Scripted([say("Sure.")])
    brain, _ = make_brain(settings, llm)
    brain._talking_until = time.monotonic() - 60
    brain.stt = ears = PcFirstEars("Yeah I'll pick up the kids at five.")
    await brain.hear(b"audio", hands_free=True)
    assert ears.sent == 0 and llm.prompts == []


async def test_words_for_pyxi_go_on_as_usual(settings):
    llm = Scripted([say("It's 21 degrees.")])
    brain, _ = make_brain(settings, llm)
    brain._talking_until = time.monotonic() - 60
    brain.stt = ears = PcFirstEars("Pyxi, what's the temperature outside?")
    await brain.hear(b"audio", hands_free=True)
    assert ears.sent == 1 and len(llm.prompts) == 1


async def test_the_key_itself_hears_as_before(settings):
    llm = Scripted([say("Sure.")])
    brain, _ = make_brain(settings, llm)
    brain.stt = ears = PcFirstEars("what's the weather")

    async def no_first(*a, **k):
        raise AssertionError("pc_heard is only for hands-free")

    ears.pc_heard = no_first

    async def early(audio, language="en", **k):
        assert not k  # nothing heard ahead
        ears.sent += 1
        return "what's the weather", None, 0.1, "en"

    ears.early = early
    await brain.hear(b"audio")
    assert ears.sent == 1
