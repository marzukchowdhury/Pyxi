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
