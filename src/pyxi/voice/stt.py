"""Push-to-talk transcription with faster-whisper, on this PC (Bengali excepted, see below).

The overlay records with MediaRecorder (webm/opus) and sends the clip; faster-whisper
decodes it with its bundled PyAV/FFmpeg, so no system FFmpeg install is needed. The model
loads lazily on first use and stays warm afterwards.

English uses the small, fast English-only model. Any other language, or "Automatic", uses a
multilingual model (downloaded once, on first use) that also reports which language you spoke,
so Pyxi can answer in it.

Memory: a model loads when the talk key goes down (it is ready before the user stops speaking),
only one stays loaded at a time, and it is let go after a few idle minutes
(``voice.unload_after_s``), so an idle Pyxi holds none. The GPU is used only when its CUDA
libraries are really there: just trying it costs about 500 MB that never comes back.

Bengali is different: every stock Whisper model tested on real Bengali speech either looped or
misheard most words (small: 168% character errors, large-v3: 35%). So Bengali goes to a cloud
model that hears it well (Gemini 3.1 Flash-Lite via OpenRouter: 14%, about $0.001 a minute),
through the beta server in the beta. Offline, a Bengali fine-tuned Whisper on the PC takes over
(18%, 1.5 GB, `pyxi setup-voice --bengali`). In Automatic, the local model first decides whether
you spoke English: it is very sure about English (0.92 and up on English, 0.14 or less on
Bengali) even when it can't tell which other language it heard, so English stays on the PC and
free, and only speech it can't place goes to the cloud.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

from pyxi import cloud
from pyxi.config import VoiceConfig
from pyxi.llm import NO_TRAINING

log = logging.getLogger(__name__)


async def _done(value: Any) -> Any:
    return value


def decode_audio(data: bytes | str | Path, rate: int = 16000):
    """webm/opus (or any container FFmpeg reads), as bytes or a file's path -> 16 kHz mono
    float32 samples.

    Decoded here with PyAV's current API rather than inside faster-whisper, whose decoder
    breaks on newer PyAV releases (they removed an argument it passes).
    """
    import av
    import numpy as np

    chunks = []
    source = io.BytesIO(data) if isinstance(data, bytes | bytearray) else str(data)
    with av.open(source, mode="r") as container:
        stream = next(s for s in container.streams if s.type == "audio")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # flush
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


_NVIDIA_READY = False


def _find_nvidia_libraries() -> None:
    """Let the GPU path find cuBLAS and cuDNN installed as pip wheels (nvidia-cublas-cu12,
    nvidia-cudnn-cu12): they live in site-packages/nvidia/*/bin, which Windows doesn't search.
    Without them Whisper runs on the CPU, about five times slower."""
    global _NVIDIA_READY
    if _NVIDIA_READY:
        return
    _NVIDIA_READY = True
    import os
    import sys
    from pathlib import Path

    if sys.platform != "win32":
        return
    try:
        import nvidia  # the namespace package the wheels install into
    except ImportError:
        return
    for root in getattr(nvidia, "__path__", []):
        for bin_dir in Path(root).glob("*/bin"):
            if any(bin_dir.glob("*.dll")):
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


