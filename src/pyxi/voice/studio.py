"""The voice studio: which engine and voice Pyxi speaks with, switchable live from the panel.

Engines:

* **gemini** (the default for anyone signed in): Google's Gemini TTS voices, with a delivery
  style ("warm, quick, lightly amused"). Signed in to Pyxi, they need no key and come with
  every plan, the trial included: the line goes to Pyxi's server, which has it spoken and
  counts its cost toward the allowance (cloud/lib/speak.ts). With a key of your own
  (``GEMINI_API_KEY``) it goes straight to Google instead, with inline sounds like ``<laugh>``.
* **kokoro**: Kokoro-82M on this PC. No account, works offline. It is what speaks when Google's
  voice can't: not signed in, local mode, offline, or a line that took too long to come back.
* **elevenlabs**: the most human-sounding option, with your own ElevenLabs key
  (``ELEVENLABS_API_KEY``). Uses ``eleven_v4_turbo``, ElevenLabs' expressive real-time model.

Which voice speaks (``VoiceStudio.speaking``): the one the person picked, if they ever picked
one (``VoicePrefs.chosen``), a voice on this PC included. Someone who never picked gets
``GOOGLE_DEFAULT_VOICE`` while they are signed in, and the voice on this PC otherwise.

Pyxi's own lines use that voice; teammates keep their own Kokoro voices so you can always
tell who's talking. If a cloud voice fails (no credit left, offline), that line falls back to
Kokoro and the panel says why, instead of Pyxi going silent. Preferences persist in
``.pyxi/voice.json``.

Bengali: Kokoro can't speak it, so any line written in Bengali script is read by Mitali, the
on-device Bengali voice (voice/bengali.py), whoever says it and whatever engine is chosen. A
cloud engine that can speak Bengali (ElevenLabs v4, Gemini) still speaks Pyxi's own lines when
chosen, and falls back to Mitali, never to an English voice reading Bengali.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import re
import time
import wave
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from pyxi import privacy, secretstore
from pyxi.config import VoiceConfig
from pyxi.voice.bengali import VOICE_ID as BENGALI_VOICE
from pyxi.voice.bengali import BengaliVoice, is_bengali
from pyxi.voice.tts import TAG, KokoroTTS, Speech, strip_tags

log = logging.getLogger(__name__)

Engine = Literal["kokoro", "elevenlabs", "gemini"]
Tone = Literal["neutral", "playful", "warm", "excited", "calm", "dry", "whisper"]
TONE_TAG = re.compile(r"^\s*\{(neutral|playful|warm|excited|calm|dry|whisper)\}\s*", re.IGNORECASE)

ELEVEN_URL = "https://api.elevenlabs.io/v1"
ELEVEN_MODEL = "eleven_v4_turbo"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_MODEL = "gemini-3.8-flash-tts"

# Spoken delivery for each tone. Gemini takes these as a style; the others use them for pacing.
STYLE: dict[str, str] = {
    "neutral": "natural and conversational, like a clever friend sitting next to you",
    "playful": "playful and lightly amused, with a smile in the voice",
    "warm": "warm, kind and unhurried",
    "excited": "genuinely excited, quick and bright",
    "calm": "calm, steady and reassuring",
    "dry": "deadpan and dry, understated comic timing",
    "whisper": "a soft conspiratorial half-whisper",
}
# Said to Google's voice with every line. Each sentence is voiced by a request of its own, and
# left to itself the voice performs each one afresh: live, 1 December, one reply's sentences
# ran from 180 to 320 Hz, and "A blank spreadsheet, coming up." rose like a question.
STEADY = (
    "One line from the middle of a relaxed talk: same steady pitch, pace and energy as the "
    "lines before, no burst at the start. Statements end falling, never like a question."
)
SPEED_BY_TONE = {"excited": 1.06, "calm": 0.94, "whisper": 0.92, "dry": 0.97}
# Google's voices come with every plan now. A server from before that still answers 402 with
# this code once a trial or Starter account has heard 15 lines: the voice on this PC says the
# line, quietly, and that server is not asked again for a while.
TASTE_USED = "voice_taste_used"
REFUSED_FOR_S = 600.0
# Pyxi's server could not be reached, or took too long: the voice on this PC speaks for this
# long before the server is tried again, so an outage is not a long wait before every line.
UNREACHED_FOR_S = 60.0
# It answered that it couldn't (a bad minute at the other end): about as long as one reply, so that
# the reply is said by one voice, and the next asks for theirs again.
FAULTY_FOR_S = 20.0
# A voice whose allowance is used up says when to come back ("retry in 7h12m"): not asked again
# before then, and never left alone longer than this.
REST_AT_MOST_S = 6 * 3600.0
PREVIEW_MAX = 300  # letters of a sentence the app asks to hear as a preview
# The Google voice a signed-in person hears until they pick one: Sulafat, the one Google
# itself calls "Warm". It is in the server's list (cloud/lib/speak.ts VOICES).
GOOGLE_DEFAULT_VOICE = "Sulafat"
LOCAL_DEFAULT_VOICE = "af_heart"
# Who on this PC speaks for a cloud voice that can't: somebody who sounds as near to it as there
# is. Live, 27 December: a man's voice ran out of its day's lines in the middle of a talk and a
# woman's voice went on. Google's men (the rest of its list are women, for whom Heart speaks):
GEMINI_MEN = frozenset(
    ("Puck", "Fenrir", "Charon", "Achird", "Sadachbia", "Umbriel", "Algieba", "Enceladus", "Zubenelgenubi", "Algenib", "Iapetus", "Orus", "Sadaltager")
)
STANDS_IN = {"Puck": "am_puck", "Fenrir": "am_fenrir", "Aoede": "af_aoede", "Kore": "af_kore"}
LOCAL_MAN = "am_michael"


class VoiceInfo(BaseModel):
    id: str
    name: str
    vibe: str
    engine: Engine
    accent: str = ""
    lang: str = "en-us"
    gender: str = ""
    sample: str = ""


# Kokoro's strongest voices (by the model card's own quality grades), each with a personality.
KOKORO_CATALOG: list[VoiceInfo] = [
    VoiceInfo(
        id="af_heart",
        name="Heart",
        vibe="Warm",
        engine="kokoro",
        accent="American",
        gender="f",
        sample="Hi, I'm Pyxi. I live on your screen, I don't pay rent, and I'm weirdly good at spreadsheets.",
    ),
    VoiceInfo(
        id="af_bella",
        name="Bella",
        vibe="Bright",
        engine="kokoro",
        accent="American",
        gender="f",
        sample="Okay, this one's fun. Give me two seconds and I'll draw it for you.",
    ),
    VoiceInfo(
        id="af_nicole",
        name="Nicole",
        vibe="Hushed",
        engine="kokoro",
        accent="American",
        gender="f",
        sample="Lean in. I'm about to explain this so gently your coffee won't notice.",
    ),
    VoiceInfo(
        id="af_aoede",
        name="Aoede",
        vibe="Breezy",
        engine="kokoro",
        accent="American",
        gender="f",
        sample="No stress. We'll take it one click at a time.",
    ),
    VoiceInfo(
        id="af_kore",
        name="Kore",
        vibe="Steady",
        engine="kokoro",
        accent="American",
        gender="f",
        sample="Here's the plan. Three steps, no surprises.",
    ),
    VoiceInfo(
        id="am_michael",
        name="Michael",
        vibe="Easygoing",
        engine="kokoro",
        accent="American",
        gender="m",
        sample="Alright, let's figure out what this button actually does. Spoiler, it's not much.",
    ),
    VoiceInfo(
        id="am_puck",
        name="Puck",
        vibe="Mischievous",
        engine="kokoro",
        accent="American",
        gender="m",
        sample="I could just tell you. But a tiny animated diagram is so much funnier.",
    ),
    VoiceInfo(
        id="am_fenrir",
        name="Fenrir",
        vibe="Bold",
        engine="kokoro",
        accent="American",
        gender="m",
        sample="Big idea, small words. Let's go.",
    ),
    VoiceInfo(
        id="bf_emma",
        name="Emma",
        vibe="Polished",
        engine="kokoro",
        accent="British",
        gender="f",
        sample="Right then. Let's make this look effortless, shall we?",
    ),
    VoiceInfo(
        id="bf_isabella",
        name="Isabella",
        vibe="Crisp",
        engine="kokoro",
        accent="British",
        gender="f",
        sample="Two things matter here, and one of them is hiding behind that menu.",
    ),
    VoiceInfo(
        id="bm_george",
        name="George",
        vibe="Gentle",
        engine="kokoro",
        accent="British",
        gender="m",
        sample="Take your time. I'll point at the bit that matters.",
    ),
    VoiceInfo(
        id="bm_fable",
        name="Fable",
        vibe="Storyteller",
        engine="kokoro",
        accent="British",
        gender="m",
        sample="Once upon a time, there was a settings page. It had far too many toggles.",
    ),
    VoiceInfo(
        id=BENGALI_VOICE,
        name="Mitali",
        vibe="Friendly",
        engine="kokoro",
        accent="Bangla",
        lang="bn",
        gender="f",
        sample="হাই, আমি পিক্সি। তোমার স্ক্রিনেই থাকি, আর এক ক্লিক করে করে সব দেখিয়ে দিই।",
    ),
]

# Google's prebuilt voices with the personalities Google gives them.
GEMINI_CATALOG: list[VoiceInfo] = [
    VoiceInfo(id=n, name=n, vibe=v, engine="gemini")
    for n, v in [
        ("Puck", "Upbeat"),
        ("Zephyr", "Bright"),
        ("Aoede", "Breezy"),
        ("Fenrir", "Excitable"),
        ("Leda", "Youthful"),
        ("Kore", "Firm"),
        ("Charon", "Informative"),
        ("Sulafat", "Warm"),
        ("Achird", "Friendly"),
        ("Sadachbia", "Lively"),
        ("Callirrhoe", "Easy-going"),
        ("Umbriel", "Easy-going"),
        ("Algieba", "Smooth"),
        ("Despina", "Smooth"),
        ("Enceladus", "Breathy"),
        ("Achernar", "Soft"),
        ("Vindemiatrix", "Gentle"),
        ("Zubenelgenubi", "Casual"),
        ("Gacrux", "Mature"),
        ("Algenib", "Gravelly"),
        ("Iapetus", "Clear"),
        ("Orus", "Firm"),
        ("Sadaltager", "Knowledgeable"),
        ("Laomedeia", "Upbeat"),
    ]
]

LANGUAGES: dict[str, str] = {
    "auto": "Automatic",
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "hi": "Hindi",
    "it": "Italian",
    "pt": "Portuguese",
    "ja": "Japanese",
    "zh": "Chinese",
    "bn": "Bengali",
}
# Kokoro speaks these. Bengali has its own on-device voice (Mitali); anything else needs a cloud voice.
KOKORO_LANG = {
    "en": "en-us",
    "es": "es",
    "fr": "fr-fr",
    "hi": "hi",
    "it": "it",
    "pt": "pt-br",
    "ja": "ja",
    "zh": "cmn",
}
# Kokoro voice ids start with their language: a/b English, e Spanish, f French, h Hindi...
KOKORO_PREFIX = {
    "en": "ab",
    "es": "e",
    "fr": "f",
    "hi": "h",
    "it": "i",
    "pt": "p",
    "ja": "j",
    "zh": "z",
}
KOKORO_VOICE_FOR = {
    "es": "ef_dora",
    "fr": "ff_siwis",
    "hi": "hf_alpha",
    "it": "if_sara",
    "pt": "pf_dora",
    "ja": "jf_alpha",
    "zh": "zf_xiaobei",
}


class VoicePrefs(BaseModel):
    # What they picked. Until ``chosen`` is true nobody picked: these two are then only the
    # voice on this PC, and what speaks is ``VoiceStudio.speaking()``.
    engine: Engine = "kokoro"
    voice: str = LOCAL_DEFAULT_VOICE
    chosen: bool = False  # True once they picked an engine or a voice themselves
    speed: float = Field(1.0, ge=0.5, le=1.6)
    language: str = "en"  # Automatic is opt-in: it downloads a bigger multilingual model
    captions: bool = True
    listen_here: bool = False  # True: speech is turned into text on this PC only (less accurate)
    # True: after a spoken answer the microphone stays open a few seconds for a follow-up,
    # so a conversation needs no key press between questions. Silence closes it.
    keep_listening: bool = False


def pyxi_voice() -> tuple[str, str] | None:
    """Where Pyxi's own server speaks, and the token that says who is asking: (url, token),
    or None when this PC isn't signed in to it (pyxi/cloud.py sets these when it is)."""
    if os.environ.get("PYXI_BETA") != "1":
        return None
    base = (os.environ.get("PYXI_OPENROUTER_URL") or "").rstrip("/")
    token = os.environ.get("OPENROUTER_API_KEY") or ""
    if not base.startswith("https://") or not token.startswith("pyxi_"):
        return None
    return base + "/audio/speech", token


