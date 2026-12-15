"""The stronger conversation model comes with the Max plan, and only there."""

from __future__ import annotations

from pyxi import cloud
from pyxi.companion import brain as brain_mod
from pyxi.stream_llm import StreamingChat
from test_answer_card import make_brain


def on_plan(brain, plan: str, status: str = "active") -> None:
    brain.account.info = {"plan": plan, "status": status}


def test_max_gets_the_stronger_model_and_everyone_else_the_usual_one(settings, monkeypatch):
    monkeypatch.setenv("PYXI_BETA", "1")
    brain, _rec = make_brain(settings)
    usual = brain.llm = StreamingChat(cloud.BETA_MODEL)
    for plan in ("trial", "starter", "pro", "none"):
        on_plan(brain, plan)
        assert brain._chat_llm() is usual
    on_plan(brain, "max")
    strong = brain._chat_llm()
    assert strong.model == brain_mod.MAX_MODEL and strong.model in cloud.BETA_MODELS
    assert strong.reasoning == {"effort": "low"} and strong.cache_ttl == "1h"  # it has to think
    assert brain._chat_llm() is strong  # made once
    on_plan(brain, "max", "canceled")  # a Max plan that has ended
    assert brain._chat_llm() is usual
    brain.account.info = None  # not signed in
    assert brain._chat_llm() is usual


def test_a_model_they_chose_themselves_or_a_test_double_is_left_alone(settings, monkeypatch):
    brain, _rec = make_brain(settings)
    on_plan(brain, "max")
    scripted = brain.llm
    assert brain._chat_llm() is scripted  # not a streamed chat at all
    monkeypatch.setenv("PYXI_BETA", "1")
    own = brain.llm = StreamingChat("vendor/some-other-model")
    assert brain._chat_llm() is own
    monkeypatch.delenv("PYXI_BETA")
    theirs = brain.llm = StreamingChat(cloud.BETA_MODEL)  # their own key, not Pyxi's server
    assert brain._chat_llm() is theirs