def _cuda_usable() -> bool:
    """An NVIDIA GPU whose CUDA libraries Whisper can load. Without cuBLAS a model loads on the
    GPU and fails on first use, and the CUDA runtime it started keeps about 500 MB for good."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() <= 0:
            return False
    except Exception:
        return False
    import sys

    if sys.platform != "win32":
        return True
    import ctypes

    try:
        ctypes.WinDLL("cublas64_12.dll")
        return True
    except OSError:
        return False


# Languages the local multilingual model hears well (the ones offered in the voice settings).
LOCAL_LANGUAGES = {"en", "es", "fr", "hi", "it", "pt", "ja", "zh"}
OPENROUTER_URL = "https://openrouter.ai/api/v1"
MAX_CLOUD_SECONDS = 80  # a push-to-talk question is far shorter; keeps every request small
# How long a question waits for the cloud's words before the PC's are used. Measured on
# clips of 2 to 16 seconds, 17 December: the cloud took 1.9 to 3.5 s, and once 12.3 s
# (a question then waited 16.8 s before anything happened); the PC took 0.06 to 0.5 s.
# A longer clip gets a little longer: the cloud's time grows with it.
CLOUD_WAIT_S = 3.5
CLOUD_WAIT_PER_S = 0.1

# When the PC's own words are sure enough to act on without waiting for the cloud's (Skydive,
# OpenAI, December 2026, acts about a second after the last word; waiting for the cloud cost
# 2.7 s on every spoken question, measured on the founder's turns, 18 December).
# Measured 18 December on 24 spoken commands (three voices, the PC's base.en with Pyxi's hint
# words, as live; word timings made it 3 to 7 times slower and repeat words, so none): clear
# sentences scored -0.04 to -0.22 (a name in the hints included); the slip the cloud is there
# for scored lower ("expert settings" for export, -0.29). Short commands ("zoom in", -0.27 to
# -0.42) wait, and mostly go their own quick way anyway.
SURE_MIN_LOGPROB = -0.25  # every stretch's average log probability
SURE_MAX_NO_SPEECH = 0.4
SURE_MAX_COMPRESSION = 2.2  # higher: repeated words, a known way Whisper goes wrong
SURE_MIN_WORDS = 3


def sure_enough(segments: list[Any]) -> bool:
    """Are the PC's words clear enough to act on at once? ``segments`` are faster-whisper's."""
    words = " ".join(str(getattr(s, "text", "")) for s in segments).split()
    if len(words) < SURE_MIN_WORDS:
        return False
    return all(
        getattr(s, "avg_logprob", -9) >= SURE_MIN_LOGPROB
        and getattr(s, "no_speech_prob", 1) <= SURE_MAX_NO_SPEECH
        and getattr(s, "compression_ratio", 9) <= SURE_MAX_COMPRESSION
        for s in segments
    )


def _bengali_script(text: str) -> bool:
    from pyxi.voice.bengali import is_bengali

    return is_bengali(text)


def _cached(repo: str) -> bool:
    """Whether a Hugging Face model is already on this PC (never downloads)."""
    if Path(repo).exists():
        return True
    try:
        from huggingface_hub import try_to_load_from_cache

        return isinstance(try_to_load_from_cache(repo, "model.bin"), str)
    except Exception:
        return False


def _cached_whisper(name: str) -> bool:
    """Whether faster-whisper's model ``name`` (a size like "base.en" or a repo id) is here."""
    try:
        from faster_whisper.utils import _MODELS

        return _cached(_MODELS.get(name, name))
    except Exception:
        return False


def _wav(samples, rate: int = 16000) -> bytes:
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, samples, rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


_NO_SPEECH = re.compile(r"^[\[(]?\s*(no speech|silence|inaudible|no audio)[^)\]]*[)\]]?\.?$", re.I)


# "name at the rate of gmail dot com": how an address is said aloud in much of South Asia.
_AT = re.compile(r"(?i)\s+at the rate(?: of)?\s+(?=[\w-]+\s*(?:\.|dot)\s*(?:com|net|org|io|co|ca|in|bd|uk|edu)\b)")
_DOT = re.compile(r"(?i)(@[\w-]{1,40})\s+dot\s+(?=(?:com|net|org|io|co|ca|in|bd|uk|edu)\b)")


def _tidy(text: str) -> str:
    text = text.strip().strip('"“”').strip()
    if _NO_SPEECH.match(text):
        return ""
    return _DOT.sub(r"\1.", _AT.sub("@", text))


# Words people say to Pyxi that Whisper mishears without a hint: "Hi Pyxi" came out "Hi Wes",
# "Open Gmail" came out "OpenGL" and "open G means".
# (And the other way: with only "Pyxi" to go by, "can you create a pivot?" in a spreadsheet
# came out "Can you create a Pyxi?". "pivot table" is in the list so both spellings are known.)
HOTWORDS = "Pyxi, Gmail, Google Sheets, Google Docs, spreadsheet, pivot table, YouTube, Notepad, alarm, timer"
MAX_HINT_CHARS = 320  # the model's prompt is short: the standing words, then what fits


