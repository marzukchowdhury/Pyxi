"""The voice studio: preferences persist, tone tags are performed not read, cloud voices fall back."""

from __future__ import annotations

import pytest

from pyxi.config import VoiceConfig
from pyxi.voice.studio import VoiceStudio, split_tone
from pyxi.voice.tts import Speech, split_sentences, strip_tags


@pytest.fixture
def studio(tmp_path, monkeypatch):
    s = VoiceStudio(VoiceConfig(), tmp_path / "models", tmp_path / "voice.json")
    calls: list[dict] = []

    async def fake_kokoro(text, *, voice, speed, lang):
        calls.append({"text": text, "voice": voice, "speed": speed, "lang": lang})
        return Speech(text=text, wav=b"RIFF", duration_s=1.0)

    monkeypatch.setattr(s.kokoro, "synthesize_with", fake_kokoro)
    s.calls = calls  # type: ignore[attr-defined]
    return s


def test_prefs_persist_and_switching_engine_picks_a_voice(studio, tmp_path):
    studio.update(engine="gemini")
    assert studio.prefs.voice == "Puck"
    studio.update(speed=1.25, language="es", captions=False)
    again = VoiceStudio(VoiceConfig(), tmp_path / "models", tmp_path / "voice.json")
    assert (again.prefs.engine, again.prefs.speed, again.prefs.language, again.prefs.captions) == (
        "gemini",
        1.25,
        "es",
        False,
    )


def test_tone_tags_are_performed_not_spoken():
    assert split_tone("{Playful} Ha, nice.") == ("playful", "Ha, nice.")
    assert strip_tags("{dry} Nine settings pages [laugh].") == "Nine settings pages ."
    assert split_sentences("Sure. {dry} Nine pages.") == ["Sure.", "{dry} Nine pages."]


async def test_teammates_keep_their_own_kokoro_voice(studio):
    studio.update(engine="gemini")
    await studio.synthesize("Found it.", voice="am_puck")
    assert studio.calls[-1]["voice"] == "am_puck"


async def test_a_failing_cloud_voice_falls_back_and_says_why(studio, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    studio.update(engine="elevenlabs", voice="abc")

    async def boom(*a, **k):
        raise RuntimeError("HTTP 401: quota_exceeded")

    monkeypatch.setattr(studio, "_eleven", boom)
    speech = await studio.synthesize("{excited} It works!")
    assert speech.wav == b"RIFF" and studio.calls[-1]["voice"] == "af_heart"
    assert studio.calls[-1]["speed"] == pytest.approx(1.06)  # excited reads a touch quicker
    assert "ElevenLabs voice failed" in (studio.last_error or "")


async def test_spanish_gets_a_spanish_voice(studio):
    studio.update(language="es")
    await studio.synthesize("Hola, soy Pyxi.")
    assert studio.calls[-1]["lang"] == "es" and studio.calls[-1]["voice"] == "ef_dora"


def test_recorded_clips_decode_with_current_pyav():
    """The overlay records webm/opus; we decode it ourselves (faster-whisper's decoder breaks on
    newer PyAV)."""
    import io

    import av
    import numpy as np

    from pyxi.voice.stt import decode_audio

    buf = io.BytesIO()
    with av.open(buf, mode="w", format="webm") as out:
        stream = out.add_stream("libopus", rate=48000)
        stream.layout = "mono"
        tone = (np.sin(np.linspace(0, 440 * 2 * np.pi, 48000)) * 12000).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(tone.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = 48000
        for pkt in stream.encode(frame):
            out.mux(pkt)
        for pkt in stream.encode(None):
            out.mux(pkt)
    samples = decode_audio(buf.getvalue())
    assert samples.dtype == np.float32 and 14000 < len(samples) < 18000  # ~1 s at 16 kHz
    assert 0.2 < float(np.abs(samples).max()) <= 1.0


async def test_missing_gpu_libraries_fall_back_to_cpu(monkeypatch):
    from pyxi.voice.stt import Transcriber

    cfg = VoiceConfig(stt_device="cuda")
    tr = Transcriber(cfg)
    loads: list[str] = []

    class Model:
        def __init__(self, device: str) -> None:
            self.device = device

        def transcribe(self, audio, **kw):
            if self.device == "cuda":
                raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
            return iter([type("S", (), {"text": " hello "})()]), type("I", (), {"language": "en"})()

    def load(name: str):
        loads.append(cfg.stt_device)
        return Model(cfg.stt_device)

    monkeypatch.setattr(tr, "_load", load)
    monkeypatch.setattr("pyxi.voice.stt.decode_audio", lambda data: data)
    text, _, lang = await tr.transcribe(b"x", "en")
    assert (text, lang, loads, cfg.stt_device) == ("hello", "en", ["cuda", "cpu"], "cpu")


# ---------------------------------------------------------------- the voice that comes with Pyxi


def _wav(seconds: float = 1.5) -> bytes:
    import io
    import wave

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * int(24000 * seconds))
    return out.getvalue()


class _Server:
    """Pyxi's server, for one test: what it was asked, and what it answers."""

    def __init__(self, monkeypatch, status=200, error=None):
        import httpx

        self.asked: list = []
        server = self

        class Client:
            def __init__(self, *a, **k):
                self.timeout = k.get("timeout")

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, json=None):
                server.asked.append({"url": url, "headers": headers, "json": json, "timeout": self.timeout})
                if status == 200:
                    return httpx.Response(200, content=_wav(), headers={"Content-Type": "audio/wav"})
                return httpx.Response(status, json={"error": error or {}})

        monkeypatch.setattr(httpx, "AsyncClient", Client)


