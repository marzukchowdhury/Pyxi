"""Notes for one app, from them, brought up only while that app is in front."""

from __future__ import annotations

from types import SimpleNamespace

from otto.storage.memory import MemoryStore

from pyxi.companion import appnotes
from test_fast_paths import desk  # noqa: F401  (the fixture)


def win(process: str, title: str):
    return SimpleNamespace(process=process, title=title)


def test_an_app_is_kept_under_its_plain_name():
    assert appnotes.key("Microsoft Excel") == "excel"
    assert appnotes.key("github.com") == "github"
    assert appnotes.key("Google Sheets") == "sheets"
    assert appnotes.key("") == ""


def test_notes_come_up_only_in_their_app(tmp_path):
    store = MemoryStore(tmp_path / "m.db")
    store.remember(appnotes.scope("Excel"), "sheet", "They always use the Sales sheet")
    store.remember(appnotes.scope("GitHub"), "repo", "Their main repo is pyxi")
    store.remember("agent:pyxi", "name", "Call them Sam")
    name, notes = appnotes.notes_for(store, win("EXCEL.EXE", "Budget.xlsx - Excel"))
    assert name == "excel" and notes == ["They always use the Sales sheet"]
    name, notes = appnotes.notes_for(store, win("firefox.exe", "pyxi/pyxi: Pull requests - GitHub - Mozilla Firefox"))
    assert notes == ["Their main repo is pyxi"]
    assert appnotes.notes_for(store, win("notepad.exe", "Untitled - Notepad")) == ("", [])
    assert "Sales sheet" in appnotes.note("excel", ["They always use the Sales sheet"])


async def test_remember_for_an_app_and_forget_it(desk):  # noqa: F811
    brain, _state = desk
    brain._calls = [{"tool": "say"}]
    brain._ctx = SimpleNamespace(
        window=SimpleNamespace(hwnd=42, title="Budget.xlsx - Excel", process="EXCEL.EXE", app="EXCEL"), excluded=None
    )
    await brain._act("remember", {"key": "sheet", "content": "They always use the Sales sheet", "app": "this app"})
    assert [m.content for m in brain.memory.all("app:excel")] == ["They always use the Sales sheet"]
    assert any("Sales sheet" in n for n in brain._app_notes())
    brain._ctx.window = SimpleNamespace(hwnd=7, title="Untitled - Notepad", process="notepad.exe", app="notepad")
    assert brain._app_notes() == []  # another app: not brought up
    await brain._act("forget", {"app": "Excel"})
    assert brain.memory.all("app:excel") == []


async def test_a_fact_with_no_app_is_kept_as_before(desk):  # noqa: F811
    brain, _state = desk
    brain._calls = [{"tool": "say"}]
    await brain._act("remember", {"key": "team", "content": "They work on the design team"})
    assert [m.content for m in brain.memory.all("agent:pyxi")] == ["They work on the design team"]