def hotwords(hints: list[str] | None) -> str:
    """The standing words, then names likely to be said right now (the programs and pages that
    are open, what is on the desktop), each once, as many as fit. Live: "GenOffice" was heard
    as "Jen Office", "TechLand" as "Deckland", "Gmail.com" as "Chimeel.com"."""
    out, seen = HOTWORDS, {w.strip().lower() for w in HOTWORDS.split(",")}
    for hint in hints or []:
        # The name alone, not what a page adds to it: given "SAFAR (Official Video)" the cloud
        # model wrote all of that when they had only said "Safar".
        word = " ".join(re.split(r"[(\[|]", str(hint))[0].split())[:40].strip(" ,.-")
        if len(word) < 3 or word.lower() in seen or "," in word:
            continue
        if len(out) + len(word) + 2 > MAX_HINT_CHARS:
            break
        out += ", " + word
        seen.add(word.lower())
    return out


def _reasoning(model: str) -> dict[str, object]:
    """Listening needs no thinking. Gemini up to 3.1 can turn it off; the later ones refuse a
    request without any, so they get the least there is."""
    if re.search(r"gemini-(?:[12](?:\.\d)?|3(?:\.[01])?)(?:-|$)", model):
        return {"enabled": False}
    return {"effort": "minimal"}


_SAFETY_BLOCK = re.compile(r"(?i)\bSAFETY\b|content_filter|PROHIBITED_CONTENT|blocked due to safety|BLOCKLIST|SPII")


class Blocked(RuntimeError):
    """The model's safety filter turned the request back."""


