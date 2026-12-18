"""Words said while the hands work go into the work: the next look has them as the newest
instruction, "go back" allows the undo, and "stop" still stops."""

import asyncio
from types import SimpleNamespace

from otto.types import LLMResponse, ToolCall, Usage
from tests.test_operator import operator, screen

from pyxi.companion.brain import Brain


class Seeing:
    """A model that keeps what each look was told."""

    def __init__(self, *calls):
        self.calls, self.told = list(calls), []

    async def complete(self, **kw):
        self.told.append(kw["messages"][0].parts[0].text)
        name, args = self.calls.pop(0) if self.calls else ("done", {"ok": True, "summary": "Done."})
        return LLMResponse(text="", tool_calls=[ToolCall(id="c", name=name, arguments=args)], usage=Usage())


def test_the_next_look_has_what_they_said():
    llm = Seeing()
    op = operator(llm, [])
    op._task = "brighten the photo"
    op.steer("not that much,  a bit less")
    asyncio.run(op._decide("brighten the photo", [], screen()))
    told = llm.told[-1]
    assert "“not that much, a bit less”" in told and "newest instruction" in told


def test_go_back_allows_the_undo_that_was_kept_from_them():
    hands_box: list = []
    llm = Seeing(("act", {"actions": [{"do": "press", "text": "ctrl+z"}]}))
    op = operator(llm, hands_box)
    op._task = "make the photo warmer"
    op.steer("go back")
    async def go():
        return await op._do(hands_box[0] if hands_box else op.make_hands(), screen(), {"do": "press", "text": "ctrl+z"}, 1)

    line, note = asyncio.run(go())
    assert line == "pressed ctrl+z" and note == ""


def test_without_being_asked_the_undo_is_still_kept_from_them():
    op = operator(Seeing(), [])
    op._task = "make the photo warmer"
    _, note = asyncio.run(op._do(op.make_hands(), screen(), {"do": "press", "text": "ctrl+z"}, 1))
    assert note.startswith("not pressed")


def test_only_the_last_few_are_kept():
    op = operator(Seeing(), [])
    for i in range(9):
        op.steer(f"say {i}")
    assert op.steered == [f"say {i}" for i in range(4, 9)]


def brain_with(op) -> Brain:
    b = Brain.__new__(Brain)
    b._operator = op
    return b


def test_the_brain_passes_their_words_on_and_tells_its_model():
    op = operator(Seeing(), [])
    op._task = "set the exposure"
    note = brain_with(op)._steer_hands("the other slider")
    assert op.steered == ["the other slider"]
    assert "hands take them" in note and "set the exposure" in note


def test_stop_and_nothing_running_are_not_steering():
    op = operator(Seeing(), [])
    b = brain_with(op)
    assert b._steer_hands("stop") == "" and op.steered == []
    assert b._steer_hands("   ") == ""
    op.cancelled = True
    assert b._steer_hands("the other one") == ""
    assert brain_with(None)._steer_hands("the other one") == ""
    assert brain_with(SimpleNamespace(cancelled=False))._steer_hands("x") == ""  # no steer: left alone
