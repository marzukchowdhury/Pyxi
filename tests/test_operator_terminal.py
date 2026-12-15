"""Typing into a terminal is running a command: the hands hold it to run_command's rules
(companion/operator.py, companion/shell.py). Pretend hands: nothing is really typed."""

from __future__ import annotations

import time

import pytest
from PIL import Image

from pyxi.companion import operator as operator_mod
from pyxi.companion.operator import terminal_kind
from pyxi.screen.context import ScreenContext, WindowInfo
from test_operator import Scripted, operator


def window(title: str, process: str, hwnd: int = 77) -> ScreenContext:
    ctx = ScreenContext(time.time(), WindowInfo(title, process, (0, 0, 1366, 768), hwnd), [], Image.new("RGB", (1366, 768), "black"))
    ctx.model_scale = 1.0
    return ctx


def typing(text: str) -> Scripted:
    return Scripted(
        ("act", {"actions": [{"do": "type", "text": text}, {"do": "press", "text": "enter"}]}),
        ("done", {"ok": False, "summary": "Stopped."}),
    )


@pytest.fixture(autouse=True)
def not_elevated(monkeypatch):
    monkeypatch.setattr(operator_mod, "_elevated", lambda hwnd: False)


def test_which_windows_are_terminals():
    assert terminal_kind(WindowInfo("Windows PowerShell", "WindowsTerminal.exe")) == "powershell"
    assert terminal_kind(WindowInfo("Command Prompt", "cmd.exe")) == "cmd"
    assert terminal_kind(WindowInfo("C:\\WINDOWS\\system32\\cmd.exe", "conhost.exe")) == "cmd"
    assert terminal_kind(WindowInfo("report.py - code - Visual Studio Code", "Code.exe"), "Terminal 1, pwsh") == "powershell"
    assert terminal_kind(WindowInfo("report.py - code - Visual Studio Code", "Code.exe"), "report.py") == ""
    assert terminal_kind(WindowInfo("Untitled - Notepad", "notepad.exe")) == ""


async def test_a_command_pyxi_never_runs_is_not_typed():
    box = []
    op = operator(typing("format C: /q"), box, capture=lambda: window("Command Prompt", "cmd.exe"), allow=True)
    out = await op.run("free up space on my PC")
    assert not any(d[0] == "type" for d in box[0].did)
    assert "never runs that command" in out.steps[0].note


async def test_a_change_asks_first_and_a_no_types_nothing():
    box, asked = [], []
    op = operator(typing("pip install requests"), box, capture=lambda: window("Windows PowerShell", "WindowsTerminal.exe"), asked=asked)
    out = await op.run("install requests")
    assert asked and asked[0].startswith("Type this into PowerShell and run it? It changes your PC")
    assert not any(d[0] == "type" for d in box[0].did) and "declined" in out.steps[0].note


async def test_a_change_they_allow_is_typed():
    box, asked = [], []
    op = operator(typing("pip install requests"), box, capture=lambda: window("Windows PowerShell", "WindowsTerminal.exe"), allow=True, asked=asked)
    await op.run("install requests")
    assert len(asked) == 1 and ("type", "pip install requests") in box[0].did


async def test_a_read_is_typed_without_a_card():
    box, asked = [], []
    op = operator(typing("Get-Date"), box, capture=lambda: window("Windows PowerShell", "WindowsTerminal.exe"), asked=asked)
    await op.run("what's the date in the terminal")
    assert not asked and ("type", "Get-Date") in box[0].did


async def test_an_admin_terminal_gets_a_note_not_blind_typing(monkeypatch):
    monkeypatch.setattr(operator_mod, "_elevated", lambda hwnd: True)
    box = []
    op = operator(typing("Get-Date"), box, capture=lambda: window("Administrator: Windows PowerShell", "WindowsTerminal.exe"), allow=True)
    out = await op.run("show the date")
    assert not any(d[0] == "type" for d in box[0].did)
    assert "runs as administrator" in out.steps[0].note and "Get-Date" in out.steps[0].note


async def test_other_apps_are_not_terminals():
    box, asked = [], []
    op = operator(typing("format C: /q"), box, capture=lambda: window("Untitled - Notepad", "notepad.exe"), asked=asked)
    await op.run("write this note")
    assert not asked and ("type", "format C: /q") in box[0].did


def test_mac_terminals_are_known_by_their_app_names():
    assert terminal_kind(WindowInfo("zsh", "Terminal")) == "powershell"  # (the rules used; never typed unasked on a Mac)
    assert terminal_kind(WindowInfo("~ (zsh)", "iTerm2")) == "powershell"
    assert terminal_kind(WindowInfo("report.py", "Code"), "Terminal 1, zsh") == "powershell"
    assert terminal_kind(WindowInfo("Notes", "Notes")) == ""


async def test_on_a_mac_even_a_read_asks_first(monkeypatch):
    """zsh is judged by PowerShell's rules, so on a Mac nothing typed into a terminal is taken
    as harmless, and Windows' administrator check is not made."""
    monkeypatch.setattr(operator_mod.sys, "platform", "darwin")
    monkeypatch.setattr(operator_mod, "_elevated", lambda hwnd: pytest.fail("the admin check is Windows only"))
    box, asked = [], []
    op = operator(typing("ls"), box, capture=lambda: window("~ (zsh)", "Terminal"), asked=asked)
    out = await op.run("list my files in the terminal")
    assert asked and asked[0].startswith("Type this into Terminal and run it? It may change your Mac.")
    assert not any(d[0] == "type" for d in box[0].did) and "declined" in out.steps[0].note
