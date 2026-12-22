"""Boxes that open or save a file: Enter there is not asked about for a label's weak word,
and a file name put in one says which folder the box is in."""

import asyncio
import time
from types import SimpleNamespace

from PIL import Image
from tests.test_operator import Scripted, operator

from pyxi.companion.operator import _file_dialog, _risky_label, _saved_where
from pyxi.screen.context import ScreenContext, UIElement, WindowInfo


def dialog(*extra: UIElement, title: str = "Select a media resource") -> ScreenContext:
    ctx = ScreenContext(
        time.time(),
        WindowInfo(title, "capcut.exe", (0, 0, 1000, 700)),
        [
            UIElement(1, "File name:", "ComboBox", (100, 600, 400, 24)),
            UIElement(2, "Open", "SplitButton", (520, 640, 80, 24)),
            UIElement(3, "Cancel", "Button", (610, 640, 80, 24)),
            *extra,
        ],
        Image.new("RGB", (1000, 700), "white"),
    )
    ctx.model_scale = 1.0
    return ctx


def page() -> ScreenContext:
    ctx = ScreenContext(time.time(), WindowInfo("Checkout", "firefox.exe", (0, 0, 1000, 700)),
                        [UIElement(1, "Card number", "Edit", (10, 10, 200, 20))], Image.new("RGB", (1000, 700)))
    ctx.model_scale = 1.0
    return ctx


def test_a_file_box_is_told_apart():
    assert _file_dialog(dialog())
    assert _file_dialog(dialog(title="Save As")) and not _file_dialog(page())


def test_in_a_file_box_confirm_is_not_risky_but_delete_still_is():
    assert not _risky_label("confirm", dialog())
    assert not _risky_label("Submit the file selection", dialog())
    assert _risky_label("delete the selected file", dialog())
    assert _risky_label("confirm", page())  # elsewhere, as before


def test_the_enter_that_opens_a_clip_is_not_asked_about():
    asked: list = []
    op = operator(Scripted(), [], asked=asked)
    op._task = "import the clip"
    line, note = asyncio.run(op._do(op.make_hands(), dialog(), {"do": "press", "text": "enter", "label": "confirm"}, 1))
    assert line == "pressed enter" and asked == []
    _, note = asyncio.run(op._do(op.make_hands(), dialog(), {"do": "press", "text": "enter", "risky": True}, 1))
    assert note == "declined by the user" and asked  # said risky by the model: asked, as before


def test_a_file_name_says_which_folder_the_box_is_in():
    box = dialog(UIElement(4, r"Address: C:\Users\Someone\Pictures", "ToolBar", (100, 40, 600, 24)), title="Save As")
    got = SimpleNamespace(name="File name:", now="lake (edited)")
    assert "Pictures" in _saved_where(box, got) and "whole path" in _saved_where(box, got)
    assert _saved_where(box, SimpleNamespace(name="File name:", now=r"C:\work\lake.jpg")) == ""  # a whole path
    assert _saved_where(box, SimpleNamespace(name="Search", now="lake")) == ""
    assert _saved_where(dialog(), got) == ""  # no folder shown: nothing to say


def photo_editor() -> ScreenContext:
    ctx = ScreenContext(
        time.time(),
        WindowInfo("lake.jpg - Photos", "photos.exe", (0, 0, 1000, 700)),
        [
            UIElement(1, "Brightness", "Text", (700, 200, 100, 20)),
            UIElement(2, "Brightness", "Slider", (700, 230, 250, 20)),
        ],
        Image.new("RGB", (1000, 700), "white"),
    )
    ctx.model_scale = 1.0
    return ctx


def test_a_slider_aimed_at_by_its_words_is_never_clicked():
    hands_box: list = []
    op = operator(Scripted(), hands_box)
    op.control = None  # mouse and keyboard only
    _, note = asyncio.run(
        op._do(op.make_hands(), photo_editor(), {"do": "set_value", "quote": "Brightness slider", "text": "40"}, 1)
    )
    assert note.startswith("skipped: that is a slider")
    assert not [d for h in hands_box for d in h.did]  # nothing clicked or typed
    _, note = asyncio.run(op._do(op.make_hands(), photo_editor(), {"do": "set_value", "box": [760, 232, 20, 10], "text": "40"}, 1))
    assert note.startswith("skipped: that is a slider")


def test_a_slider_aimed_at_by_its_words_is_set_itself():
    class Sliders:
        def __init__(self):
            self.set = []

        def set_value(self, aim, text, wait_s=0.0, if_empty=False):
            from pyxi.screen.control import Done

            self.set.append((aim.name, aim.role, text))
            return Done(ok=True, name=aim.name, role="Slider", now=text, sure=True)

    op = operator(Scripted(), [])
    op.control = Sliders()
    line, _ = asyncio.run(
        op._do(op.make_hands(), photo_editor(), {"do": "set_value", "quote": "Brightness", "text": "40"}, 1)
    )
    assert op.control.set == [("Brightness", "Slider", "40")] and "it now reads that" in line