class CloudEars:
    """Speech to text with a model that listens (Gemini on OpenRouter). In the beta, the beta
    server stands in for OpenRouter, so testers need no key and it counts against their
    allowance like any other model call."""

    def __init__(self, model: str) -> None:
        self.model = model

    @staticmethod
    def available() -> bool:
        return bool(os.environ.get("OPENROUTER_API_KEY"))

    @staticmethod
    def prompt(language: str, hints: list[str] | None = None) -> str:
        who = (
            "Someone is talking to Pyxi (written পিক্সি in Bengali), an assistant on their computer"
        )
        if language not in ("bn", "auto"):
            names = hotwords(hints)
            # No Bengali here: told how Pyxi is written in Bengali, a stronger model wrote
            # Bengali for English it could not make out (4 December).
            return (
                "Someone is talking to Pyxi, an assistant on their computer. Transcribe exactly "
                "what they say, word for word, in the language they speak. They may say the names of programs, sites and people. This list is "
                "only for spelling: when a word they say sounds like a word in it, spell that "
                f"word as it is here, and never add a word they did not say: {names}. 'Pyxi' is "
                "only the assistant's name, said to call it: a thing they ask for is never 'a "
                "Pyxi', so 'create a pivot', 'a pivot table' and 'a pixie cut' are written as "
                "said. An email address "
                "said aloud ('name at the rate of gmail dot com', 'name at gmail dot com') is "
                "written as an address, and so is a website's name; the words before it stay "
                "their own words ('on techland bd dot com' is 'on techlandbd.com', never "
                "'ontechlandbd.com'). A well-known site is spelled as it is written, not as it "
                "sounds: 'amazon dot c a' is 'amazon.ca', never 'amaazon.ka'. When they stumble and say a word or phrase twice ('can "
                "you can you open'), write it once. Output only the transcript, with no comment. If there "
                "is no speech, output nothing."
            )
        if language == "bn":
            return (
                f"{who}, in Bengali (Bangla), maybe with some English words. Transcribe exactly "
                "what they say: Bengali in Bengali script, English words in English. Output only "
                "the transcript. If there is no speech, output nothing."
            )
        return (
            f"{who}. Transcribe exactly what they say, in the language and script they speak "
            "(Bengali in Bengali script). Output only the transcript. If there is no speech, "
            "output nothing."
        )

    async def transcribe(self, samples, language: str, hints: list[str] | None = None) -> str:
        """What they said. A request the model's safety filter turns back is asked again once
        without the names from their screen (window titles: a video's or a post's title can
        carry words the filter stops on), before the PC takes over.

        Live, 6 December: "HTTP 403: Gemini blocked the request: SAFETY" on a question about
        a football sheet; the PC's model then heard "I want the correct stats" as "I won the
        correct stats". The words spoken were harmless: what else went with them was not."""
        samples = samples[: MAX_CLOUD_SECONDS * 16000]
        audio = base64.b64encode(await asyncio.to_thread(_wav, samples)).decode()
        try:
            return await self._ask(samples, audio, language, hints)
        except Blocked:
            if not hints:
                raise
            log.warning("cloud listening: the safety filter turned it back; asked again without the names on screen")
            return await self._ask(samples, audio, language, None)

    async def _ask(self, samples, audio: str, language: str, hints: list[str] | None) -> str:
        import httpx

        body = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 600,
            "reasoning": _reasoning(self.model),
            "provider": NO_TRAINING,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": self.prompt(language, hints)},
                        {"type": "input_audio", "input_audio": {"data": audio, "format": "wav"}},
                    ],
                }
            ],
        }
        base = os.environ.get("PYXI_OPENROUTER_URL", OPENROUTER_URL).rstrip("/")
        # A short request should not hang on a bad connection for long before the PC takes
        # over: the wait grows with the clip, and stops at 25 seconds.
        wait = min(25.0, 8.0 + len(samples) / 16000)
        async with httpx.AsyncClient(timeout=httpx.Timeout(wait, connect=5)) as client:
            r = await client.post(
                base + "/chat/completions",
                json=body,
                headers={
                    "Authorization": f"Bearer {os.environ.get('OPENROUTER_API_KEY', '')}",
                    **(cloud.headers() if cloud.in_beta() else {}),
                },
            )
        if r.status_code >= 400:
            try:
                detail = r.json().get("error", {}).get("message", "")
            except (ValueError, AttributeError):
                detail = r.text
            cls = Blocked if _SAFETY_BLOCK.search(str(detail)) else RuntimeError
            raise cls(f"HTTP {r.status_code}: {str(detail)[:160]}")
        data = r.json()
        if cost := (data.get("usage") or {}).get("cost"):
            log.info("cloud transcription: %.1fs of audio, $%.5f", len(samples) / 16000, cost)
        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        # Stopped by the filter partway, with a 200: the same as turned back.
        stop = f"{choice.get('finish_reason') or ''} {choice.get('native_finish_reason') or ''}"
        if not text.strip() and _SAFETY_BLOCK.search(stop):
            raise Blocked(f"stopped: {stop.strip()}")
        return _tidy(text)


