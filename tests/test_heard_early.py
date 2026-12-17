"""The turn starts on the PC's words while the cloud's are still coming (Brain.hear,
Transcriber.early). Nothing is said, shown or done until they agree; when the cloud heard
other words, that start is dropped and the turn begun again on them."""

from __future__ import annotations

import asyncio
import time

from pyxi.voice.stt import same_words
from test_answer_card import Scripted, make_brain, say


class EarlyEars:
    """The ears as Brain.hear uses them: the PC's words at once, the final ones later."""

    hints: list[str] = []
    on_this_pc = False

    def __init__(self, pc: str, final: str, after: float = 0.2) -> None:
        self.pc, self.final, self.after = pc, final, after
        self.final_at: float | None = None

    async def early(self, audio, language="en"):
        async def later() -> str:
            await asyncio.sleep(self.after)
            self.final_at = time.monotonic()
            return self.final

        return self.pc, asyncio.create_task(later()), 0.1, "en"

    def warm(self, *a, **k) -> None:
        pass


class Timed(Scripted):
    def __init__(self, *replies) -> None:
        super().__init__(*replies)
        self.asked_at: list[float] = []

    async def complete(self, **kw):
        self.asked_at.append(time.monotonic())
        return await super().complete(**kw)


HEADSETS = "which gaming headset should I buy for under fifty dollars"


async def test_the_model_is_asked_before_the_cloud_answers_and_it_is_said_once_they_agree(settings):
    llm = Timed([say("The HyperX Cloud Stinger is a good gaming headset.")])
    brain, rec = make_brain(settings, llm)
    brain.stt = ears = EarlyEars(HEADSETS, HEADSETS.capitalize() + ".", after=0.3)
    await brain.hear(b"audio")
    assert len(llm.prompts) == 1
    assert llm.asked_at[0] < ears.final_at  # started on the PC's words
    assert "gaming headset" in " ".join(brain._said)
    assert [e["text"] for e in rec.of("user")] == [HEADSETS]  # shown once, once agreed
    assert brain.history[-1][0] == HEADSETS


async def test_when_the_cloud_heard_other_words_the_turn_is_begun_again_on_them(settings):
    llm = Timed([say("Okay, Marzuq.")], [say("Okay, Marzuk.")])
    brain, rec = make_brain(settings, llm)
    pc = "write an email to marzuq about the meeting on monday"
    cloud = "Write an email to Marzuk about the meeting on Monday."
    brain.stt = EarlyEars(pc, cloud)
    await brain.hear(b"audio")
    assert len(llm.prompts) == 2 and "Marzuk" in llm.prompts[1]
    said = " ".join(brain._said)
    assert "Marzuq" not in said and "Marzuk" in said
    assert [e["text"] for e in rec.of("user")] == [cloud]  # the misheard words never shown
    assert [u for u, _ in brain.history] == [cloud]  # and never kept


async def test_a_quick_route_waits_for_the_final_words(settings):
    llm = Timed([say("Okay.")])
    brain, _ = make_brain(settings, llm)
    assert not brain._to_model("open notepad")
    assert not brain._to_model("stop")
    assert not brain._to_model("set a timer for five minutes")
    assert brain._to_model(HEADSETS)


async def test_an_answer_to_a_waiting_card_or_a_running_turn_waits_for_the_final_words(settings):
    brain, _ = make_brain(settings)
    brain.hub._pending = {"x": object()}
    assert not brain._to_model(HEADSETS)
    brain.hub._pending = {}
    async with brain._lock:
        assert not brain._to_model(HEADSETS)


def test_same_words_ignores_case_punctuation_and_little_words():
    assert same_words("Opening new tab for you.", "opening a new tab for you")
    assert same_words("meet at 7:03 p.m.", "Meet at 7.03pm")
    assert not same_words("Marzuk", "Marzuq")
    assert not same_words("at 7:03", "at 7:30")
    assert not same_words("open the tab", "close the tab")
