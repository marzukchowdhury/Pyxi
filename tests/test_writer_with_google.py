"""Quill given a Google Sheet to write from, and asked for a Google Doc (companion/filework.py).

Live, 6 December: "open a Google Doc and write a report on the top five models in this data".
Quill was handed only the sheet's link, couldn't open it, and wrote a text file; the new Doc
stayed empty.
"""

from __future__ import annotations

from typing import Any

from pyxi.companion import filework
from test_brain_and_server import make_brain
from test_notes_and_guides import Scripted

SHEET = "https://docs.google.com/spreadsheets/d/abc123XYZ/edit"
DOC = "https://docs.google.com/document/d/doc456/edit"


async def test_quill_gets_the_sheet_and_ledger_puts_it_in_the_doc(settings, monkeypatch):
    task = f"Write a report on the top five models in the sheet at {SHEET}, in a new Google Doc."
    brain, _ = make_brain(settings, llm=Scripted([("delegate", {"agent": "Quill", "task": task}), ("say", {"text": "On it."})]))
    g = brain.connectors.google
    monkeypatch.setattr(g, "connected", lambda: True)

    async def meta(sheet_id: str) -> dict[str, Any]:
        assert sheet_id == "abc123XYZ"
        return {"sheets": [{"properties": {"title": "Sheet1"}}]}

    async def values(sheet_id: str, ranges: list[str], **kw: Any) -> list[list[list[Any]]]:
        return [[["Model", "Score"], ["Alpha Nine", 93.7], ["Beta Two", 92.5]]]

    monkeypatch.setattr(g, "sheets_meta", meta, raising=False)
    monkeypatch.setattr(g, "sheets_values_batch", values, raising=False)

    async def opened(brain: Any, ref: str) -> str:
        return DOC

    monkeypatch.setattr(filework, "_open_google_file", opened)
    started: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def start(*a: Any, **k: Any) -> Any:
        started.append((a, k))

        class J:
            id, agent_name = "job-1", "Quill"

        return J()

    monkeypatch.setattr(brain.jobs, "start", start)
    await brain.turn("write the report in a Google Doc")
    (a, k), = started
    assert "Alpha Nine | 93.7" in a[1] and "Beta Two | 92.5" in a[1]
    assert k["then"] is not None and k["then"].agent == "Ledger"
    assert k["then"].params == {"google": [DOC]}


async def test_quill_without_google_is_left_alone(settings, monkeypatch):
    brain, _ = make_brain(settings)
    monkeypatch.setattr(brain.connectors.google, "connected", lambda: False)
    task, then = await filework.writer_with_google(brain, f"A report from {SHEET} in a Google Doc", None)
    assert then is None and "Alpha" not in task


def _jobs(brain: Any, monkeypatch: Any) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    started: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def start(*a: Any, **k: Any) -> Any:
        started.append((a, k))

        class J:
            id, agent_name = "job-1", str(a[0]).title()

        return J()

    monkeypatch.setattr(brain.jobs, "start", start)
    return started


def _doc(brain: Any, monkeypatch: Any, read: list[str]) -> None:
    g = brain.connectors.google
    monkeypatch.setattr(g, "connected", lambda: True)

    async def docs_read(args: dict[str, Any]) -> str:
        read.append(args["doc"])
        return "Google Doc '1 - SOP':\nStatement of Purpose\nI choosed this program becuase data matters."

    monkeypatch.setattr(g, "docs_read", docs_read, raising=False)

    async def opened(brain: Any, ref: str) -> str:
        return DOC if "doc" in ref else ""

    monkeypatch.setattr(filework, "_open_google_file", opened)


async def test_quill_asked_to_review_the_open_doc_gets_its_text_and_no_new_doc(settings, monkeypatch):
    # Live, 17 December: "I can't open the Google Doc from here", and the review never came.
    task = "Read the open Google Doc \"1 - SOP\" in full. Do NOT edit it. List every grammar problem."
    brain, _ = make_brain(settings, llm=Scripted([("delegate", {"agent": "Quill", "task": task}), ("say", {"text": "On it."})]))
    read: list[str] = []
    _doc(brain, monkeypatch, read)
    brain._google_in_front = lambda: "this doc"  # type: ignore[method-assign]
    started = _jobs(brain, monkeypatch)
    await brain.turn("go through this statement of purpose and tell me what problems it has")
    (a, k), = started
    assert read == [DOC] and "I choosed this program" in a[1]
    assert k["then"] is None  # a review is told to them, not written into a new Doc


async def test_a_deck_asked_for_from_a_doc_is_made_in_a_deck_from_its_text(settings, monkeypatch):
    # Live, 17 December: Ledger got only the Doc's link, failed in a second, and no deck came.
    task = "Create a new Google Slides presentation for this statement of purpose, with every point."
    brain, _ = make_brain(settings)
    read: list[str] = []
    _doc(brain, monkeypatch, read)
    started = _jobs(brain, monkeypatch)
    await filework.handle(brain, "edit_document", {"google": [DOC], "task": task})
    (a, k), = started
    assert read == [DOC] and "I choosed this program" in a[1]
    assert k["params"]["google"] == ["new slides: 1 - SOP"]
