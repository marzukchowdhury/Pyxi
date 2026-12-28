"""The voice studio: preferences persist, tone tags are performed not read, cloud voices fall back."""

from __future__ import annotations

import pytest

from pyxi.config import VoiceConfig
from pyxi.voice.studio import STEADY, VoiceStudio, split_tone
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
    assert studio.prefs.voice == "Sulafat"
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

    def __init__(self, monkeypatch, status=200, error=None, down=None):
        import httpx

        self.asked: list = []
        self.down = down  # an httpx error to raise instead of answering: no internet, too slow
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
                if server.down is not None:
                    raise server.down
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
        "instructions": "Say it warm, kind and unhurried. " + STEADY,
    }
    assert len(asked["json"]["instructions"]) <= 400  # what the server keeps of it
    assert asked["timeout"] == 12.0  # never a long silence waiting for the cloud
    assert studio.last_error is None


async def test_when_the_server_cant_speak_the_voice_here_does_and_says_why(studio, monkeypatch):
    _signed_in(monkeypatch)
    studio.update(engine="gemini", voice="Achird")
    used_up = "You've used your trial's allowance. Choose a plan to keep going."
    _Server(monkeypatch, 429, {"code": "trial_allowance_used", "message": used_up})
    speech = await studio.synthesize("Here it is.")
    assert speech.wav == b"RIFF" and studio.calls[-1]["voice"] == "am_michael"  # spoken all the same
    assert studio.last_error == f"{used_up} Pyxi's own voice is speaking for now."
    _Server(monkeypatch, 502, {"code": "voice_failed", "message": "The cloud voice didn't answer."})
    studio._rest_until = 0.0  # (a while later)
    await studio.synthesize("And again.")
    assert studio.last_error == "The cloud voice didn't answer, so Pyxi's own voice is speaking for now. Try again in a minute."
    assert studio.available()["gemini"] is True  # a bad minute doesn't take the voice away
    # a server with no voice at all: it stops being offered
    _Server(monkeypatch, 503, {"code": "voice_off", "message": "The cloud voice isn't switched on."})
    studio._rest_until = 0.0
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


# ---------------------------------------------------------------- Google's voice is the default