# How long a line may take to come back before the voice on this PC says it instead.
PYXI_VOICE_TIMEOUT_S = 12.0


def _key(*names: str) -> str | None:
    for n in names:
        if v := os.environ.get(n):
            return v
    return None


# A cloud voice's key: from the environment (someone running Pyxi from the code), else the
# one pasted into the Voice tab, which is kept in the protected store (pyxi/secretstore.py).
KEY_ENV = {
    "elevenlabs": ("ELEVENLABS_API_KEY", "XI_API_KEY"),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}
KEY_NAMES = {"elevenlabs": "ElevenLabs", "gemini": "Google Gemini"}
KEY_BAD_SHAPE = "That doesn't look like a key. Copy the whole key and paste it again."


class VoiceKeys:
    """The keys pasted into the Voice tab, encrypted on this PC. A key goes in and is used;
    it is never sent back to the window, shown, or written to the log."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._saved: dict[str, str] | None = None

    def _load(self) -> dict[str, str]:
        if self._saved is None:
            data = secretstore.read_json(self.path) or {}
            self._saved = {k: v for k, v in data.items() if k in KEY_ENV and isinstance(v, str) and v}
        return self._saved

    def get(self, engine: str) -> str | None:
        return _key(*KEY_ENV.get(engine, ())) or self._load().get(engine)

    def saved(self) -> dict[str, bool]:
        """Which engines have a key of theirs in the store (never the keys)."""
        return {e: e in self._load() for e in KEY_ENV}

    def save(self, engine: str, key: str) -> str:
        """Keep a pasted key. Returns "" when kept, else why not, in plain words."""
        key = (key or "").strip().strip("\"'")
        if engine not in KEY_ENV:
            return "Pick a voice service first."
        if not (12 <= len(key) <= 400) or re.search(r"\s", key) or not key.isascii():
            return KEY_BAD_SHAPE
        data = {**self._load(), engine: key}
        secretstore.write_json(self.path, data)
        self._saved = data
        return ""

    def forget(self, engine: str) -> None:
        data = {k: v for k, v in self._load().items() if k != engine}
        if data:
            secretstore.write_json(self.path, data)
        else:
            self.path.unlink(missing_ok=True)
        self._saved = data


def _wav_duration(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError):
        return 0.0


def split_tone(text: str) -> tuple[Tone, str]:
    """'{playful} Ha, nice.' -> ('playful', 'Ha, nice.')"""
    m = TONE_TAG.match(text)
    if not m:
        return "neutral", text
    return m.group(1).lower(), text[m.end() :]  # type: ignore[return-value]


class VoiceStudio:
    """A TTS that speaks Pyxi's lines with the chosen engine and voice."""

    def __init__(self, config: VoiceConfig, models_dir: Path, prefs_path: Path) -> None:
        self._server_voice_off = False  # Pyxi's server said it has no voice (voice_off)
        self.config = config
        self.kokoro = KokoroTTS(config, models_dir)
        self.prefs_path = prefs_path
        self.keys = VoiceKeys(prefs_path.with_name("voice_keys.json"))
        self.prefs = self._load()
        self.bengali = BengaliVoice(models_dir)
        self.last_error: str | None = None
        self._detected = "en"
        self._prep: Any = None
        self._eleven_voices: list[VoiceInfo] | None = None
        self.name = "studio"
        # From when Google's voices were a taste: the brain still sets these two. Nothing
        # here reads them now (the voices come with every plan, and nothing is counted).
        self.voice_access: Callable[[], str] = lambda: ""
        self.on_voice_refused: Callable[[str, Any], Awaitable[None]] | None = None
        # The cloud voice in use is not asked to speak before this (it was unreachable a moment
        # ago, it refused, or its allowance is used up): the voice on this PC speaks until
        # then, every line of it, so that one reply is not said by two people in turns.
        self._rest_until = 0.0

    # ------------------------------------------------------------------ language
    @property
    def detected_language(self) -> str:
        return self._detected

    @detected_language.setter
    def detected_language(self, code: str) -> None:
        self._detected = code or "en"
        if self._detected == "bn":
            self.prepare_bengali()  # first Bengali heard in Automatic: fetch the voice now

    def wants_bengali(self) -> bool:
        lang = self.prefs.language
        return lang == "bn" or (lang == "auto" and self._detected == "bn")

    def prepare_bengali(self) -> None:
        """Download and load the Bengali voice in the background, so the first answer is quick."""
        import asyncio

        if self.bengali._session is not None or (self._prep and not self._prep.done()):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no event loop (a script or test): the first Bengali line loads it instead

        async def run() -> None:
            try:
                await self.bengali.ensure()
            except RuntimeError as exc:
                log.warning("Bengali voice not ready: %s", exc)

        self._prep = loop.create_task(run())

    def warm(self) -> None:
        """A question is coming: load the voice that will answer it, in the background."""
        if self.wants_bengali():
            self.prepare_bengali()
        elif (engine := self.speaking()[0]) == "kokoro" or self._resting() or not self.available().get(engine):
            self.kokoro.warm()

    def release_idle(self, idle_s: float) -> list[str]:
        """Let go of voices that have been quiet for ``idle_s`` seconds."""
        gone = []
        if self.kokoro.release_idle(idle_s):
            gone.append("kokoro")
        if self.bengali.release_idle(idle_s):
            gone.append("bengali")
        return gone

    async def _bengali(self, text: str, speed: float) -> Speech:
        """Mitali reads it. If she can't (no download yet, offline), the words still show as a
        caption and the panel says why: never an English voice mangling Bengali."""
        try:
            return await self.bengali.synthesize(text, speed)
        except RuntimeError as exc:
            msg = f"{exc}. Pyxi will show its Bengali answers as text until the voice is ready."
            if msg != self.last_error:
                log.warning(msg)
            self.last_error = msg
            return Speech(text=strip_tags(text), wav=None)

    # ------------------------------------------------------------------ prefs
    def _load(self) -> VoicePrefs:
        try:
            raw = json.loads(self.prefs_path.read_text(encoding="utf-8"))
            prefs = VoicePrefs.model_validate(raw)
        except (OSError, ValueError):
            return VoicePrefs(voice=self.config.voice)
        if "chosen" not in raw:
            # Kept before Google's voices were everyone's: the file has a voice in it whether
            # or not anyone picked one. Anything but the voice Pyxi started with was picked.
            started_with = {LOCAL_DEFAULT_VOICE, self.config.voice}
            prefs.chosen = prefs.engine != "kokoro" or prefs.voice not in started_with
        return prefs

    def speaking(self) -> tuple[str, str]:
        """The engine and voice Pyxi's own lines use right now. What they picked, if they
        ever picked. Otherwise one of Google's voices while this PC is signed in to Pyxi,
        and the voice on this PC when it is not (signed out, local mode, a key of their own
        for the model)."""
        if not self.prefs.chosen and self.included("gemini"):
            return "gemini", GOOGLE_DEFAULT_VOICE
        return self.prefs.engine, self.prefs.voice

    def update(self, **changes: Any) -> VoicePrefs:
        changes = {k: v for k, v in changes.items() if v is not None}
        data = self.prefs.model_dump()
        if "engine" in changes or "voice" in changes:
            # They are picking: from the voice they hear now (which the Voice tab shows as
            # theirs), and it is their choice from here on.
            data["engine"], data["voice"] = self.speaking()
            data["chosen"] = True
            self._rest_until = 0.0  # another voice: it is asked
        data.update(changes)
        if "engine" in changes and "voice" not in changes:
            data["voice"] = self.default_voice(data["engine"])
        self.prefs = VoicePrefs.model_validate(data)
        self.last_error = None
        if self.prefs.language == "bn":
            self.prepare_bengali()
        self.prefs_path.parent.mkdir(parents=True, exist_ok=True)
        self.prefs_path.write_text(self.prefs.model_dump_json(indent=2), encoding="utf-8")
        return self.prefs

    @staticmethod
    def default_voice(engine: str) -> str:
        return {"kokoro": LOCAL_DEFAULT_VOICE, "gemini": GOOGLE_DEFAULT_VOICE}.get(engine, "")

    def available(self) -> dict[str, bool]:
        return {
            "kokoro": self.kokoro.installed(),
            "elevenlabs": bool(self.keys.get("elevenlabs")),
            "gemini": bool(self.keys.get("gemini")) or self.included("gemini"),
            "bengali": self.bengali.installed(),
        }

    def included(self, engine: str) -> bool:
        """Does this voice come with Pyxi here, with no key of their own? Gemini does for
        anyone signed in, unless the server has said it has no voice."""
        return engine == "gemini" and not self._server_voice_off and pyxi_voice() is not None

    async def save_key(self, engine: str, key: str) -> tuple[bool, str]:
        """A key pasted into the Voice tab: kept in the protected store, then tried once
        where that costs nothing (ElevenLabs lists the voices). (kept, a line to show)."""
        if problem := self.keys.save(engine, key):
            return False, problem
        name = KEY_NAMES[engine]
        self.last_error, self._rest_until = None, 0.0
        if engine == "elevenlabs":
            self._eleven_voices = None
            voices = await self._eleven_catalog()
            if not voices and self.last_error:
                why, self.last_error = self.last_error, None
                self._eleven_voices = None
                if "key was turned down" in why:
                    self.keys.forget(engine)
                    return False, f"{name} turned that key down. Copy it again from the {name} website and paste it here."
                return True, f"Saved. {name} couldn't be reached to load your voices just now. Open this tab again in a minute."
        return True, f"Saved on this PC. {name} voices are ready to pick."

    def forget_key(self, engine: str) -> str:
        if engine not in KEY_ENV:
            return ""
        self.keys.forget(engine)
        if engine == "elevenlabs":
            self._eleven_voices = None
        if self.prefs.chosen and self.prefs.engine == engine and not self.available().get(engine):
            # The voice they picked is gone with the key: back to what Pyxi starts with
            # (Google's voice when signed in, else the voice on this PC).
            self.update(engine="kokoro")
            self.update(chosen=False)
        return f"The {KEY_NAMES[engine]} key was removed from this PC."

    @property
    def engine_name(self) -> str:
        return self.speaking()[0]

    async def catalog(self) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {
            "kokoro": [v.model_dump() for v in KOKORO_CATALOG],
            "gemini": [v.model_dump() for v in GEMINI_CATALOG],
            "elevenlabs": [],
        }
        if self.available()["elevenlabs"]:
            out["elevenlabs"] = [v.model_dump() for v in await self._eleven_catalog()]
        return out

    async def _eleven_catalog(self) -> list[VoiceInfo]:
        """The voices in the user's own ElevenLabs library (premade ones included)."""
        if self._eleven_voices is not None:
            return self._eleven_voices
        import httpx

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.get(
                    f"{ELEVEN_URL}/voices",
                    headers={"xi-api-key": self.keys.get("elevenlabs") or ""},
                )
                r.raise_for_status()
            voices = []
            for v in r.json().get("voices", [])[:40]:
                labels = v.get("labels") or {}
                vibe = (
                    labels.get("description")
                    or labels.get("descriptive")
                    or labels.get("use_case")
                    or "Natural"
                ).replace("_", " ")
                voices.append(
                    VoiceInfo(
                        id=v["voice_id"],
                        name=v.get("name", "Voice").split(" - ")[0],
                        vibe=vibe.capitalize(),
                        engine="elevenlabs",
                        accent=(labels.get("accent") or "").capitalize(),
                        gender=(labels.get("gender") or "")[:1],
                    )
                )
            self._eleven_voices = voices
        except Exception as exc:  # a bad key shouldn't break the settings page
            log.warning("ElevenLabs voices could not be listed: %s", _short(exc))
            self.last_error = f"Couldn't load your ElevenLabs voices: {_why(exc)}. {_next('ElevenLabs', exc)}"
            self._eleven_voices = []
        return self._eleven_voices

    # ------------------------------------------------------------------ speaking
    async def synthesize(self, text: str, voice: str | None = None) -> Speech:
        tone, text = split_tone(text)
        if voice:  # a teammate with its own Kokoro voice (which can't read Bengali)
            if is_bengali(text):
                return await self._bengali(text, self.prefs.speed)
            return await self.kokoro.synthesize(text, voice)
        engine, own = self.speaking()
        if engine != "kokoro" and self._resting():
            # It is being left alone (see ``_rest_until``): the voice on this PC says the line
            # at once, with nothing more shown.
            if is_bengali(text):
                return await self._bengali(text, self.prefs.speed * SPEED_BY_TONE.get(tone, 1.0))
            engine, own = "kokoro", self.stands_in(engine, own)
        if self.own_key_voice(engine) and privacy.google_data_recent():
            # A voice service on a key of their own has its own terms, which may let it train
            # on what it is sent. While what Pyxi says may carry their mail, calendar or
            # files, the voice on this PC says it (see pyxi.privacy).
            if is_bengali(text):
                return await self._bengali(text, self.prefs.speed * SPEED_BY_TONE.get(tone, 1.0))
            engine, own = "kokoro", self.stands_in(engine, own)
        speech, here = await self._speak(engine, own, text, tone=tone)
        if engine != "kokoro" and not here and self._resting() and not is_bengali(text):
            # The next sentence, asked for at the same time, was refused while this one was on
            # its way, and the voice on this PC says it: then it says this one too.
            speech, _ = await self._speak("kokoro", self.stands_in(engine, own), text, tone=tone)
        return speech

    def _resting(self) -> bool:
        return time.monotonic() < self._rest_until

    def stands_in(self, engine: str, voice: str) -> str:
        """The voice on this PC that speaks when this cloud voice can't."""
        if engine == "gemini":
            return STANDS_IN.get(voice) or (LOCAL_MAN if voice in GEMINI_MEN else LOCAL_DEFAULT_VOICE)
        man = any(v.id == voice and v.gender == "m" for v in self._eleven_voices or [])
        return LOCAL_MAN if man else LOCAL_DEFAULT_VOICE

    def _leave_alone(self, engine: str, exc: Exception) -> None:
        """The voice in use didn't answer: how long before it is asked again."""
        if engine != self.speaking()[0]:
            return  # a sample of another voice: nothing to do with the one that speaks
        if isinstance(exc, PyxiVoiceError):
            wait = REFUSED_FOR_S if exc.code == TASTE_USED else FAULTY_FOR_S
        elif _kind(exc) in ("quota", "key"):
            wait = min(max(_retry_in(str(exc)) or REFUSED_FOR_S, UNREACHED_FOR_S), REST_AT_MOST_S)
        else:
            wait = UNREACHED_FOR_S if _kind(exc) == "net" else FAULTY_FOR_S
        self._rest_until = max(self._rest_until, time.monotonic() + wait)

    def own_key_voice(self, engine: str) -> bool:
        """Is this engine reached on a key of the user's own, outside Pyxi's no-training
        routing? (Google's voice with no key goes through Pyxi's server, which asks only
        providers that keep nothing.)"""
        return engine == "elevenlabs" or (engine == "gemini" and bool(self.keys.get("gemini")))

    async def speak_as(
        self,
        engine: str,
        voice: str,
        text: str,
        *,
        tone: Tone = "neutral",
        speed: float | None = None,
    ) -> Speech:
        return (await self._speak(engine, voice, text, tone=tone, speed=speed))[0]

    async def _speak(
        self, engine: str, voice: str, text: str, *, tone: Tone = "neutral", speed: float | None = None
    ) -> tuple[Speech, bool]:
        """The line, and whether the voice on this PC said it."""
        speed = (speed or self.prefs.speed) * SPEED_BY_TONE.get(tone, 1.0)
        lang = self.prefs.language if self.prefs.language != "auto" else self.detected_language
        bengali = is_bengali(text)
        if bengali and (engine == "kokoro" or not self.available().get(engine)):
            return await self._bengali(text, speed), True
        try:
            if engine == "elevenlabs":
                return await self._eleven(voice, text, speed), False
            if engine == "gemini":
                return await self._gemini(voice, text, tone, speed), False
        except Exception as exc:
            # The panel shows this: why in plain words and what to check, not the raw reply
            # (it used to read "elevenlabs voice failed (HTTP 401: {"detail": ...").
            name = {"elevenlabs": "ElevenLabs", "gemini": "Gemini"}.get(engine, engine)
            self._leave_alone(engine, exc)
            if isinstance(exc, PyxiVoiceError) and exc.code == TASTE_USED:
                # An older server, which still counts lines: not a fault and nothing to show.
                # The voice on this PC says the line, and that server is left alone a while.
                log.info("an older server refused a spoken line: the voice on this PC is speaking")
            else:
                msg = (
                    exc.said()
                    if isinstance(exc, PyxiVoiceError)
                    else f"The {name} voice failed ({_why(exc)}), so Pyxi's own voice is speaking "
                    f"for now. {_next(name, exc)}"
                )
                if msg != self.last_error:
                    log.warning("%s voice failed: %s", name, _short(exc))
                self.last_error = msg
            if bengali:
                return await self._bengali(text, speed), True
        own = voice if engine == "kokoro" else self.stands_in(engine, voice)
        return await self._kokoro(own, text, speed, lang), True

    async def _kokoro(self, voice: str, text: str, speed: float, lang: str) -> Speech:
        if voice == BENGALI_VOICE:  # Mitali chosen, but this line isn't Bengali
            voice, lang = "af_heart", "en" if lang == "bn" else lang
        code = KOKORO_LANG.get(lang, "en-us")
        if voice[:1] not in KOKORO_PREFIX.get(lang, "ab"):
            voice = KOKORO_VOICE_FOR.get(
                lang, voice
            )  # an English voice can't do a Spanish accent justice
        if voice.startswith("b"):
            code = "en-gb" if code == "en-us" else code
        return await self.kokoro.synthesize_with(text, voice=voice, speed=speed, lang=code)

    async def _eleven(self, voice: str, text: str, speed: float) -> Speech:
        import httpx

        key = self.keys.get("elevenlabs")
        if not key:
            raise RuntimeError("no ElevenLabs key")
        clean = strip_tags(text)
        body = {
            "text": clean,
            "model_id": ELEVEN_MODEL,
            "voice_settings": {
                "stability": 0.42,
                "similarity_boost": 0.8,
                "style": 0.3,
                "use_speaker_boost": True,
                "speed": max(0.7, min(1.2, speed)),
            },
        }
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{ELEVEN_URL}/text-to-speech/{voice}",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": key},
                json=body,
            )
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:600]}")
        audio = r.content
        return Speech(text=clean, wav=audio, duration_s=len(audio) / 16000)  # 128 kbps mp3

    async def _gemini(self, voice: str, text: str, tone: Tone, speed: float) -> Speech:
        import httpx

        key = self.keys.get("gemini")
        if not key:
            return await self._gemini_from_pyxi(voice, text, tone, speed)
        clean = strip_tags(text)
        spoken = TAG.sub(
            lambda m: f"<{m.group(1).lower()}>", text
        ).strip()  # Gemini performs <laugh>, <sigh>
        style = STYLE[tone] + (
            ", a little faster than usual"
            if speed > 1.08
            else ", a little slower than usual"
            if speed < 0.92
            else ""
        ) + ". " + STEADY
        body = {
            "model": GEMINI_MODEL,
            "input": [
                {
                    "type": "user_input",
                    "content": [
                        {
                            "type": "text",
                            "text": spoken,
                            "annotations": [{"type": "speech_metadata", "style": style}],
                        }
                    ],
                }
            ],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice or GOOGLE_DEFAULT_VOICE}]},
        }
        async with httpx.AsyncClient(timeout=40) as client:
            r = await client.post(GEMINI_URL, headers={"x-goog-api-key": key}, json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:600]}")
        import base64

        audio = None
        for step in r.json().get("steps", []):
            if step.get("type") == "model_output":
                for c in step.get("content", []):
                    if c.get("type") == "audio" and c.get("data"):
                        audio = base64.b64decode(c["data"])
        if not audio:
            raise RuntimeError("no audio in the response")
        return Speech(text=clean, wav=audio, duration_s=_wav_duration(audio))

    async def _gemini_from_pyxi(self, voice: str, text: str, tone: Tone, speed: float) -> Speech:
        """A Gemini voice with no key on this PC: Pyxi's server has the line spoken. The words
        of the line and the voice's name are all that is sent."""
        import httpx

        from pyxi import cloud

        where = pyxi_voice()
        if where is None or self._server_voice_off:
            raise RuntimeError("no Gemini key")
        url, token = where
        clean = strip_tags(text)
        if not clean:
            return Speech(text="", wav=None)
        style = "Say it " + STYLE[tone] + (
            ", a little faster than usual" if speed > 1.08 else ", a little slower than usual" if speed < 0.92 else ""
        ) + ". " + STEADY
        async with httpx.AsyncClient(timeout=PYXI_VOICE_TIMEOUT_S) as client:
            r = await client.post(
                url,
                headers={"Authorization": f"Bearer {token}", **cloud.headers()},
                json={"input": clean[:600], "voice": voice or GOOGLE_DEFAULT_VOICE, "instructions": style},
            )
        if r.status_code >= 400:
            try:
                answer = r.json()
                error = answer.get("error") or {}
            except (ValueError, AttributeError):
                answer, error = {}, {}
            if not isinstance(error, dict):
                error = {}
            if error.get("code") == "voice_off":
                self._server_voice_off = True  # this server has no voice: stop offering it
            raise PyxiVoiceError(
                r.status_code,
                str(error.get("code") or ""),
                str(error.get("message") or ""),
                features=answer.get("features"),
            )
        audio = r.content
        seconds = _wav_duration(audio)
        if not seconds:
            raise RuntimeError("no audio in the response")
        return Speech(text=clean, wav=audio, duration_s=seconds)

    async def preview(
        self, engine: str, voice: str, speed: float | None = None, text: str | None = None
    ) -> Speech:
        """A voice's sample line, or (``text``) a sentence the app gives, said in that voice
        without changing the setting."""
        said = " ".join(str(text or "").split())[:PREVIEW_MAX]
        # This sample's own failure, not one left from an earlier line: the panel plays no
        # other voice in its place, and says why (live, 4 December: every Gemini voice
        # pressed played the same voice of this PC, because the key had no credit left).
        self.last_error = None
        if said:
            tone, said = split_tone(said)
            return await self.speak_as(engine, voice, said, tone=tone, speed=speed)
        sample = next(
            (v.sample for v in [*KOKORO_CATALOG, *GEMINI_CATALOG] if v.id == voice and v.sample), ""
        )
        line = sample or "Hey, it's me. Same brain, new voice. How do I sound?"
        return await self.speak_as(engine, voice, line, tone="playful", speed=speed)

    def public(self) -> dict[str, Any]:
        engine, voice = self.speaking()
        return {
            **self.prefs.model_dump(),
            # The voice that speaks now: theirs if they picked one, else the one Pyxi starts
            # with here (``chosen`` says which).
            "engine": engine,
            "voice": voice,
            "available": self.available(),
            # Whether a key of theirs is kept for each cloud voice. Never the key itself.
            "own_keys": self.keys.saved(),
            # A cloud voice that comes with Pyxi here, needing no key of theirs.
            "included": {"gemini": self.included("gemini") and not self.keys.get("gemini")},
            "languages": LANGUAGES,
            "error": self.last_error,
        }


