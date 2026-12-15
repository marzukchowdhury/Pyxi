"""A finished job is told like a person would tell it, and never with words its record lacks;
and a new Google file asked for in a request is not opened a second time as an empty one."""

from __future__ import annotations

from types import SimpleNamespace

from otto.types import LLMResponse, Usage

from pyxi.companion import brain as brain_mod
from pyxi.stream_llm import StreamingChat
from test_answer_card import make_brain

TASK = 'Make a three-slide deck about the demo. Slide 1: title "Demo day".'
SUMMARY = "Set the title text on slide 1; added slide 'What it does'. It's a new file in your Google Drive: https://docs.google.com/presentation/d/x/edit"
PLAIN = "Set the title text on slide 1, and 4 more changes."


def test_a_sentence_with_nothing_the_record_lacks_is_kept():
    record = f"{TASK} {SUMMARY}"
    assert brain_mod.result_words_ok("Your Demo day deck is ready in Google Slides.", record)
    assert not brain_mod.result_words_ok("Okay, your deck is ready.", record)
    assert not brain_mod.result_words_ok("Your deck is ready with 12 slides.", record)  # a number it never had
    assert not brain_mod.result_words_ok("Formatted A1:F1 on Sheet1.", record)
    assert not brain_mod.result_words_ok("Your Quarterly deck is ready.", record)  # a name it never had
    assert not brain_mod.result_words_ok("It's at https://docs.google.com/presentation/d/x/edit.", record)


async def test_a_chart_that_was_made_as_a_table_is_not_called_a_chart(settings):
    """Live, 3 December: a chart asked for in a Google Doc became a table, and Pyxi said
    "Your chart is in the doc" because the request held the word."""
    brain, _rec = make_brain(settings)
    asked = SimpleNamespace(role="documents", agent_name="Ledger", task="Add a chart of the sales by month to the doc",
                            summary="Added 2 paragraphs; added a 8 x 2 table.")
    brain.llm = Writes("Your sales chart is in the doc.")
    assert await brain._result_in_words(asked, "Added 2 paragraphs, and 1 more change.") == "Added 2 paragraphs, and 1 more change."
    brain.llm = Writes("Your sales table is in the doc.")
    assert await brain._result_in_words(asked, "Added 2 paragraphs, and 1 more change.") == "Your sales table is in the doc."


class Writes(StreamingChat):
    def __init__(self, text: str):
        self.text_out, self.model, self.cache_ttl = text, "anthropic/claude-haiku-5.5", ""

    async def complete(self, **kw):
        return LLMResponse(text=self.text_out, tool_calls=[], usage=Usage(cost_usd=0.0001), stop_reason="end_turn")


def job(role="documents"):
    return SimpleNamespace(role=role, agent_name="Ledger", task=TASK, summary=SUMMARY)


async def test_the_written_sentence_is_said_and_a_bad_one_falls_back(settings):
    brain, _rec = make_brain(settings)
    brain.llm = Writes("Your Demo day deck is ready in Google Slides.")
    assert await brain._result_in_words(job(), PLAIN) == "Your Demo day deck is ready in Google Slides."
    brain.llm = Writes("Okay. Set 35 cells.")
    assert await brain._result_in_words(job(), PLAIN) == PLAIN
    brain.llm = Writes("Your Demo day deck is ready.")
    assert await brain._result_in_words(job(role="browser"), PLAIN) == PLAIN  # only for teammates that make things


async def test_a_new_google_file_in_the_request_is_not_opened_again_as_a_blank_one(settings):
    brain, _rec = make_brain(settings)
    brain._user_text = "open a new tab on Google Slides and make a three-slide deck about our demo"
    brain._calls = [{"tool": "edit_document", "arguments": {"google": ["new slides: Demo"], "task": TASK}}]
    out = await brain._act("quick_action", {"action": "open_url", "value": "https://slides.new"})
    assert out and "open_url: not opened" in out and "second, empty file" in out