def _signed_in(monkeypatch):
    monkeypatch.setenv("PYXI_BETA", "1")
    monkeypatch.setenv("PYXI_OPENROUTER_URL", "https://api.example.com/api/v1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "pyxi_test_token")
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_the_gemini_voices_come_with_pyxi_only_when_signed_in(studio, monkeypatch):
    for name in ("PYXI_BETA", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert studio.available()["gemini"] is False and studio.public()["included"] == {"gemini": False}
    _signed_in(monkeypatch)
    assert studio.available()["gemini"] is True and studio.public()["included"] == {"gemini": True}
    # a key of their own: the voice is theirs, not Pyxi's to count
    monkeypatch.setenv("GEMINI_API_KEY", "their-own-key")
    assert studio.available()["gemini"] is True and studio.public()["included"] == {"gemini": False}
    # a token that isn't Pyxi's, or a server that isn't https: not signed in
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-their-own")
    assert studio.available()["gemini"] is False


async def test_a_line_is_spoken_by_pyxis_server_with_no_key_here(studio, monkeypatch):
    _signed_in(monkeypatch)
    server = _Server(monkeypatch)
    studio.update(engine="gemini", voice="Achird")
    speech = await studio.synthesize("{warm} July had the lowest revenue [laugh].")
    assert speech.wav and speech.wav[:4] == b"RIFF" and speech.duration_s == pytest.approx(1.5, abs=0.01)
    assert speech.text == "July had the lowest revenue ."  # what the caption shows: no tags
    assert not studio.calls  # the voice on this PC said nothing
    asked = server.asked[0]
    assert asked["url"] == "https://api.example.com/api/v1/audio/speech"
    assert asked["headers"]["Authorization"] == "Bearer pyxi_test_token" and "X-Pyxi-Version" in asked["headers"]
    assert asked["json"] == {
        "input": "July had the lowest revenue .",
        "voice": "Achird",
        "instructions": "Say it warm, kind and unhurried.",
    }
    assert asked["timeout"] == 12.0  # never a long silence waiting for the cloud
    assert studio.last_error is None


async def test_when_the_server_cant_speak_the_voice_here_does_and_says_why(studio, monkeypatch):
    _signed_in(monkeypatch)
    studio.update(engine="gemini", voice="Achird")
    used_up = "You've used your trial's allowance. Choose a plan to keep going."
    _Server(monkeypatch, 429, {"code": "trial_allowance_used", "message": used_up})
    speech = await studio.synthesize("Here it is.")
    assert speech.wav == b"RIFF" and studio.calls[-1]["voice"] == "af_heart"  # spoken all the same
    assert studio.last_error == f"{used_up} Pyxi's own voice is speaking for now."
    _Server(monkeypatch, 502, {"code": "voice_failed", "message": "The cloud voice didn't answer."})
    await studio.synthesize("And again.")
    assert studio.last_error == "The cloud voice didn't answer, so Pyxi's own voice is speaking for now. Try again in a minute."
    assert studio.available()["gemini"] is True  # a bad minute doesn't take the voice away
    # a server with no voice at all: it stops being offered
    _Server(monkeypatch, 503, {"code": "voice_off", "message": "The cloud voice isn't switched on."})
    await studio.synthesize("Once more.")
    assert "isn't available right now" in studio.last_error
    assert studio.available()["gemini"] is False


def test_every_voice_offered_is_one_the_server_lets_through():
    import re
    from pathlib import Path

    from pyxi.voice.studio import GEMINI_CATALOG

    source = (Path(__file__).resolve().parent.parent / "cloud" / "lib" / "speak.ts").read_text(encoding="utf-8")
    allowed = set(re.findall(r'"([A-Z][a-z]+)"', source.split("export const VOICES = [", 1)[1].split("]", 1)[0]))
    assert len(allowed) == 30
    assert {v.id for v in GEMINI_CATALOG} <= allowed
