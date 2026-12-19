"""Clearly heard on the PC: acted on at once, without waiting for the cloud's words.

Measured 18 December: waiting for the cloud cost 2.7 s on every spoken question. The PC's
words are used straight away only when Whisper is sure of every stretch of them; anything
less still waits for the cloud, as before (test_heard_early.py).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from pyxi.config import VoiceConfig
from pyxi.voice import stt


def seg(text: str, logprob: float = -0.1, no_speech: float = 0.01, compression: float = 0.8):
    return SimpleNamespace(text=text, avg_logprob=logprob, no_speech_prob=no_speech, compression_ratio=compression)


def test_a_clear_sentence_is_sure():
    assert stt.sure_enough([seg("Make it warmer and add some contrast.")])


def test_a_doubtful_word_a_short_command_or_noise_is_not():
    assert not stt.sure_enough([seg("Open the expert settings.", logprob=-0.29)])  # the slip, measured
    assert not stt.sure_enough([seg("Zoom in.")])  # too short to judge: waits, as before
    assert not stt.sure_enough([seg("Thanks for watching.", no_speech=0.7)])
    assert not stt.sure_enough([seg("contrast contrast contrast contrast", compression=2.6)])
    assert not stt.sure_enough([seg("Set the saturation"), seg("to one thirty", logprob=-0.4)])
    assert not stt.sure_enough([])


class Cloud:
    def __init__(self) -> None:
        self.cancelled = False
        self.asked = 0

    async def transcribe(self, samples, language, hints=None):
        self.asked += 1
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return "Make it warmer and add some contrast."


def ears(monkeypatch, sure: bool):
    t = stt.Transcriber(VoiceConfig(stt_model="base.en", stt_device="cpu"))
    t.ears = cloud = Cloud()
    monkeypatch.setattr(t, "listens_in_the_cloud", lambda: True)
    monkeypatch.setattr(stt, "decode_audio", lambda audio: [0.0] * 32000)

    async def scored(name, samples, language, scored=False):
        return "Make it warmer and add some contrast", "en", sure

    monkeypatch.setattr(t, "_local_scored", scored)
    return t, cloud


async def test_sure_words_are_final_at_once_and_the_cloud_is_not_waited_for(monkeypatch):
    t, cloud = ears(monkeypatch, sure=True)
    text, final, took, _ = await t.early(b"clip", "en")
    assert text == "Make it warmer and add some contrast" and final is None
    assert took < 1.0
    await asyncio.sleep(0)
    assert cloud.cancelled  # not asked to finish: nothing more is spent on it


async def test_words_not_sure_still_wait_for_the_cloud(monkeypatch):
    t, _ = ears(monkeypatch, sure=False)
    monkeypatch.setattr(stt, "CLOUD_WAIT_S", 0.05)
    monkeypatch.setattr(stt, "CLOUD_WAIT_PER_S", 0.0)
    _, final, _, _ = await t.early(b"clip", "en")
    assert final is not None  # the brain holds every move until the final words agree
    assert await final == "Make it warmer and add some contrast"  # the cloud too slow: the PC's


async def test_the_pc_words_alone_are_told_and_reused(monkeypatch):
    from pyxi.voice import stt as stt_mod

    t = stt_mod.Transcriber.__new__(stt_mod.Transcriber)
    asked = {"cloud": 0, "pc": 0}

    async def pc_words(samples, language, scored=False):
        asked["pc"] += 1
        return ("Pyxi open the file", True)

    monkeypatch.setattr(t, "_pc_words", pc_words, raising=False)
    monkeypatch.setattr(t, "listens_in_the_cloud", lambda: True, raising=False)
    monkeypatch.setattr(stt_mod, "decode_audio", lambda audio: [0.0] * 16000)
    assert await t.pc_heard(b"x") == ("Pyxi open the file", True)
    assert asked == {"cloud": 0, "pc": 1}
    monkeypatch.setattr(t, "listens_in_the_cloud", lambda: False, raising=False)
    assert await t.pc_heard(b"x") is None  # not heard in the cloud anyway: the usual way
