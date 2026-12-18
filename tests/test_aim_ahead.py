"""Guessed click spots are checked up close while the answer is still arriving, side by side,
and nothing is clicked before its turn."""

import asyncio

from otto.types import LLMResponse, ToolCall, Usage
from tests.test_operator import PretendHands, Scripted, operator, screen

from pyxi.companion import operator as op_mod
from pyxi.companion.operator import _streams

PEAK = {"now": 0, "most": 0}


def slow_checks(monkeypatch, seconds: float = 0.3) -> list[str]:
    asked: list[str] = []
    PEAK.update(now=0, most=0)

    async def confirm(llm, crop, origin, label):
        asked.append(label)
        PEAK["now"] += 1
        PEAK["most"] = max(PEAK["most"], PEAK["now"])
        await asyncio.sleep(seconds)
        PEAK["now"] -= 1
        return (origin[0] + 5, origin[1] + 5), Usage()

    monkeypatch.setattr(op_mod, "confirm_target", confirm)
    return asked


def click(box, label):
    return {"do": "click", "box": box, "label": label}


def test_only_guessed_small_spots_are_checked_ahead(monkeypatch):
    slow_checks(monkeypatch)
    op = operator(Scripted(), [])
    ctx = screen()

    async def go():
        op._aim_ahead(ctx, click([600, 400, 40, 20], "Exposure slider"))
        op._aim_ahead(ctx, {"do": "click", "element_id": 1})  # an id is exact
        op._aim_ahead(ctx, click([0, 0, 900, 600], "the photo"))  # a big area: not checked
        op._aim_ahead(ctx, click([10, 10, 30, 20], "the canvas"))  # a canvas: not checked
        op._aim_ahead(ctx, {"do": "press", "text": "ctrl+s"})
        op._aim_ahead(ctx, {"do": "scroll", "box": [10, 10, 30, 20]})
        op._aim_ahead(ctx, click([600, 400, 40, 20], "Exposure slider"))  # the same again
        n = len(op._ahead)
        op._drop_ahead()
        return n

    assert asyncio.run(go()) == 1


def test_a_check_started_ahead_is_the_one_used(monkeypatch):
    asked = slow_checks(monkeypatch)
    op = operator(Scripted(), [])
    ctx = screen()
    a = click([600, 400, 40, 20], "Exposure slider")

    async def go():
        op._aim_ahead(ctx, dict(a))
        return await op._where(ctx, a, "Exposure slider")

    spot, why = asyncio.run(go())
    assert why == "" and spot is not None
    assert asked == ["Exposure slider"]  # once, not twice
    assert not op._ahead


def test_a_batch_of_guesses_is_checked_side_by_side(monkeypatch):
    asked = slow_checks(monkeypatch, 0.3)
    hands_box: list = []
    llm = Scripted(
        ("act", {"actions": [click([600, 400, 40, 20], "Exposure"), click([600, 450, 40, 20], "Contrast"),
                             click([600, 500, 40, 20], "Highlights"), click([600, 550, 40, 20], "Shadows")]}),
    )
    op = operator(llm, hands_box)
    out = asyncio.run(op.run("set four sliders", None))
    assert sorted(asked) == ["Contrast", "Exposure", "Highlights", "Shadows"]
    clicks = [d for h in hands_box for d in h.did if d[0] == "click"]
    assert len(clicks) == 4  # each still clicked, in its turn
    assert PEAK["most"] == 4  # the four checks at once, not one after another
    assert out is not None


def test_a_streamed_answer_starts_checks_before_it_ends(monkeypatch):
    asked = slow_checks(monkeypatch, 0.05)
    seen_mid: list[int] = []

    class Streaming:
        async def complete(self, *, system, messages, tools=None, max_tokens=None, on_call=None, on_partial=None):
            raw = '{"actions": [{"do": "click", "box": [600, 400, 40, 20], "label": "Exposure"}, {"do": "cl'
            await on_partial(0, "act", raw)
            await asyncio.sleep(0.1)  # the rest of the answer is still being written
            seen_mid.append(len(asked))
            args = {"actions": [click([600, 400, 40, 20], "Exposure"), click([600, 450, 40, 20], "Contrast")]}
            return LLMResponse(text="", tool_calls=[ToolCall(id="c", name="act", arguments=args)], usage=Usage())

    op = operator(Streaming(), [])
    ctx = screen()

    async def go():
        return await op._decide("set two sliders", [], ctx)

    call = asyncio.run(go())
    assert call.name == "act"
    assert seen_mid == [1]  # the first one was being checked while the rest arrived


def test_which_models_stream():
    class Plain:
        async def complete(self, **_):
            pass

    class Streams:
        async def complete(self, *, system, messages, on_partial=None):
            pass

    assert not _streams(Plain())
    assert _streams(Streams())
    assert not _streams(object())
    assert PretendHands  # the pretend hands of the operator tests