class PyxiVoiceError(RuntimeError):
    """Pyxi's server didn't speak a line. It says why in its own words (the allowance is
    used up, Pyxi is paused), which are for the person; anything else gets a plain line."""

    def __init__(self, status: int, code: str, message: str, features: Any = None) -> None:
        super().__init__(f"HTTP {status}: {code or message}"[:160])
        self.status, self.code, self.message = status, code, message
        self.features = features if isinstance(features, dict) else None

    def said(self) -> str:
        tail = "Pyxi's own voice is speaking for now."
        if self.status in (401, 403):
            return f"The cloud voice needs you signed in to Pyxi. {tail}"
        if self.status in (402, 426, 429, 503) and self.message and self.code not in ("voice_off", "too_fast"):
            return f"{self.message} {tail}"  # the server's own sentence: allowance, paused, update
        if self.code == "voice_off":
            return f"The cloud voice isn't available right now. {tail}"
        return f"The cloud voice didn't answer, so {tail} Try again in a minute."


def _retry_in(said: str) -> float:
    """The seconds in "Please retry in 7h12m3.5s" (0 when it doesn't say)."""
    m = re.search(r"(?i)\bretry in ((?:[\d.]+\s*(?:h|ms|m|s)\s*)+)", said)
    if not m:
        return 0.0
    each = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}
    with contextlib.suppress(ValueError):
        return sum(float(n) * each[u.lower()] for n, u in re.findall(r"(?i)([\d.]+)\s*(ms|h|m|s)", m.group(1)))
    return 0.0