class Transcriber:
    def __init__(self, config: VoiceConfig) -> None:
        self.config = config
        self._models: dict[str, object] = {}
        self._used: dict[str, float] = {}  # name -> when it was last used
        self._busy: dict[str, int] = {}  # name -> transcriptions running on it now
        self._lock = asyncio.Lock()
        self._warming: asyncio.Task | None = None
        self.ears = CloudEars(config.stt_cloud_model)
        self.hints: list[str] = []  # names likely to be said now; the brain sets them per request
        self.on_this_pc = False  # their switch in the Voice panel: speech never leaves the PC

    def listens_in_the_cloud(self) -> bool:
        """Is speech turned into text by the cloud model: it is allowed (the setting, and their
        switch) and it can be reached (the beta, or their own key)."""
        return self.config.stt_cloud and not self.on_this_pc and self.ears.available()

    def _device(self) -> str:
        device = self.config.stt_device
        if device == "auto":
            _find_nvidia_libraries()
            device = "cuda" if _cuda_usable() else "cpu"
            self.config.stt_device = device  # decided once: the answer doesn't change
        elif device == "cuda":
            _find_nvidia_libraries()
        return device

    def _load(self, name: str):
        from faster_whisper import WhisperModel

        device = self._device()
        started = time.monotonic()

        def make(device: str):
            kind = "float16" if device == "cuda" else "int8"
            try:  # already on this PC: no round trip to Hugging Face on every reload
                return WhisperModel(name, device=device, compute_type=kind, local_files_only=True)
            except Exception as exc:
                if re.search(r"cublas|cudnn|cuda", str(exc), re.I):
                    raise
                return WhisperModel(name, device=device, compute_type=kind)

        try:
            model = make(device)
        except Exception as exc:  # CUDA libs missing etc: CPU always works
            if device == "cpu":
                raise
            log.warning("Whisper on %s failed (%s); using CPU.", device, exc)
            self.config.stt_device = "cpu"
            model = make("cpu")
        log.info("speech model %s loaded in %.1f s", name, time.monotonic() - started)
        return model

    def prepare(self, language: str = "en") -> None:
        """At start-up: make sure the speech libraries and this language's model are on the PC
        (a fresh install downloads them here), without loading the model into memory."""
        if language == "bn" and (self.ears.available() or not self.bengali_offline()):
            return
        from faster_whisper.utils import download_model

        name = self.model_for(language)
        if not Path(name).exists() and not _cached_whisper(name):
            log.info("downloading the speech model %s", name)
            download_model(name)

    def warm(self, language: str = "en", *, here: bool = False) -> None:
        """The talk key went down: load the model now, while they speak. Never blocks.
        When the cloud listens too: the PC listens beside it, and its words are used when the
        cloud is slow (CLOUD_WAIT_S). ``here``: this one is heard on the PC whatever the
        setting (dictation)."""
        if language == "bn" and (self.ears.available() or not self.bengali_offline()):
            return
        name = self.model_for(language)
        if name in self._models or (self._warming and not self._warming.done()):
            self._used[name] = time.monotonic()
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def run() -> None:
            try:
                await self._get(name)
            except Exception as exc:  # the real request reports it
                log.debug("speech warm-up failed: %s", exc)

        self._warming = loop.create_task(run())

    def release_idle(self, idle_s: float) -> list[str]:
        """Let go of models nobody has used for ``idle_s`` seconds. Returns their names."""
        now = time.monotonic()
        gone = [
            n
            for n in list(self._models)
            if not self._busy.get(n) and now - self._used.get(n, 0.0) >= idle_s
        ]
        for n in gone:
            self._models.pop(n, None)
            self._used.pop(n, None)
        return gone

    def loaded(self) -> list[str]:
        return list(self._models)

    def bengali_offline(self) -> bool:
        return _cached(self.config.stt_bengali_model)

    def model_for(self, language: str) -> str:
        if language == "bn" and self.bengali_offline():
            return self.config.stt_bengali_model
        english_only = self.config.stt_model.endswith(".en")
        return (
            self.config.stt_model
            if language == "en" or not english_only
            else self.config.stt_multilingual_model
        )

    async def pc_heard(self, audio: bytes, language: str = "en") -> tuple[str, bool] | None:
        """The PC's words alone, and whether they were clearly heard: nothing is sent. None
        when this is not the way these words would be heard anyway (the cloud doesn't listen,
        another language, too long) or the PC can't listen: then the usual way decides.
        For a hands-free session, where most of what is heard is not for Pyxi and is never
        to be sent to be written down."""
        if language in ("bn", "auto") or not self.listens_in_the_cloud():
            return None
        samples = await asyncio.to_thread(decode_audio, audio)
        if len(samples) > MAX_CLOUD_SECONDS * 16000:
            return None
        text, sure = await self._pc_words(samples, language, scored=True)
        return None if text is None else (text, sure)

    async def early(
        self, audio: bytes, language: str = "en", heard: tuple[str, bool] | None = None
    ) -> tuple[str, asyncio.Task[str | None] | None, float, str]:
        """The PC's words at once, and the words to use, still coming: (words, final, seconds
        taken, language spoken). ``final`` is None when the words are already final (the cloud
        doesn't listen, or the PC heard nothing). Otherwise it gives the cloud's words when
        they come in time, else the PC's (as ``transcribe``): the brain starts on the PC's
        and acts once ``final`` agrees (Brain.hear). Measured 17 December: the PC's words in
        0.06 to 0.5 s, the cloud's in 1.9 to 3.5 s, on every question."""
        started = time.monotonic()
        if language in ("bn", "auto") or not self.listens_in_the_cloud():
            text, took, spoken = await self.transcribe(audio, language)
            return text, None, took, spoken
        samples = await asyncio.to_thread(decode_audio, audio)
        if len(samples) > MAX_CLOUD_SECONDS * 16000:
            text, took, spoken = await self.transcribe(audio, language)
            return text, None, took, spoken
        # ``heard``: the PC's words already in (pc_heard), not worked out twice.
        pc = asyncio.create_task(_done(heard) if heard is not None else self._pc_words(samples, language, scored=True))
        cloud_ask = asyncio.create_task(self.ears.transcribe(samples, language, self.hints))
        mine, sure = await pc
        if sure and (mine or "").strip():
            # Clearly heard (sure_enough): these are the words. The cloud isn't waited for
            # (it took 1.9 to 3.5 s), and isn't asked to finish.
            cloud_ask.cancel()
            log.info("acting on the PC's words at once (clearly heard)")
            return mine, None, time.monotonic() - started, language
        pc = asyncio.create_task(_done(mine))
        if not (mine or "").strip():  # the PC heard nothing: the cloud's words, as before
            text = await self._settle(cloud_ask, pc, len(samples), started)
            if text is None:
                raise RuntimeError("neither the cloud nor this PC could make out the words")
            return text, None, time.monotonic() - started, language
        final = asyncio.create_task(self._settle(cloud_ask, pc, len(samples), started))
        return mine, final, time.monotonic() - started, language

    async def _settle(
        self, cloud_ask: asyncio.Task, pc: asyncio.Task, n: int, started: float
    ) -> str | None:
        """The cloud's words when they come within CLOUD_WAIT_S of ``started``, else the PC's.
        None when neither could listen (the cloud failed and the PC has no words)."""
        wait = CLOUD_WAIT_S + CLOUD_WAIT_PER_S * n / 16000
        try:
            text = await asyncio.wait_for(
                asyncio.shield(cloud_ask), max(0.05, wait - (time.monotonic() - started))
            )
            if not pc.done():
                pc.cancel()
            return text
        except TimeoutError:
            mine = await pc
            if mine is not None:
                cloud_ask.cancel()
                log.warning("cloud listening took over %.1f s; the PC's words were used", wait)
                return mine
            try:  # the PC couldn't either: the cloud, however long it takes
                return await cloud_ask
            except Exception as exc:
                log.warning("cloud listening failed (%s)", str(exc) or type(exc).__name__)
                raise
        except Exception as exc:
            log.warning("cloud listening failed (%s); listening on this PC", str(exc) or type(exc).__name__)
            return await pc

    async def _pc_words(self, samples, language: str, scored: bool = False) -> Any:
        """The PC's transcript, beside the cloud's: None when the PC can't listen. With
        ``scored``, (words, sure): sure when clearly heard (``sure_enough``)."""
        name = self.model_for(language)
        lang = "en" if name.endswith(".en") else language
        try:
            if getattr(self._local, "__func__", None) is Transcriber._local:
                text, _, sure = await self._local_scored(name, samples, lang, scored)
            else:  # a stand-in for the PC's ears (tests): it can't say how sure it is
                (text, _), sure = await self._local(name, samples, lang), False
        except Exception:
            log.debug("the PC couldn't listen beside the cloud", exc_info=True)
            return (None, False) if scored else None
        return (text, sure) if scored else text

    async def _get(self, name: str):
        async with self._lock:
            if name not in self._models:
                # One model at a time: switching language swaps it rather than adding one.
                for other in [n for n in self._models if not self._busy.get(n)]:
                    del self._models[other]
                self._models[name] = await asyncio.to_thread(self._load, name)
            self._used[name] = time.monotonic()
            return self._models[name]

    @contextlib.asynccontextmanager
    async def hold(self, language: str):
        """The model for ``language``, kept loaded until the block ends (a long recording)."""
        name = self.model_for(language)
        self._busy[name] = self._busy.get(name, 0) + 1
        try:
            yield await self._get(name)
        finally:
            self._busy[name] -= 1
            self._used[name] = time.monotonic()

    async def warm_up(self, language: str = "en"):
        return await self._get(self.model_for(language))

    def _gpu_failed(self, exc: RuntimeError) -> bool:
        """A GPU without its CUDA libraries (cuBLAS/cuDNN) loads fine and fails on first use:
        switch to the CPU for good. Returns whether that was the problem."""
        if not re.search(r"cublas|cudnn|cuda", str(exc), re.I) or self.config.stt_device == "cpu":
            return False
        log.warning("Whisper on the GPU failed (%s); switching to the CPU.", exc)
        self.config.stt_device = "cpu"
        self._models.clear()
        return True

    async def _local(self, name: str, samples, language: str | None) -> tuple[str, str]:
        """Transcribe on this PC. Returns (text, language spoken)."""
        text, spoken, _ = await self._local_scored(name, samples, language)
        return text, spoken

    async def _local_scored(
        self, name: str, samples, language: str | None, scored: bool = False
    ) -> tuple[str, str, bool]:
        """Transcribe on this PC. Returns (text, language spoken, sure); ``sure`` only
        when ``scored``."""
        for attempt in (1, 2):
            model = await self._get(name)
            self._busy[name] = self._busy.get(name, 0) + 1

            def run(model=model) -> tuple[str, str, bool]:
                segments, info = model.transcribe(
                    samples,
                    language=language,
                    vad_filter=True,
                    beam_size=1,
                    # Words people say to Pyxi that Whisper mishears without a hint: "Hi Pyxi"
                    # came out "Hi Wes", "Open Gmail" came out "OpenGL" and "open G means".
                    hotwords=hotwords(self.hints),
                )
                segments = list(segments)
                text = " ".join(s.text.strip() for s in segments).strip()
                sure = scored and sure_enough(segments)
                return text, language or getattr(info, "language", "en") or "en", sure

            try:
                return await asyncio.to_thread(run)
            except RuntimeError as exc:
                if attempt == 2 or not self._gpu_failed(exc):
                    raise
            finally:
                self._busy[name] -= 1
                self._used[name] = time.monotonic()
        raise AssertionError("unreachable")

    async def _bengali(self, samples) -> str:
        """Bengali: the cloud if it can be reached, else the Bengali model on this PC."""
        problem = ""
        if not self.on_this_pc and self.ears.available():  # their switch: nothing is sent
            try:
                return await self.ears.transcribe(samples, "bn")
            except Exception as exc:  # offline, allowance used up, server down
                problem = str(exc) or exc.__class__.__name__
                log.warning("cloud transcription failed (%s); trying this PC", problem)
        if self.bengali_offline():
            text, _ = await self._local(self.config.stt_bengali_model, samples, "bn")
            return text
        raise RuntimeError(
            "Bengali listening needs the internet (signed in to Pyxi, or an OpenRouter key), or "
            "`pyxi setup-voice --bengali` for offline Bengali."
            + (f" ({problem})" if problem else "")
        )

    async def _automatic(self, samples) -> tuple[str, str]:
        """English stays on the PC; speech the local model can't place goes to the cloud."""
        name = self.model_for("auto")
        if name.endswith(".en"):
            return await self._local(name, samples, "en")
        model = await self._get(name)
        try:
            guess, prob, probs = await asyncio.to_thread(model.detect_language, samples)
        except Exception as exc:  # very short or silent audio
            log.debug("language detection failed: %s", exc)
            return await self._local(name, samples, None)
        if dict(probs).get("en", 0.0) >= 0.5:
            return await self._local(name, samples, "en")
        if guess in LOCAL_LANGUAGES and prob >= 0.6:
            return await self._local(name, samples, guess)
        if not self.on_this_pc and self.ears.available():  # their switch: nothing is sent
            try:
                text = await self.ears.transcribe(samples, "auto")
                return text, "bn" if _bengali_script(text) else guess
            except Exception as exc:
                log.warning("cloud transcription failed (%s); using this PC", exc)
        if guess == "bn" and self.bengali_offline():
            text, _ = await self._local(self.config.stt_bengali_model, samples, "bn")
            return text, "bn"
        return await self._local(name, samples, None)

    async def transcribe(
        self, audio: bytes, language: str = "en", *, here: bool = False
    ) -> tuple[str, float, str]:
        """Return (text, seconds taken, language spoken). ``language`` may be "auto".

        ``here``: hear this one on the PC even when the cloud listens (dictation: measured on
        the same clips, the PC had a five-second sentence written down in 0.1 s with a graphics
        card and 0.6 s without, the cloud in 1.6 to 2.5 s). Bengali and Automatic go their
        usual way: the PC has no good ears for Bengali."""
        started = time.monotonic()
        if language in ("bn", "auto"):
            samples = await asyncio.to_thread(decode_audio, audio)
            if language == "bn":
                text, spoken = await self._bengali(samples), "bn"
            else:
                text, spoken = await self._automatic(samples)
            return text, time.monotonic() - started, spoken
        samples = await asyncio.to_thread(decode_audio, audio)
        # (Longer than the cloud takes in one piece, a long dictation say: the PC, which
        # has no limit, rather than a transcript that stops partway.)
        if not here and self.listens_in_the_cloud() and len(samples) <= MAX_CLOUD_SECONDS * 16000:
            # The small model on the PC mishears names and plain words alike (live, in one
            # afternoon: "earphones" as "Airphones", "GenOffice" as "Jen Office", "Gmail.com"
            # as "Chimeel.com", "SAFAR" as "Supper"). The model that listens gets it right,
            # and is told the names in reach. Offline, or when it fails, the PC takes over.
            # The PC listens at the same time (well under a second), so a slow cloud answer
            # (12 s, once in fifteen) never holds the question: past CLOUD_WAIT_S the PC's
            # words are used.
            pc = asyncio.create_task(self._pc_words(samples, language))
            cloud_ask = asyncio.create_task(self.ears.transcribe(samples, language, self.hints))
            text = await self._settle(cloud_ask, pc, len(samples), started)
            if text is not None:
                return text, time.monotonic() - started, language
        name = self.model_for(language)
        lang = "en" if name.endswith(".en") else language
        try:
            await self._get(name)
            text, spoken = await self._local(name, samples, lang)
        except Exception as exc:
            # Asked for on the PC, and the PC can't (its model is missing, say): the cloud,
            # when their own switch allows it, rather than nothing.
            if not (here and self.listens_in_the_cloud() and len(samples) <= MAX_CLOUD_SECONDS * 16000):
                raise
            log.warning("listening on this PC failed (%s); the cloud listens", str(exc) or type(exc).__name__)
            text, spoken = await self.ears.transcribe(samples, language, self.hints), language
        return text, time.monotonic() - started, spoken


_FILLER = frozenset({"a", "an", "the", "uh", "um", "er", "erm", "ah", "oh", "hmm"})


def same_words(a: str, b: str) -> bool:
    """Do two transcripts say the same thing? Case, punctuation, "a"/"the" and fillers aside
    ("Opening new tab for you." and "opening a new tab for you" are the same; "Marzuk" and
    "Marzuq" are not, nor "7:03" and "7:30")."""

    def norm(t: str) -> list[str]:
        t = re.sub(r"(?i)(\d)\s*([ap])\.?\s?m\b\.?", r"\1 \2m", t or "")  # 7.03pm, 7:03 p.m.
        t = re.sub(r"(\d)[:.](\d)", r"\1\2", t)
        return [w for w in re.findall(r"[a-z0-9']+", t.lower()) if w.strip("'") and w not in _FILLER]

    return norm(a) == norm(b)
