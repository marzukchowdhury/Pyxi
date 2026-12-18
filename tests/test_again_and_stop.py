"""'Again' and 'a bit more' after a shortcut, a request that is only a shortcut, and 'stop'
said while Pyxi talks or works, without the talk key."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import numpy as np
import pytest

from pyxi.companion import shortcuts
from pyxi.companion.stopear import StopEar, heard_stop
from test_fast_paths import Typist, desk  # noqa: F401  (the fixture)


# ---------------------------------------------------------------------------- the words
@pytest.mark.parametrize(
    ("words", "want"),
    [
        ("again", (1, False)),
        ("Again.", (1, False)),
        ("Okay, again please.", (1, False)),
        ("a bit more", (1, False)),
        ("a little more", (1, False)),
        ("twice more", (2, False)),
        ("three more times", (3, False)),
        ("again twice", (2, False)),
        ("keep scrolling", (1, False)),
        ("do it again", (1, False)),
        ("the other way", (1, True)),
        ("a bit less", (1, True)),
        ("too far", (1, True)),
        ("go back a bit", (1, True)),
    ],
)
def test_more_of_the_last_shortcut_is_read_from_the_words(words, want):
    assert shortcuts.again(words) == want


@pytest.mark.parametrize(
    "words", ["again, and open Gmail", "tell me more", "more about this", "no more", "say that again slowly"]
)
def test_anything_more_than_again_is_a_request_of_its_own(words):
    assert shortcuts.again(words) is None


def test_a_request_that_is_only_a_shortcut_is_known_without_the_model():
    assert shortcuts.said("scroll down") == ("page down", ["pagedown"])
    assert shortcuts.said("Can you zoom in twice please?") == ("zoom in", ["ctrl+=", "ctrl+="])
    assert shortcuts.said("zoom in on this page") == ("zoom in", ["ctrl+="])
    assert shortcuts.said("go to the top") == ("top", ["ctrl+home"])
    assert shortcuts.said("refresh") == ("refresh", ["f5"])
    # Changes their work, acts on the whole desktop, a lone word that could mean anything,
    # a page that depends on the app, or more than one step: the model takes those.
    for words in ("save", "copy that", "show desktop", "start", "down", "next page", "scroll down and open the first link"):
        assert shortcuts.said(words) is None, words


# ---------------------------------------------------------------------------- pressing
@pytest.fixture
def keyed(desk, monkeypatch):  # noqa: F811
    from pyxi import windows

    brain, state = desk
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [(42, "Report - Notes", "notes.exe")])
    monkeypatch.setattr(brain, "_view_window", lambda: 42)
    brain._calls = []
    return brain, state


async def test_again_presses_the_last_shortcut_in_the_same_window(keyed):
    brain, state = keyed
    assert await brain._said_keys("zoom in twice", None)
    assert Typist.pressed == ["ctrl+=", "ctrl+="] and state["front"] == 42
    last = brain._last_keys
    Typist.pressed = []
    state["front"] = 99  # they clicked somewhere else in between
    assert await brain._said_keys("again", last)
    assert Typist.pressed == ["ctrl+=", "ctrl+="] and state["front"] == 42  # the same, in the same window
    Typist.pressed = []
    assert await brain._said_keys("a bit more", brain._last_keys)
    assert Typist.pressed == ["ctrl+="]
    Typist.pressed = []
    assert await brain._said_keys("too far", brain._last_keys)
    assert Typist.pressed == ["ctrl+-"]  # the other way
    assert all(c["instant"] for c in brain._calls)


async def test_again_needs_a_shortcut_just_before_in_a_window_still_open(keyed, monkeypatch):
    from pyxi import windows

    brain, _state = keyed
    assert not await brain._said_keys("again", None)  # nothing before it: the model sees
    old = ("page down", ["pagedown"], 42, time.monotonic() - shortcuts.AGAIN_S - 1)
    assert not await brain._said_keys("again", old)  # long ago
    snap = ("snap left", ["win+left"], 42, time.monotonic())
    assert not await brain._said_keys("again", snap)  # not one that repeats
    monkeypatch.setattr(windows, "open_windows", lambda minimized=False: [])
    assert not await brain._said_keys("again", ("page down", ["pagedown"], 42, time.monotonic()))
    assert Typist.pressed == []


async def test_a_shortcut_that_presses_nothing_goes_to_the_model(keyed, monkeypatch):
    from pyxi import windows

    brain, _state = keyed
    monkeypatch.setattr(windows, "focus", lambda hwnd: None)  # Windows won't hand the focus over
    assert not await brain._said_keys("scroll down", None)
    assert Typist.pressed == [] and brain._calls == []


async def test_only_the_request_right_after_a_shortcut_can_be_its_again(keyed):
    """A turn starts by taking the last shortcut away: an 'again' two requests later is not it."""
    brain, _state = keyed
    brain._last_keys = ("page down", ["pagedown"], 42, time.monotonic())
    assert brain._to_model("again") is False  # acted on at once, not started on early words
    brain._last_keys = None
    assert brain._to_model("again") is True


# ---------------------------------------------------------------------------- "stop" by voice
def test_a_whole_stop_is_heard_and_pyxis_own_voice_is_not():
    assert heard_stop("Stop.", [])
    assert heard_stop("Okay, stop, stop.", [])
    assert heard_stop("never mind", ["The cheapest one is the blue jacket."])
    # Pyxi saying it, heard back through the speakers:
    assert not heard_stop("Never mind.", ["Okay, never mind."])
    # Their stop over the end of Pyxi's sentence:
    assert heard_stop("the cheapest one is the blue stop", ["The cheapest one is the blue jacket at forty dollars."])
    # Talk that only has the word in it, or nothing to do with Pyxi:
    assert not heard_stop("stop the music", [])
    assert not heard_stop("I told him to stop", [])
    assert not heard_stop("can you pass the salt stop", ["Your meeting starts at noon."])


class _Mic:
    """A microphone that plays what the test hands it."""

    made: list[_Mic] = []

    def __init__(self, source, sink):
        self.source, self.sink, self.problem = source, sink, ""
        _Mic.made.append(self)

    def start(self, wait_s=3.0):
        return True

    def stop(self):
        pass


def _brain(busy: bool):
    lock = asyncio.Lock()
    stopped: list[str] = []

    async def stop_by_voice(words):
        stopped.append(words)

    b = SimpleNamespace(
        settings=SimpleNamespace(stop_by_voice=True),
        screen=SimpleNamespace(paused=False),
        listening=SimpleNamespace(active=lambda: False),
        hub=SimpleNamespace(voiced=[]),
        stt=SimpleNamespace(model_for=lambda lang: "small.en"),
        state="speaking" if busy else "idle",
        _lock=lock,
        _operator=object() if busy else None,
        _speech=None,
        _talking_until=0.0,
        _dictating_until=0.0,
        stop_by_voice=stop_by_voice,
    )
    return b, stopped


async def test_stop_said_while_she_works_stops_everything(monkeypatch):
    from pyxi.listen import live
    from pyxi.voice import stt as stt_mod

    monkeypatch.setattr(StopEar, "allowed", lambda self: True)
    monkeypatch.setattr(stt_mod, "_cached_whisper", lambda name: True)
    words = iter(["stop the music", "Stop."])

    class Ears(live.LiveEars):
        def __init__(self, stt, *, gate=None):
            super().__init__(stt, gate=gate, make_capture=_Mic, transcribe=lambda m, s, lang, task="transcribe": (next(words), "en", 1.0))

        async def _ensure_model(self):
            self._model = object()
            self._model_lang = "small.en"

    monkeypatch.setattr(live, "LiveEars", Ears)
    _Mic.made = []
    b, stopped = _brain(busy=True)
    ear = StopEar(b)
    ear.poke()
    for _ in range(40):
        if _Mic.made:
            break
        await asyncio.sleep(0.02)
    mic = _Mic.made[0]
    assert mic.source == "mic"
    loud, quiet = np.full(16000, 0.3, dtype=np.float32), np.zeros(16000, dtype=np.float32)
    t = 0.0
    for chunk in (loud, quiet, loud, quiet):  # two short stretches, a breath apart
        t += 1.0
        mic.sink(chunk, t)
    for _ in range(100):
        if stopped:
            break
        await asyncio.sleep(0.02)
    assert stopped == ["Stop."]  # "stop the music" did nothing
    # Done and quiet: the microphone is let go after a moment.
    b._operator, b.state = None, "idle"
    for _ in range(200):
        if ear._task.done():
            break
        await asyncio.sleep(0.02)
    assert ear._task.done() and ear._sub is None


async def test_the_stop_listener_stays_off_while_idle_or_not_allowed(monkeypatch):
    b, _ = _brain(busy=False)
    ear = StopEar(b)
    monkeypatch.setattr(StopEar, "allowed", lambda self: True)
    ear.poke()
    assert ear._task is None  # nothing is running: no microphone
    b2, _ = _brain(busy=True)
    ear2 = StopEar(b2)
    monkeypatch.setattr(StopEar, "allowed", lambda self: False)  # paused, a call, the setting off
    ear2.poke()
    assert ear2._task is None


def test_off_in_tests_and_replays_and_when_set_off():
    b, _ = _brain(busy=True)
    assert not StopEar(b).allowed()  # a pretend screen: never the real microphone
    b.settings.stop_by_voice = False
    assert not StopEar(b).allowed()
