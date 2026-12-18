"""Saved workflows: a request kept by a name and run again with new words."""

from __future__ import annotations

import pytest
from otto.llm.base import TextPart
from otto.types import LLMResponse, ToolCall, Usage

from conftest import FakeScreen, Recorder
from pyxi.companion import workflows as wf
from pyxi.companion.brain import Brain
from pyxi.hub import Hub
from pyxi.voice import make_tts


@pytest.mark.parametrize(
    ("words", "name"),
    [
        ("save that as YouTube search", "YouTube search"),
        ('Save this as a workflow called "morning news"', "morning news"),
        ("remember that as standup notes", "standup notes"),
        ("make that a shortcut called rent check", "rent check"),
        ("save that", None),
        ("save that file as report.docx", None),  # a file, not a workflow
    ],
)
def test_saving_is_read_from_the_words(words, name):
    assert wf.save_ask(words) == name


def test_listing_and_deleting_are_read_from_the_words():
    assert wf.list_ask("what workflows do I have") and wf.list_ask("my workflows")
    assert wf.delete_ask("delete the YouTube search workflow") == "YouTube search"
    assert wf.delete_ask("forget workflow morning news") == "morning news"
    assert wf.delete_ask("delete this file") is None


def test_a_workflow_runs_by_its_name_with_new_words(tmp_path):
    flows = wf.Workflows(tmp_path)
    flows.add("YouTube search", "Open YouTube and search for lo-fi beats", "lo-fi beats")
    cases = {
        "YouTube search for rain sounds": "Open YouTube and search for rain sounds",
        "Pyxi, youtube search: whales please": "Open YouTube and search for whales",
        "do the YouTube search with jazz": "Open YouTube and search for jazz",
        "run YouTube search": "Open YouTube and search for lo-fi beats",
    }
    for words, request in cases.items():
        flow, new = flows.match(words)
        assert flow.with_words(new) == request, words
    assert flows.match("youtube searching is slow today") is None
    assert wf.Workflows(tmp_path).get("youtube SEARCH") is not None  # kept on disk, any case


def test_the_changing_part_must_be_in_the_request():
    request = "Open YouTube and search for lo-fi beats"
    assert wf.slot_from('{"slot": "lo-fi beats"}', request) == "lo-fi beats"
    assert wf.slot_from('Here: {"slot": "lo-fi beats"}', request) == "lo-fi beats"
    assert wf.slot_from('{"slot": "jazz"}', request) == ""  # made up
    assert wf.slot_from('{"slot": ""}', request) == ""
    assert wf.slot_from("no idea", request) == ""


class Model:
    """Picks "lo-fi beats" when asked for the changing part; says "On it." to everything else,
    and keeps each request it was given."""

    model = "scripted"

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def complete(self, *, system, messages, tools=None, max_tokens=None, **kw):
        text = "\n".join(p.text for m in messages for p in m.parts if isinstance(p, TextPart))
        if system == wf.SLOT_SYSTEM:
            return LLMResponse(text='{"slot": "lo-fi beats"}', usage=Usage(cost_usd=0.0))
        self.asked.append(text)
        return LLMResponse(usage=Usage(cost_usd=0.0001), tool_calls=[ToolCall(id="s", name="say", arguments={"text": "On it."})])


async def test_save_the_last_request_then_run_it_with_new_words(settings):
    model = Model()
    hub = Hub()
    Recorder(hub)
    brain = Brain(settings, hub, llm=model, screen=FakeScreen(), tts=make_tts(settings.voice, settings.models_dir))
    await brain.turn("Open YouTube and search for lo-fi beats")
    await brain.turn("save that as YouTube search")
    flow = brain.workflows.get("YouTube search")
    assert flow is not None and flow.request == "Open YouTube and search for lo-fi beats" and flow.slot == "lo-fi beats"
    await brain.turn("YouTube search for rain sounds")
    assert "Open YouTube and search for rain sounds" in model.asked[-1]
    assert brain.workflows.get("YouTube search").runs == 1
    await brain.turn("delete the YouTube search workflow")
    assert brain.workflows.get("YouTube search") is None


async def test_nothing_to_save_with_nothing_asked_before(settings):
    model = Model()
    hub = Hub()
    Recorder(hub)
    brain = Brain(settings, hub, llm=model, screen=FakeScreen(), tts=make_tts(settings.voice, settings.models_dir))
    await brain.turn("save that as morning news")
    assert brain.workflows.items == [] and model.asked == []