def _kind(exc: Exception) -> str:
    s = f"{type(exc).__name__} {exc}".lower()
    if re.search(r"\b40[13]\b|unauthori[sz]ed|invalid.{0,12}key|api key not valid|permission", s):
        return "key"
    if re.search(r"\b402\b|\b429\b|quota|credits|limit", s):
        return "quota"
    if re.search(r"connect|getaddrinfo|network|timeout|timed out|unreachable", s):
        return "net"
    return ""


def _why(exc: Exception) -> str:
    """Why a cloud voice didn't work, in a few plain words (the log keeps the raw reply)."""
    return {
        "key": "its key was turned down",
        "quota": "its allowance is used up",
        "net": "it can't be reached",
    }.get(_kind(exc), "it didn't answer properly")


def _next(name: str, exc: Exception) -> str:
    return {
        "key": f"Check the {name} key.",
        "quota": "Add credit to your Google AI Studio account (Billing), or pick a voice On this PC."
        if name == "Gemini"
        else f"Top up the {name} account, or pick another voice.",
        "net": "Check the internet connection.",
    }.get(_kind(exc), "Try again in a minute, or pick another voice.")


def _short(exc: Exception) -> str:
    s = str(exc) or type(exc).__name__
    try:
        detail = json.loads(s.split(": ", 1)[1]).get("detail")
        if isinstance(detail, dict):
            s = detail.get("message", s)
    except (IndexError, ValueError, AttributeError):
        pass
    return s[:140]
