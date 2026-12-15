"""The conversation model keeps its rules and tools cached for an hour, and is warmed while
the person is still asking when that hour has passed."""

import time

from otto.types import LLMResponse, Usage

from pyxi.companion import brain as brain_mod
from pyxi.stream_llm import StreamingChat, cache_for
from test_answer_card import make_brain


def test_a_claude_model_is_cached_for_an_hour_and_others_as_before():
    assert cache_for("anthropic/claude-haiku-5.5") == "1h"
    assert cache_for("claude-opus-5-5") == "1h"
    assert cache_for("google/gemini-3.8-flash") == ""


async def test_the_hour_goes_out_with_the_system_prompt(monkeypatch):
    sent: dict = {}

    class Stream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

    async def create(**req):
        sent.update(req)
        return Stream()

    for ttl, want in (("1h", {"type": "ephemeral", "ttl": "1h"}), ("", {"type": "ephemeral"})):
        chat = StreamingChat("anthropic/claude-haiku-5.5", cache_ttl=ttl)
        monkeypatch.setattr(chat.client.chat.completions, "create", create)
        await chat.complete(system="rules", messages=[])
        assert sent["messages"][0]["content"][0]["cache_control"] == want


class Cached:
    """A model that says it caches, and records what it was asked."""

    cache_ttl = "1h"

    def __init__(self):
        self.asked: list[dict] = []

    async def complete(self, **kw):
        self.asked.append(kw)
        return LLMResponse(text="", tool_calls=[], usage=Usage(cost_usd=0.01), stop_reason="length")


async def test_a_cold_model_is_warmed_once_with_the_very_words_of_a_turn(settings):
    brain, _rec = make_brain(settings)
    brain.llm = Cached()
    brain._user_text = "explain this in 3D"  # the last turn's words do not choose the tools
    await brain._warm_model()
    [ask] = brain.llm.asked
    assert ask["max_tokens"] == 1 and ask["system"] == brain._system()
    names = [t.name for t in ask["tools"]]
    assert "say" in names and not set(names) & brain_mod.THREE_D_TOOLS
    assert brain._user_text == "explain this in 3D"
    assert brain.turns.spent_today() == 0.01  # counted against the day
    await brain._warm_model()  # asked a moment ago: still warm
    assert len(brain.llm.asked) == 1
    brain._model_asked_at = time.monotonic() - brain_mod.WARM_AFTER_S - 1
    await brain._warm_model()
    assert len(brain.llm.asked) == 2


async def test_no_warm_up_for_a_model_that_is_not_cached_or_a_spent_budget(settings):
    brain, _rec = make_brain(settings)
    cached = Cached()
    brain.llm = cached
    brain.turns.add_spend("turn", settings.budget.daily_cost_usd + 1)
    await brain._warm_model()
    assert not cached.asked

    class Plain(Cached):
        cache_ttl = ""

    brain2, _ = make_brain(settings)
    brain2.llm = Plain()
    await brain2._warm_model()
    assert not brain2.llm.asked
