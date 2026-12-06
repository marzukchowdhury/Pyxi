"""A table for a Google Sheet on screen goes in through Google, never a paste.

Live, 6 December: "make a sample" in a new Google Sheet was pasted, missed the grid, and Pyxi
asked them to click A1 first.
"""

from __future__ import annotations

from typing import Any

from pyxi.companion import filework
from test_brain_and_server import make_brain
from test_notes_and_guides import Scripted

ROWS = [["Region", "Sales"], ["West", 1200]]


async def test_ledger_delegated_with_a_google_sheet_in_front_edits_that_sheet(settings, monkeypatch):
    """Live, 6 December: "add the top 50 AI models" went to Ledger by delegate with no file;
    it asked "Which file?" and stopped, with the sheet open in front of them."""
    from pyxi import windows

    asked: list[dict[str, Any]] = []
    handle = filework.handle

    async def fake(brain: Any, name: str, args: dict[str, Any]) -> str | None:
        if name == "edit_document":
            asked.append(args)
            return "Started job-1: Ledger is on it."
        return await handle(brain, name, args)

    monkeypatch.setattr(filework, "handle", fake)
    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [(4, "Untitled spreadsheet - Google Sheets - Google Chrome", "chrome.exe")])
    task = "Fill in ranks 4 to 50 of the leaderboard below what is there."
    brain, _ = make_brain(settings, llm=Scripted([("delegate", {"agent": "Ledger", "task": task}), ("say", {"text": "On it."})]))
    brain._named_window = lambda text, ctx: 4 if ctx is None else None  # type: ignore[method-assign]
    monkeypatch.setattr(brain.connectors.google, "connected", lambda: True)
    started: list[Any] = []
    monkeypatch.setattr(brain.jobs, "start", lambda *a, **k: started.append(a))
    await brain.turn("add the top 50 models")
    assert asked and asked[0]["google"] == ["this sheet"] and asked[0]["task"] == task
    assert not started  # not a Ledger job with no file


async def test_a_google_sheet_in_front_gets_the_table_through_google(settings, monkeypatch):
    from pyxi import windows

    asked: list[dict[str, Any]] = []
    handle = filework.handle

    async def fake(brain: Any, name: str, args: dict[str, Any]) -> str | None:
        if name == "edit_document":
            asked.append(args)
            return "Started job-1: Ledger is on it."
        return await handle(brain, name, args)

    monkeypatch.setattr(filework, "handle", fake)
    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [(4, "Untitled spreadsheet - Google Sheets - Mozilla Firefox", "firefox.exe")])
    brain, rec = make_brain(settings, llm=Scripted([("paste_table", {"rows": ROWS}), ("say", {"text": "On it."})]))
    brain._named_window = lambda text, ctx: 4 if ctx is None else None  # type: ignore[method-assign]
    monkeypatch.setattr(brain.connectors.google, "connected", lambda: True)
    await brain.turn("make a sample table")
    assert asked and asked[0]["google"] == ["this sheet"] and '"Region"' in asked[0]["task"]
    assert not rec.of("action")  # nothing was pasted
