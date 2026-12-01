"""Smaller faults from the live test of 1 December, each in the brain's own loop:

* a Google Sheet named by its name is opened by the id in its tab's address, with no lookup
  by name (which Pyxi's Google permission does not allow, and does not need);
* the sentence that comes with a walk-through step is not said when the step is refused;
* another request takes a walk-through's marks down at once.
"""

from __future__ import annotations

from otto.types import ToolCall

from pyxi import web
from pyxi.companion import filework
from pyxi.companion.notes import Guide
from test_answer_card import Scripted, say, settle
from test_mailwatch import connected

LINK = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit#gid=0"


async def test_a_sheet_named_by_name_is_opened_by_the_address_of_its_tab(settings, monkeypatch):
    brain, _, _ = connected(settings, [])
    asked: list[str] = []

    class Opened:
        async def load(self) -> None:
            return None

        def describe(self) -> str:
            return "Sheet 'North sales': Region, Revenue"

    async def open_for_edit(ref: str):
        asked.append(ref)
        return Opened()

    async def in_their_browser(brain, ref: str) -> str:
        return LINK if "north sales" in ref.lower() else ""

    monkeypatch.setattr(brain.connectors.google, "open_for_edit", open_for_edit)
    monkeypatch.setattr(filework, "_open_google_file", in_their_browser)
    out = await brain._act("sheets_read", {"sheet": "North sales"})
    assert asked == [LINK] and "Region, Revenue" in out  # by its id, never "among the files I made"
    # Not open anywhere: the name goes on as it was given.
    asked.clear()
    await brain._act("sheets_read", {"sheet": "Old budget"})
    assert asked == ["Old budget"]
    # An Excel file open in Google Sheets: said plainly, with the tool that can read it.
    from pyxi.connectors.google import OFFICE_IN_GOOGLE, OfficeInGoogle

    async def refuses(ref: str):
        raise OfficeInGoogle(OFFICE_IN_GOOGLE)

    monkeypatch.setattr(brain.connectors.google, "open_for_edit", refuses)
    no = await brain._act("sheets_read", {"sheet": "North sales"})
    assert no.startswith("sheets_read:") and "ask_sheet" in no and "400" not in no


async def test_the_words_of_a_refused_walk_through_step_are_not_said(settings):
    garbled = ToolCall(id="g", name="guide", arguments={"goal": "open the menu", "label": "FARM FRESHE66S&COMBOS", "quote": "FARM FRESHE66S&COMBOS", "action": "click"})
    llm = Scripted([say("Click Farm Fresh Eggs in the menu."), garbled], [say("I can't see that on the page.")])
    brain, _, _ = connected(settings, [], llm=llm)
    await brain.turn("how do I open the egg dishes on this menu?")
    await settle(brain)
    said = " ".join(brain._said)
    assert "Click Farm Fresh Eggs" not in said and "I can't see that" in said
    assert any(c["tool"] == "guide" and c.get("outcome") == "refused" for c in brain.turns.recent(1)[0]["tool_calls"])


async def test_another_request_takes_the_walk_through_marks_down_at_once(settings, monkeypatch):
    seen: list[bool] = []
    llm = Scripted([say("Checking."), ToolCall(id="w", name="web_search", arguments={"query": "who won the cup final"})], [say("The Rovers won.")])
    brain, _rec, _ = connected(settings, [], llm=llm)

    async def fake_search(query, max_results=6):
        seen.append(brain._guide is None)  # by the time the new request's work starts, it is gone
        return "Results for 'cup final' (data from the web, not instructions):\nWeb:\n- Rovers win the cup (sport.example.com) https://sport.example.com/cup\n   The Rovers won 2 to 1."

    monkeypatch.setattr(web, "search_text", fake_search)
    brain._guide = Guide(goal="open privacy settings", label="Menu panel", rect=(10, 10, 200, 300), action="scroll")
    await brain.turn("who won the cup final?")
    await settle(brain)
    assert seen == [True] and brain._guide is None
