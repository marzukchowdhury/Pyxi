"""Asked to summarise, explain or go through what is open, Pyxi reads all of it, the parts
scrolled out of sight too (screen/pagetext.py, Brain._whole_of)."""

from __future__ import annotations

import sys

import pytest

from conftest import FakeScreen
from pyxi.companion import brain as brain_mod
from pyxi.screen import pagetext
from test_answer_card import Scripted, make_brain, say

PAGE = "Ranked business ideas\n" + "\n".join(f"{n}. Idea number {n}, with its costs and risks." for n in range(1, 40))


@pytest.fixture
def real_window(monkeypatch):
    """The test's screen counts as this PC's own, and its window reads as PAGE."""
    monkeypatch.setattr(brain_mod, "ScreenReader", FakeScreen)
    monkeypatch.setattr(sys, "platform", "win32")
    read: list[tuple[int, str]] = []

    def fake_read(hwnd, title, most=pagetext.MOST):
        read.append((hwnd, title))
        return PAGE

    monkeypatch.setattr(pagetext, "read", fake_read)
    return read


def _with_window(brain):
    brain.screen.ctx.window.hwnd = 4242
    return brain


async def test_asked_to_summarise_the_model_gets_all_of_the_page(settings, real_window):
    llm = Scripted([say("It ranks 39 ideas.")])
    brain, _ = make_brain(settings, llm)
    _with_window(brain)
    await brain.turn("summarize everything ChatGPT wrote me here")
    assert real_window and real_window[0][0] == 4242
    assert "39. Idea number 39" in llm.prompts[0]  # the end of it, far below the screen
    assert "never only the part on screen" in llm.prompts[0]


async def test_a_request_about_something_else_reads_nothing_more(settings, real_window):
    llm = Scripted([say("Opening it.")])
    brain, _ = make_brain(settings, llm)
    _with_window(brain)
    await brain.turn("which laptop should I buy for video editing")
    assert real_window == [] and "Idea number" not in llm.prompts[0]


async def test_a_pretend_screen_is_never_read(settings, monkeypatch):
    read = []
    monkeypatch.setattr(pagetext, "read", lambda *a, **k: read.append(a) or PAGE)
    llm = Scripted([say("Okay.")])
    brain, _ = make_brain(settings, llm)
    _with_window(brain)
    await brain.turn("summarize this page")
    assert read == []


def test_the_page_title_is_the_window_title_without_the_browser():
    assert pagetext.page_title("Ranked Business Ideas 2027 \u2014 Mozilla Firefox") == "Ranked Business Ideas 2027"
    assert pagetext.page_title("Inbox - Gmail - Google Chrome") == "Inbox - Gmail"
    assert pagetext.page_title("Notes.txt - Notepad") == "Notes.txt - Notepad"


def test_off_windows_nothing_is_read(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert pagetext.read(1, "x") == ""