def _signed_out(monkeypatch):
    for name in ("PYXI_BETA", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_the_default_google_voice_is_one_the_server_and_the_voice_tab_have():
    from pathlib import Path

    from pyxi.voice.studio import GEMINI_CATALOG, GOOGLE_DEFAULT_VOICE, VoiceStudio

    source = (Path(__file__).resolve().parent.parent / "cloud" / "lib" / "speak.ts").read_text(encoding="utf-8")
    assert f'"{GOOGLE_DEFAULT_VOICE}"' in source.split("export const VOICES = [", 1)[1].split("]", 1)[0]
    assert [v.vibe for v in GEMINI_CATALOG if v.id == GOOGLE_DEFAULT_VOICE] == ["Warm"]
    assert VoiceStudio.default_voice("gemini") == GOOGLE_DEFAULT_VOICE == "Sulafat"


async def test_someone_signed_in_who_never_picked_a_voice_hears_googles(studio, monkeypatch):
    _signed_in(monkeypatch)
    server = _Server(monkeypatch)
    assert studio.prefs.chosen is False and studio.speaking() == ("gemini", "Sulafat")
    shown = studio.public()
    assert (shown["engine"], shown["voice"], shown["chosen"]) == ("gemini", "Sulafat", False)
    assert studio.engine_name == "gemini"
    speech = await studio.synthesize("Here it is.")
    assert speech.wav[:4] == b"RIFF" and not studio.calls
    assert server.asked[0]["json"]["voice"] == "Sulafat" and server.asked[0]["timeout"] == 12.0
    # Changing something else is not picking a voice.
    studio.update(speed=1.2, captions=False)
    assert studio.prefs.chosen is False and studio.speaking() == ("gemini", "Sulafat")


async def test_not_signed_in_the_voice_on_this_pc_speaks_and_nothing_is_sent(studio, monkeypatch):
    _signed_out(monkeypatch)
    server = _Server(monkeypatch)
    assert studio.speaking() == ("kokoro", "af_heart") and studio.public()["engine"] == "kokoro"
    speech = await studio.synthesize("Here it is.")
    assert speech.wav == b"RIFF" and studio.calls[-1]["voice"] == "af_heart"
    assert server.asked == [] and studio.last_error is None
    # Signing in later brings Google's voice, with nothing to set.
    _signed_in(monkeypatch)
    assert studio.speaking() == ("gemini", "Sulafat")


async def test_a_local_voice_someone_picked_stays_theirs_when_signed_in(studio, monkeypatch, tmp_path):
    _signed_in(monkeypatch)
    server = _Server(monkeypatch)
    studio.update(engine="kokoro", voice="bf_emma")
    assert studio.prefs.chosen is True and studio.speaking() == ("kokoro", "bf_emma")
    await studio.synthesize("Right then.")
    assert studio.calls[-1]["voice"] == "bf_emma" and server.asked == []
    again = VoiceStudio(VoiceConfig(), tmp_path / "models", tmp_path / "voice.json")
    assert again.prefs.chosen is True and again.speaking() == ("kokoro", "bf_emma")
    # Picking the PC's first voice on purpose is a choice too, and is kept.
    studio.update(engine="kokoro", voice="af_heart")
    again = VoiceStudio(VoiceConfig(), tmp_path / "models", tmp_path / "voice.json")
    assert again.speaking() == ("kokoro", "af_heart")


def test_picking_another_google_voice_starts_from_the_one_being_heard(studio, monkeypatch, tmp_path):
    _signed_in(monkeypatch)
    studio.update(voice="Achird")  # the Voice tab showed Google's as theirs, so it sends only the voice
    assert (studio.prefs.engine, studio.prefs.voice, studio.prefs.chosen) == ("gemini", "Achird", True)
    again = VoiceStudio(VoiceConfig(), tmp_path / "models", tmp_path / "voice.json")
    assert again.speaking() == ("gemini", "Achird")


def test_a_voice_file_from_before_keeps_a_picked_voice_and_moves_everyone_else(tmp_path, monkeypatch):
    import json

    _signed_in(monkeypatch)
    before = {"speed": 1.1, "language": "en", "captions": True, "listen_here": False}

    def opened(engine: str, voice: str) -> VoiceStudio:
        path = tmp_path / f"{engine}-{voice}.json"
        path.write_text(json.dumps({**before, "engine": engine, "voice": voice}), encoding="utf-8")
        return VoiceStudio(VoiceConfig(), tmp_path / "models", path)

    # Never moved off the voice Pyxi started with: Google's from now on, their speed kept.
    never = opened("kokoro", "af_heart")
    assert never.prefs.chosen is False and never.speaking() == ("gemini", "Sulafat") and never.prefs.speed == 1.1
    # A local voice they picked, and a cloud voice they picked: both stay.
    assert opened("kokoro", "bm_george").speaking() == ("kokoro", "bm_george")
    assert opened("gemini", "Puck").speaking() == ("gemini", "Puck")
    assert opened("elevenlabs", "abc").prefs.chosen is True


async def test_offline_or_too_slow_the_voice_here_speaks_and_the_server_is_left_a_moment(studio, monkeypatch):
    import httpx

    from pyxi.voice import studio as studio_module

    _signed_in(monkeypatch)
    for down in (httpx.ConnectError("getaddrinfo failed"), httpx.ReadTimeout("timed out")):
        studio._rest_until, studio.last_error = 0.0, None
        studio.calls.clear()
        server = _Server(monkeypatch, down=down)
        speech = await studio.synthesize("Here it is.")
        assert speech.wav == b"RIFF" and studio.calls[-1]["voice"] == "af_heart"  # spoken all the same
        assert "Pyxi's own voice is speaking" in studio.last_error
        # The next lines are not held up asking a server that just did not answer.
        await studio.synthesize("And the next.")
        await studio.synthesize("And one more.")
        assert len(server.asked) == 1 and len(studio.calls) == 3
        # Pressing a voice to hear it still asks.
        await studio.preview("gemini", "Achird")
        assert len(server.asked) == 2
    # A minute on, the server is asked again.
    assert studio_module.UNREACHED_FOR_S == 60.0
    studio._rest_until = 0.0
    back = _Server(monkeypatch)
    assert (await studio.synthesize("Back.")).wav[:4] == b"RIFF" and len(back.asked) == 1
    assert studio.speaking() == ("gemini", "Sulafat")  # the default never changed


def test_removing_their_own_google_key_goes_back_to_what_pyxi_starts_with(studio, monkeypatch):
    _signed_out(monkeypatch)
    assert studio.keys.save("gemini", "made-up-key-0123456789") == ""
    studio.update(engine="gemini", voice="Kore")
    studio.forget_key("gemini")
    assert studio.prefs.chosen is False and studio.speaking() == ("kokoro", "af_heart")
    # Signed in, the voice they picked still comes with Pyxi: it stays.
    _signed_in(monkeypatch)
    assert studio.keys.save("gemini", "made-up-key-0123456789") == ""
    studio.update(engine="gemini", voice="Kore")
    studio.forget_key("gemini")
    assert studio.speaking() == ("gemini", "Kore")


DAY_IS_USED_UP = (
    'HTTP 429: {"error":{"message":"Rate limit exceeded for model gemini-3.8-flash-tts (limit: 100 '
    'requests per day on Tier 1). Please retry in 7h12m3.5s."}}'
)


async def test_a_voice_that_ran_out_is_not_heard_in_turns_with_another(studio, monkeypatch):
    """Live, 27 December: Google's voice reached its 100 lines a day in the middle of a talk. It
    was asked again for every sentence, some went through, and two people spoke by turns."""
    import asyncio
    import time

    assert studio.keys.save("gemini", "made-up-key-0123456789") == ""
    studio.update(engine="gemini", voice="Sadachbia")
    asked, answers = [], []

    async def gemini(voice, text, tone, speed):
        asked.append(text)
        slow, ok = answers.pop(0)
        await asyncio.sleep(slow)
        if not ok:
            raise RuntimeError(DAY_IS_USED_UP)
        return studio_speech(text)

    def studio_speech(text):
        from pyxi.voice.tts import Speech

        return Speech(text=text, wav=b"CLOUD", duration_s=1.0)

    monkeypatch.setattr(studio, "_gemini", gemini)
    # Sentences are asked for side by side. The first is still on its way when the second is
    # refused: both are said by the voice on this PC, and a man's voice stays a man's.
    answers[:] = [(0.05, True), (0.0, False)]
    said = await asyncio.gather(studio.synthesize("One."), studio.synthesize("Two."))
    assert [s.wav for s in said] == [b"RIFF", b"RIFF"]
    assert {c["voice"] for c in studio.calls} == {"am_michael"}
    # Not asked again until it says it can be, however many lines there are.
    answers[:] = [(0.0, True)] * 5
    for _ in range(5):
        assert (await studio.synthesize("More.")).wav == b"RIFF"
    assert asked == ["One.", "Two."]
    left = studio._rest_until - time.monotonic()
    assert left > 5.9 * 3600 and left <= 6 * 3600  # it said seven hours: six at most
    # Another voice they pick is asked at once.
    studio.update(voice="Kore")
    assert (await studio.synthesize("Hello.")).wav == b"CLOUD"


def test_when_a_voice_says_to_come_back():
    from pyxi.voice.studio import _retry_in

    assert _retry_in(DAY_IS_USED_UP) == 25923.5  # 7 h, 12 min and 3.5 s
    assert _retry_in("Please retry in 38.2s.") == 38.2 and _retry_in("Please retry in 7m") == 420
    assert _retry_in("quota_exceeded") == 0


def test_who_stands_in_sounds_like_them(studio):
    from pyxi.voice.studio import GEMINI_CATALOG, GEMINI_MEN, KOKORO_CATALOG

    here = {v.id: v.gender for v in KOKORO_CATALOG}
    assert {v.id for v in GEMINI_CATALOG} >= GEMINI_MEN
    for v in GEMINI_CATALOG:
        assert here[studio.stands_in("gemini", v.id)] == ("m" if v.id in GEMINI_MEN else "f"), v.id
