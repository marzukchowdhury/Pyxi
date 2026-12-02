"""A reply's sentences are voiced ahead of the one being said, and the note for a turn does not
read the same time zones again on every round."""

from __future__ import annotations

import asyncio
import zoneinfo

from pyxi import timecontext
from pyxi.voice.tts import Speech
from test_answer_card import make_brain


async def test_the_next_sentences_are_voiced_while_this_one_is(settings):
    brain, rec = make_brain(settings)
    started: list[str] = []
    go = asyncio.Event()

    class Slow:
        """A voice asked over the network: every sentence takes until `go`."""

        async def synthesize(self, text, voice=None):
            started.append(text)
            await go.wait()
            return Speech(text=text, wav=b"RIFF" + text.encode(), duration_s=1.0)

    brain.tts = Slow()
    brain._quiet = lambda: False
    brain._hushed = lambda: False
    words = "One is first. Two [point:1] is marked. Three [point:2] is too. Four [point:3] is last."
    task = asyncio.ensure_future(brain._stream_speech(words, agent="Pyxi", voice=None, gen=brain._speech_gen, ctx=None))
    await asyncio.sleep(0.05)
    assert len(started) == 3  # the first sentence and the two after it, all asked for at once
    go.set()
    await task
    said = [e["text"] for e in rec.of("say")]
    assert len(said) == 4 and said[0].startswith("One") and said[-1].startswith("Four")  # in order
    assert len(started) == 4  # and none asked for twice


async def test_speech_that_is_cut_short_drops_what_was_voiced_ahead(settings):
    brain, rec = make_brain(settings)
    asked: list[asyncio.Task] = []

    class Never:
        async def synthesize(self, text, voice=None):
            asked.append(asyncio.current_task())
            await asyncio.sleep(30)

    brain.tts = Never()
    brain._quiet = lambda: False
    brain._hushed = lambda: False
    words = "One is first. Two [point:1] is marked. Three [point:2] is too."
    task = asyncio.ensure_future(brain._stream_speech(words, agent="Pyxi", voice=None, gen=brain._speech_gen, ctx=None))
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0.01)
    assert asked and all(t.done() for t in asked) and rec.of("say") == []


def test_a_zone_is_read_once_however_many_the_note_names(monkeypatch):
    read: list[str] = []
    real = zoneinfo.ZoneInfo

    def counted(name):
        read.append(name)
        return real(name)

    monkeypatch.setattr(timecontext, "ZoneInfo", counted)
    monkeypatch.setattr(timecontext, "_ZONES", {})
    for _ in range(3):
        note = timecontext.now_block("America/Vancouver")
    assert "Other time zones today" in note and len(timecontext.ELSEWHERE) > 8
    assert sorted(read) == sorted({"America/Vancouver", *(name for _, name in timecontext.ELSEWHERE)})
