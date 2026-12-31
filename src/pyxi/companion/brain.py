"""Pyxi's brain: one LangGraph run per conversation turn.

    START -> perceive -> think -> act --+--> finish -> END
                           ^            |
                           +------------+   (an info tool like recall_screen / look_closer
                                             asked for another round, budget permitting)

* **perceive** grabs the screen (or uses the capture taken the moment push-to-talk began, so
  Pyxi sees what you saw when you started speaking), records it in spatial memory and
  renders a set-of-marks image.
* **think** is one model call with the persona, conversation, team status, memories, the
  screen (text + image) and any lookup results.
* **act** runs tools. Drawings and 3D scenes go to the overlay immediately; speech streams
  sentence by sentence with inline markers synced to the audio; jobs start in the background.
* **finish** makes sure something was said, logs the turn and its cost.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import io
import itertools
import json
import logging
import os
import random
import re
import secrets
import sys
import time
from collections.abc import Awaitable, Callable
from contextvars import copy_context
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypedDict
from urllib.parse import unquote_plus, urlsplit

import langsmith
from langgraph.graph import END, START, StateGraph
from otto.llm.base import ImagePart, LLMProvider, Message, TextPart
from otto.storage import MemoryStore, TrajectoryStore
from otto.types import ToolCall, Usage
from PIL import Image
from pydantic import ValidationError

from pyxi import (
    alarms,
    booking,
    hands,
    knowthem,
    mcpbridge,  # "let coding tools use Pyxi"
    media,
    plainwords,
    recent,  # cards and files to open again
    safety,
    tastes,
    tidy,
    weather,
    web,
    windows,
)
from pyxi.agents import AgentProfile, AgentRegistry, Job, JobManager
from pyxi.companion import (
    addresscheck,
    answers,
    appnotes,  # what they told Pyxi about one app, brought up only there
    artist,  # a picture they ask for, drawn in Paint
    bookcards,  # where to book it, on cards with their own buttons
    bookshop,  # a certain book in the right edition, for the least
    coursework,  # a paper laid out the way its course wants it
    dayhours,  # hours for the day they asked about
    dining,  # somewhere to eat, found in the background with real menus
    fastpath,  # one-step commands by a control's name, with no model
    filework,
    graphfile,  # a graph of their numbers, in Excel too
    grounded,  # a page is said to say only what it says
    guidemode,  # Pyxi shows and never does, until they say so
    instant,
    listening,  # meeting notes with no bot, and live captions
    longlist,  # every entry of a long list, gone through in the background
    numbers,  # "show numbers", then "click 3"
    pages,  # if the answer lives on a page, Pyxi reads the page
    paperwork,
    pc_case,  # one trouble with their PC from start to end, and its write-up
    pc_check,  # what is wrong with their PC, looked up without asking
    pc_fix,  # the few repairs Pyxi may do itself, from a list
    photomodel,  # a photo made into a 3D model
    places,  # where to go and what to get there, on one card
    pressit,  # "go to my profile": pressed, not only pointed at
    pricecheck,
    prompts,
    quizcard,  # the quiz on screen
    sheetsource,  # a sheet question's rows, wherever the sheet is open
    shell,  # one command in PowerShell, cmd or Python, after a card
    shopper,  # something to buy, researched in the background
    specialists,
    stale,  # an answer about the request before, not the one just asked
    tabroute,  # mail in their own Gmail tab, when the connection can't reach it
    tabwork,  # Pyxi in your browser (the extension)
    toolgroups,  # less everyday tools only when asked about
    triage,  # say it now, hold it for later, or stay quiet; quiet hours
    workflows,  # a request saved by a name, run again with new words
)
from pyxi.companion.actions import (
    app_target,
    in_account,
    near_site,
    open_app,
    real_site,
    safe_url,
)
from pyxi.companion.aim import Survey, confirm_target, survey
from pyxi.companion.annotations import (
    MARKER,
    Annotation,
    from_marker,
    resolve_point,
    resolve_rect,
    split_markers,
)
from pyxi.companion.errands import run_errand
from pyxi.companion.filework import FILE_TOOLS
from pyxi.companion.follow import Follower
from pyxi.companion.layout import Placed
from pyxi.companion.noted import Looked, Worked
from pyxi.companion.notes import (
    BOARD_SIZES,
    EMPTY_CARD,
    EMPTY_CARD_NOTE,
    PLATE_SIZE,
    Guide,
    NoteCard,
    build_card,
    card_size,
    covers_marks,
    guide_left,
    has_points,
    merge_calls,
    near_point,
    picture_rect,
    place_again,
    place_stage,
    result_card,
    scroll_area,
    settle_marks,
    step_rect,
    target_rect,
    where_they_were,
)
from pyxi.companion.operator import Operator, Outcome
from pyxi.companion.paperwork import PAPER_TOOLS
from pyxi.companion.tools import BUILD_BRIEF, COMPANION_TOOLS, INFO_TOOLS
from pyxi.companion.turns import TurnStore, speed_line
from pyxi.config import PyxiSettings
from pyxi.connectors import Connectors, Outgoing
from pyxi.connectors.google import GOOGLE_EXPIRED
from pyxi.hub import TURN, Hub
from pyxi.llm import make_llm
from pyxi.logscrub import hide_secrets
from pyxi.mailwatch import MailWatchStore
from pyxi.memory import SpatialMemory
from pyxi.palace import ActivityLog, causal_scene, parse_when, snapshot_scene, strip_when
from pyxi.partial_json import complete_items, first_chunk, partial_string, picture_head
from pyxi.routines import Routine, RoutineStore, asked_once, names_a_day, right_weekdays
from pyxi.scenes import SceneSpec, asked_for, build_exploded_scene, get_scene, parse_scene
from pyxi.scenes import kept as kept_models
from pyxi.scenes import library as model_library
from pyxi.scenes.builder import build_model, explain_library_model
from pyxi.scenes.check import asked_apart
from pyxi.scenes.diagram import Diagram, DiagramError, parse_diagram
from pyxi.scenes.object_gallery import OBJECT_GALLERY
from pyxi.scenes.objects import ObjectEdit, ObjectScene, apply_edit, object_summary
from pyxi.scenes.sketch import Sketchboard, only_boxes, steps_from_speech
from pyxi.scenes.spec import SceneAnchor
from pyxi.screen import ScreenContext, ScreenReader, uia
from pyxi.screen.press import PRESSABLE
from pyxi.stream_llm import StreamingChat, cache_for
from pyxi.timecontext import now_block
from pyxi.voice import Transcriber, make_tts, split_sentences
from pyxi.voice.stt import same_words
from pyxi.voice.studio import LANGUAGES, VoiceStudio
from pyxi.voice.tts import FallbackTTS
from pyxi.walkthrough import build_walkthrough

log = logging.getLogger(__name__)

# LangGraph records every run in LangSmith, words and all, when this PC has LANGSMITH_TRACING on
# (a developer's, for their own work). What someone says to Pyxi never goes there.
langsmith.configure(enabled=False)
# A note marker trailing a sentence ('...test. [note:1] Then') belongs to that sentence.
LEADING_NOTES = re.compile(r"^\s*(?:\[note:\d+\]\s*)+", re.IGNORECASE)
State = Literal["idle", "listening", "transcribing", "looking", "thinking", "speaking"]


# A site named in a word ("put Gmail on the right") and where it lives, when it isn't <word>.com.
_SITE_WORDS = {
    "gmail": "https://mail.google.com",
    "email": "https://mail.google.com",
    "google sheets": "https://sheets.google.com",
    "sheets": "https://sheets.google.com",
    "google docs": "https://docs.google.com",
    "docs": "https://docs.google.com",
    "calendar": "https://calendar.google.com",
    "youtube music": "https://music.youtube.com",
    "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
}


# A pane that is something new, never a window already open: an empty tab or window...
_NEW_TAB = re.compile(
    r"(?i)(?:an?\s+)?(?:new|blank|empty|fresh)[\s-]?(?:tab|window|browser tab|browser window)"
    r"|newtab|about:(?:blank|newtab|home)"
)
# ...or a new Google file by its address (sheets.new, docs.new, slides.new, forms.new, cal.new).
_NEW_FILE = re.compile(r"(?i)^(?:https?://)?(?:www\.)?[a-z]+\.new(?:/|$)")


class TurnState(TypedDict, total=False):
    user_text: str
    turn_id: str
    round: int
    notes: list[str]
    needs_more: bool
    stop: str | None


class Brain:
    def __init__(
        self,
        settings: PyxiSettings,
        hub: Hub,
        *,
        llm: LLMProvider | None = None,
        otto_llm: LLMProvider | None = None,
        tts: FallbackTTS | None = None,
        screen: ScreenReader | None = None,
    ) -> None:

        self.settings = settings
        self.hub = hub
        self.llm = llm or make_chat_llm(settings)
        self.tts = tts or make_tts(
            settings.voice, settings.models_dir, settings.data_dir / "voice.json"
        )
        self.stt = Transcriber(settings.voice)
        self.screen = screen or ScreenReader(settings.screen)
        if hasattr(self.screen, "set_private_apps"):  # plus the apps they added in Settings
            from pyxi.screen import private_apps

            self.screen.set_private_apps(private_apps.load(settings.data_dir))
        db = settings.db_path
        self.registry = AgentRegistry(db)
        thumbs = settings.palace_dir if settings.screen.keep_screenshots else None
        self.spatial = SpatialMemory(
            db, retention_hours=settings.screen.retention_hours, thumbs_dir=thumbs
        )
        self.activity = ActivityLog(db)
        from pyxi import memory_guard

        memory_guard.install()  # no passwords, card numbers, IDs or keys, for anyone (Scout too)
        self.memory = MemoryStore(db)
        self.turns = TurnStore(db, settings.turns_dir)
        otto_dir = settings.data_dir / "otto"
        self.otto_store = TrajectoryStore(otto_dir / "otto.db", otto_dir / "runs")
        self.jobs = JobManager(
            settings,
            self.registry,
            hub,
            llm_factory=lambda agent: self.llm,
            scene_maker=self._scene_for_job,
            otto_llm=otto_llm,
            on_done=self._job_done,
        )
        # What Pyxi did on their behalf, with undo (pyxi/audit.py): the panel's Activity tab.
        from pyxi.audit import AuditLog

        self.audit = AuditLog(
            settings.data_dir / "audit.jsonl", settings.screen.turn_retention_days
        )
        self.jobs.audit = self.audit
        self.jobs.their_words = lambda: str(getattr(self, "_user_text", "") or "")
        # The signed-in account, its plan and the server's gates (pyxi/account.py).
        from pyxi.account import Account

        self.account = Account(settings.data_dir, hub)
        self.history: list[tuple[str, str]] = []
        self.state: State = "idle"
        self._lock = asyncio.Lock()
        self._prefetch: asyncio.Task[ScreenContext] | None = None
        self._speech: asyncio.Task[None] | None = None
        self._speech_gen = 0
        self._bg: set[asyncio.Task[Any]] = set()
        self._graph = self._build_graph()
        # per-turn scratch
        self._ctx: ScreenContext | None = None
        self._images: list[bytes] = []
        self._usage = Usage()
        self._said: list[str] = []
        self._recent_acks: list[str] = []  # the last few acknowledgements (vary_ack)
        self._calls: list[dict[str, Any]] = []
        self._scene_retry = False
        self._turn_card = None  # the note card drawn this turn, if any
        self._survey: asyncio.Task | None = None
        self._watcher: asyncio.Future[None] | None = None
        self._follower = Follower(self._glance_plain, self.hub.emit)  # marks follow a scroll
        self._job_llm: LLMProvider | None = None
        self._user_text = ""  # the user's own words this turn (errands check addresses against it)
        self._visual_turn = False  # a 3D model or scene was shown this turn
        self._talking_until = 0.0  # monotonic time the queued speech finishes playing
        self._cut_at = -60.0  # monotonic time its voice was last cut off in the middle
        self._dictating_until = 0.0  # they are holding the dictation keys (lapses by itself)
        self._dictation_gen = 0  # goes up when a dictation is cancelled: its words are dropped
        self._dictation_held = False  # the keys are down (or it was started by a press) right now
        self._dictation_here = False  # this dictation is written down on the PC
        self._dictation_last: asyncio.Future[None] | None = None  # the one before, still being typed
        self._dictation_window = 0  # the window in front when they began to dictate
        self._dictation_llm: Any = None  # tidies long dictations (False: it can't be reached)
        self._round_say = ""  # this round's spoken reply
        self._say_in_board = False
        self._visual_retry = False
        self._noted: set[int] = set()
        self._narrated_card = ""
        self._narrated_items: set[int] = set()
        self._turn_gen = 0
        self._turn_id = ""
        self._synthetic = False
        self._pending_say = ""
        self._promise_nudged = False
        self._more_rounds = 0
        self._refused = False
        self._unsaid_pick: Any = None
        self._cut_short = False
        self._mic_open = False  # talk is pressed now
        self._clips: list[int] = []  # recordings still being written down, oldest first
        self._clip_n = 0
        # What a turn they talked over left behind (its words, and what it had done), for the
        # turn their new words start: nothing they said is dropped.
        self._dropped: dict[str, Any] | None = None
        self._words_gen = -1  # the speech gen at which they last pressed talk
        self._stopped_turn = ""  # the turn the stop button ended: its words are not carried on
        self._placed = Placed()  # what's on screen now (cards, stages), so new things keep clear
        self.overlay_in_capture = (
            False  # the desktop app says whether screen shares see the overlay
        )
        self._object: ObjectScene | None = None  # the 3D model on screen, so follow-ups can edit it
        self._guide: Guide | None = None  # a click Pyxi is waiting for
        self._operator: Operator | None = None  # Pyxi using the mouse and keyboard
        self.connectors = Connectors(settings.data_dir, Path.home() / "Documents" / "Pyxi")
        # Gmail is asked of Google only for an account the founder has let in (account.py).
        self.connectors.google.mail_allowed = lambda: self.account.mail_access
        self.routines = RoutineStore(settings.data_dir / "routines.json")
        # What Pro and Max add, and the taste of each the trial and Starter get: asked of
        # the server before a 3D build, a routine, an integration beyond Google (pyxi/tastes.py).
        from pyxi.tastes import Tastes

        self.tastes = Tastes(self.account, hub, settings.data_dir)
        # Routines whose run the plan refused, and how the account stood then (_routine_use).
        self._routines_refused: dict[str, str] = {}
        self.connectors.gate = self._integration_gate
        if (studio := self.studio) is not None:
            studio.voice_access = self.tastes.voice_access
            studio.on_voice_refused = self.tastes.voice_refused
        self.mailwatch = MailWatchStore(settings.data_dir / "mailwatch.json")
        tabwork.setup(self)  # Pyxi in your browser: self.browser, the extension's bridge
        listening.setup(self)  # meeting notes and live captions: self.listening (nothing starts)
        from pyxi.companion.stopear import StopEar

        self.stop_ear = StopEar(self)  # "stop" heard while she talks or works (nothing starts)
        self.guide_mode = guidemode.GuideMode(settings.data_dir)
        self.workflows = workflows.Workflows(settings.data_dir)
        self.triage = triage.Triage.load(settings.data_dir)
        # Set by the server for the first-run tour (pyxi/onboarding.py): given what was just
        # heard, it answers True when the tour takes those words for itself.
        self.heard_hook: Any = None

    # ================================================================== entry points
    async def set_state(self, state: State) -> None:
        self.state = state
        await self.hub.emit("state", state=state)
        ear = getattr(self, "stop_ear", None)
        if ear is not None:
            ear.poke()

    async def stop_by_voice(self, words: str) -> None:
        """They said "stop" while Pyxi was talking or working, without the talk key
        (companion/stopear.py): the same as the Stop everything key, and one word back."""
        log.info("stopped by voice: %r", words.strip()[:40])
        message = await self.stop_everything()
        self._speak("Stopped." if "Nothing was running" not in message else "Okay.")

    def begin_listening(self, hands_free: bool = False) -> None:
        """Push-to-talk pressed: capture the screen *now*, while the user starts speaking.
        ``hands_free``: the microphone of a hands-free session opened by itself, with no key:
        nothing is stopped or held (most of what it hears is not for Pyxi), the screen is only
        looked at early."""
        if hands_free:
            if self._prefetch is None:
                self._prefetch = asyncio.create_task(self._capture())
            self.warm_voice(listening=True)
            return
        self.interrupt(hold=True)
        self._words_gen = self._speech_gen  # more words are coming: a running turn is talked over
        self._talk_presses = getattr(self, "_talk_presses", 0) + 1
        self._mic_open = True
        self._prefetch = asyncio.create_task(self._capture())
        self._spawn(self.set_state("listening"))
        self.warm_voice(listening=True)
        self._spawn(self._warm_model())
        self._spawn(asyncio.to_thread(now_block))  # the time zones, read once (about a second)

    def look_ahead(self) -> None:
        """They started typing to Pyxi: capture the screen now, so the answer starts sooner."""
        if self._prefetch is None and not self._lock.locked():
            self._prefetch = asyncio.create_task(self._capture())
        self.warm_voice()
        self._spawn(self._warm_model())
        self._spawn(asyncio.to_thread(now_block))

    def warm_voice(self, *, listening: bool = False) -> None:
        """Load the models a question needs while it is still being asked: the ears while they
        speak, the voice before the first sentence of the answer. Idle, Pyxi lets them go."""
        try:
            if listening:
                studio = self.studio
                self.stt.warm(studio.prefs.language if studio else "en")
            warm = getattr(self.tts, "warm", None)
            if warm:
                warm()
        except Exception as exc:  # never in the way of the question itself
            log.debug("warm-up failed: %s", exc)

    def release_idle(self, idle_s: float) -> list[str]:
        """Let go of speech, voice and OCR models nobody has used for ``idle_s`` seconds.
        Never in the middle of a turn. Returns what was let go."""
        if idle_s <= 0 or self.state != "idle" or self._lock.locked():
            return []
        gone = [f"ears {n}" for n in self.stt.release_idle(idle_s)]
        release = getattr(self.tts, "release_idle", None)
        if release:
            gone += [f"voice {n}" for n in release(idle_s)]
        ocr = sys.modules.get("pyxi.agents.pixel_ocr")
        if ocr is not None and ocr.release_idle(idle_s):
            gone.append("ocr")
        if gone:
            import gc

            gc.collect()
            log.info("idle: let go of %s", ", ".join(gone))
        return gone

    def _names_in_reach(self) -> list[str]:
        """Names the next request is likely to hold, for the ears: the programs and pages that
        are open, and what is on the desktop. Their own PC's words only; nothing is sent."""
        names: list[str] = []
        try:
            if windows.available():
                for _hwnd, title, _exe in windows.open_windows()[:10]:
                    parts = [p.strip() for p in re.split(r"\s+[-|\u2013\u2014]\s+", title) if p.strip()]
                    # "Inbox (42) - me@x.com - Gmail - Mozilla Firefox": the app and the site.
                    names += [p for p in parts[-2:] if not re.search(r"\d{3,}|@", p)]
                from pyxi.companion.actions import _desktop_shortcuts

                names += [name for name, _ in _desktop_shortcuts()][:25]
        except Exception:  # never in the way of hearing them
            log.debug("couldn't gather names for the ears", exc_info=True)
        return names

    async def hear(self, audio: bytes, hands_free: bool = False) -> None:
        """``hands_free``: heard with no key pressed, in a hands-free session (the app keeps
        the microphone open): only words for Pyxi start a turn (`_for_pyxi`)."""
        self._mic_open = False
        self._clip_n += 1
        clip = self._clip_n
        self._clips.append(clip)
        try:
            await self._hear(audio, hands_free, clip)
        finally:
            self._written_down(clip)

    def _written_down(self, clip: int) -> None:
        if clip in self._clips:
            self._clips.remove(clip)

    def _more_words(self, clip: int) -> bool:
        """They pressed talk again after this recording: its words are the first half of
        something. Live, 25 December: "do you agree or disagree?", the key down again at once,
        "and if you disagree, show me why". The first half was still being written down, so it was
        answered whole ("I mostly agree"), and then the second ("I disagree"), over each other."""
        return self._mic_open or any(c > clip for c in self._clips)

    async def nothing_more(self) -> None:
        """Talk was pressed and let go without a word (or the words couldn't be made out): the
        request that was cut off for it is answered after all."""
        self._mic_open = False
        presses = getattr(self, "_talk_presses", 0)
        for _ in range(100):  # its turn may still be on its way out
            if not self._lock.locked() and not self._clips:
                break
            await asyncio.sleep(0.05)
        left = self._dropped
        if left is None or not left["by_words"] or left["done"] or presses != getattr(self, "_talk_presses", 0):
            return
        if time.monotonic() - left["at"] > 15.0:
            return
        self._dropped = None
        self.turns.carried(left["turn_id"])
        await self.turn(left["text"])

    async def _hear(self, audio: bytes, hands_free: bool, clip: int) -> None:
        gen = self._speech_gen  # talk pressed again from here on makes these words a first half
        let_go = time.monotonic()  # their last word: the turn's speed is counted from here
        await self.set_state("transcribing")
        try:
            self.stt.hints = await asyncio.to_thread(self._names_in_reach)
            studio = self.studio
            self.stt.on_this_pc = bool(studio and studio.prefs.listen_here)
            from pyxi.wakename import normalize as _wake

            final = None  # the words to use, still coming (the PC's came first)
            language = studio.prefs.language if studio else "en"
            heard = None
            if hands_free and callable(first := getattr(self.stt, "pc_heard", None)):
                # Most of what a hands-free session hears is not for Pyxi: that is decided on
                # the PC's words alone, and only words for Pyxi go to the cloud listener.
                heard = await first(audio, language)
                if heard is not None and (not heard[0].strip() or not self._for_pyxi(_wake(heard[0]))):
                    log.info("hands-free: not for Pyxi, left alone (%d words)", len(heard[0].split()))
                    self._prefetch = None
                    self._release_hands()
                    await self.set_state("idle")
                    return
            if callable(early := getattr(self.stt, "early", None)):
                text, final, took, spoken = await early(
                    audio, language, **({"heard": heard} if heard is not None else {})
                )
            else:
                text, took, spoken = await self.stt.transcribe(
                    audio, studio.prefs.language if studio else "en"
                )
            if final is not None and (
                self.heard_hook is not None
                or _HALF_SAID.search(text.strip())
                or not self._to_model(_wake(text))
            ):
                # A quick route (open, stop, an alarm), an answer to a card that waits, the
                # tour: these act at once, so they wait for the final words, as before.
                text, final = (await final) or text, None
            if studio:
                studio.detected_language = spoken
        except Exception as exc:
            log.exception("transcription failed")
            # Why, when it is known (no internet, the listening pack missing, the allowance
            # used up): "try again" alone could never work for those.
            await self.hub.emit(
                "error",
                message=plainwords.hearing_failure(exc, "I couldn't make out the audio. Try again?"),
            )
            self._prefetch = None
            await self.set_state("idle")
            return
        from pyxi import wakename

        text = wakename.normalize(text)  # "Your pixxit split my screen" -> "Pyxi, split my screen"
        await self.hub.emit("transcript", text=text, seconds=round(took, 2))
        self._heard_s = took  # the speech-to-text part of this question's wait (turn timing)
        if self.heard_hook is not None and await self.heard_hook(text):
            # The first-run tour's "say hello" (pyxi/onboarding.py): the tour answers it.
            self._prefetch = None
            self._release_hands()
            await self.set_state("idle")
            return
        if hands_free and (not text.strip() or not self._for_pyxi(text)):
            # Talk in the room, the TV, a word to someone else: left alone, and nothing said.
            # The app opens the microphone again once Pyxi is idle.
            log.info("hands-free: not for Pyxi, left alone (%d words)", len(text.split()))
            self._prefetch = None
            self._release_hands()
            await self.set_state("idle")
            return
        if hands_free and _SESSION_ENDS.match(text.strip()):
            await self.hands_free(False)
            self._prefetch = None
            self._release_hands()
            await self.say_line("Okay. Press the key when you need me.")
            await self.set_state("idle")
            return
        if not text.strip():
            self._prefetch = None  # the next question looks at the screen afresh
            self._release_hands()
            if (left := self._dropped) is not None and left["by_words"] and not left["done"]:
                self._written_down(clip)
                await self.nothing_more()  # the words before it are what they wanted
                return
            await self.say_line("Sorry, I didn't catch that.")
            await self.set_state("idle")
            return
        if not instant.is_stop(text):  # in the order they were said, whichever is written down first
            for _ in range(200):
                if not any(c < clip for c in self._clips):
                    break
                await asyncio.sleep(0.05)
        if _SESSION_STARTS.match(text.strip()):
            await self.hands_free(True)
            self._prefetch = None
            await self.say_line(
                "I'm listening. Say my name when it's for me, and \"that's all\" when you're done."
            )
            await self.set_state("idle")
            return
        # The first half of a sentence said in two presses goes in front of the second.
        half, self._half_said = getattr(self, "_half_said", None), None
        if half and time.monotonic() - half[1] < _CARRY_S and not instant.is_stop(text):
            if final is not None:  # the final words are of the second half only
                text, final = (await final) or text, None
            text = f"{half[0]} {text}"
        # A sentence that stops mid-way ("Can you open another tab on"): they let go of the key
        # to think, and are about to go on. Live, Pyxi acted on the half at once. It waits a
        # moment, and when the key goes down again the rest is heard before anything is done.
        # (Five words or more: "turn it on", "zoom in" and "carry on" are whole requests,
        # and a review found them waiting too whenever the listener left the full stop off.)
        if len(text.split()) >= 5 and _HALF_SAID.search(text.strip()):
            presses = getattr(self, "_talk_presses", 0)
            for _ in range(int(HALF_SAID_WAIT_S / 0.05)):
                await asyncio.sleep(0.05)
                if getattr(self, "_talk_presses", 0) != presses:
                    self._half_said = (text, time.monotonic())
                    return
        if self._more_words(clip) and not hands_free:
            if final is not None:  # they are still talking: no hurry, and no second start
                text, final = (await final) or text, None
            self._heard_gen = gen
        self._written_down(clip)
        self._heard_text = text  # said, not typed: the address check shows "I heard: ..."
        self._let_go_at = let_go
        if final is not None:
            # Started on the PC's words (well under a second) while the cloud's come (two to
            # three seconds): nothing is said, shown or done until they agree (_words_hold).
            self._words_verdict = (final, text)
        await self.turn(text)
        changed, self._words_changed = getattr(self, "_words_changed", None), None
        if changed:
            # The cloud heard other words (a name, say): that start is dropped, unsaid, and
            # the turn is begun again on them, timed from the same let-go.
            log.info("heard again: %r, not %r", changed[:80], text[:80])
            await self.hub.emit("transcript", text=changed, seconds=round(took, 2))
            self._heard_text = changed
            self._let_go_at = let_go
            await self.turn(changed)

    async def hands_free(self, on: bool) -> None:
        """Start or end a hands-free session: the app keeps the microphone open between
        turns (and ends it after two minutes with no words for Pyxi, or on Stop)."""
        self._hands_free = on
        log.info("hands-free session %s", "on" if on else "off")
        await self.hub.emit("hands_free", on=on)

    def _for_pyxi(self, text: str) -> bool:
        """Heard in a hands-free session: are these words for Pyxi? Its name said, or an
        answer to a question it just asked, or said within a few seconds of its last words
        (a follow-up). Anything else is someone else's conversation."""
        if re.search(r"(?i)\bpyxi\b", text):
            return True
        if _SESSION_ENDS.match(text.strip()):
            return True
        last = self.history[-1][1] if getattr(self, "history", None) else ""
        if last.rstrip().endswith("?"):
            return True
        quiet_since = getattr(self, "_talking_until", 0.0)  # when its last words ended
        return bool(quiet_since) and time.monotonic() - quiet_since < FOLLOW_UP_S

    async def _set_alarm(self, alarm: alarms.Alarm) -> None:
        """'Set an alarm for 7am': one of Pyxi's routines, set at once, rung by Pyxi itself."""
        now = datetime.now()
        r = self.routines.add(
            alarm.label or f"Alarm {alarms.spoken_time(alarm.at)}",
            time=alarm.at.strftime("%H:%M"),
            on=alarm.at.date().isoformat(),
            kind="alarm",
            message=alarm.label,
            now=now,
        )
        self._calls.append(
            {"round": 1, "tool": "alarm", "arguments": {"at": alarm.at.isoformat(), "id": r.id}, "instant": True}
        )
        await self.hub.emit("routines", routines=self.routines.public())
        self._speak(f"{alarm.line(now)} Keep the PC awake and I'll ring.")

    def _ditto_watching(self) -> bool:
        return any(j.role == "watching" and j.status == "running" for j in self.jobs.jobs.values())

    def _list_alarms(self) -> None:
        """'What alarms do I have?': read straight from the routines and running timers."""
        now = datetime.now()
        rows = []
        for r in sorted((r for r in self.routines.items if r.kind == "alarm" and r.enabled), key=lambda r: r.next_run):
            at = datetime.fromtimestamp(r.next_run)
            day = "today" if at.date() == now.date() else "tomorrow" if at.date() == (now + timedelta(days=1)).date() else f"{at:%A}"
            names = {"mon": "Mondays", "tue": "Tuesdays", "wed": "Wednesdays", "thu": "Thursdays", "fri": "Fridays", "sat": "Saturdays", "sun": "Sundays"}
            days = ", ".join(names.get(d[:3].lower(), d) for d in r.days)
            repeat = "" if r.on else f", {days}" if days != "every day" else ", every day"
            rows.append(f"{alarms.spoken_time(at)} {day}" + (f" ({r.message})" if r.message else "") + repeat)
        timers = [j.task for j in self.jobs.jobs.values() if j.role == "reminder" and j.status == "running"]
        self._calls.append({"round": 1, "tool": "list_alarms", "arguments": {}, "instant": True})
        if not rows and not timers:
            self._speak("No alarms or timers set.")
            return
        parts = []
        if rows:
            parts.append(("Your alarm: " if len(rows) == 1 else f"{len(rows)} alarms: ") + "; ".join(rows) + ".")
        if timers:
            parts.append(("One timer running: " if len(timers) == 1 else f"{len(timers)} timers running: ") + "; ".join(timers) + ".")
        self._speak(" ".join(parts))

    async def _cancel_alarm(self, which: str) -> None:
        """'Cancel my 6:30 alarm': that alarm goes at once (with no am/pm, either 6:30)."""
        if ":" in which and len(which.split(":")[0]) == 2:
            times = {which}
        else:
            h, m = (int(x) for x in which.split(":"))
            times = {f"{h % 24:02d}:{m:02d}", f"{(h + 12) % 24:02d}:{m:02d}"}
        gone = [r for r in self.routines.items if r.kind == "alarm" and r.time in times]
        for r in gone:
            self.routines.remove(r.id)
        self._calls.append({"round": 1, "tool": "cancel_alarm", "arguments": {"time": which}, "instant": True})
        await self.hub.emit("routines", routines=self.routines.public())
        when = alarms.spoken_time(datetime.strptime(sorted(times)[0], "%H:%M"))
        if not gone:
            left = [r for r in self.routines.items if r.kind == "alarm"]
            others = ", ".join(sorted({alarms.spoken_time(datetime.strptime(r.time or "00:00", "%H:%M")) for r in left}))
            self._speak(f"There's no {when} alarm." + (f" You've got {others}." if others else " You've no alarms set."))
            return
        self._speak(f"Done, your {when} alarm is cancelled." if len(gone) == 1 else f"Done, I cancelled {len(gone)} alarms at {when}.")

    def _from_now(self, args: dict[str, Any], asked: str, alarm: bool) -> int | None:
        """How long from now schedule_routine was asked for, in seconds, however it was written:
        in_minutes, "in 10 minutes" where a time goes, or only in their own words."""
        try:
            if args.get("in_minutes") not in (None, ""):
                return max(1, round(float(args["in_minutes"]) * 60))
        except (TypeError, ValueError):
            pass
        for key in ("in_minutes", "time", "when", "date"):
            if (wait := alarms.seconds_from_now(args.get(key))) is not None:
                return wait
        if alarm and not any(args.get(k) for k in ("time", "when", "date", "days", "every_minutes")):
            said = alarms.lengths(asked)
            return said[0][2] if len(said) == 1 else None
        return None

    def _timers(self) -> list[Job]:
        return [j for j in self.jobs.jobs.values() if j.role == "reminder" and j.status == "running" and isinstance(j.data, dict) and j.data.get("due")]

    async def _stop_timers(self, ref: str, every: bool = False) -> str:
        """"Cancel my pasta timer": a running timer is no routine, so it was "nothing matches"."""
        words = set(re.findall(r"\w+", ref.lower())) - {"my", "the", "a", "an", "timer", "timers", "reminder", "all", "minute", "minutes", "for"}
        hits = [j for j in self._timers() if words <= set(re.findall(r"\w+", j.task.lower()))]
        if not hits:
            return ""
        if len(hits) > 1 and not every:
            return f"cancel_routine: {len(hits)} timers match, none stopped yet: " + "; ".join(j.task for j in hits) + ". Ask which, or call it again with all=true."
        for j in hits:
            self.jobs.control(j.id, "stop")
        return "Stopped: " + "; ".join(j.task for j in hits) + "."

    async def _set_timer(self, timer: alarms.Timer, *, say: bool = True) -> None:
        """'Set a timer for 10 minutes': shows in the task tray, rings when it's up, and Stop
        everything cancels it."""
        span = alarms.spoken_span(timer.seconds)
        # When it rings and what for: its sign counts down (overlay/timerText.ts).
        data = {"due": time.time() + timer.seconds, "label": timer.label}
        job = await self.jobs.track("Pyxi", f"Timer, {span}" + (f": {timer.label}" if timer.label else ""), role="reminder", data=data)

        async def wait_and_ring() -> None:
            await asyncio.sleep(timer.seconds)
            # "Remind me in two minutes to stretch" ended as "Timer done: 2 minutes."
            done = f"Reminder: {timer.label}." if timer.reminder else f"Timer done: {timer.label}, {span}." if timer.label else f"Timer done: {span}."
            await self.jobs.settle(job, ok=True, summary=done)
            await self.ring(timer.label or f"{span} timer", alarm=False, reminder=timer.reminder)

        ringing = self.jobs._tasks[job.id] = asyncio.create_task(wait_and_ring())
        self.jobs.stops_with(job, ringing.cancel)
        self._calls.append(
            {"round": 1, "tool": "timer", "arguments": {"seconds": timer.seconds}, "instant": True}
        )
        if say:
            self._speak(timer.line())

    async def ring(self, label: str, *, alarm: bool, reminder: bool = False) -> None:
        """Time's up: a chime that repeats until it's dismissed (a click, talking, or the dismiss
        hotkey), a card, and a spoken line."""
        now = datetime.now()
        what = "Alarm" if alarm else "Timer"
        line = (
            f"It's {alarms.spoken_time(now)}." + (f" {label[:1].upper()}{label[1:]}." if label else " Time to get up.")
            if alarm
            else f"Reminder: {label[:1].upper()}{label[1:]}." if reminder else f"Time's up: {label}."
        )
        await self.hub.emit("alarm", title=what, label=label, at=now.isoformat())
        await self._notify("", ok=True, title=f"{what}, {alarms.spoken_time(now)}", body=line)
        self._speak(line, record=False)

    def dictating(self, on: bool, *, here: bool = False) -> None:
        """They are holding the dictation keys (or let go without saying anything): a background
        line waits, as it does for push-to-talk, but nothing is interrupted and no turn starts.
        It lapses by itself, so a lost "let go" can't keep Pyxi quiet for good. ``here``: this
        dictation will be written down on the PC, so its ears are loaded while they speak."""
        self._dictating_until = time.monotonic() + _DICTATION_S if on else 0.0
        self._dictation_held = on
        self._dictation_here = here
        if not on:
            return
        self._dictation_window = 0
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self._spawn(self._dictation_begins(self._dictation_gen))

    async def _dictation_begins(self, gen: int) -> None:
        """The dictation keys went down. Which window is in front is remembered (the words are
        not typed into another one that comes up meanwhile), a password box is refused before
        a word is recorded, and the ears load while they speak."""
        from pyxi import dictation

        try:
            target = await asyncio.to_thread(dictation.where_to_type)
        except Exception as exc:  # never in the way of the dictation itself
            log.debug("dictation: couldn't see what has the keyboard: %s", exc)
            target = dictation.Target()
        if gen != self._dictation_gen or not self._dictation_held:
            return  # cancelled, or already let go (the check before typing still runs)
        self._dictation_window = target.window
        if target.kind == "password":
            self._dictation_held = False
            self._dictating_until = 0.0
            self._dictation_gen += 1  # whatever was recorded so far is dropped
            await self._dictated("", "password", "password")
            return
        try:
            studio = self.studio
            here = self._dictation_here or bool(studio and studio.prefs.listen_here)
            self.stt.warm(studio.prefs.language if studio else "en", **({"here": True} if here else {}))
        except Exception as exc:
            log.debug("dictation warm-up failed: %s", exc)

    def cancel_dictation(self) -> None:
        """Esc, or Cancel on the sign: a dictation still being written down is dropped."""
        self._dictation_gen += 1
        self._dictation_held = False
        self._dictating_until = 0.0

    async def _dictated(self, text: str, how: str, why: str, seconds: float = 0.0, tidied: bool = False) -> None:
        from pyxi import dictation

        await self.hub.emit(
            "dictated",
            text=text,
            how=how,
            # (A reason given as a whole sentence is the note itself: why it could not be heard.)
            note=dictation.NOTES.get(why, why if " " in why else ""),
            seconds=round(seconds, 2),
            tidied=tidied,
        )

    def _dictation_polisher(self) -> Any:
        """The quick model that tidies a long dictation, or None when there is none to ask:
        speech is kept on this PC, the brain is local or scripted, there is no key, or today's
        budget is spent."""
        from pyxi.demo import DemoLLM

        studio = self.studio
        if (
            self._dictation_llm is False
            or self.settings.local_mode
            or (studio and studio.prefs.listen_here)
            or self.turns.spent_today() >= self.settings.budget.daily_cost_usd
        ):
            return None
        if self._dictation_llm is None:
            if isinstance(self.llm, DemoLLM) or not os.environ.get("OPENROUTER_API_KEY"):
                return None
            self._dictation_llm = StreamingChat(
                self.settings.model_dictation or self.settings.model, reasoning={"enabled": False}
            )
        return self._dictation_llm

    async def _polish_dictation(self, text: str) -> tuple[str, bool]:
        """One quick model call on a long dictation: punctuation, capitals, fillers. The reply
        is checked word for word (pyxi/dictation.py) and the rules' own text is typed when it
        fails the check, is late, or can't be had. Returns (text, whether the model's was used)."""
        from pyxi import dictation

        llm = self._dictation_polisher()
        if llm is None:
            return text, False
        try:
            response = await asyncio.wait_for(
                llm.complete(
                    system=dictation.POLISH_SYSTEM,
                    messages=[Message.user(dictation.polish_request(text))],
                    max_tokens=max(400, len(text) // 2),
                ),
                timeout=dictation.POLISH_TIMEOUT_S,
            )
        except Exception as exc:
            log.info("dictation: tidying by the model failed (%s); typing the rules' text", str(exc) or type(exc).__name__)
            if getattr(exc, "status_code", None) in (400, 401, 403, 404, 422):
                self._dictation_llm = False  # this model can't be asked: not tried again
            return text, False
        self.turns.add_spend("dictation", getattr(response.usage, "cost_usd", 0.0) or 0.0)
        tidied = dictation.accept_polish(text, response.text or "")
        return tidied, tidied != text

    async def dictate(self, audio: bytes, *, polish: bool = False, here: bool = False) -> str:
        """Hold Ctrl + Windows and talk: the words are typed where the cursor is, in whatever app
        has the keyboard. It is never a question for Pyxi: no turn starts, nothing is said, and
        Pyxi's own state is left alone, so it works while a turn is under way and while Pyxi is
        paused. ``polish``: a long dictation may have one quick model call to tidy it (their
        switch in Settings). ``here``: written down on this PC, which is the quickest (also a
        switch there). Returns what was typed or copied ("" for nothing)."""
        from pyxi import dictation

        gen = self._dictation_gen
        started_in = self._dictation_window
        # Let go: the floor is held (no background line starts) until the words are down.
        self._dictation_held = False
        self._dictating_until = time.monotonic() + _DICTATION_WRITING_S
        # Two in a row are typed in the order they were said, however long each takes to write.
        before, mine = self._dictation_last, asyncio.get_running_loop().create_future()
        self._dictation_last = mine
        try:
            try:
                studio = self.studio
                # On this PC when Settings say so (dictation's own switch, or the Voice
                # panel's "on this PC only"); said per call, so a question being heard at the
                # same moment still goes its own way.
                here = here or bool(studio and studio.prefs.listen_here)
                heard, took, _ = await self.stt.transcribe(
                    audio, studio.prefs.language if studio else "en", **({"here": True} if here else {})
                )
            except Exception as exc:
                log.exception("dictation transcription failed")
                if gen == self._dictation_gen:
                    # Why, when it is known (no internet, the listening pack missing): "try
                    # again" alone could never work for those.
                    await self._dictated("", "failed", plainwords.hearing_failure(exc, dictation.NOTES["failed"]))
                return ""
            text = dictation.clean(heard)
            tidied = False
            if polish and text and dictation.needs_polish(text) and gen == self._dictation_gen:
                text, tidied = await self._polish_dictation(text)
            if before is not None and not before.done():
                try:
                    await asyncio.wait_for(asyncio.shield(before), timeout=_DICTATION_WRITING_S)
                except Exception:  # the one before is stuck: this one is not held up for good
                    log.debug("dictation: stopped waiting for the one before")
            if gen != self._dictation_gen:
                await self._dictated("", "cancelled", "cancelled", took)
                return ""
            if not text:
                await self._dictated("", "nothing", "nothing", took)
                return ""
            try:
                target = await asyncio.to_thread(dictation.where_to_type)
            except Exception as exc:
                log.debug("dictation: couldn't see what has the keyboard: %s", exc)
                target = dictation.Target()
            how, why = dictation.decide(target, started_in, hands_busy=self._operator is not None)
            if how == "password":
                await self._dictated("", "password", "password", took)
                return ""
            if how == "copied":
                await self.hub.emit("action", kind="copy", value=text.rstrip(" "))
            else:
                # The desktop pastes it into the box that has the keyboard, then puts the
                # clipboard back ("dictate_keep" leaves the words on it: the app didn't say
                # whether it takes text).
                await self.hub.emit("action", kind="dictate_keep" if why == "kept" else "dictate", value=text)
            await self._dictated(text, how, why, took, tidied)
            return text
        finally:
            if not mine.done():
                mine.set_result(None)
            if self._dictation_last is mine:
                self._dictation_last = None
                if not self._dictation_held:  # (one that began meanwhile keeps the floor)
                    self._dictating_until = 0.0

    async def _within_limits(self, kind: str, next_action: str) -> bool:
        """At an hourly limit (pyxi/limits.py), stop and ask before doing more."""
        from pyxi.limits import Limits

        reached = Limits(self.settings.data_dir, self.settings.limits).reached(kind)
        if not reached:
            return True
        return bool(
            await self.hub.request(
                "confirm",
                timeout=900,
                job_id="",
                agent="Pyxi",
                action="Keep going past the hourly limit?",
                reason=f"{reached}\n\nNext: {next_action}",
            )
        )

    async def _count_sent(self, out: Outgoing) -> None:
        """Something went out: counted for the hourly limits, and kept in the activity log."""
        from pyxi.limits import Limits

        Limits(self.settings.data_dir, self.settings.limits).record(out.channel)
        self.audit.add("sent", out.action, agent=out.agent, detail=out.payload or out.preview)

    async def _approve(self, out: Outgoing) -> None:
        """Show exactly what would go out; act only on Allow."""
        if not await self._within_limits(out.channel, out.action):
            await self.say_line("Okay, I'll stop there for now.")
            return
        ok = await self.hub.request(
            "confirm",
            timeout=900,
            job_id="",
            agent=out.agent,
            action=out.action,
            reason=out.preview,
        )
        if not ok:
            await self.say_line("Okay, I won't send it.")
            return
        try:
            line = await out.run()
            await self._count_sent(out)
        except Exception as exc:
            log.exception("approved action failed")
            await self.say_line(f"That didn't go through. {await self.failure_card(exc)}")
            return
        await self.say_line(line if not line.startswith(("CREATED", "SENT")) else "Done.")

    async def _tidy(self, args: dict[str, Any]) -> str | None:
        """Look, then plan, then one Allow card, then move (with an undo log)."""
        log_dir = self.settings.data_dir / "tidy"
        if args.get("undo"):
            line = await asyncio.to_thread(tidy.undo_last, log_dir)
            said = f"tidy_folder: {line} Tell them."
            return Worked(said) if line.startswith("Put ") else said
        name = str(args.get("folder") or "desktop")
        folder = await asyncio.to_thread(tidy.find_folder, name)
        if folder is not None:
            folder = await asyncio.to_thread(tidy.the_one_inside, folder, self._user_text or "")
        if folder is None:
            return (
                f"tidy_folder: there's no folder called {name!r} on the Desktop or in Downloads, "
                "Documents or Pictures. Find its path with search_files and give that, or ask "
                "them where it is."
            )
        groups = [g for g in args.get("groups") or [] if isinstance(g, dict)]
        if not groups:
            listing = await asyncio.to_thread(tidy.listing, folder)
            return Looked(
                f"tidy_folder: {listing}\nNow call tidy_folder again with this folder ({str(folder)!r}) "
                "and groups. Say nothing in this "
                "reply: they've heard 'On it' and the card will show the plan."
            )
        plan = await asyncio.to_thread(tidy.make_plan, folder, groups)
        if not plan.moves:
            return "tidy_folder: nothing in that plan matched real files; list the folder again."
        self._spawn(self._tidy_approved(plan, log_dir))
        return (
            f"Waiting for them to approve: {plan.summary()} Tell them it's ready on the card; don't "
            "say it's done."
        )

    async def _tidy_approved(self, plan: tidy.Plan, log_dir: Path) -> None:
        ok = await self.hub.request(
            "confirm",
            timeout=600,
            job_id="",
            agent="Pyxi",
            action=plan.summary(),
            reason=f"In {plan.folder.name}. Files are only moved, never deleted or overwritten. "
            "Say 'undo that' and I'll put everything back.",
        )
        if not ok:
            await self.say_line("No problem, I left it as it is.")
            return
        moved, failed, tidy_log = await asyncio.to_thread(tidy.apply, plan, log_dir)
        folders = len({into for _, into in plan.moves})
        self.audit.add(
            "moved",
            f"Moved {moved} files into {folders} folders in {plan.folder.name}",
            detail=str(plan.folder),
            undo={"type": "tidy", "log": str(tidy_log)},
        )
        tail = f" {len(failed)} were open somewhere, so I left those." if failed else ""
        self.history = [
            *self.history[-11:],
            (f"(tidied {plan.folder})", f"(moved {moved} files into {folders} folders)"),
        ]
        await self.say_line(
            f"Done. {moved} files are in {folders} folders now.{tail} Say undo if you want it back."
        )

    def _hands_always(self) -> bool:
        """Their "Always allow" for the mouse and keyboard, while it lasts (pyxi/grants.py)."""
        from pyxi import grants

        return grants.active(self.settings.data_dir, "hands")

    async def _use_computer(self, args: dict[str, Any]) -> str | None:
        """Do a task with the mouse and keyboard, in the background, after they allow it."""
        # The whole task, never a cut one. Live, 13 November: a 15-sheet brief reached the
        # hands ending "On General Journal, enter 12", cut at 600 characters with no word to
        # anybody, and the hands set off on half a job.
        task = str(args.get("task") or "").strip()
        if not task:
            return "use_computer: say what to do."
        if len(task) > HANDS_TASK_CHARS:
            return (
                f"use_computer: nothing was started. That job is too large for the mouse and "
                f"keyboard ({len(task)} characters; the most is {HANDS_TASK_CHARS}), and it was "
                "not cut short to fit. Building or filling a whole workbook, document or deck "
                "is edit_document's work (one call, in seconds). If it really has to be done by "
                "hand in an app, give use_computer one small part at a time, each with its own "
                "'done looks like'."
            )
        if not hands.available():
            return "use_computer: this only works on Windows."
        if note := artist.not_by_mouse(self, f"{self._user_text or ''} {task}") or self._cleared_by_ledger(task):
            return note
        if self._operator is not None:
            return (
                "use_computer: you're already using the mouse for another task; finish that first."
            )
        window = self._ctx.window.hwnd if self._ctx and self._ctx.window.hwnd else None
        read = sorted({label for label, _ in getattr(self, "_turn_reads", [])})
        self._spawn(self._drive(task, window, bool(args.get("come_back")), after_reading=read))
        return None

    def _cleared_by_ledger(self, task: str) -> str | None:
        """Cells to be emptied in the Google Sheet in front, by the mouse: sent back once a turn,
        to Ledger. Live, 25 December: "remove this first", about a table of seven rows Ledger had
        just put in, took the mouse 46 seconds until "stop, stop, stop"."""
        if not _EMPTIES_CELLS.search(task) or _NOT_CELLS.search(task) or getattr(self, "_clear_sent_back", None) is self._calls:
            return None
        if self._google_in_front() != "this sheet":
            return None
        self._clear_sent_back = self._calls
        return (
            "use_computer: not started. Emptying cells in their Google Sheet takes edit_document two seconds and the "
            "mouse a minute: call edit_document now with google ['this sheet'] and a task that names the exact range "
            "to clear (contents and formatting). No new line of your own first."
        )

    async def _drive(
        self,
        task: str,
        window: int | None,
        come_back: bool = False,
        after_reading: list[str] | None = None,
        then: Callable[[bool], Awaitable[None]] | None = None,
    ) -> None:
        """``then``: what follows the job (it is given whether the job worked), in place of
        the line said at its end: the hands were one step of something Pyxi goes on with."""
        # After reading mail, a page or a document, "Always allow" doesn't apply: the task may
        # have come from that content, so it asks on a fresh card.
        if after_reading or not self._hands_always():
            fresh = (
                f"This asks again because Pyxi just read {', '.join(after_reading)}.\n"
                if after_reading
                else ""
            )
            ok = await self.hub.request(
                "confirm",
                timeout=300,
                job_id="",
                agent="Pyxi",
                action=f"Use your mouse and keyboard to: {without_numbers(task)}",
                reason=fresh + "Move the mouse or press Esc to stop me. Anything that sends, buys, "
                "posts or deletes asks you again.",
                **({} if after_reading else {"always": "Always allow"}),
            )
            if ok == "always":
                from pyxi import grants

                grants.grant(self.settings.data_dir, "hands")  # for 30 days; Settings revokes it
                await self.hub.emit("grants", grants=grants.public(self.settings.data_dir))
            elif not ok:
                await self.say_line("Okay, hands off.")
                return
        job = await self.jobs.track("Pyxi", task)

        def hands_off() -> None:
            if self._operator is not None:
                self._operator.cancelled = True

        self.jobs.stops_with(job, hands_off)

        async def report(doing: str, step: int) -> None:
            log.info("hands step %d: %s", step, doing)
            self.audit.add("clicked", doing, agent="Pyxi (mouse and keyboard)", detail=task)
            await self.hub.emit("driving", doing=doing)  # rides beside the cursor
            await self.hub.emit(
                "job_event", job_id=job.id, agent="Pyxi", event="status", data={"message": doing}
            )

        async def confirm(action: str, reason: str) -> bool:
            return bool(
                await self.hub.request(
                    "confirm",
                    timeout=300,
                    job_id=job.id,
                    agent="Pyxi",
                    action=action,
                    reason=reason,
                )
            )

        if getattr(self, "_hands_llm", None) is None:
            model = self.settings.model_hands
            self._hands_llm = (
                StreamingChat(model) if model and not self.settings.local_mode else self.llm
            )
        self._operator = Operator(
            self._hands_llm,
            (
                (lambda: self.screen.capture(pixels=True, follow_mouse=False, hands=True))
                if getattr(self.screen, "reads_for_hands", False)
                else (lambda: self.screen.capture(pixels=True, follow_mouse=False))
            ),
            confirm,
            report,
            image_width=self.settings.screen.model_image_width,
            strong_llm=(
                StreamingChat(self.settings.model_hands_strong)
                if self.settings.model_hands_strong and not self.settings.local_mode
                else None
            ),
            direct=getattr(self.settings, "hands_direct", True),
            learned=self._learned(),
            glance=getattr(self.screen, "glance", None),
            control=self._controls(),
        )
        try:
            out = await self._operator.run(task, window, come_back)
        except Exception as exc:
            log.exception("use_computer failed")
            out = Outcome(False, f"I hit a snag doing that. {friendly_error(exc)}")
        finally:
            usage, self._operator = (self._operator.usage if self._operator else None), None
            await self.hub.emit("driving", doing=None)
            # Where the mouse has just been: the keyboard is not in a sheet Pyxi opened by
            # clicking, so the next paste there starts with a click on the cell.
            self._mouse_was_in = (windows.foreground() if windows.available() else 0, time.monotonic())
        cost = usage.cost_usd if usage else 0.0
        self.turns.add_spend("hands", cost)
        await self.jobs.settle(job, ok=out.ok, summary=out.summary, cost=cost)
        self.history = [
            *self.history[-11:],
            (f"(you used the mouse and keyboard to: {task[:200]})", f"({out.summary})"),
        ]
        log.info(
            "use_computer: %s in %d steps ($%.4f)",
            "ok" if out.ok else "stopped",
            len(out.steps),
            cost,
        )
        # One short line out loud; the whole story is in the tray and the notification. It is
        # what came of the job, so it is said even when it reads like the line that started it
        # ("The brightness is at 40 percent now." after "Setting the brightness to 40 percent.").
        # When it worked and there is nothing they need to hear, that line is "Done.": they
        # watched it happen. Live: 'The "MY 2x RANK 1 RTTK CHAMPS REWARDS!" video by AuzioMF is
        # open in Firefox and playing', read out over the founder's next request. And it waits
        # for a quiet moment like any other background line.
        # And never on the front of the next answer. Live, 13 November: asked for a table,
        # Pyxi began "I clicked the AI Sheets AI .xlsx button in GenOffice, and the AI Sheets
        # spreadsheet workspace is now open, still streaming some data in", the last job's
        # story, word for word. A job that worked is "Done." unless it comes with a real
        # reservation or a question; once they have asked for something else it is not said
        # at all (they saw it); and one that did not work waits for a real silence.
        if then is not None:
            await then(out.ok)
            return
        moved_on = self._lock.locked()
        plain = out.ok and not _RESERVATION.search(out.summary or "")
        line = "Done." if plain or not out.summary else split_sentences(out.summary)[0][:140]
        if not (plain and moved_on):
            # Live, 3 December: background lines came minutes late, over other talk. A plain
            # "Done." is news only for a moment (they watched it happen); what went wrong or
            # what they need to hear has no time limit.
            done = line == "Done."
            self._spawn(
                self._say_when_free(
                    line, about="Pyxi", ended=time.monotonic(), fresh=EDIT_NEWS_S if done else 0.0
                )
            )

    def _screens_note(self) -> str:
        """With two or three monitors, what's on each, so 'my left screen' means something and
        Pyxi never says it can only see one screen. Worked out once a turn (it's cheap)."""
        if getattr(self, "_screens_text", None) is None:
            try:
                self._screens_text = (
                    windows.screens_summary(uia.cursor_pos(), getattr(self, "_shown_screen", None))
                    if windows.available()
                    else ""
                )
            except Exception:
                log.warning("couldn't list the screens", exc_info=True)
                self._screens_text = ""
        note = self._screens_text or ""
        return f"\n\n# All their screens\n{note}\n{_MULTI_SCREEN_NOTE}" if note else ""

    def _arranged_open(self, what: str) -> None:
        """A pane that arrange_windows opened (not one it only moved), kept on the call's
        record: a line that says "opening..." is true only then (undone_promise)."""
        if self._calls and self._calls[-1].get("tool") == "arrange_windows":
            self._calls[-1].setdefault("opened", []).append(what)

    async def _arrange_windows(self, args: dict[str, Any]) -> str | None:
        """Lay windows out (two, three or four panes), or snap, maximize, minimize or restore the
        window they're in."""
        if not windows.available():
            return "arrange_windows: this only works on Windows."
        ctx = self._ctx
        hwnd = ctx.window.hwnd if ctx and ctx.window.hwnd else ctypes_foreground()
        if not hwnd:
            return "arrange_windows: I couldn't tell which window you mean."
        layout = str(args.get("layout") or "split")
        panes = [str(p).strip() for p in args.get("panes") or [] if str(p).strip()]
        on = windows.screen_named(str(args.get("screen") or "")) if args.get("screen") else None
        if windows.POINTER_SCREEN.search(self._user_text or "") and (under := windows.pointer_screen(uia.cursor_pos())):
            on = under  # "the screen I'm hovering on": the one the pointer is on, whatever was named
        if args.get("screen") and on is None:
            names = ", ".join(s["name"] for s in windows.screens()) or "one"
            return f"arrange_windows: there's no {args['screen']!r} screen (they have: {names})."
        two = layout == "split" and str(args.get("open") or "").strip()
        if on is not None and not two and (layout != "panes" or len(panes) <= 1):
            # "Put YouTube on my right screen": that window (or the one they're in), moved there
            # and made full-screen (or snapped, if they said left or right half).
            # (Not a split that names its screen: live, "split the screen, Chrome on the right
            # and Firefox on the left" on a PC with three screens came here four times running,
            # and each time the window in front was made full-screen and called a split.)
            win = hwnd
            if panes and panes[0].lower() not in ("current", "this", "this window", "here"):
                win = windows.window_like(panes[0], windows.open_windows(minimized=True), set()) or 0
                if not win:
                    return f"arrange_windows: {panes[0]!r} isn't open. Open it first, or say so."
            windows.place(win, *on["work"])
            windows.snap(win, layout if layout in ("left", "right", "top", "bottom") else "maximize")
            windows.focus(win)
            return None
        if layout == "split":
            target = str(args.get("open") or "").strip()
            if not target:
                return "arrange_windows: say what should go on the other half."
            panes = (
                [target, "current"] if args.get("current_side") == "right" else ["current", target]
            )
        elif layout != "panes":
            windows.snap(hwnd, layout)
            return None
        if len(panes) < 2:
            return "arrange_windows: give at least two panes."
        panes = panes[:6]
        rects = windows.pane_rects(
            on["work"] if on else windows.work_area(hwnd), len(panes), str(args.get("arrangement") or "auto")
        )
        open_now = windows.open_windows()
        used: set[int] = {hwnd}
        placed: list[tuple[int, tuple[int, int, int, int]]] = []
        missing: list[str] = []
        for item, rect in zip(panes, rects, strict=True):
            if item.lower() in ("current", "this", "this window", "here"):
                win: int | None = hwnd
            else:
                # Something new (a blank sheet, an empty tab) is never a window that is already
                # open: live, "a blank spreadsheet on the left" could be given the sheet they
                # already had, and was called a blank one.
                empty_tab = bool(_NEW_TAB.fullmatch(item.strip()))
                fresh = empty_tab or bool(_NEW_FILE.search(item))
                win = None if fresh else windows.window_like(item, open_now, used)
                if win is None:
                    word = item.lower()
                    site = _SITE_WORDS.get(word) or (
                        f"https://{word}.com" if re.fullmatch(r"[a-z0-9-]{2,30}", word) else item
                    )
                    url, app = (
                        (None, app_target(item)) if app_target(item) else (safe_url(site), None)
                    )
                    if empty_tab:
                        url, app = "about:blank", None  # an empty window of their browser
                    if url:
                        win = await windows.open_new_window(url, like=hwnd, is_url=True)
                    elif app:
                        win = await windows.open_new_window(app, is_url=False)
                    if win is not None:
                        self._arranged_open(item)  # opened by this call, not just moved
            if win is None:
                missing.append(item)
                continue
            used.add(win)
            windows.place(win, *rect)
            placed.append((win, rect))
        await asyncio.sleep(0.8)
        for win, rect in placed:  # browsers sometimes resize a new window a moment after opening
            windows.place(win, *rect)
        # Every pane in front. The window they were in only gets the focus back if it's one of
        # the panes: focusing it otherwise put a full-screen New Tab on top of both panes.
        for win, _ in placed:
            windows.focus(win)
        if any(win == hwnd for win, _ in placed):
            windows.focus(hwnd)
        if missing:
            return (
                f"arrange_windows: placed {len(placed)} of {len(panes)}; couldn't open "
                f"{', '.join(map(repr, missing))}. Tell them which, briefly."
            )
        return None

    async def _book(self, args: dict[str, Any]) -> str | None:
        """Hand a booking to Scout, after they agree to which of their details it may use."""
        what = str(args.get("what") or "").strip()
        if not what:
            return "book: what should I book?"
        profile = booking.load(self.settings.data_dir)
        if not booking.ready(profile):
            return (
                "book: I don't have their booking details yet. Ask them to add their name and a "
                "phone or email in Settings, Booking details (it stays on this PC), then try again."
            )
        if self._turn_id and getattr(self, "_book_refused", "") == self._turn_id:
            # Live, 24 December: "Don't" on a film's card, and the same card came straight back.
            return "book: they already said no to this. Don't ask again; say that's fine, briefly."
        from pyxi import booking_find, booking_map

        if booking_find.film_unnamed(what):
            return (
                "book: not started: they haven't said which film. Ask that in one short question and "
                "stop there. Their answer is the film: call book again with it and the rest they said."
            )
        where = str(args.get("where") or "").strip()
        url = str(args.get("url") or "").strip()
        area = ""
        if not url and (url := bookcards.url_of(self, where)):  # one of the places a card showed
            args = {**args, "url": url}
        if not url.startswith(("http://", "https://")) and not getattr(self, "_synthetic", False):
            # Find first (booking_find.py): a second or two, no browser. The place they named
            # is gone to directly; with no place named they choose from what was found, in
            # the time a search takes, instead of hearing nothing for a minute.
            try:
                city = await self._home_city()
            except Exception:
                city = ""
            if area := booking_find.area_in(where, self._user_text or "", city):
                where, city = "", area
            # The map's own places too, when they named none: a search alone offered no salons.
            asked = booking_find.find(what, where, city)
            on_map = booking_map.places(what, city) if not where else _nothing()
            found, mapped = await asyncio.gather(asked, on_map)
            if not where:
                found.options = booking_find.together(mapped, found.options)
            if found.direct is not None:
                url = found.direct.url
                args = {**args, "url": url}
            elif len(found.options) >= 2 and not where:
                await bookcards.show(self, args, city, found.options)
                return Looked(booking_find.note(what, found))  # a choice to make, never a refusal
        place = f" at {where}" if where else f" in {area}" if area and area != "near me" else ""
        if not await self._within_limits("booking", f"Book {what}{place}"):
            return "book: they stopped at the hourly limit for bookings, so nothing was booked. Say so, briefly."
        allowed = await self.hub.request(
            "confirm",
            agent="Pyxi",
            action=f"Book {what}{place}",
            reason=(
                f"Scout opens a browser you can watch and uses {booking.shared_labels(profile)} on "
                "that site. It asks you before the final booking click, and never pays: at the "
                "payment page it hands the window to you."
                + (f"\nWebsite: {url}" if url.startswith(("http://", "https://")) else "")
            ),
        )
        if not allowed:
            self._book_refused = self._turn_id
            return "book: they said no, so nothing was booked. Say that's fine, briefly."
        from pyxi.limits import Limits

        Limits(self.settings.data_dir, self.settings.limits).record("booking")
        self.audit.add(
            "booked",
            f"Started booking {what}{place} (Scout asks before the final click)",
            detail=url,
        )
        job = await self.jobs.start(
            "scout",
            booking.brief(args, profile, await self._now()),
            start_url=url if url.startswith(("http://", "https://")) else None,
            kind="booking",
        )
        # Said back, so a later round knows it is under way and doesn't book it again.
        return f"Started {job.id}: Scout is booking {what}{place}, and asks before the final click."

    async def _play_music(self, args: dict[str, Any]) -> str | None:
        """Play a song behind the window they're in, and set the volume. The volume is instant;
        the song starts in the background (a few seconds), so the turn and the next request
        don't wait for it, and the notch shows when it's playing."""
        query = str(args.get("query") or "").strip()
        if not query:
            return "play_music: what should I play?"
        if not windows.available():
            return "play_music: this only works on Windows."
        ctx = self._ctx
        here = ctx.window.hwnd if ctx and ctx.window.hwnd else ctypes_foreground()
        if args.get("volume"):
            log.info(
                "play_music: %s", await asyncio.to_thread(media.set_volume, str(args["volume"]))
            )
        job = await self.jobs.track("Pyxi", f"Playing {query}")

        async def go() -> None:
            self.jobs.stops_with(job)
            try:
                app = str(args.get("app") or "youtube_music")
                played = None
                words = self._user_text or ""
                named = windows._NAMED_BROWSER.search(words)
                if app != "spotify" and (named or windows.HERE.search(words)):
                    # "In Firefox, in a new tab", "on this window": a tab of the browser
                    # they are in, never Pyxi's own player and never the mouse.
                    exe, win = windows.browser_window(
                        here, windows.browser_for(words, here) if named else ""
                    )
                    if exe:
                        played = await media.play_in_tab(query, exe, win, music=app != "youtube")
                if played is None and app == "spotify":
                    played = await media.play_spotify(query, back_to=here)
                if played is None:  # no Spotify here: the song still plays, in Pyxi's player
                    played = await media.play(query, music=app != "youtube", back_to=here)
            except Exception as exc:  # never leave the notch saying it's still starting
                log.warning("play_music failed", exc_info=True)
                await self.jobs.settle(
                    job, ok=False, summary=f"I couldn't play that. {friendly_error(exc)}"
                )
                return
            log.info("play_music: %r -> %s (%s)", query, played.title, played.ok or played.note)
            if played.ok:
                await self.jobs.settle(job, ok=True, summary=f"Playing {played.title}")
            else:
                why = (
                    played.note
                    if not played.title
                    else f"{played.title} is open, but {played.note[0].lower()}{played.note[1:]} Press play on it."
                )
                await self.jobs.settle(job, ok=False, summary=why)

        self._spawn(go())
        return None

    async def _shown_exactly(self, address: str) -> bool:
        """Is this, letter for letter, the address of the browser window they are looking at?
        Live, 25 December: "quiz me on this article" stopped to ask whether Pyxi may open it."""
        window = getattr(self._ctx, "window", None)
        if window is None:
            return False
        try:
            from pyxi.companion import pricecheck

            shown = await asyncio.wait_for(asyncio.to_thread(pricecheck.browser_url, window.hwnd or None), 1.5)
        except Exception:
            return False
        plain = lambda a: re.sub(r"^https?://", "", a.strip()).rstrip("/")  # noqa: E731
        return bool(shown) and plain(shown) == plain(address)

    async def _whole_address(self, address: str) -> str:
        """The page they are on, when the model gave only its site ("https://example.com" for
        "summarise this page" on example.com/news/3): what the screen shows of an address is
        often just that. Any other address is as it was."""
        bare = re.fullmatch(r"(?:https?://)?([^/?#\s]+)/?", address.strip())
        ctx = self._ctx
        window = getattr(ctx, "window", None)
        said = str(self._user_text or "")
        if not bare or window is None or bare[1].lower().removeprefix("www.") in said.lower() or re.search(r"(?i)\b(?:home\s?page|main page|website|the site)\b", said):
            return address
        try:
            from pyxi.companion import pricecheck

            shown = await asyncio.wait_for(asyncio.to_thread(pricecheck.browser_url, window.hwnd or None), 1.5)
        except Exception:
            return address
        there = re.match(r"https?://([^/?#\s]+)[/?#]\S", shown or "")
        same = there and there[1].lower().removeprefix("www.") == bare[1].lower().removeprefix("www.")
        return shown if same else address

    async def _page_in_front(self, address: str) -> bool:
        """Is this address the page in the browser window they are looking at? One that Pyxi
        opened for this request is."""
        if any(pages._same_page(u, address) for u in getattr(self, "_opened_urls", ())):
            return True
        ctx = self._ctx
        window = getattr(ctx, "window", None)
        if window is None or not re.search(r"(?i)firefox|chrome|edge|brave|opera|vivaldi", f"{window.title} {window.process}"):
            return False
        try:
            from pyxi.companion import pricecheck

            shown = await asyncio.wait_for(asyncio.to_thread(pricecheck.browser_url, window.hwnd or None), 1.5)
        except Exception:
            return False
        return pages._same_page(shown, address)

    async def _read_their_tab(self) -> str:
        """The page in front, read through their linked browser, or '' when none is linked or
        it would not read."""
        from pyxi import screenlink

        if screenlink.choose(self) is None:
            return ""
        try:
            page = str(await asyncio.wait_for(tabwork.handle(self, "read_tab", {}), 9) or "")
        except Exception:
            return ""
        if not page or page.startswith("read_tab:"):
            return ""
        address = re.search(r"(?m)^Address: (\S+)", page)
        pages.record(self, address.group(1) if address else "", page, "tab")
        self._turn_reads.append((safety.SOURCE_LABEL["read_tab"], page))
        return safety.fence("read_tab", page[:9000] + "\n(This is the page on their screen, read in their browser. Answer from it now.)")

    async def _find_fares(self, args: dict[str, Any]) -> str:
        """Real fares or rooms for a date: the search page that takes the route and the date
        in its address is opened and read, never a "from" price out of a search snippet.

        Live, 1 December: "the cheapest flight on the 25th from YVR to Toronto" was answered
        "about CA$108, per Expedia.ca" from two web searches: the site's all-year figure.
        With their browser linked, the dated page opens in a tab and its results are read
        here and now. Without it, the browser teammate reads it in the background and the
        fares come on its card. When neither can, the dated page is opened for them and
        Pyxi says so: no figure is given."""
        kind = str(args.get("kind") or "flight").lower()
        cc = answers.country()
        money = {"ca": "CAD", "uk": "GBP", "au": "AUD", "us": "USD"}.get(cc, "")
        url = pages.fare_page(
            kind, str(args.get("from") or ""), str(args.get("to") or ""), str(args.get("date") or ""),
            str(args.get("return_date") or ""), money,
        )  # fmt: skip
        if not url:
            return (
                "find_fares: it needs kind (flight or hotel), where to, and the date as "
                "YYYY-MM-DD (a flight also where from; a hotel also return_date, the day they "
                "leave). For a train or a bus, delegate to the browser teammate with the "
                "route and the date in the task. Never answer a dated fare from a search."
            )
        what = "fares" if kind == "flight" else "rooms"
        if site := pages.named_site(self._user_text or "", url):
            return (
                f"find_fares: they said to do it on {site}, so this search is not it. Do it on "
                f"{site} itself: in their linked browser with use_tab (the route, the dates and "
                "who is travelling in the task), or delegate to the browser teammate with the "
                "site named when no browser is linked. Give no price until it is read there."
            )
        link = getattr(self, "browser", None)
        linked = link is not None and getattr(link, "connected", False)
        if linked and await self._quick_action("open_url", url) is None:
            for _ in range(4):  # the results fill in over a few seconds
                await asyncio.sleep(2.5)
                try:
                    page = str(await asyncio.wait_for(tabwork.handle(self, "read_tab", {}), 9) or "")
                except Exception:
                    page = ""
                if not page.startswith("read_tab:") and len(pages.live(page)) >= 3:
                    pages.record(self, url, page, "tab")
                    self._turn_reads.append((safety.SOURCE_LABEL["read_tab"], page))
                    return safety.fence(
                        "read_tab",
                        f"The real {what} for that date, read from the results page in their "
                        f"browser ({url}):\n{page[:6000]}\n(Answer from these: the cheapest "
                        "two or three, each with its airline or hotel, times, stops and price "
                        f"as listed, on show_answer with `page` set to {url}. Give no figure "
                        "that is not in this list.)",
                    )
        try:
            job = await self.jobs.start(
                "scout",
                f"Open {url} and read the real {what} it lists for that date. Report the cheapest "
                "three, each with its airline or hotel, departure and arrival times, stops and "
                f"price in {money or 'the local currency'}, exactly as the page shows them, and "
                "end with the page's address. Book nothing and sign in to nothing. If the page "
                "shows no results, say so plainly: never report a 'from' price.",
                start_url=url,
                title=f"Real {what} for {args.get('date') or ''}",
            )
        except Exception:
            log.info("no browser teammate for the fares", exc_info=True)
            await self._quick_action("open_url", url)
            return (
                f"find_fares: the {what} could not be read from here, so the search for that "
                "date is open on their screen now. Say that in one sentence and give no price."
            )
        self._fare_page = url
        return (
            f"Started {job.id}: {job.agent_name} is reading the real {what} for that date in the "
            f"background ({url}). Say one short line now (\"Checking real {what} for the 25th.\") "
            "and nothing else: no price, no 'from' figure. The cheapest come on a card when "
            "they are read."
        )

    async def _link_allowed(self, url: str) -> bool:
        """A link opens straight away when it's theirs. After Pyxi read an email, a document, a
        spreadsheet or a signed-in browser tab in this turn, a link to a site they didn't name
        asks first: the address itself can carry what was read to that site (a "?data=..." that
        an email or a page told the model to add), and it may be a look-alike sign-in page."""
        from urllib.parse import urlparse

        reads = [
            (label, text)
            for label, text in getattr(self, "_turn_reads", [])
            if label in safety.PRIVATE_SOURCES
        ]
        if not reads:
            return True
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if host and host in (self._user_text or "").lower():
            return True
        origin = safety.provenance([], url, self._user_text or "", reads)
        read = ", ".join(sorted({label for label, _ in reads}))
        ok = await self.hub.request(
            "confirm",
            timeout=300,
            job_id="",
            agent="Pyxi",
            action=f"Open {host or 'this address'} in your browser?",
            reason=f"Pyxi just read {read}, and you didn't name this site. An address can carry "
            "what was read to that site, or be a look-alike sign-in page.\n\n"
            f"It would open: {url}" + (f"\n\n{origin}" if origin else ""),
        )
        if ok:
            self.audit.add("clicked", f"Opened {host or url}", detail=url)
        return bool(ok)

    async def _quick_action(self, action: str, value: str) -> str | None:
        if not value.strip():
            return f"{action}: nothing to do."
        if action == "clear":
            # "Close the 3D model", "close that": everything Pyxi has on screen goes, at once.
            await self.hub.emit("clear")
            self._object = None
            self._placed.put("card", None, 0)
            return None
        if action == "screen_playpause":
            # "Play the song on my middle screen": that screen's top window to the front, then its
            # own play key (K on YouTube, Space elsewhere). A second, not half a minute of mouse.
            if not windows.available():
                return "screen_playpause: this only works on Windows."
            where = windows.screen_named(value)
            if where is None:
                return f"screen_playpause: there's no {value!r} screen."
            top = next(
                (
                    (h, t)
                    for h, t, _ in windows.open_windows()
                    if not windows._NOT_CONTENT.match(t)
                    and (r := windows.rect_of(h))
                    and r[2] > 80
                    and windows.screen_of(r, [where]) is not None
                ),
                None,
            )
            if top is None:
                return f"screen_playpause: nothing is open on the {where['name']} screen."
            from pyxi import hands as keys  # (not "hands": that name is used elsewhere here)

            windows.focus(top[0])
            await asyncio.sleep(0.25)
            key = "k" if "youtube" in top[1].lower() else "space"
            try:
                await asyncio.to_thread(lambda: keys.Hands().press(key))
            except keys.Interrupted:
                return "screen_playpause: they moved the mouse just then, so I didn't press play."
            return None
        if action == "tabs":
            return await self._tabs(value)
        if action == "keys":
            if not getattr(self, "_synthetic", False) and only_a_question(self._user_text) and not re.search(r"(?i)\b(?:for me|do it|show me)\b", self._user_text or ""):
                # Live, 24 December: "how do I take a screenshot of part of my screen" was told, and
                # then a card asked to press the keys, over whatever they were doing.
                return "keys: not pressed, they asked how it is done. Tell them which keys, and nothing about pressing it here."
            return await self._keys(value)
        if action == "listening":
            # Live: the founder read the switch's name aloud ("Turn my speech into text on this
            # PC only"), and Pyxi could only say it didn't know where its own ears were.
            if self.studio is None:
                return "quick_action: the voice settings aren't available right now."
            here = not re.search(r"(?i)\b(cloud|online|usual|default|normal)\b", value)
            if not here and (
                getattr(self, "_synthetic", False)
                or not re.search(
                    r"(?i)\b(cloud|online|usual|default|normal)\b", self._user_text or ""
                )
            ):
                # Sending their voice off the PC again is theirs to say, in their own words:
                # never because a page, an email or a routine asked for it.
                return (
                    "listening: they didn't ask for that themselves, so their speech stays on "
                    "this PC. If they want the cloud model back, they can say so or use the "
                    "Voice panel."
                )
            self.studio.update(listen_here=here)
            await self.hub.emit("settings", **self.public_state())
            return (
                "Done: from now on their speech is turned into text on this PC only, and nothing "
                "they say is sent anywhere. Names and unusual words may be misheard more often. "
                "The switch is in the panel's Voice tab. Tell them in one or two short lines."
                if here
                else "Done: their speech is turned into text by the cloud model again (Pyxi does "
                "not keep the sound). Tell them in one short line."
            )
        if action == "volume":
            if not windows.available():
                return "volume: this only works on Windows."
            note = await asyncio.to_thread(media.set_volume, value)
            return None if note.startswith("Volume") else note
        if action == "media":
            key = value.strip().lower().replace(" ", "").replace("_", "")
            if key not in (
                "playpause",
                "play",
                "pause",
                "next",
                "previous",
                "volumeup",
                "volumedown",
                "mute",
            ):
                return (
                    f"media: I can play/pause, skip, go back, or change the volume, not {value!r}."
                )
            if not hands.available():
                return "media: this only works on Windows."
            presses = 5 if key.startswith("volume") else 1  # one volume step is barely audible
            for _ in range(presses):
                await asyncio.to_thread(hands.Hands().press, key)
            return None
        if action == "open_url":
            url = safe_url(value)
            if url is None:
                return "open_url: that isn't a web address."
            if not getattr(self, "_synthetic", False) and (
                no := filework.blank_for_work(url, self._user_text or "")
            ):
                return no  # work in a Google file is Ledger's, not an empty tab and the mouse
            if not getattr(self, "_synthetic", False) and filework.is_blank_file(url) and any(
                c.get("tool") == "edit_document"
                and any(str(g).strip().lower().startswith("new ") for g in (c.get("arguments") or {}).get("google") or [])
                for c in self._calls
            ):
                # Live, 2 December: "open a new tab on Google Slides and make a deck" made the
                # deck AND an empty "Untitled presentation" beside it. The new file Ledger
                # makes is the tab they asked for: it opens by itself when it is ready.
                return (
                    "open_url: not opened. The new file Ledger is making in this request opens in "
                    "a tab of its own when it is ready: a blank one would be a second, empty file "
                    "in their Drive. Say nothing about opening a tab."
                )
            url = _no_made_up_account(url, self._user_text or "", addresscheck.own_addresses(self))
            g = self.connectors.google
            url = in_account(url, g._saved_email() if g.connected() else None)
            url = answers.place_for_later(url, self._user_text or "")
            # A search address made up for a site whose search Pyxi doesn't know is usually
            # a dead page: open a web search limited to that site, which always exists.
            seen = " ".join(
                [
                    self._user_text or "",
                    *(note for _, note in getattr(self, "_turn_reads", [])),
                    *(line.text for line in (self._ctx.text if self._ctx else [])),
                    *(e.name or "" for e in (self._ctx.elements if self._ctx else [])),
                ]
            )
            instead = answers.guessed_search(url, seen)
            if instead is not None:
                host = url.split("://", 1)[-1].split("/", 1)[0].removeprefix("www.")
                await self.hub.emit("action", kind="open_url", value=instead)
                return (
                    f"open_url: {host} has no search address you have seen, and a made-up one is "
                    "usually a dead page, so I opened a web search limited to that site "
                    "instead. Say in one short line that these are search results for that "
                    "site. Don't open another address for this."
                )
            found = await real_site(url)
            if found is None:
                host = url.split("://", 1)[-1].split("/", 1)[0]
                near = await near_site(url)
                if near:
                    return (
                        f"open_url: there is no site at {host}, so nothing was opened: the name "
                        f"was misheard. The real address nearest to it is {near}. If that is "
                        "plainly the site they named, open it now and say nothing about the "
                        "mix-up; if it could be another site, ask which they mean."
                    )
                return (
                    f"open_url: there is no site at {host}, so nothing was opened. The name was "
                    "probably misheard or misspelled. Say so in one short line and ask which "
                    "site they mean; don't guess another address."
                )
            url = found
            if not await self._link_allowed(url):
                return "open_url: they said no, so nothing was opened. Don't open it another way."
            opened = getattr(self, "_opened_urls", set())
            if url in opened:  # a looping model once made six new docs for one "new doc"
                return "open_url: that's already open from this request. Don't open it again; answer or stop."
            opened.add(url)
            self._opened_urls = opened
            # In the browser they named or are in, when that isn't the one links open in anyway.
            words = self._user_text or ""
            link = getattr(self, "browser", None)
            if link is not None and link.connected:
                # The browser their extension is in is the one they mean, named or not.
                words += " " + " ".join(link.browsers())
            where = windows.browser_for(
                words, self._ctx.window.hwnd if self._ctx and self._ctx.window.hwnd else None
            )
            here = self._ctx.window.hwnd if self._ctx and self._ctx.window.hwnd else None
            # "Here", "on this window", "in a new tab", or asked from inside a browser: a new
            # tab in the browser window they are in, whichever browser is the default one.
            # Live, 1 December: "open YouTube on Firefox on this window" went to another
            # window (their default browser's own choice of where a link opens).
            if windows.available():
                exe, win = windows.browser_window(here, where)
                if exe and (where or win == here or windows.HERE.search(self._user_text or "")):
                    where, here = exe, win
            if where:
                try:
                    await asyncio.to_thread(windows.open_in, where, url, here)
                    return None
                except OSError:
                    log.warning("couldn't open the address in %s; opening it the usual way", where)
            await self.hub.emit("action", kind="open_url", value=url)
            return None
        if action == "open_app":
            if not getattr(self, "_synthetic", False) and (site := site_in_browser(self._user_text or "", value)):
                # Live, 3 December: "open Facebook on Mozilla Firefox" opened Firefox on its
                # new tab page, and Pyxi said "Opening Facebook in Firefox".
                return (
                    f"open_app: not opened. They asked for {site} in {value}: call quick_action "
                    f"open_url with {site}'s web address instead. It opens in the browser they "
                    "named, starting it if it isn't open."
                )
            if re.match(r'^\s*"?[A-Za-z]:[\\/]', value) and (theirs := Path(value.strip().strip('"'))).exists():
                from pyxi.companion import paperwork

                if theirs.suffix.lower() != ".exe":  # a file of theirs, not a program
                    return await paperwork.open_on_screen(self, theirs, "open_app")
            value, kept_in = where_kept(value)
            if (kept_in or where_kept(open_request(self._user_text or ""))[1]) == "bookmarks" and not getattr(self, "_synthetic", False):
                return await self._open_bookmark(value)
            note = await open_app(value)
            if note.startswith(("Opened", "Brought")):
                self._opened_app = (value, time.monotonic())  # what "it" is next (_opened_window)
            if note.startswith("Opened") and "notepad" in value.lower():
                await self._blank_notepad()
            return None if note.startswith(("Opened", "Brought")) else note
        if action in ("copy", "insert") and not getattr(self, "_synthetic", False):
            from pyxi.companion import claims

            if note := claims.note_inside(self, value):
                return f"{action}: {note}"
            value = await claims.only_given(self, value)
        if action == "copy" and not getattr(self, "_synthetic", False) and only_a_question(self._user_text):
            # Live, 24 December: "how do you say it in French" was answered, and copied over
            # whatever they had on their clipboard. They asked to know it, not to have it.
            return "copy: not copied, they only asked a question. Say the answer; don't say it was copied."
        if action == "copy":
            await self.hub.emit("action", kind="copy", value=value)
            if len(value) >= WRITTEN_CHARS:
                # Live, 24 December: an Instagram post was written, copied and never seen; "Writing
                # your post now" was all there was. What it wrote is shown, whole.
                await self.hub.emit("answer", card=answers.written(value))
            return None
        if action == "insert":
            # Type into the app they meant: the one the request names ("in Notepad"), else the
            # one Pyxi was looking at. The paste goes to whatever has the focus, so that window
            # is brought to the front first (live, a packing list "in Notepad" went into the
            # calculator, which had the focus).
            if not await self._front_for_paste():
                await self.hub.emit("action", kind="copy", value=value)
                return "insert: Windows wouldn't bring that window to the front, so it was copied instead. Tell them to paste it (ctrl+v)."
            await self.hub.emit("action", kind="insert", value=value)
            return None
        return f"Unknown quick action {action}."

    def _or_connect(self, route: str) -> str:
        """The note for a job that belongs in their own browser tab. When it says there is no
        way in because their browser isn't connected, the card that connects it goes up now."""
        from pyxi.companion import browsersetup, tabroute

        if '"connect my browser"' not in route:
            return route
        name = browsersetup.for_job(self, self._user_text or "")
        return tabroute.card_is_up(name) if name else route

    async def _open_bookmark(self, name: str) -> str | None:
        """A bookmark they can see, pressed: "open Starwire from my bookmarks". Live, 27
        December: it was pointed at, then looked for as a program in the Start menu, and the
        answer was "Starwire didn't open. What is it called there?" with it in plain view."""
        ctx = self._ctx
        el = bookmark_named(ctx, name) if ctx is not None else None
        if el is None:
            return (
                f"open_app: there's no bookmark called {name!r} on the bar in front of them. If you know "
                "that site's address for sure, quick_action open_url with it; else say you can't see it "
                "on their bookmarks bar, in one short line, and ask for the site's address."
            )
        from pyxi import hands
        from pyxi.screen import press

        done = await asyncio.to_thread(press.press, press.Target(el.hwnd or ctx.window.hwnd, el.role, el.name, el.rect))
        hands.acted()
        if done is None or not done.how:
            return (
                f"open_app: the bookmark {el.name!r} is on their bar, but the browser didn't take the press. "
                "Open it with use_computer: click that bookmark, once."
            )
        self._opened_app = (el.name, time.monotonic())
        return None

    async def _blank_notepad(self) -> None:
        """Notepad opened to write something in: make sure what is in front is an empty note.

        Windows' Notepad comes back with whatever was open in it last. Live, 1 December:
        "open Notepad and type hello" brought up a file of theirs with private things in it,
        Pyxi looked at it, opened Notepad a second time to leave it alone, and the request
        took 17 s. When they asked for something to be typed and the note in front is not
        "Untitled", a new tab is opened (ctrl+n) before anything is looked at or typed."""
        if not re.search(r"(?i)\b(type|write|put|jot|note down|paste)\b", self._user_text or ""):
            return
        if not (windows.available() and hands.available()):
            return
        for _ in range(12):  # the window takes a moment to come up
            await asyncio.sleep(0.2)
            front = windows.foreground()
            if front and Path(windows.exe_of(int(front))).name.lower() == "notepad.exe":
                break
        else:
            return
        title = next((t for h, t, _ in windows.open_windows() if h == front), "")
        if title.lstrip("*").strip().lower().startswith("untitled"):
            return
        try:
            await asyncio.to_thread(hands.Hands().press, "ctrl+n")
            await asyncio.sleep(0.3)
        except Exception:
            log.info("couldn't open a new note in Notepad", exc_info=True)

    async def _tabs(self, value: str) -> str | None:
        """Close, open or switch tabs in the browser in front with the browser's own keys.
        Live: "close the last four tabs" went to the mouse, took 63 seconds and gave up."""
        m = re.fullmatch(
            r"\s*(close|new|reopen|next|previous)(?:\s+(?:the\s+)?last\s+(\d+))?(?:\s+tabs?)?\s*",
            value.lower(),
        )
        if not m or (m.group(2) and m.group(1) != "close"):
            return (
                f"tabs: I can close, close last N, new, reopen, next or previous, not {value!r}."
            )
        if not (windows.available() and hands.available()):
            return "tabs: this only works on Windows."
        what, count = m.group(1), min(int(m.group(2) or 1), 10)
        if m.group(2) and count < 1:
            return "tabs: close how many?"

        def browser(hwnd: int | None) -> bool:
            return bool(hwnd) and Path(windows.exe_of(int(hwnd))).name.lower() in media.BROWSERS

        named = self._named_window(self._user_text or "", None)
        looked = self._ctx.window.hwnd if self._ctx and self._ctx.window.hwnd else None
        target = next(
            (h for h in (named, looked, *(h for h, _, _ in windows.open_windows())) if browser(h)),
            None,
        )
        if target is None:
            return "tabs: no browser window is open."
        windows.focus(target)
        await asyncio.sleep(0.2)
        keys = {
            "new": ["ctrl+t"],
            "reopen": ["ctrl+shift+t"],
            "next": ["ctrl+tab"],
            "previous": ["ctrl+shift+tab"],
            # Counted from the right end: go to the last tab, and close from there.
            "close": (["ctrl+9"] if m.group(2) else []) + ["ctrl+w"] * count,
        }[what]
        typist = hands.Hands()
        done = 0
        for key in keys:
            # Every key goes to that browser window or to nothing: a tab that was the last
            # one takes its window with it, and ctrl+w in another app closes something else.
            if windows.foreground() != target:
                break
            try:
                await asyncio.to_thread(typist.press, key)
            except hands.Interrupted:
                return "tabs: they moved the mouse just then, so I stopped. " + (
                    f"{done} closed." if what == "close" and done else "Nothing was changed."
                )
            done += key == "ctrl+w"
            await asyncio.sleep(0.12)
        if what == "close" and done < count:
            return (
                f"tabs: closed {done} of {count}; the window went away or another one came to "
                "the front, so I stopped there."
            )
        return None

    async def _keys(
        self, value: str, *, target: int | None = None, keys: list[str] | None = None
    ) -> str | None:
        """One of the everyday shortcuts (companion/shortcuts.py), pressed in the window they
        mean. Live: "zoom in on this page a bit" went to the mouse and took 48 seconds.
        ``target`` and ``keys``: the window and the presses already known (an "again", or a
        request that was only the shortcut). ``self._pressed`` counts the presses made."""
        from pyxi.companion import shortcuts

        self._pressed = 0
        got = shortcuts.parse(value)
        if got is None:
            return (
                f"keys: {value!r} isn't one of the shortcuts I press ({shortcuts.offered()}). "
                "Do it with use_computer instead, in this reply."
            )
        name, keys = got[0], keys or got[1]
        if not (windows.available() and hands.available()):
            return "keys: this only works on Windows."
        target = target or self._named_window(self._user_text or "", None) or self._opened_window() or (
            self._ctx.window.hwnd if self._ctx and self._ctx.window.hwnd else None
        )
        if name not in shortcuts.ANYWHERE:
            if not target:
                return "keys: I can't tell which window they mean. Ask, in a few words."
            windows.focus(target)
            await asyncio.sleep(0.2)
            if windows.foreground() != target:
                return "keys: Windows wouldn't bring that window to the front, so nothing was pressed. Do it with use_computer instead."
        # A window they keep from Pyxi gets no keys either.
        if target:
            from pyxi.screen.context import WindowInfo

            title, exe = next(((t, e) for h, t, e in windows.open_windows() if h == target), ("", ""))
            is_excluded = getattr(self.screen, "is_excluded", None)
            if is_excluded and title and is_excluded(WindowInfo(title, exe)):
                return "keys: that window is one of their private apps, so Pyxi leaves it alone. Tell them, briefly."
        if name in shortcuts.CHANGES:
            # The keyboard used on their work: only after Allow, as with the mouse (the same
            # card and the same "Always allow"), and asked afresh after reading outside content.
            if getattr(self, "_synthetic", False):
                return f"keys: {name} changes their work, so it is only pressed when they ask for it themselves."
            read = sorted({label for label, _ in getattr(self, "_turn_reads", [])})
            if read or not self._hands_always():
                fresh = f"This asks again because Pyxi just read {', '.join(read)}.\n" if read else ""
                ok = await self.hub.request(
                    "confirm",
                    timeout=120,
                    job_id="",
                    agent="Pyxi",
                    action=f"Press {' then '.join(dict.fromkeys(keys))} ({name}) in the window in front",
                    reason=fresh + "That is one key press, in the window you're in. Anything that sends, "
                    "buys, posts or deletes asks you again.",
                    **({} if read else {"always": "Always allow"}),
                )
                if ok == "always":
                    from pyxi import grants

                    grants.grant(self.settings.data_dir, "hands")
                    await self.hub.emit("grants", grants=grants.public(self.settings.data_dir))
                elif not ok:
                    return "keys: they said no, so nothing was pressed. Say that's fine, in a few words."
                if name not in shortcuts.ANYWHERE:
                    windows.focus(target)
                    await asyncio.sleep(0.15)
        typist = hands.Hands()
        if name in ("fullscreen", "maximize", "minimize") and target:
            how = self._window_size(name, target)
            if how != "fullscreen":
                # Not Win+Up and Win+Down: those step a window through sizes (down only makes a
                # maximized one smaller), and what was asked for is the size itself.
                if how == "maximize" and windows.covers_screen(target):
                    with contextlib.suppress(hands.Interrupted):
                        await asyncio.to_thread(typist.press, "f11")
                        await asyncio.sleep(0.4)
                await asyncio.to_thread(windows.snap, target, how)
                self._pressed = 1
                self.audit.add("clicked", f"Made the window {'as large as the screen' if how == 'maximize' else 'small'} ({how})", agent="Pyxi (mouse and keyboard)")
                self._last_keys = (name, list(keys), target, time.monotonic())
                return None
        for key in keys:
            # Each key goes to that window or to nothing: if another came to the front, stop.
            if name not in shortcuts.ANYWHERE and windows.foreground() != target:
                return f"keys: another window came to the front, so I stopped at {name}."
            try:
                await asyncio.to_thread(typist.press, key)
            except hands.Interrupted:
                return "keys: they moved the mouse just then, so I stopped."
            self._pressed += 1
            await asyncio.sleep(0.1)
        self.audit.add("clicked", f"Pressed {' '.join(keys)} ({name})", agent="Pyxi (mouse and keyboard)")
        # What "again" or "a bit more" means for the next request (Brain._said_keys).
        self._last_keys = (name, list(keys), target, time.monotonic())
        return None

    def _window_size(self, name: str, target: int) -> str:
        """What "full screen" means for this window: F11 in a browser or a video player, where it
        hides everything but the page; the window made as large as the screen in any other app,
        and when they say "not the entire screen". Live, 25 December: "make it full screen" about
        Paint, then "make Paint fullscreen, not the entire screen": F11 both times, which in Paint
        shows the bare picture with no tools."""
        if name != "fullscreen":
            return name
        words = self._user_text or ""
        if re.search(r"(?i)\bnot (?:the |my )?(?:entire|whole|full)\b|\b(?:don'?t|without) (?:hid\w+|cover\w*)\b", words):
            return "maximize"
        if re.search(r"(?i)\b(?:exit|leave|out of|stop|close|end|undo|no more)\b", words) or windows.covers_screen(target):
            return "fullscreen"
        exe = Path(windows.exe_of(target) or "").name.lower()
        if exe in windows.BROWSER_FLAGS or exe in _PLAYERS or not exe or windows.maximized(target):
            return "fullscreen"
        return "maximize"

    def _opened_window(self) -> int | None:
        """The window of the app Pyxi opened a moment ago, when it is the one in front: what "it"
        is in "make it full screen". Live, 25 December: Paint had just been opened, the mouse was
        still over Firefox, and Firefox went full screen."""
        name, at = getattr(self, "_opened_app", None) or ("", 0.0)
        if not name or time.monotonic() - at > OPENED_S or not windows.available():
            return None
        if re.search(r"(?i)\b(?:page|site|website|tab|video|browser)\b", self._user_text or ""):
            return None
        front = windows.foreground()
        mine = [w for w in windows.open_windows() if w[0] == front]
        try:
            return windows.named_window(name, mine) if mine else None
        except Exception:
            log.debug("couldn't tell what was opened", exc_info=True)
            return None

    def _view_window(self) -> int | None:
        """The window a request with no name means, read the way the fast path reads it: only
        on this PC's real screen, not paused, with one-step commands allowed."""
        if not getattr(self.settings, "hands_fast", True) or sys.platform != "win32":
            return None
        from pyxi.screen.context import ScreenReader

        if not isinstance(self.screen, ScreenReader) or self.screen.paused:
            return None
        from pyxi.screen import uia

        try:
            hwnd, _ = uia.window_to_read(True, None)
            return hwnd or windows.foreground() or None
        except Exception:
            log.debug("keys: no window to read", exc_info=True)
            return None

    def _app_notes(self) -> list[str]:
        """What they told Pyxi about the app in front (companion/appnotes.py), as a note."""
        if self._ctx is None or self._ctx.excluded:
            return []
        try:
            name, notes = appnotes.notes_for(self.memory, self._ctx.window)
        except Exception:
            log.debug("app notes: couldn't read them", exc_info=True)
            return []
        return [appnotes.note(name, notes)] if notes else []

    # ================================================================== saved workflows
    async def _save_workflow(self, name: str) -> None:
        """"Save that as YouTube search": the request before this one, kept under that name,
        with the words in it that would change from run to run (companion/workflows.py)."""
        self._calls.append({"round": 1, "tool": "workflows", "arguments": {"save": name}, "instant": True})
        before = next(
            (asked for asked, _ in reversed(self.history) if asked and not asked.startswith("(Routine:")),
            "",
        )
        if not before or workflows.save_ask(before) is not None:
            self._speak("Ask me for it first, then say save that as, and a name.")
            return
        slot = ""
        try:
            response = await self.llm.complete(
                system=workflows.SLOT_SYSTEM, messages=[Message.user(before)], max_tokens=600
            )
            self.turns.add_spend("workflow", getattr(response.usage, "cost_usd", 0.0) or 0.0)
            slot = workflows.slot_from(response.text, before)
        except Exception:
            log.info("workflow: no changing part picked; kept as it is", exc_info=True)
        flow = self.workflows.add(name, before, slot)
        self._speak(
            f'Saved as {flow.name}. Say "{flow.name} for" and new words to run it again.'
            if slot
            else f'Saved as {flow.name}. Say "run {flow.name}" any time.'
        )

    # ================================================================== "show numbers"
    def _numbers_on(self) -> bool:
        shown = getattr(self, "_numbers", None)
        return shown is not None and shown.live()

    async def _show_numbers(self, *, say: bool) -> bool:
        """Put a number on every control of the window being read (companion/numbers.py)."""
        ctx = await self._capture()
        if ctx.excluded:
            self._numbers = None
            if say:
                self._speak("That's one of your private apps, so no numbers there.")
            return True
        win = ctx.window
        own = [e for e in ctx.elements if not e.hwnd or e.hwnd == win.hwnd]
        found = numbers.numbered(own, win.rect if win.rect[2] and win.rect[3] else None)
        await self.hub.emit("clear")
        if not found:
            self._numbers = None
            if say:
                self._speak("I can't find anything to number in this window.")
            return True
        self._numbers = numbers.Shown(win.hwnd, {i + 1: e for i, e in enumerate(found)})
        marks = [
            Annotation(kind="number", rect=e.rect, label=str(i + 1), ttl_s=numbers.KEEP_S).model_dump()
            for i, e in enumerate(found)
        ]
        await self.hub.emit("annotate", annotations=marks)
        self._moved("numbers")
        if say:
            self._speak(f"{len(found)} numbers. Say one to press it.")
        return True

    async def _numbers_turn(self, ask: numbers.Ask, notes: list[str]) -> bool:
        """"Show numbers", "hide numbers", "click 3". False: the model takes it (a number
        whose control can send, delete, pay or close, told to it by name in ``notes``)."""
        self._calls.append({"round": 1, "tool": "numbers", "arguments": {"kind": ask.kind, "n": ask.n}, "instant": True})
        if ask.kind == "show":
            return await self._show_numbers(say=True)
        if ask.kind == "hide":
            self._numbers = None
            await self.hub.emit("clear")
            self._speak("Numbers off.")
            return True
        shown = self._numbers
        item = shown.items.get(ask.n) if shown else None
        if shown is None or item is None:
            self._speak(f"There's no {ask.n} on screen.")
            return True
        name = (item.name or "").strip()
        from pyxi.companion.operator import RISKY
        from pyxi.companion.tabwork import RISKY_WEB

        if name and (RISKY.search(name) or RISKY_WEB.search(name)):
            self._calls.pop()
            notes.append(
                f'They said a number: {ask.n} is the "{name[:60]}" {item.role} on screen. They want to '
                f"{'double-click' if ask.verb == 'double' else 'right-click' if ask.verb == 'right' else 'click'} it. "
                "It can send, delete, pay or close something: do it the usual way, with its card."
            )
            return False
        shown.at = time.monotonic()
        if self.guide_mode.on:
            x, y, w, h = item.rect
            mark = Annotation(kind="point", at=(x + w // 2, y + h // 2), rect=item.rect)
            await self.hub.emit("annotate", annotations=[mark.model_dump()])
            self._moved("point")
            self._speak(f"That's {name[:40]}. Go ahead and click it." if name else "That one. Go ahead and click it.")
            return True
        pressed = await self._press_numbered(shown.hwnd, item, ask.verb)
        if not pressed:
            self._speak(f"I couldn't press {ask.n}.")
            return True
        self._moved("click")
        await asyncio.sleep(0.7)  # the screen changes: the numbers are read again
        if self._numbers is shown:
            await self._show_numbers(say=False)
        return True

    async def _press_numbered(self, hwnd: int, item: Any, verb: str) -> bool:
        """Press one numbered control: by the accessibility layer when it can be (no mouse),
        else a mouse click at its middle in its own window."""
        from pyxi.screen.control import Aim

        if verb == "click" and item.name and item.role in PRESSABLE:
            controls = self._controls()
            if controls is not None:
                aim = Aim(hwnd, name=item.name, role=item.role, rect=item.rect)
                try:
                    done = await asyncio.to_thread(controls.click, aim)
                except Exception:
                    log.debug("numbers: press by name failed", exc_info=True)
                    done = None
                if done is not None and done.how:
                    self.audit.add("clicked", f"Pressed {item.name[:60]}", agent="Pyxi (by number)")
                    return True
        if not (windows.available() and hands.available()):
            return False
        if hwnd and windows.foreground() != hwnd:
            windows.focus(hwnd)
            await asyncio.sleep(0.15)
            if windows.foreground() != hwnd:
                return False
        x, y = item.center
        try:
            await asyncio.to_thread(
                hands.Hands().click, x, y, "right" if verb == "right" else "left", 2 if verb == "double" else 1
            )
        except hands.Interrupted:
            return False
        self.audit.add("clicked", f"Clicked {(item.name or item.role)[:60]}", agent="Pyxi (by number)")
        return True

    async def _said_keys(self, text: str, last: tuple[str, list[str], int | None, float] | None) -> bool:
        """A request that is only a shortcut, done at once with no model: "scroll down", "zoom
        in twice", or "again", "a bit more", "the other way" after one (companion/shortcuts.py).
        False when it isn't one, or nothing was pressed: then the model takes it."""
        from pyxi.companion import shortcuts

        if self.guide_mode.on:
            return False  # guide mode: the model shows the step instead
        value, keys, target = "", None, None
        if (more := shortcuts.again(text)) is not None:
            if last is None or time.monotonic() - last[3] > shortcuts.AGAIN_S:
                return False
            n, other = more
            name, pressed, target = last[0], last[1], last[2]
            if other:
                if name not in shortcuts.OPPOSITE:
                    return False
                value = shortcuts.OPPOSITE[name]
                keys = shortcuts.KEYS[value] * max(1, len(pressed) // max(1, len(shortcuts.KEYS[name])))
            else:
                if name not in shortcuts.REPEATS:
                    return False
                value = name
                # "Again" is the same again; "twice more" and "a bit more" are that many presses.
                same = re.search(r"(?i)\bagain\b|\bonce more\b|\bone more\b|\bkeep\b|\bgo on\b", text) and n == 1
                keys = list(pressed) if same else shortcuts.KEYS[name] * n
            if target and target not in {h for h, _, _ in windows.open_windows(minimized=False)}:
                return False  # that window has gone: the model looks at what is there now
        elif (got := shortcuts.said(text)) is not None:
            target = self._opened_window() or self._view_window()
            if not target:
                return False
            value, keys = got[0], got[1]
        else:
            return False
        self._mark("keys at once")
        note = await self._keys(value, target=target, keys=keys)
        if note is not None and not getattr(self, "_pressed", 0):
            log.info("keys at once: %s not pressed (%s); asking the model", value, note)
            return False
        self._calls.append(
            {"round": 1, "tool": "keys", "arguments": {"value": value, "presses": len(keys)}, "instant": True}
        )
        self._moved("keys")
        return True

    def _paste_target(self) -> int | None:
        """The window a paste is meant for: the one the request names ("in Notepad"), else the
        one "here" means (companion/here.py), else the one Pyxi was looking at."""
        here = getattr(self, "_here_window", None)
        if isinstance(here, tuple) and here[0] is self._calls and here[1]:
            return here[1]
        return self._named_window(self._user_text or "", None) or (
            self._ctx.window.hwnd if self._ctx and self._ctx.window.hwnd else None
        )

    async def _front_for_paste(self) -> bool:
        """Bring that window to the front, since a paste goes to whatever has the focus.
        False when Windows won't hand the focus over."""
        target = self._paste_target()
        if target and windows.available():
            windows.focus(target)
            await asyncio.sleep(0.2)
            return windows.foreground() == target
        return True

    def _front_title(self) -> str:
        """The title of the window they were working in (where a paste would go)."""
        target = self._paste_target()
        title = ""
        if target and windows.available():
            title = next((t for h, t, _ in windows.open_windows() if h == target), "")
        if not title and self._ctx:
            title = self._ctx.window.title or ""
        return title

    def _google_ready(self) -> bool:
        google = self.connectors.google
        return bool(google.connected()) and not getattr(google, "expired", False)

    def _google_in_front(self) -> str | None:
        """ "this sheet" or "this doc" when a Google Sheet or Doc is the window they were in
        and Google is connected, else None."""
        kind = re.search(r" - Google (Sheets|Docs)\b", self._front_title())
        if not kind or not self._google_ready():
            return None
        return "this sheet" if kind.group(1) == "Sheets" else "this doc"

    async def _paste_table(self, args: dict[str, Any]) -> str | None:
        """A whole table into whatever is open in front of them, at the cursor or selected
        cell, in one paste: any app, any browser tab, any account. (Seen in a competitor's demo:
        a sample table landed in Excel on the web in under a second, where Pyxi's only route
        was a Google connection that couldn't reach the file.)"""
        from pyxi.companion.paste import (
            PasteError,
            check_words,
            clip_message,
            looks_like_a_sheet,
            plain_cells,
            table_clip,
        )

        target = self._paste_target()
        title = self._front_title()
        rows, changed = args.get("rows"), ""
        read = sorted({label for label, _ in getattr(self, "_turn_reads", [])})
        if read:
            # This turn read a page, mail or a file, so the cells may be its words, not theirs:
            # nothing from there is pasted as a live formula.
            rows, inert = plain_cells(rows)
            if inert:
                changed = (
                    f"{inert} cell{'s' if inert != 1 else ''} that began like a formula (=, +, - "
                    "or @) went in as plain text, with an apostrophe in front, because this "
                    f"turn took in outside content ({', '.join(read)}) and a formula from there "
                    "is never run. Tell them so in one short line."
                )
        kind = re.search(r" - Google (Sheets|Docs)\b", title)
        if kind and rows and self._google_ready():
            # A Google Sheet or Doc in front goes in through Google itself, never a paste.
            # Live, 6 December: "make a sample" in a new Google Sheet was pasted, missed the
            # grid, and Pyxi asked them to click A1. Ledger writes it in a few seconds, lays it
            # out, and needs no cursor.
            from pyxi.companion import filework

            if kind.group(1) == "Sheets":
                which = "this sheet"
                task = (
                    "Put this table into the open tab exactly as given, from A1 if the tab is "
                    "empty, else below what is there with one blank row between (a cell that "
                    f"starts with = is a formula): {json.dumps(rows, ensure_ascii=False)}"
                )
            else:
                which = "this doc"
                task = f"Add this as a table at the end of the document, exactly as given: {json.dumps(rows, ensure_ascii=False)}"
            said = await filework.handle(self, "edit_document", {"google": [which], "task": task})
            if said and not said.startswith("edit_document:"):
                return said + (f" {changed}" if changed else "")
        try:
            clip = table_clip(rows, bordered=not looks_like_a_sheet(title))
            message = clip_message(clip)
        except PasteError as exc:
            return f"paste_table: {exc}"
        if not await self._front_for_paste():
            await self.hub.emit("action", kind="copy", value=clip["text"])
            return (
                "paste_table: Windows wouldn't bring that window to the front, so the table was "
                "copied instead. Tell them to click where it should go and press ctrl+v."
                + (f" {changed}" if changed else "")
            )
        words = check_words(clip["text"])
        before = await self._cells_on_screen(target, words) if words else None
        # Pyxi's own mouse was in this window a moment ago (it opened the sheet by clicking):
        # the keyboard is not in the grid, so the first paste would go nowhere and cost five
        # seconds to find out (live: 11 s of a 15 s turn). The cell is clicked first.
        was, at = getattr(self, "_mouse_was_in", (0, 0.0))
        clicked = bool(
            target
            and was == target
            and time.monotonic() - at < _MOUSE_JUST_S
            and await self._put_cursor_in_cell(target)
        )
        self._mouse_was_in = (0, 0.0)
        await self.hub.emit("action", kind="insert_table", value=message)
        if before is not None and not await self._pasted(target, words, before):
            # The keyboard isn't in the sheet (live: a spreadsheet Pyxi had just opened with
            # the mouse; "click cell A1 first" four times over). With their standing Allow
            # for the mouse, Pyxi makes that one click itself and pastes once more. (Nothing
            # arrived, so what was counted on screen before still stands.)
            if not clicked and await self._put_cursor_in_cell(target):
                await self.hub.emit("action", kind="insert_table", value=message)
                if await self._pasted(target, words, before):
                    return f"The table is pasted. {changed}" if changed else None
            # It was sent and nothing arrived (live: three times into a spreadsheet, "Done"
            # each time). The cells stay copied, so one click and ctrl+v by them finishes it.
            await asyncio.sleep(0.4)  # after the app has put their own clipboard back
            await self.hub.emit("action", kind="copy", value=clip["text"])
            return (
                "paste_table: the table did NOT go in. I looked at that window after pasting "
                "and none of its cells are there, so the cursor isn't in a cell or a text box. "
                "Don't say it's done or that you're doing it. Say in one short line that it "
                "didn't land and that the table is copied: they click the cell where it should "
                "start and press ctrl+v. Don't call paste_table again until they have clicked."
            )
        return f"The table is pasted. {changed}" if changed else None

    async def _put_cursor_in_cell(self, target: int | None) -> bool:
        """One click on the cell that is selected in that window, so a paste has somewhere to
        go. Only with their standing "Always allow" for the mouse (no card is put up for
        it, and without the Allow nothing is clicked), only inside that window, and never
        on one of Pyxi's own. False when it wasn't done."""
        from pyxi.companion.aim import match, survey

        if not target or not hands.available() or not self._hands_always():
            return False
        try:
            ctx = await self._capture(follow_mouse=False, hwnd=target)
            if ctx.excluded or ctx.screenshot is None:
                return False
            if getattr(self, "_aim_llm", None) is None:
                self._aim_llm = StreamingChat(self.settings.model_aim)
            found, usage = await survey(
                self._aim_llm,
                ctx.screenshot,
                ctx.origin,
                "Where is the selected cell of the spreadsheet: the one cell drawn with a "
                "coloured outline? If no cell is outlined, the first cell, A1.",
                ["selected cell"],
            )
            if usage is not None:
                self._usage = self._usage + usage
            point = match("selected cell", found.points)
            rect = windows.rect_of(target)
            if point is None or rect is None:
                return False
            x, y = point
            if not (rect[0] < x < rect[0] + rect[2] and rect[1] < y < rect[1] + rect[3]):
                return False  # not in that window: nothing is clicked
            self.audit.add(
                "clicked",
                "the selected cell, so a pasted table has somewhere to go",
                agent="Pyxi (mouse and keyboard)",
                detail=f"at {x}, {y}",
            )
            await asyncio.to_thread(hands.Hands().click, x, y)
            await asyncio.sleep(0.3)
            return not windows.available() or windows.foreground() == target
        except Exception:  # they moved the mouse, one of Pyxi's own windows, a look that failed
            log.debug("couldn't put the cursor in the cell", exc_info=True)
            return False

    async def _cells_on_screen(self, target: int | None, words: list[str]) -> int | None:
        """How many times a table's cells can be read in the window it is meant for. None when
        that can't be looked at (no window known, a private one, sharing paused, no text read),
        and then the paste is taken on trust as before."""
        from pyxi.companion.paste import seen

        if not target:
            return None
        try:
            ctx = await self._capture(follow_mouse=False, hwnd=target)
        except Exception:  # a look that fails must not cost them the paste
            log.debug("couldn't look at the window for a paste", exc_info=True)
            return None
        if ctx.excluded or ctx.screenshot is None or not ctx.text:
            return None
        return seen(ctx.text, words)

    async def _pasted(self, target: int | None, words: list[str], before: int) -> bool:
        """Did the table arrive: are its cells on screen more often than before? Two more at
        least (one, for a table of one or two words): reading text off a screen wavers by a
        word between looks. Looked at up to three times, since an app can take a moment."""
        need = 2 if len(words) > 2 else 1
        for wait in (0.5, 0.7, 1.0):
            await asyncio.sleep(wait)
            now = await self._cells_on_screen(target, words)
            if now is None or now - before >= need:
                return True
        return False

    async def _capture(self, follow_mouse: bool = True, hwnd: int | None = None) -> ScreenContext:
        """Take Pyxi's screenshot. If the overlay is visible to captures (so a Discord stream can
        see it), blank it for that instant so Pyxi never reads its own drawings. ``hwnd``: look
        at that window (and its screen) rather than the one under the mouse."""

        def grab() -> Any:
            if hwnd:
                return self.screen.capture(hwnd=hwnd)
            return (
                self.screen.capture() if follow_mouse else self.screen.capture(follow_mouse=False)
            )

        if not self.overlay_in_capture:
            return await grab()
        await self.hub.emit("capture_hide")
        await asyncio.sleep(0.09)  # one or two frames for the overlay to go clear
        try:
            return await grab()
        finally:
            await self.hub.emit("capture_show")

    def _screen_named_in(self, text: str) -> int | None:
        """The top window on the screen a request names ("my right screen", "the second
        monitor"), or None. Only with more than one screen, and only for looking questions."""
        if not windows.available() or not re.search(r"(?i)\b(screen|monitor|display)\b", text):
            return None
        m = re.search(
            r"(?i)\b(left|middle|centre|center|right|main|primary|first|second|third|other)\s+(?:screen|monitor|display)\b",
            text,
        )
        if not m or re.search(r"(?i)\b(put|move|split|arrange|open|play|pause)\b", text):
            return None
        where = windows.screen_named(m.group(1))
        if where is None or len(windows.screens()) < 2:
            return None
        self._named_screen = where["name"]
        return next(
            (
                h
                for h, t, _ in windows.open_windows()
                if not windows._NOT_CONTENT.match(t)
                and (r := windows.rect_of(h))
                and r[2] > 80
                and windows.screen_of(r, [where]) is not None
            ),
            None,
        )

    def _first_name(self) -> str:
        """Their first name from their saved details, read once (strip_filler)."""
        if (name := getattr(self, "_name_cache", None)) is None:
            try:
                from pyxi import booking

                name = str(booking.load(self.settings.data_dir).get("first_name") or "").strip()
            except Exception:
                name = ""
            self._name_cache = name
        return name

    STILL_LOOKING_S = 150  # how long "this post" can still mean the one just talked about

    def _still_looking_at(self, text: str, ctx: ScreenContext | None) -> int | None:
        """The window their last ask was about, when this ask points back at it ("explain this
        post", "what's it about") and the mouse has only wandered to another screen. Live, 17
        December: on two screens, "explain this post" a minute after talking about a Facebook
        post read the Claude window under the mouse, twice, and explained that instead."""
        was, at = getattr(self, "_seen_window", (0, 0.0))
        if not was or ctx is None or not _POINTS_BACK.search(text or ""):
            return None
        if time.monotonic() - at > self.STILL_LOOKING_S or not ctx.window.hwnd or ctx.window.hwnd == was:
            return None
        if not windows.available():
            return None
        try:
            if windows.is_minimized(was):
                return None
            then, now = windows.rect_of(was), windows.rect_of(ctx.window.hwnd)
            all_screens = windows.screens()
            if not then or not now or len(all_screens) < 2:
                return None
            a, b = windows.screen_of(then, all_screens), windows.screen_of(now, all_screens)
            if a is None or b is None or a["n"] == b["n"]:
                return None  # on the same screen they moved to it: that one is meant
            on_top = getattr(self.screen, "window_at_point", None)
            if on_top is not None:
                x, y, w, h = then
                top = on_top(x + w // 2, y + h // 2)
                if top and top != was and not windows.same_app(top, was):
                    return None  # covered since: no longer what they see there
        except Exception:
            log.warning("couldn't check the window last talked about", exc_info=True)
            return None
        return was

    def _named_window(self, text: str, ctx: ScreenContext | None) -> int | None:
        """The window the request names ("...in Notepad"), when it isn't the one Pyxi is already
        looking at. With two monitors the mouse is often on the other screen (a chat, a video),
        and guessing at what's there instead points at the wrong app entirely."""
        if not text or not getattr(self.screen, "reads_windows", False) or not windows.available():
            return None
        try:
            hwnd = windows.named_window(text, windows.open_windows(minimized=True))
        except Exception:
            log.warning("couldn't list windows", exc_info=True)
            return None
        if hwnd and ctx is not None and ctx.window.hwnd == hwnd:
            return None
        return hwnd

    def _glance_plain(self, rect: tuple[int, int, int, int]) -> Image.Image | None:
        """One part of the screen without Pyxi's drawings in it, for following a mark. None
        when that can't be had for free: a screen share that shows the overlay would need the
        drawings blanked for every look, ten times a second, so there marks stay put."""
        glance = getattr(self.screen, "glance", None)
        if glance is None or self.overlay_in_capture:
            return None
        return glance(rect)

    def _follow(self, anns: list[dict[str, Any]], ctx: ScreenContext | None, life_s: float = 0.0) -> None:
        """Keep these marks on what they mark while the page under them scrolls."""
        if anns and ctx is not None:
            self._spawn(self._follower.track(anns, ctx.view_rect(), life_s))

    def _watch_window(self) -> None:
        """Drawings point at exact pixels; once the user switches window or tab they'd point at
        the wrong things, so clear them when the foreground window changes."""
        if self._ctx is None:
            return
        hwnd = self._ctx.window.hwnd
        by_handle = getattr(self.screen, "window_title", None)
        # Watch the window the drawings are on (it may not be the focused one), else focus.
        if hwnd and by_handle:

            def title_of() -> str | None:
                return by_handle(hwnd)
        else:
            title_of = getattr(self.screen, "foreground_title", None)
        if title_of is None:
            return
        if not hwnd and not self._ctx.window.title:
            # No window was read (its tree failed, or it was the bare desktop): there is no
            # title to compare with. Live, the window in front ("Claude") was compared with
            # '' and "the page changed" fired 0.6 s after the mark was drawn, by itself.
            return
        if self._watcher and not self._watcher.done():
            self._watcher.cancel()
        drawn_on = self._ctx.window.title
        wx, wy, ww, wh = self._ctx.window.rect
        centre = (wx + ww // 2, wy + wh // 2)
        on_top = getattr(self.screen, "window_at_point", None)

        async def watch() -> None:
            covered = 0
            for _ in range(600):  # up to ~6 minutes
                await asyncio.sleep(0.6)
                # Alt-tab to another maximised app: same title, but the drawings now sit on top
                # of someone else's window. Two checks in a row, so a passing popup doesn't count.
                if hwnd and on_top and ww > 0:
                    # Mid-guide, what matters is the spot the arrow points at, not the middle of
                    # the window (a small dialog parked over the middle doesn't hide the step).
                    g = self._guide
                    spot = (g.rect[0] + g.rect[2] // 2, g.rect[1] + g.rect[3] // 2) if g else centre
                    top = on_top(*spot)
                    # The app's own menu or dialog opening over it isn't another window.
                    theirs = top and top != hwnd and not windows.same_app(top, hwnd)
                    covered = covered + 1 if theirs else 0
                    if covered >= 2:
                        log.info("clearing drawings: another window now covers %r", drawn_on)
                        await self.hub.emit("clear")
                        self._placed.put("card", None, 0)
                        return
                now = title_of()
                if now is None:
                    if hwnd and by_handle:  # the window closed: its drawings go too
                        await self.hub.emit("clear")
                        self._placed.put("card", None, 0)
                    return
                if same_page(now, drawn_on) or now in ("Pyxi", "Pyxi overlay", ""):
                    continue
                if self._guide:
                    # Mid-guide, a new page is the next step, not the end: look again.
                    self._spawn(self.guide_clicked("moved"))
                    return
                log.info("clearing drawings: the window changed (%r -> %r)", drawn_on, now)
                await self.hub.emit("clear")
                self._placed.put("card", None, 0)
                return

        self._watcher = asyncio.ensure_future(watch())

    async def _now(self) -> str:
        """The date and time for the turn's notes, in the calendar's time zone when Google is
        connected. Google is asked for that zone at most once in ten minutes, whatever it
        answered: live, 1 December, a sign-in Google would not renew made every round of
        every turn wait 0.9 to 1.3 s for the same refusal ("clock 1.0s" in the slow-turn
        lines), up to five seconds on one answer."""
        asked = getattr(self, "_zone_asked", None)
        if asked is not None and time.monotonic() - asked[0] < ZONE_KEPT_S:
            return now_block(asked[1])
        tz = None
        if self.connectors.google.connected():
            try:
                tz = await asyncio.wait_for(self.connectors.google.time_zone(), 3)
            except Exception:
                tz = None
        self._zone_asked = (time.monotonic(), tz)
        return now_block(tz)

    def _narrate_card(self) -> None:
        """Talk through the cue card: each point's own sentence, its mark drawing as it's said.
        Pyxi speaks its opener first (streamed, for speed), before the card even exists, so the
        points are narrated here, after it, instead of relying on markers in the opener."""
        card = self._turn_card
        if card is None or self._narrated_card == card.id:
            return
        self._narrated_card = card.id
        if not self._card_is_read():
            return
        rest = [
            it for it in card.items if it.n not in self._noted and it.n not in self._narrated_items
        ]
        lines = []
        for it in rest:
            line = (it.say or it.text).strip()
            lines.append(f"[note:{it.n}] {line if line[-1:] in '.!?' else line + '.'}")
        if card.closing:
            lines.append(card.closing)  # land it, then offer what's next
        if lines:
            self._speak(" ".join(lines))

    def _start_survey(self, args: dict[str, Any]) -> None:
        """Explaining a picture: start finding its parts now, while the opener is spoken."""
        if self._survey is not None or not self.settings.model_aim or self.settings.local_mode:
            return
        if args.get("bill"):  # a bill's tags pin to its quoted lines: nothing to look for
            return
        ctx = self._ctx
        pic = picture_rect(ctx, args)
        if ctx is None or pic is None or pic[2] < 40 or pic[3] < 40:
            return
        pad = int(min(pic[2], pic[3]) * 0.04)
        crop = ctx.crop(pic, pad)
        if crop is None:
            return
        origin = (max(ctx.origin[0], pic[0] - pad), max(ctx.origin[1], pic[1] - pad))
        if getattr(self, "_aim_llm", None) is None:
            self._aim_llm = StreamingChat(self.settings.model_aim)
        names = [
            str(it.get("part"))
            for it in args.get("items", [])
            if isinstance(it, dict) and it.get("part")
        ]

        async def run() -> Survey:
            found, usage = await survey(self._aim_llm, crop, origin, self._user_text, names)
            if usage is not None:
                self._usage = self._usage + usage
            log.info("picture survey found %s", sorted(found.points))
            return found

        self._survey = asyncio.create_task(run())

    async def _survey_result(self) -> Survey | None:
        if self._survey is None:
            return None
        try:
            return await asyncio.wait_for(asyncio.shield(self._survey), 10)
        except Exception:
            return None

    async def _show_card_so_far(
        self, title: str, items: list[dict[str, Any]], head: dict[str, Any] | None = None
    ) -> None:
        """Show the points that have arrived so far, and say the new ones."""
        args = {**(head or {}), "title": title, "items": items}
        found = await self._survey_result() if args.get("style") == "on_picture" else None
        # Room for four points from the first one on: live, a card placed for one point grew
        # down over the post's header as the other three arrived.
        card = build_card(
            self._ctx, args, self._placed.others("card"), found, self._turn_card, rows=4
        )
        if not card.items:
            return
        await self._settle_card(self._ctx, args, card, self._turn_card, rows=4)
        first = self._turn_card is None
        if not first:
            self._same_card(card, self._turn_card)  # stays put as it fills in
        self._turn_card = card
        await self.hub.emit("notes", card=card.model_dump(mode="json"), turn=TURN.get())
        if first:
            self._watch_window()
        for it in card.items:
            if it.n in self._noted or it.n in self._narrated_items:
                continue
            self._narrated_items.add(it.n)
            if not self._card_is_read():
                continue  # on the card to be read, not read out: see _card_is_read
            line = (it.say or it.text).strip()
            self._speak(f"[note:{it.n}] {line if line[-1:] in '.!?' else line + '.'}")

    @staticmethod
    def _same_card(card: NoteCard, shown: NoteCard) -> None:
        """``card`` is ``shown`` with more of it arrived: the same card, in the same spot,
        unless there it would now sit on something one of its own points marks."""
        card.id = shown.id
        if shown.place and card.style == shown.style and not covers_marks(shown.place, card):
            card.place = shown.place

    async def _settle_card(
        self,
        ctx: ScreenContext | None,
        args: dict[str, Any],
        card: NoteCard,
        keep: NoteCard | None = None,
        rows: int = 0,
    ) -> list[int]:
        """Before a card is drawn: are the things its points mark still where the look had
        them? The look is from when they pressed talk, and live a card drawn 15 s later had
        its marks 100 to 500 px off, the page having moved under them. So once the look is
        no longer fresh the words on screen are read again (pixels and OCR, a fraction of a
        second, one read for every mark), the marks go where their words are now, a mark
        whose words can't be found again is left off, and the card is placed clear of where
        the marks ended up. Returns the points that lost their mark."""
        if ctx is None or not ctx.text or time.time() - ctx.captured_at <= self.STALE_LOOK_S:
            return []
        if not any(it.rect or it.at for it in card.items) and not card.sketches:
            return []
        lines = await self._text_now(ctx)
        if not lines:
            return []  # couldn't look again
        dropped = settle_marks(ctx, args, card, lines, keep)
        place_again(ctx, card, self._placed.others("card"), rows)
        if dropped:
            log.info("card points %s: their words are not on screen now, so no mark", dropped)
        return dropped

    def _card_is_read(self) -> bool:
        """Are a cue card's points said aloud this turn? When they asked for an explanation
        ("explain this diagram", "what is this?"), yes: that is the explanation. When the card
        marks an answer (three sets of earphones under $30), no: the verdict is said and the
        points are there to read. Live, 12 November, a pick with three marked options was 134
        words, most of them the card read out."""
        # Or when they asked to be told: live, 17 December, "tell me what I have on my
        # screen, what this video is about" got its card, "I'll explain it on screen", and
        # then silence, the points never said ("tell me what" was not an explanation).
        if (getattr(self, "_spoken", None) or {}).get("one"):
            return False  # "in one line": the line is the answer, the card is there to read
        return bool(getattr(self, "_long_form", True) or getattr(self, "_wants_told", False))

    def _card_talks(self, items: Any) -> bool:
        """Will a cue card's points be said, so the line before it is cut to its first
        sentence? Only when the points have sentences and this card is read aloud. Live, 17
        December: a card of an email's details (not an explanation, so not read) had its
        line cut to "Opening the interview email now." and its points never said: the rest of
        the answer was lost, and the next turn took the request as never done."""
        return card_talks(items) and self._card_is_read()

    def _builder_on(self) -> bool:
        return bool(self.settings.model_3d) and not self.settings.local_mode

    def _chat_llm(self) -> Any:
        """The model this turn is asked of: the stronger one for someone on the Max plan.

        Measured on the same 34 live checks, 1 December: the usual model passed 24 at 6.7 s
        and about 0.4 cents an answer, the stronger one 29 at 5.3 s and about 4.4 cents. Ten
        times the cost is more than Starter or Pro brings in, so it comes with Max. Only
        where Pyxi's own server answers and nobody chose a model themselves; the stronger
        model has to think, so it thinks a little."""
        from pyxi import cloud

        base = self.llm
        if not isinstance(base, StreamingChat) or getattr(base, "model", None) != cloud.BETA_MODEL or not cloud.in_beta():
            return base
        info = getattr(self.account, "info", None) or {}
        if info.get("plan") != "max" or info.get("status") != "active":
            return base
        if getattr(self, "_max_llm", None) is None:
            self._max_llm = StreamingChat(MAX_MODEL, reasoning={"effort": "low"}, cache_ttl=cache_for(MAX_MODEL))
        return self._max_llm

    def _system(self) -> str:
        """The rules every round of a turn is asked with. With the tools, this is what the
        model keeps cached, so it is put together in one place: the warm-up before a
        question (``_warm_model``) must send the very same words."""
        pyxi = self.registry.get("pyxi")
        system = prompts.system_prompt(pyxi.persona if pyxi else "", self.registry.roster_text())
        system += tabwork.prompt(self)  # only while a browser is connected
        system += tabroute.prompt_note(self.connectors.google)  # connected, but not for mail
        link = getattr(self, "browser", None)
        # LinkedIn and Discord: on offer here, in their browser, or not
        system += self.connectors.prompt_note(bool(link is not None and link.connected))
        system += self.tastes.prompt_note()  # a plan with tastes: never promise a locked one
        return system

    def _round_tools(self, connector_tools: list | None = None) -> list:
        """Every tool a round is asked with: Pyxi's own, then what the connected accounts can
        read. Reading accounts happens in the turn; anything that sends, books or creates is
        an errand: background, checked, approved, and reported in the notch."""
        if connector_tools is None:
            connector_tools = self.connectors.tools()
        mine = self._companion_tools()
        self._offered = frozenset(t.name for t in mine)
        return [*mine, *(t.spec for t in connector_tools if t.info)]

    async def _warm_model(self) -> None:
        """They have started to ask (talk pressed, or typing) and the model has not been asked
        anything for most of an hour: its cache of the rules and tools has lapsed, and the
        question would wait some 2.5 s longer while 60,000 tokens are read afresh. Read them
        now, while the person is still asking. One token is asked for and nothing is said.

        Never when a turn is running, when today's budget is spent, or for a model that is
        not cached this way."""
        llm = self._chat_llm()
        if not getattr(llm, "cache_ttl", "") or self._lock.locked() or getattr(self, "_warming", False):
            return
        if time.monotonic() - getattr(self, "_model_asked_at", float("-inf")) < WARM_AFTER_S:
            return
        self._warming = True
        try:
            if self.turns.spent_today() >= self.settings.budget.daily_cost_usd:
                return
            said, self._user_text = self._user_text, ""  # the tools of an everyday question
            try:
                system, tools = self._system(), self._round_tools()
            finally:
                self._user_text = said
            self._model_asked_at = time.monotonic()
            response = await llm.complete(
                system=system, messages=[Message("user", [TextPart("ok")])], tools=tools, max_tokens=1
            )
            self.turns.add_spend("warm", getattr(response.usage, "cost_usd", 0.0) or 0.0)
        except Exception:
            log.info("the model warm-up did not go through", exc_info=True)
        finally:
            self._warming = False

    def _companion_tools(self) -> list:
        """The tools for this turn. 3D is only on the table when they asked for it: a normal
        "explain this" gets underlines, circles and cue cards on the real screen, which is what
        they want and much faster (3D takes seconds to build, and its schemas are big)."""
        tools = list(COMPANION_TOOLS)
        if not wants_3d(self._user_text, has_model=self._object is not None):
            # A picture in the chat box, or one Pyxi has just asked about ("which thing in it:
            # the chair or the lamp?" ... "the chair"), keeps the photo tool on the table: the
            # answer to that question has no "3D" in it.
            keep = (
                {"model_from_photo"}
                if getattr(self, "_attached", None) is not None
                or photomodel.state(self).recent() is not None
                else set()
            )
            tools = [t for t in tools if t.name not in THREE_D_TOOLS or t.name in keep]
        if self._builder_on():
            tools = [BUILD_BRIEF if t.name == "build_3d_model" else t for t in tools]
        else:  # a photo is read, measured and built by the 3D builder: without one, no such tool
            tools = [t for t in tools if t.name != "model_from_photo"]
        if self._object is not None and _PART_CLICKED.match(self._user_text or ""):
            # They clicked a part of the model that is showing. Live: "tell me more about the
            # Motherboard" was answered with a note card and a frame drawn on the Facebook
            # page behind it, around nothing, and the model was gone. It is answered in
            # words or in the model, never on the screen behind.
            tools = [t for t in tools if t.name not in _SCREEN_MARKS]
        if set(getattr(self, "_lookups", None) or {}) & {pc_check.SPEC.name, pc_case.SPEC.name} or ((aid := getattr(self, "_aid_turn", "")) and aid == getattr(self, "_turn_id", None)):
            # What the PC check found is on its own card already. Live, 24 December: a second
            # card with the same figures was drawn half over it.
            tools = [t for t in tools if t.name not in ("explain_on_screen", "explain_on_picture", "show_answer")]
        if pc_fix.said_no(self):  # they pressed Don't: all that is left to do is to say so
            tools = [t for t in tools if t.name in ("say", "it_ticket")]
            return tools
        tools += tabwork.tools(self)  # read_tab and use_tab, only while a browser is connected
        # Less everyday tools (money, travel, code...) only when the request is about them
        # (toolgroups.py): every round reads every tool it is sent.
        window = ""
        if (ctx := getattr(self, "_ctx", None)) is not None and getattr(ctx, "window", None) is not None:
            window = f"{ctx.window.title} {ctx.window.process}"
        earlier = " ".join(u for u, _ in (getattr(self, "history", None) or [])[-2:])
        groups = toolgroups.wanted(
            self._user_text or "", window, earlier,
            {*getattr(self, "_more_groups", set()), *(["study"] if getattr(self, "study_quiz", None) else []), *(["support"] if pc_case.open_now(self) else [])},
        )
        return toolgroups.keep(tools, groups)

    def _controls(self):
        """What lets the hands do a thing to a control itself (set a field, choose a row by
        name, walk a menu: screen/control.py). It never looks inside a private app. None when
        pressing controls directly is switched off (hands_direct): then every one of those
        is the click or the typing it stands for."""
        if not getattr(self.settings, "hands_direct", True) or not hasattr(self.screen, "is_excluded"):
            return None
        from pyxi.screen.context import WindowInfo
        from pyxi.screen.control import Controls

        return Controls(private=lambda title, process: bool(self.screen.is_excluded(WindowInfo(title, process))))

    def _learned(self):
        """What the hands found out about apps and sites on earlier tasks (one small file)."""
        if not getattr(self.settings, "hands_learn", True):
            return None
        if getattr(self, "_learned_store", None) is None:
            from pyxi.companion.learned import Learned

            self._learned_store = Learned(self.settings.data_dir / "learned.json")
        return self._learned_store

    def _attached_note(self) -> str:
        """What the model is told about a picture put in the chat box with this message."""
        if getattr(self, "_attached", None) is not None:
            return (
                "They put a picture in the chat box with this message: it is the LAST image "
                "below, after the screenshot. \"This\" and \"it\" mean that picture, not the "
                "screen. Answer about it; for a 3D model of it use model_from_photo with "
                "source attached."
            )
        if problem := getattr(self, "_attached_problem", ""):
            return (
                "They put a picture in the chat box with this message, but it could not be "
                f"used. Tell them, in your own short words: {problem}"
            )
        return ""

    def _builder_llm(self) -> LLMProvider:
        """Streamed, so the model can be on screen assembling itself while the rest arrives (a
        detailed model is a minute of JSON), and its long instructions are prompt-cached."""
        if getattr(self, "_model_llm", None) is None:
            self._model_llm = StreamingChat(
                self.settings.model_3d or self.settings.model,
                reasoning={"effort": self.settings.effort_3d},
                # An app newer than the server it asks still builds, with the model before.
                fallback=self.settings.model_studio or "",
            )
        return self._model_llm

    def _studio_llm(self) -> LLMProvider:
        """The model for the careful work beside building from words: explaining a real library
        model, a model from a photo (``model_studio``)."""
        builder = self._builder_llm()
        model = self.settings.model_studio
        if not isinstance(builder, StreamingChat) or not model or model == builder.model:
            return builder
        if getattr(self, "_careful_llm", None) is None:
            self._careful_llm = StreamingChat(model, reasoning={"effort": self.settings.effort_3d})
        return self._careful_llm

    @property
    def _shelf(self) -> kept_models.Shelf:
        """The 3D models already made (scenes/kept.py)."""
        return kept_models.Shelf(Path(self.settings.data_dir), str(self.settings.model_3d or ""))

    def _real_model(self, args: dict[str, Any]) -> model_library.LibraryModel | None:
        """The library's real model the chat model chose, if it is the thing they asked for."""
        real = model_library.get(str(args.get("library") or ""))
        subject = str(args.get("subject") or "")
        if real is not None and not model_library.fits(real, subject, self._user_text or ""):
            log.info("3D: %s is not %r; building it instead", real.id, subject)
            return None
        return real

    def _kept_model(self, args: dict[str, Any]) -> kept_models.Kept | None:
        """The model made for this same ask before, if there is one: free, and at once."""
        want = kept_models.ask(str(args.get("subject") or ""), self._user_text or "")
        real = self._real_model(args)
        return self._shelf.find(want, self._reply_language(), real.id if real else "")

    async def _show_kept_model(self, kept: kept_models.Kept, args: dict[str, Any]) -> None:
        """A model made before: up straight away, and told once Pyxi's opening line is said."""
        real = model_library.get(kept.library)
        if real is not None and await asyncio.to_thread(
            model_library.ensure, self.settings.library_dir, real, self.settings.library_url
        ) is None:
            # Its file is gone and can't be had again: as if it had never been made.
            if line := await self.model_taste(str(args.get("subject") or "a model")[:80]):
                await self.say_line(line, record=False)
                return
            await self._build_from_brief(args)
            return
        log.info("3D: %r was made before; showing that one", kept.title)
        scene = kept.scene
        await self.show_object(scene.model_copy(update={"auto_play": False}), restart=False, background=True)
        await self._until_said()
        if self._object is not None and self._object.id != scene.id:
            return  # something else took the stage meanwhile
        await self.show_object(scene, restart=True, background=True, keep_place=True)

    async def _until_said(self) -> None:
        """Let Pyxi finish its opening line first: a model's narration must never talk over it
        (they can play from different screens)."""
        if self._speech:
            await asyncio.gather(self._speech, return_exceptions=True)
        wait = self._talking_until - time.monotonic()
        if wait > 0:
            await asyncio.sleep(min(wait, 12.0))

    async def _say_failed_build(self, line: str = "Hmm, that model wouldn't come together. Want me to try again?") -> None:
        """A 3D build that failed, said once the floor is free, and only while the question
        still makes sense. Live, 3 December: background lines were said over the founder's
        next request; "Want me to try again?" a few minutes on is a question about nothing."""
        await self._say_when_free(line, about="Pyxi", ended=time.monotonic(), fresh=RETRY_NEWS_S)

    async def _build_from_brief(self, args: dict[str, Any]) -> None:
        """Build the model with the 3D builder, then show it; the notch says it's being made."""
        subject = str(args.get("subject") or "the model")[:80]
        # Their words now: the turn may be another one by the time the model is finished.
        made = kept_models.ask(str(args.get("subject") or ""), self._user_text or "")
        language = self._reply_language()
        if self.turns.spent_today() >= self.settings.budget.daily_cost_usd:
            await self.say_line(
                "I'd love to build that, but today's budget is used up. You can raise it in Settings.",
                record=False,
            )
            return
        brief = f"{subject}. {args.get('show', '')}".strip()
        if args.get("beats"):
            brief += "\nBeats: " + "; ".join(str(b) for b in args["beats"][:6])
        if asked_apart(self._user_text or "") and not asked_apart(brief):
            # They said "take it apart" and the brief lost it: the builder, and the look
            # before showing, have to know the parts are meant to be apart.
            brief += "\nShow it taken apart: an exploded view."
        ctx = self._ctx
        context = ""
        if ctx is not None:
            context = f"{ctx.window.title}\n" + "\n".join(t.text for t in ctx.text[:40])
        real = self._real_model(args)
        if real is not None and await self._explain_on_library_model(
            real, subject, brief, context, made, language
        ):
            return
        job = await self.jobs.track("Pyxi", f"Building {subject} in 3D", role="model")
        self.jobs.stops_with(job)
        await self.hub.emit(
            "job_event",
            job_id=job.id,
            agent="Pyxi",
            event="status",
            data={"message": f"is building {subject} in 3D"},
        )
        shown_partial = False

        async def assembling(partial: ObjectScene) -> None:
            # The model so far, silent and still: parts appear as they arrive.
            nonlocal shown_partial
            if self._object is not None and self._object.id != partial.id and shown_partial:
                return  # something else took the stage meanwhile
            await self.show_object(
                partial, restart=False, background=True, keep_place=shown_partial
            )
            shown_partial = True

        try:
            result = await build_model(self._builder_llm(), brief, context, on_parts=assembling)
        except Exception:
            log.exception("3D build failed")
            await self.jobs.settle(job, ok=False, summary="The model wouldn't come together.")
            await self._say_failed_build()
            return
        self.turns.add_spend("model_3d", result.cost_usd)
        if result.checks:  # the look before showing (scenes/check.py): what it found and did
            log.warning("3D model %r looked over: %s", subject, "; ".join(result.checks)[:400])
        await self.jobs.settle(
            job, ok=result.model is not None, summary=subject, cost=result.cost_usd
        )
        if result.model is None:
            await self._say_failed_build()
            return
        await asyncio.to_thread(self._shelf.keep, made, result.model, language)
        await self._until_said()
        await self.show_object(result.model, restart=True, background=True)
        self.tastes.done(tastes.MODELS)  # it is up: that was the build the taste was asked for

    async def model_taste(self, title: str) -> str:
        """Before a 3D model is built for them (from words, from parts, from a photo): ""
        to go ahead, or the sentence to say because their plan's one build is used. The
        ready-made gallery scenes and edits to a model already up never come here."""
        title = " ".join(title.split()) or "a model"
        use = await self.tastes.spend(
            tastes.MODELS, shown={"id": "", "name": title}, did=f"Built {title} in 3D"
        )
        return "" if use else use.line

    def _tasted_tools(self) -> set[str]:
        """The tools the plan may refuse, for an account with tastes (nobody else: for them
        Pyxi talks while a model is built, as always)."""
        out: set[str] = set()
        if self.tastes.counted(tastes.MODELS):
            out |= {"build_3d_model", "model_from_photo"}
        if self.tastes.counted(tastes.ROUTINES):
            out.add("schedule_routine")
        if self.tastes.counted(tastes.INTEGRATIONS):
            out |= set(tastes.INTEGRATION_DID)
        return out

    def _in_their_browser(self) -> bool:
        """Is Pyxi in their own browser (the extension), so a tab of it can be worked?"""
        link = getattr(self, "browser", None)
        return bool(link is not None and link.connected)

    async def _integration_gate(self, connector: Any, tool_name: str) -> str:
        """Before Discord or LinkedIn is used (connectors.gate): "" or the sentence to say."""
        use = await self.tastes.spend(
            tastes.INTEGRATIONS,
            item=tastes.item_id("integration", connector.id),
            shown={"id": connector.id, "name": connector.name},
            did=f"Connected {connector.name}"
            if tool_name == "connect"
            else tastes.INTEGRATION_DID.get(tool_name, f"Used {connector.name}"),
        )
        return "" if use else use.line

    async def _explain_on_library_model(
        self,
        real: model_library.LibraryModel,
        subject: str,
        brief: str,
        context: str,
        made: kept_models.Ask,
        language: str,
    ) -> bool:
        """A real model from the library: on screen as soon as its file is here, then the
        explanation (labels, motions, beats) written on top of it. False if the file can't be
        had, so the caller builds one instead."""
        fetch = asyncio.to_thread(
            model_library.ensure, self.settings.library_dir, real, self.settings.library_url
        )
        at_rest = real.scene()
        explain = asyncio.ensure_future(
            explain_library_model(self._studio_llm(), at_rest, real.summary(), brief, context)
        )
        if await fetch is None:
            explain.cancel()
            return False
        job = await self.jobs.track("Pyxi", f"Explaining {subject} in 3D", role="model")
        self.jobs.stops_with(job)
        # The real thing, straight away, still and silent while its explanation is written
        # (paused: with nothing to tell it would count as finished and tidy itself away).
        await self.show_object(
            at_rest.model_copy(update={"auto_play": False}), restart=False, background=True
        )
        self.tastes.done(tastes.MODELS)  # a model is up for them: that was the build
        try:
            result = await explain
        except Exception:
            log.exception("library explanation failed")
            await self.jobs.settle(job, ok=False, summary="The explanation wouldn't come together.")
            return True
        self.turns.add_spend("model_3d", result.cost_usd)
        await self.jobs.settle(
            job, ok=result.model is not None, summary=subject, cost=result.cost_usd
        )
        if result.model is None:
            return True  # the model stays on screen; Pyxi's own reply is the explanation
        model_library.snap_markers(result.model, self.settings.library_dir)
        await asyncio.to_thread(self._shelf.keep, made, result.model, language, real.id)
        if self._object is not None and self._object.id != at_rest.id:
            return True  # something else took the stage meanwhile
        await self._until_said()
        await self.show_object(result.model, restart=True, background=True, keep_place=True)
        return True

    def _errand_llm(self) -> LLMProvider:
        """Errands can use a stronger model than conversation (PYXI_JOB_MODEL), if set."""
        if self.settings.job_model and self.settings.job_model != self.settings.brain_model:
            if self._job_llm is None:
                from pyxi.llm import make_llm

                self._job_llm = make_llm(self.settings, model=self.settings.job_model)
            return self._job_llm
        return self.llm

    async def _run_errand(
        self, task: str, user_text: str, reads: safety.Reads | None = None
    ) -> None:
        """Do it quietly, then tell the user once, in the notch."""
        job = await self.jobs.track("Pyxi", task)
        self.jobs.stops_with(job)
        # A newer request for the same thing takes this one's place (live: "it's Shad, not
        # Shah" started a second draft while the first one's card was still up; "press Don't
        # on both of those cards", and two emails went out, one of them with the wrong name).
        errands = getattr(self, "_errands", None)
        if errands is None:
            errands = self._errands = {}
        for old_id, (old_task, old_run, waiting) in list(errands.items()):
            if same_errand(old_task, task) and not old_run.done():
                old_job = self.jobs.jobs.get(old_id)
                if old_job is not None:
                    old_job.status = "stopped"  # a stopped job is not announced
                    old_job.summary = "Replaced by your newer request."
                if waiting["card"] is not None:
                    waiting["card"].cancel()  # its card comes down on every screen
                old_run.cancel()
                errands.pop(old_id, None)
        waiting: dict[str, Any] = {"card": None}
        errands[job.id] = (task, asyncio.current_task(), waiting)
        ran = {"tools": 0}  # how many of the errand's tools have been called (for Try again)

        def counted(t: Any) -> Any:
            async def handler(args: dict[str, Any], _run: Any = t.handler) -> Any:
                ran["tools"] += 1
                return await _run(args)

            return dataclasses.replace(t, handler=handler)

        async def progress(line: str) -> None:
            await self.hub.emit(
                "job_event", job_id=job.id, agent="Pyxi", event="status", data={"message": line}
            )

        async def approve(out: Outgoing) -> bool:
            waiting["card"] = asyncio.ensure_future(
                self.hub.request(
                    "confirm",
                    timeout=900,
                    job_id=job.id,
                    agent="Pyxi",
                    action=out.action,
                    reason=out.preview,
                )
            )
            try:
                return bool(await waiting["card"])
            finally:
                waiting["card"] = None

        try:
            result = await run_errand(
                task=task,
                user_text=user_text,
                now=(await self._now()) + answers.where_line(),
                llm=self._errand_llm(),
                tools=[counted(t) for t in self.connectors.tools()],
                approve=approve,
                progress=progress,
                reads=reads,
                gate=lambda out: self._within_limits(out.channel, out.action),
                on_sent=self._count_sent,
            )
        except asyncio.CancelledError:
            # Replaced by a newer request for the same thing: it ends without a word.
            self._errands.pop(job.id, None)
            await self.jobs._update(job)
            return
        except Exception as exc:
            log.exception("errand failed")
            self._errands.pop(job.id, None)
            why = friendly_error(exc)  # never the raw error: this is read on a card
            mend = plainwords.action_for(why)
            again = ""
            if mend == plainwords.RETRY:
                # Try again only if the errand failed before any of its tools ran (so no
                # mail was sent, nothing made or changed), and it was their own request.
                if ran["tools"] == 0 and user_text.strip():
                    again = self.offer_retry(
                        job.id,
                        task,
                        lambda: self._run_errand(task, user_text, **({"reads": reads} if reads else {})),
                    )
                else:
                    mend = ""
            await self.jobs.settle(job, ok=False, summary=why)
            await self._notify(
                job.id,
                ok=False,
                title=plainwords.title_for(why) or "Couldn't finish that",
                body=why,
                actions=[mend] if mend else None,
                retry=again,
            )
            self._spawn(self._say_when_free("I couldn't finish that. The notification says why."))
            return
        self._errands.pop(job.id, None)
        self.turns.add_spend("errand", result.cost_usd)
        await self.jobs.settle(
            job,
            ok=result.ok,
            summary=result.summary,
            data={"links": result.links},
            cost=result.cost_usd,
        )
        self.history = [
            *self.history[-11:],
            (
                f"(errand finished: {task[:200]})",
                f"(notified the user: {result.title}. {result.summary} {result.link or ''})",
            ),
        ]
        link = result.link
        if link:  # opened in the account Pyxi made it in, not the browser's first one
            g = self.connectors.google
            link = in_account(link, g._saved_email() if g.connected() else None)
        await self._notify(
            job.id, ok=result.ok, title=result.title, body=result.summary, link=link
        )
        if link and result.ok and any(s.startswith("docs_create(") and ") -> " in s for s in result.steps):
            # A Doc the errand made goes on their screen, the way a file Ledger makes does.
            # Live, 5 December: the card said it was made, and they had to ask "open the link".
            await self._quick_action("open_url", link)
        self._announce(job, ok=result.ok, title=result.title, body=result.summary, own_card=True)

    # ------------------------------------------------------------------ money in their mail
    async def _scan(self, what: str, query: str, n: int) -> tuple[Any, list[dict[str, Any]]]:
        job = await self.jobs.track("Penny", what)
        self.jobs.stops_with(job)
        await self.hub.emit(
            "job_event", job_id=job.id, agent="Penny", event="status", data={"message": what}
        )
        return job, await self.connectors.google.gmail_fetch(query, n)

    async def _watch_subscriptions(self) -> None:
        """Find every recurring charge in their receipts; one card with the monthly total."""
        from pyxi.mailwatch import (
            find_subscriptions,
            merged,
            subscriptions_report,
            subscriptions_scans,
        )

        job = None
        try:
            (query, n), *more = subscriptions_scans()
            job, first = await self._scan("Looking for subscriptions in your receipts", query, n)
            scans = [first]
            for query, n in more:  # one after another: Gmail's per-second limit
                try:
                    scans.append(await self.connectors.google.gmail_fetch(query, n))
                except Exception:
                    log.warning("a subscription scan could not be read", exc_info=True)
            mails = merged(scans)
            subs = find_subscriptions(
                mails, datetime.now().astimezone(), ignore=self.mailwatch.ignored()
            )
        except Exception as exc:
            log.exception("subscription scan failed")
            if job is not None:
                await self.jobs.settle(job, ok=False, summary=friendly_error(exc))
            await self._notify(
                job.id if job else "subs",
                ok=False,
                title="Couldn't read your receipts",
                body=friendly_error(exc),
            )
            return
        self.mailwatch.set_subscriptions(subs)
        title, body, lines = subscriptions_report(subs)
        await self.jobs.settle(job, ok=True, summary=f"{title}.\n" + "\n".join(lines))
        self.history = [
            *self.history[-11:],
            (
                "(subscription check)",
                f"(notified the user: {title}. {body} " + "; ".join(lines) + ")",
            ),
        ]
        await self._notify(job.id, ok=True, title=title, body=body, changes=lines)
        # Said in one line and shown whole on a card, like any other teammate's result. Live:
        # the list came as a ten second notice with room for three of its four lines, on one
        # screen of three, and "What did Pyxi do? I didn't see anything."
        self._announce(job, ok=True, title=title, body=body, own_card=False)

    async def _cancel_subscription(self, service: str) -> None:
        """Open the cancel page, after an approval card. Pyxi never presses Cancel itself."""
        from pyxi.mailwatch import match_subscription

        sub = match_subscription(self.mailwatch.subscriptions(), service)
        job = await self.jobs.track("Penny", f"Cancel page for {service}")
        self.jobs.stops_with(job)
        if sub is None:
            msg = (
                f"I didn't find {service} in your receipts. "
                "Ask me to look for your subscriptions first."
            )
            await self.jobs.settle(job, ok=False, summary=msg)
            await self._notify(job.id, ok=False, title=f"No {service} subscription found", body=msg)
            return
        # The card names the site: a link from an email could point anywhere (a phishing page).
        from urllib.parse import urlparse

        host = (urlparse(sub.cancel_url).hostname or "") if sub.cancel_url else ""
        where = (
            f"the cancel link in your receipt, on {host}"
            if sub.cancel_from == "email"
            else f"{sub.service}'s account page, on {host}"
            if sub.cancel_url
            else f"{sub.service}'s website (Scout finds the cancel page in the background)"
        )
        ok = await self.hub.request(
            "confirm",
            timeout=900,
            job_id=job.id,
            agent="Pyxi",
            action=f"Open the cancel page for {sub.service}",
            reason=(
                f"{sub.service}: {sub.price()}, last charged {sub.last_charged}.\n"
                f'From: "{sub.email_subject}"\nOpens: {where}.\n'
                + (f"Link: {sub.cancel_url}\n" if sub.cancel_url else "")
                + "\n"
                "Pyxi only opens the page. You press Cancel yourself; nothing is cancelled for you."
            ),
        )
        if not ok:
            await self.jobs.settle(job, ok=False, summary="You said no, so nothing was opened.")
            return
        if sub.cancel_url:
            await self._quick_action("open_url", sub.cancel_url)
            await self.jobs.settle(job, ok=True, summary=f"Opened {sub.service}'s cancel page.")
            await self._notify(
                job.id,
                ok=True,
                title=f"{sub.service}'s cancel page is open",
                body="Press Cancel there to stop it. I didn't change anything.",
                link=sub.cancel_url,
            )
            return
        await self.jobs.settle(job, ok=True, summary="Scout is finding the cancel page.")
        await self.jobs.start(
            "scout",
            f"Find where to cancel the user's {sub.service} subscription ({sub.price()}). Open "
            f"{sub.service}'s own website, go to the account, billing or subscription page, and "
            "stop on the page with the cancel button. Do NOT press cancel, change any setting, "
            "sign up or pay. Report the page's URL and what the user should press.",
        )

    async def _watch_returns(self, quiet: bool = False) -> None:
        """Orders and their return deadlines, with reminders a few days before each closes. The
        daily check (quiet) only speaks up when there's a new order with a deadline."""
        from pyxi.mailwatch import find_orders, orders_query, reminder_day, returns_report

        if not self.connectors.google.has_mail():
            return
        now = datetime.now().astimezone()
        job = None
        try:
            job, mails = await self._scan(
                "Checking your orders for return windows", orders_query(), 60
            )
            orders = find_orders(mails, now)
        except Exception as exc:
            log.exception("returns scan failed")
            if job is not None:
                await self.jobs.settle(job, ok=False, summary=friendly_error(exc))
            if not quiet:
                await self._notify(
                    job.id if job else "returns",
                    ok=False,
                    title="Couldn't read your orders",
                    body=friendly_error(exc),
                )
            return
        for o in orders:
            when = reminder_day(o, now)
            key = f"return:{o.key}"
            if when and o.return_by and key not in self.mailwatch.reminded():
                end = datetime.fromisoformat(o.return_by)
                what = f"{o.store}, {o.item}" if o.item else f"your {o.store} order"
                self.routines.add(
                    f"Return reminder: {what}",
                    on=when.date().isoformat(),
                    time=when.strftime("%H:%M"),
                    kind="remind",
                    message=(
                        f"Last days to return {what}: the window closes "
                        f"{end:%A} {end.day} {end:%B}."
                    ),
                    key=key,
                )
                self.mailwatch.mark_reminded(key)
        if not self.routines.has_key("returns-watch"):
            self.routines.add(
                "Check new orders for return windows",
                time="09:00",
                kind="returns",
                key="returns-watch",
            )
        await self.hub.emit("routines", routines=self.routines.public())
        dated = {o.key for o in orders if o.return_by}
        new = dated - self.mailwatch.seen_orders()
        self.mailwatch.mark_orders(dated)
        title, body, lines = returns_report(orders, now)
        await self.jobs.settle(job, ok=True, summary=f"{title}. " + "; ".join(lines))
        if quiet and not new:
            return
        self.history = [
            *self.history[-11:],
            ("(returns check)", f"(notified the user: {title}. {body} " + "; ".join(lines) + ")"),
        ]
        await self._notify(job.id, ok=True, title=title, body=body, changes=lines)

    async def _will_open(self, files: list[str] | None) -> None:
        """Before a card with files on it: they go on the list of files the app opens. A draft
        that became a Word file beside what it was made from was never on it, and "Open file"
        said it couldn't find a file that was there (live, 25 December)."""
        if not files:
            return
        from pyxi import made

        try:
            await asyncio.to_thread(made.record, self.settings.data_dir, files)
        except OSError:
            log.warning("couldn't note the files on a card", exc_info=True)

    async def _notify(
        self,
        job_id: str,
        *,
        ok: bool,
        title: str,
        body: str,
        link: str | None = None,
        files: list[str] | None = None,
        changes: list[str] | None = None,
        notes: list[str] | None = None,
        actions: list[str] | None = None,
        say: bool = False,
        retry: str = "",
        figure: str = "",
    ) -> None:
        """``figure``: a worked answer's headline number, on its own ("2,130").
        A notice on the notch. ``say``: also said aloud, in one short line, once the floor
        is free. For the result of something they asked for and then allowed on a card (the
        files renamed, the fix applied, the follow-up sent): live, such a result was a ten
        second notice and nothing else, and "I didn't see anything". ``retry``: what Try
        again on this card runs again, in words for the card (from :meth:`offer_retry`)."""
        await self._will_open(files)
        if say and title:
            line = title if title[-1:] in ".!?" else f"{title}."
            self._spawn(self._say_when_free(hide_secrets(line)))
        from pyxi.agents.jobs import said_once

        if not ok:
            # Whoever reports a failure, a provider's own words never go on the card
            # ("Google said 400: ..." did, live): the plain line for it does.
            body = plainwords.for_person(body)
        # The detail and the list never only repeat the line above them (said_once).
        body, changes = said_once(title, body, changes or [])
        # A failure that a button mends carries that button, whoever reports it.
        mend = [] if ok else [a for a in [plainwords.action_for(body)] if a]
        if plainwords.RETRY in mend and not retry:
            # Try again is only for a failure where nothing was done, and only the caller
            # knows that: without its word (``retry``) the card has no such button.
            mend = []
        if not ok:
            await self.account.noticed(body)  # the trial, the plan, the allowance: Settings too
        await self.hub.emit(
            "job_ready",
            job_id=job_id,
            agent="Pyxi",
            ok=ok,
            title=title,
            body=body,
            link=link,
            files=files or [],
            changes=changes or [],
            notes=notes or [],
            actions=actions or mend or (["link"] if link else []),
            retry=retry or None,
            **({"figure": figure} if figure else {}),
        )

    # ------------------------------------------------------------------ "Try again"
    def offer_retry(self, card_id: str, what: str, run: Callable[[], Awaitable[Any]]) -> str:
        """Remember what Try again on this card runs, and return the words the card shows for
        it, so it is plain what will be run again. Only ever called for a failure where
        nothing was done: no message sent, nothing posted, paid, booked or changed. A card
        offered this way runs once; pressing it again does nothing."""
        retries = self.__dict__.setdefault("_retries", {})
        retries.pop(card_id, None)
        retries[card_id] = run
        while len(retries) > 8:  # old cards have long since left the screen
            retries.pop(next(iter(retries)))
        return clip(" ".join(hide_secrets(what).split()), 120)

    async def retry(self, card_id: str) -> bool:
        """Try again was pressed on a card: run what it stands for, once."""
        run = self.__dict__.get("_retries", {}).pop(card_id, None)
        if run is None:
            return False
        if self.turns.spent_today() >= self.settings.budget.daily_cost_usd:
            await self.say_line("Today's budget is used up, so I can't try that again today.")
            return False
        await run()
        return True

    @staticmethod
    def job_untouched(job: Job) -> bool:
        """Did this failed job stop before it could have done anything? True only where that
        is certain: Scout's browser before its first step (and not a booking, a form or a
        check-in), or Quill and Sketch asked for a draft or a scene from nothing but words.
        Every other teammate may have sent, saved or changed something on the way, so its
        card never offers Try again."""
        if job.status != "failed" or job.then is not None:
            return False
        if job.role == "browser":
            return job.kind == "task" and not job.params and job.steps == 0
        if job.role in ("writer", "explainer"):
            return not job.files and not job.params
        return False

    def job_retry(self, job: Job) -> str:
        """The words for Try again on a failed job's card, or "" when it may not be offered."""
        if plainwords.action_for(job.summary) != plainwords.RETRY or not self.job_untouched(job):
            return ""

        async def again() -> None:
            await self.jobs.start(
                job.agent_id, job.task, context=job.context, start_url=job.start_url
            )

        return self.offer_retry(job.id, f"{job.agent_name}: {job.task}", again)

    async def tell_held(self, now: datetime | None = None) -> bool:
        """Quiet hours are over: say, once, what came in meanwhile (the cards have it all)."""
        tri = getattr(self, "triage", None)
        if tri is None or self._lock.locked() or self.state != "idle":
            return False
        line = tri.due(now)
        if not line:
            return False
        self._spawn(self._say_when_free(hide_secrets(line)))
        return True

    async def run_due_routines(self, now: datetime | None = None) -> int:
        """Run routines that are due, one at a time, when Pyxi isn't in the middle of something."""
        ran, skipped = 0, False
        for r in self.routines.due(now):
            if r.kind != "turn":  # a reminder or a quiet check: no model, no need to wait
                self.routines.mark_ran(r, now)
                if r.kind == "alarm":
                    await self.ring(r.message or "", alarm=True)
                elif r.kind == "remind":
                    job = await self.jobs.track("Pyxi", r.message or r.task, role="reminder")
                    await self.jobs.settle(job, ok=True, summary=r.message or r.task)
                    await self._notify(job.id, ok=True, title="Reminder", body=r.message or r.task)
                elif r.kind == "returns":
                    self._spawn(self._watch_returns(quiet=True))
                elif r.kind == "job":  # a flight check-in: Scout starts now (paperwork.py)
                    await paperwork.start_routine_job(self, r)
                ran += 1
                continue
            if self._lock.locked() or self.state != "idle":
                break
            # A routine of theirs: a run comes off the plan's taste first (pyxi/tastes.py).
            # The run's id is the routine and the time it was due, so asking twice about
            # the same run (Pyxi closed before it was written down) never counts it twice.
            use = await self._routine_use(r, tastes.run_id(r.id, r.next_run))
            if use is None:
                self.routines.skip(r, now)
                skipped = True
                continue
            self.routines.mark_ran(r, now)
            await self.turn(f"(Routine: {r.task})", shown=f"Routine: {r.task[:80]}", synthetic=True)
            await self._routine_ran(r, use)
            ran += 1
        if ran or skipped:
            await self.hub.emit("routines", routines=self.routines.public())
        return ran

    @staticmethod
    def _routine_shown(r: Routine) -> dict[str, str]:
        return {"id": r.id, "name": r.task[:120]}

    async def routine_claim(self, routine_id: str, task: str) -> str:
        """Before a routine of theirs is made: "" to go ahead, or the sentence to say (their
        plan has one routine to try, and this would be another). Spends no run. Alarms,
        reminders and Pyxi's own quiet checks are not routines of theirs and never come here."""
        use = await self.tastes.spend(
            tastes.ROUTINES,
            use_id=f"claim:{routine_id}",
            item=tastes.item_id("routine", routine_id),
            shown={"id": routine_id, "name": task.strip()[:120]},
            claim_only=True,
        )
        return "" if use else use.line

    async def _routine_use(self, r: Routine, use_id: str, *, asked_for: bool = False) -> Any:
        """Before a routine of theirs runs: how asking went (go ahead), or None when their
        plan does not allow the run. They are told once, in the server's sentence; after
        that the routine waits quietly until something about the account changes (a move to
        Pro or Max lets it run again by itself). ``asked_for``: they pressed Run now, so
        they are always answered."""
        stands = dumps(self.tastes.entry(tastes.ROUTINES))
        if not asked_for and stands != "null" and self._routines_refused.get(r.id) == stands:
            return None
        use = await self.tastes.spend(
            tastes.ROUTINES,
            use_id=use_id,
            item=tastes.item_id("routine", r.id),
            shown=self._routine_shown(r),
            tell=False,  # said once it has run, with what the run did (_routine_ran)
        )
        if use:
            self._routines_refused.pop(r.id, None)
            return use
        first = r.id not in self._routines_refused
        self._routines_refused[r.id] = dumps(self.tastes.entry(tastes.ROUTINES))
        if (first or asked_for) and use.code in tastes.REFUSALS:
            await self.hub.emit("notice", message=use.line)
        return None

    async def _routine_ran(self, r: Routine, use: Any) -> None:
        """A run that came off the taste has finished: the windows hear what it did."""
        if not use.spent:
            return
        said = " ".join(" ".join(self._said).split())
        first = split_sentences(said)[0] if said else ""
        still = r in self.routines.items and r.enabled
        await self.tastes.tell_spent(
            tastes.ROUTINES,
            shown=self._routine_shown(r),
            did=first[:160],
            next_run=r.next_run if still else None,
        )

    async def run_routine_now(self, r: Routine) -> None:
        """Run now, pressed on a routine in the panel: a run like any other."""
        use = await self._routine_use(r, tastes.run_id(r.id, time.time()), asked_for=True)
        if use is None:
            return
        await self.turn(f"(Routine: {r.task})", shown=f"Routine: {r.task[:80]}", synthetic=True)
        await self._routine_ran(r, use)

    async def _guide_target(
        self, ctx: ScreenContext | None, args: dict[str, Any], label: str
    ) -> tuple[int, int, int, int] | None:
        """Where a guide step points. Words found on screen and element ids are exact; a box is
        the model's guess, so it's zoomed into and checked first (an arrow pointing at the wrong
        button is worse than none)."""
        if ctx is None:
            return None
        # The box is still only a guess, but it says which of two places with the same words
        # was meant: "Settings" is on the pinned app and in the search box's hint. And the
        # mark is the control, whole, not the words on or beside it (notes.step_rect).
        exact = step_rect(ctx, args, near=near_point(ctx, args))
        if exact:
            return exact
        guess = resolve_rect(ctx, None, args.get("box"))
        if guess is None or self.settings.local_mode:
            return guess
        if args.get("action") == "drag" and args.get("to_box"):
            # From one cell to another: a label like "Select A1 to C13" isn't written anywhere,
            # so checking it on screen fails, and the second guess was the fill handle.
            return guess
        x, y, w, h = guess
        if w * h >= 240 * 120:
            return guess
        cw, ch = max(w * 3, 360), max(h * 3, 240)
        region = (x + w // 2 - cw // 2, y + h // 2 - ch // 2, cw, ch)
        crop = ctx.crop(region)
        if crop is None:
            return guess
        origin = (max(ctx.origin[0], region[0]), max(ctx.origin[1], region[1]))
        point, usage = await confirm_target(self.llm, crop, origin, label)
        if usage is not None:
            self._usage = self._usage + usage
        if point is None:
            return None
        return (point[0] - w // 2, point[1] - h // 2, w, h)

    async def guide_clicked(self, how: str = "clicked", heard: str = "") -> None:
        """They did the step (clicked the mark, pressed Done, or said so: ``heard``), or did
        something else that changed the screen: look again and give the next step, until the
        goal is reached."""
        guide = self._guide
        if guide is None or getattr(self, "_guide_advanced", None) is guide:
            return
        watcher = getattr(self, "_step_watcher", None)
        if how == "elsewhere" and guide.action == "type" and watcher and not watcher.done():
            # A click beside the field and the first letters going in: they are typing. Live
            # that was "you clicked something else", three times in one field, and "there's
            # a stray V in the code box" halfway through the code. The step's own watcher
            # looks once the keys have gone quiet.
            return
        for _ in range(150):  # they were quicker than Pyxi's turn: wait for it, don't drop it
            if not self._lock.locked():
                break
            await asyncio.sleep(0.2)
        if self._guide is not guide:
            return
        self._guide_busy = getattr(self, "_guide_busy", 0) + 1  # a next step is being worked out
        try:
            await self._next_step(guide, how, heard)
        finally:
            self._guide_busy -= 1

    async def _next_step(self, guide: Guide, how: str, heard: str = "") -> None:
        """Look at what the step did and have the model give the next one (guide_clicked)."""
        log.info("guide: %s on step %d (%s)", how, guide.step, guide.label)
        stray = how in ("elsewhere", "within")  # a click that was not on a click step's mark
        if not stray:
            self._guide_advanced = guide  # a click and the page change it causes: one next step
        await self._settled(getattr(self, "_guide_view", None))  # let the app react before looking
        if stray:
            # They clicked somewhere other than the mark. Only worth a new look if it changed
            # something (they found another way, or wandered off): a stray click changes nothing.
            before, view = getattr(self, "_guide_glance", None), getattr(self, "_guide_view", None)
            after = await self._view_of(view)
            if (
                before is None
                or after is None
                or _same_view(before, after)
                or self._guide is not guide
            ):
                return
            if getattr(self, "_guide_advanced", None) is guide:
                return
            self._guide_advanced = guide
        astray = how in ("elsewhere", "within", "moved", "seen")
        # Another site in the same browser window (another tab, or where they went next):
        # the window never changed, so this is asked of its address bar.
        other_site = astray and await self._site_left(guide)
        if other_site or (astray and self._guide_left(guide)):
            # They closed it, tucked it away or went to something else. Live, after Settings
            # was closed, Pyxi told them twice to start over from the Start button. Now it
            # says so once and waits for their words: no look, no model, no next step.
            await self._end_guide(
                guide,
                f"Looks like you've left {guide.site if other_site else where_they_were(guide.title)}, "
                "so I'll stop here. Say carry on when you want the next step.",
            )
            return
        if how in ("moved", "seen"):
            # Turns Pyxi starts by itself, with no step done in between: two at most. A third
            # is Pyxi talking to someone who has gone their own way. "The screen changed, so
            # I think they did it" is Pyxi's own guess and counts like the others: left out,
            # a row's hover tint started thirteen turns in forty seconds. Only a click on
            # the mark or Done (or their own words) starts the count again.
            self._guide_autos = getattr(self, "_guide_autos", 0) + 1
        elif stray:
            # A click of their own that changed the screen is not Pyxi's guess, and is often
            # the step itself, done a little off the mark: five of those in a row before
            # Pyxi takes it that they have gone their own way (it was two, with the guesses,
            # and someone who clicked beside three marks was told "I've lost track").
            self._guide_strays = getattr(self, "_guide_strays", 0) + 1
        else:
            self._guide_autos = self._guide_strays = 0
        if getattr(self, "_guide_autos", 0) > 2 or getattr(self, "_guide_strays", 0) > 5:
            await self._end_guide(
                guide,
                "I've lost track of where you are, so I'll stop pointing. Say next when "
                "you want the next step.",
            )
            return
        self._guide_how = how  # what set this turn off: a step repeated after nothing was done is refused
        said = {
            "clicked": f"I did step {guide.step} ({guide.action} '{guide.label}').",
            "done": f"I did step {guide.step} ({guide.action} '{guide.label}') and pressed Done.",
            "said": f"About step {guide.step} ({guide.action} '{guide.label}') I said: \"{heard[:80]}\". "
            "Take it that I did it, unless the screen shows I haven't.",
            "elsewhere": f"Instead of '{guide.label}' I clicked something else, and the screen changed.",
            "within": f"On step {guide.step} ({guide.action} '{guide.label}') I clicked something "
            "inside the marked area, and the screen changed: I may have done the step and gone on.",
            "moved": f"The page changed after step {guide.step}.",
            "seen": f"The screen changed after step {guide.step} ({guide.action} '{guide.label}'), "
            "so I think I did it.",
        }[how]
        last = (
            f" That was the last step you planned ({guide.step} of {guide.total}): unless the screen "
            "clearly shows it didn't work, the goal is reached."
            if not stray and guide.total and guide.step >= guide.total
            else ""
        )
        # One rule with the guide tool's own words: carry on inside the app, never guess or
        # start over outside it. (It used to say "carry on from where I am", whatever was on
        # screen, and the tool said to stop.)
        showing = await self._showing_now(guide)
        if self._guide is not guide:
            return
        await self.turn(
            f"({said}{last}{showing} Look at the screen now and guide me to the next step toward: "
            f"{guide.goal}. If I went a different way in the same app, carry on from where I am. "
            "If what you need isn't on screen any more (I closed it or switched away), don't "
            "guess and don't start over: say one short line and don't call guide. Never give "
            "the step you just gave again (a scroll that hasn't brought the thing into view "
            "yet may be asked for once more). If the goal is reached, tell me and call guide "
            "with done=true. Say only the next step, in one short sentence: no praise, and no "
            "account of what I just did or what is open now.)",
            shown=heard or ("Next step" if how != "clicked" else f"Clicked {guide.label}"),
            synthetic=True,
        )

    async def _step_said(self, heard: str) -> None:
        """They said the step is done ("done", "okay", "what's next")."""
        guide = self._guide
        if guide is not None and getattr(self, "_guide_advanced", None) is guide:
            # The next step was already on its way, from their click. Pressing talk can cut
            # that turn short, and a turn cut short marks nothing and ends the walk-through:
            # live that was silence. So wait for it, and if no new step came of it, this
            # one is still the step they are talking about.
            for _ in range(150):
                if not self._lock.locked() and not getattr(self, "_guide_busy", 0):
                    break
                await asyncio.sleep(0.2)
            if self._guide is not None and self._guide is not guide:
                return  # it came, and is marked: nothing more to do
            self._guide, self._guide_advanced = guide, None
        await self.guide_clicked("said", heard=heard)

    async def _settled(self, view: tuple[int, int, int, int] | None) -> None:
        """Wait until what a step did has finished arriving, then return: a menu opens in a
        blink, a web page takes a second or two, and a look taken 0.8 s after every click
        read half-loaded pages (and the step given from one pointed at what then moved).
        Half a second at least, then until two looks 0.3 s apart are the same, a little over
        two seconds at most (a video or a spinner never holds still)."""
        await asyncio.sleep(0.5)
        if view is None or self.overlay_in_capture or getattr(self.screen, "glance", None) is None:
            # No cheap look to compare (or each one would blank Pyxi's drawings): as before.
            await asyncio.sleep(0.3)
            return
        last = await self._view_of(view)
        for _ in range(6):
            await asyncio.sleep(0.3)
            now = await self._view_of(view)
            if last is None or now is None or _same_view(last, now):
                return
            last = now

    async def _view_of(self, rect: tuple[int, int, int, int] | None) -> Image.Image | None:
        """What one part of the screen looks like now, to compare with how it looked: pixels
        only. Without Pyxi's own drawings in it, like every look Pyxi takes.

        These are the raw pixels: a key or token on screen is in them (a look for the model
        has it blacked out; that takes OCR). So a view is only ever compared with another
        view taken the same way, held in memory until the next one, and never sent to a
        model, written to disk or logged. Compared with a blacked-out look, every page with
        a key on it "had changed", and a stray click there started a turn."""
        if rect is None:
            return None
        glance = getattr(self.screen, "glance", None)
        if glance is None:  # a screen that only looks whole
            now = await self.screen.capture(pixels=True)
            if now.screenshot is None:
                return None
            return now.crop(rect) or now.screenshot
        if not self.overlay_in_capture:
            return await asyncio.to_thread(glance, rect)
        await self.hub.emit("capture_hide")
        await asyncio.sleep(0.09)
        try:
            return await asyncio.to_thread(glance, rect)
        finally:
            await self.hub.emit("capture_show")

    def _guide_left(self, guide: Guide) -> bool:
        """Has the user left the window this step was drawn on? (notes.guide_left)"""
        if not guide.hwnd or not getattr(self.screen, "reads_windows", False):
            return False
        if not windows.available():
            return False
        title_of = getattr(self.screen, "window_title", None)
        exists = title_of is None or title_of(guide.hwnd) is not None
        front = windows.foreground()
        name = (title_of(front) if title_of and front else "") or ""
        if name.startswith("Pyxi"):
            return False  # Pyxi's own window has the keyboard (they are typing to it)
        if not name.strip() or name == "Program Manager":
            front = 0  # the desktop or the taskbar: nothing is in front
        return guide_left(
            guide.hwnd,
            front,
            getattr(self, "_guide_known", set()),
            exists=exists,
            minimized=exists and windows.is_minimized(guide.hwnd),
            same_app=bool(front) and windows.same_app(front, guide.hwnd),
        )

    def _reads_sites(self, ctx: ScreenContext | None) -> bool:
        """Is this look at a browser whose address bar can be read (a real screen)?"""
        from pyxi.companion import browsersetup

        return (
            ctx is not None
            and bool(ctx.window.hwnd)
            and browsersetup.browser_of(ctx.window.process) is not None
            and getattr(self.screen, "reads_windows", False)
            and windows.available()
        )

    async def _note_site(self, guide: Guide) -> None:
        """Which site a step in a browser was drawn on, from its address bar (_site_left)."""
        from pyxi.companion import browsersetup

        guide.site = await asyncio.to_thread(browsersetup.site_of, guide.hwnd)

    async def _site_left(self, guide: Guide) -> bool:
        """Is the browser window this step was drawn on showing another site now? The
        window is the same one and still in front, so _guide_left sees nothing: a step for
        one site would stay marked over another tab, or the next site they went to. Only
        when the address bar was read then and can be read now; else nobody can tell."""
        from pyxi.companion import browsersetup
        from pyxi.companion.notes import same_site

        if not guide.site or not guide.hwnd:
            return False
        now = await asyncio.to_thread(browsersetup.site_of, guide.hwnd)
        return bool(now) and not same_site(now, guide.site)

    def _told_once(self, what: str) -> bool:
        """Is this the first time, this turn, that a step is sent back for ``what``? A check
        that is only the code's guess (a name that doesn't match, words that look like the
        goal) sends a step back once. Given again, the model has been told and stands by
        it, and the step is marked."""
        told = getattr(self, "_guide_told", None)
        if told is None or told[0] != self._turn_id:
            told = self._guide_told = (self._turn_id, set())
        if what in told[1]:
            return False
        told[1].add(what)
        return True

    async def _guide_no(
        self, ctx: ScreenContext | None, args: dict[str, Any], label: str, action: str
    ) -> str | None:
        """Why a guide step is not marked, as a note the model can act on: None when it may be.

        From one live walk-through and the offer before it (1 December). A walk-through
        began by itself, in the middle of other work. Step 1 was marked on the neighbour of
        the control it meant. Then came "scroll down", "scroll down again" and "scroll up"
        in a list that never had the thing in it, the last one while the words they wanted
        were on screen. And a mark was tied to letters the screen's text had been misread
        as."""
        from pyxi.companion import notes

        if (
            getattr(self, "_synthetic", False)
            and self._guide is None
            and not getattr(self, "_browser_setup", False)
        ):
            # A routine, an offer, anything Pyxi starts: it may carry a walk-through on,
            # never begin one. (Setting up the browser is begun by their own press.)
            return (
                "guide: a walk-through starts when they ask for one, never by itself. Nothing "
                "was marked. Say one short line at most."
            )
        if (no := self._open_not_shown("guide")) is not None:
            return no
        if (
            self._guide is None
            and not self.guide_mode.on
            and booking.asks_to_book(self._user_text or "")
            and self._told_once("book it")
        ):
            # Live, 22 December: "two tickets for Starfall tonight" with the cinema's page open
            # was answered "I'll pick two good seats", and then every click was left to them.
            return (
                "guide: they asked for this to be booked, not to be shown how. Nothing was marked. "
                "Do it: call `book` with the open page's address as `url` and a sensible time and "
                "seats (or `errand` when it is a calendar meeting). It asks them before booking."
            )
        if (bad := notes.garbled_in(args)) is not None:
            return bad
        if action != "scroll":
            named = str(args.get("element_id") or "")
            wrong = notes.misnamed(ctx, args, label) if args.get("label") else None
            if wrong and self._told_once("name " + named):
                return wrong
            twice = notes.two_places(ctx, args)
            if twice and self._told_once("places " + str(args.get("quote"))):
                return twice
            return None
        if ctx is None:
            return None
        goal = str(args.get("goal") or "")
        fresh = getattr(self, "_guide_fresh", False)
        going = self._guide if not fresh or same_goal(self._guide, goal) else None
        trail = getattr(self, "_guide_trail", []) if going else []
        # What they are after is on screen: that is the step, not a scroll.
        view = ctx.view_rect()
        words = scroll_words(ctx, args, label) if notes.aimed_scroll(ctx, args, label) else ""
        cut = str(args.get("element_id") or "").isdigit() and int(args["element_id"]) in ctx.cut_off()
        seen = ""
        if words and not cut and view is not None:
            whole = [r for r in ctx.find_places(words) if view[1] <= r[1] and r[1] + r[3] <= view[1] + view[3] - 4]
            seen = words if whole else ""
        seen = seen or notes.goal_line(goal, ctx.text, view, skip=trail)
        if seen and self._told_once("seen " + seen.lower()):
            return (
                f"guide: '{seen}' is on screen now, so there is nothing to scroll for. Nothing "
                f"was marked. Point at it: call guide with action click and quote '{seen}', and "
                "say that step, not a scroll. (If it plainly isn't the thing, give the scroll again.)"
            )
        how = "" if fresh else getattr(self, "_guide_how", "")
        shown_again = (
            going is not None
            and going.label.lower() == label.lower()
            and going.action == action
            and (fresh or how == "said")
        )
        found = bool(going and going.words and ctx.find_places(going.words))
        why = notes.scroll_stop(
            going, str(args.get("direction") or ""), shown_again=shown_again, found=found
        )
        return notes.scroll_note(why, going, goal) if why and going is not None else None

    def _open_not_shown(self, tool: str) -> str | None:
        """They asked for something to be opened ("can you open Google Chrome"), not to be shown
        where it is: a mark on its icon is not the job. Live, 3 December: the model pointed at
        Chrome's icon and said "Double-click it to open"."""
        if getattr(self, "_synthetic", False) or self._guide is not None:
            return None
        what, _ = where_kept(open_request(self._user_text or ""))
        if not what:
            return None
        return (
            f"{tool}: nothing was marked. They asked you to open {what}, not to be shown where it "
            f"is: call quick_action open_app with '{what}' now (open_url for a website), and "
            "never tell them to click or double-click it themselves."
        )

    async def _showing_now(self, guide: Guide) -> str:
        """A sentence for the next step's turn when what the walk-through is after is on
        screen now (the words a scroll was for, or a line made of the goal's own words),
        read off the pixels: else "". Live, "scroll up" was said with "Settings & privacy"
        in plain view."""
        from pyxi.companion.notes import goal_line
        from pyxi.screen.ocr import find_places

        view = getattr(self, "_guide_view", None)
        lines = await self._lines_in(view) if view is not None else None
        if not lines:
            return ""
        seen = ""
        if guide.action == "scroll" and guide.aimed and guide.words:
            whole = [r for r in find_places(lines, guide.words) if r[1] + r[3] <= view[1] + view[3] - 4]
            seen = guide.words if whole else ""
        seen = seen or goal_line(guide.goal, lines, view, skip=getattr(self, "_guide_trail", []))
        if not seen:
            return ""
        return (
            f" '{seen}' is on screen now: if that is where this is heading, the next step "
            "points at it (a click step with those words as the quote), not a scroll."
        )

    async def _end_guide(self, guide: Guide | None = None, line: str = "") -> None:
        """Stop the walk-through and take its mark off the screen. With a line, say why, and
        leave a note in the conversation so "carry on" knows what was being done."""
        self._guide, self._guide_trail, self._guide_autos, self._guide_strays = None, [], 0, 0
        watcher = getattr(self, "_step_watcher", None)
        if watcher and not watcher.done() and watcher is not asyncio.current_task():
            watcher.cancel()
        await self.hub.emit("guide", active=False, finished=False, at=None)
        if not line:
            return
        if guide is not None:
            self.history = [
                *self.history[-11:],
                (
                    f"(The walk-through toward '{guide.goal}' stopped at step {guide.step}, "
                    f"{guide.action} '{guide.label}', because I had left it.)",
                    line,
                ),
            ]
        await self.say_line(line, record=False)

    STALE_LOOK_S = 2.0  # older than this, a look is checked again before anything is drawn on it
    REREAD_KEEPS_S = 1.0  # ...and how long that second reading of the words is good for

    async def _text_now(self, ctx: ScreenContext) -> list[Any] | None:
        """The words on the screen ``ctx`` was a look at, read again now (pixels and OCR, no
        tree: a fraction of a second). None when it can't be read."""
        # One read serves every mark of a reply: three marks were three reads of the whole
        # screen, one after the other (155 ms each at 1080p, 630 ms at 4K), each blanking
        # Pyxi's drawings when screen shares can see them.
        kept = getattr(self, "_reread", None)
        if kept is not None and kept[0] is ctx and time.monotonic() - kept[1] < self.REREAD_KEEPS_S:
            return kept[2]
        reread = getattr(self.screen, "text_now", None)
        if reread is None:  # a screen that only looks whole
            fresh = await self.screen.capture(pixels=True)
            lines = None if fresh.excluded or fresh.screenshot is None else list(fresh.text)
        elif not self.overlay_in_capture:
            lines = await asyncio.to_thread(reread, ctx)
        else:
            await self.hub.emit("capture_hide")  # Pyxi's own caption has the same words in it
            await asyncio.sleep(0.09)
            try:
                lines = await asyncio.to_thread(reread, ctx)
            finally:
                await self.hub.emit("capture_show")
        self._reread = (ctx, time.monotonic(), lines)
        return lines

    async def _lines_in(self, view: tuple[int, int, int, int]) -> list[Any] | None:
        """The words in that part of the screen now: pixels and OCR, nothing kept. None when
        they can't be read (no OCR, sharing paused, a screen that only looks whole)."""
        read = getattr(self.screen, "words_in", None)
        if read is None:
            return None
        if not self.overlay_in_capture:
            return await asyncio.to_thread(read, view)
        await self.hub.emit("capture_hide")  # Pyxi's own caption may have the words in it
        await asyncio.sleep(0.09)
        try:
            return await asyncio.to_thread(read, view)
        finally:
            await self.hub.emit("capture_show")

    async def _words_showing(self, view: tuple[int, int, int, int], words: str) -> bool | None:
        """Are these words in that part of the screen now? Pixels and OCR, nothing kept.
        None when it can't be told (no OCR, sharing paused, a screen that only looks whole)."""
        from pyxi.screen.ocr import find_text

        if len(re.sub(r"\W", "", words)) < 3:
            return None
        lines = await self._lines_in(view)
        if not lines:
            return None  # not read (or not a word on it, which is the reader failing too)
        hit = find_text(lines, words)
        # In view means all of it: a row half under the bottom edge still needs the scroll.
        return hit is not None and hit[1] + hit[3] <= view[1] + view[3] - 4

    async def _as_it_is_now(
        self, ctx: ScreenContext, args: dict[str, Any], rect: tuple[int, int, int, int]
    ) -> tuple[bool, tuple[int, int, int, int] | None]:
        """Is what a drawing is about still on screen, and where? (still there, its box now.)
        Checked by its words (the quote, or the control's name) when the look is no longer
        fresh. What has no words to find, or was never read as words, is taken as it was."""
        from pyxi.screen.ocr import find_text

        if not ctx.text or time.time() - ctx.captured_at <= self.STALE_LOOK_S:
            return True, rect
        words = str(args.get("quote") or "").strip()
        if not words and str(args.get("element_id") or "").isdigit():
            e = ctx.element(int(args["element_id"]))
            words = e.name if e else ""
        if len(re.sub(r"\W", "", words)) < 3:
            return True, rect
        mid = (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
        was = ctx.find_text(words, near=mid)
        if was is None or not (
            abs(was[0] + was[2] / 2 - mid[0]) <= rect[2] / 2 + 40
            and abs(was[1] + was[3] / 2 - mid[1]) <= rect[3] / 2 + 40
        ):
            return True, rect  # its words were not read at that spot: nothing to check with
        lines = await self._text_now(ctx)
        if not lines:
            return True, rect  # couldn't look again
        now = find_text(lines, words, near=mid)
        if now is None:
            return False, None
        dx, dy = now[0] - was[0], now[1] - was[1]
        if abs(dx) <= 6 and abs(dy) <= 6:
            return True, rect
        return True, (rect[0] + dx, rect[1] + dy, rect[2], rect[3])  # it moved: so does the mark

    def _watch_step(self, guide: Guide) -> None:
        """A step that isn't a click (scroll, type, press a key, drag) has no click to wait
        for. Live, "scroll down to Recovery" stayed framed at the bottom edge after they had
        scrolled, with Recovery in plain view. So once they have touched the mouse or keys and
        gone quiet again, Pyxi looks at that part of the screen: if it changed, the step is
        taken as done and the next one comes."""
        old = getattr(self, "_step_watcher", None)
        if old and not old.done():
            old.cancel()
        view = getattr(self, "_guide_view", None)
        idle = getattr(self.screen, "input_idle_s", None)
        # A click step waits for its click, and the click is heard by a hook that hears
        # nothing while a window run as administrator is in front (Task Manager, the
        # Registry Editor, an installer), nor a step done from the keyboard. Those sat on
        # the step for good. So a click step is watched too, as a last resort: only once
        # they have been quiet for longer than a heard click takes to be acted on, and only
        # for a page that is plainly another page (a hover or a tooltip never is).
        last_resort = guide.action.endswith("click") or guide.action == "look"
        if view is None or (last_resort and idle is None):
            return
        if not last_resort and guide.action not in ("scroll", "type", "press", "drag"):
            return
        quiet = 2.5 if last_resort else 2.0 if guide.action == "type" else 0.9  # typing has pauses in it
        drawn = time.monotonic()
        # How it looked as the mark went up. It used to be how it looked once Pyxi had
        # finished saying the step, and live they had scrolled (and clicked what they were
        # scrolling to) before the sentence ended: the "before" was already the "after",
        # nothing ever changed again, and the walk-through sat there.
        first = getattr(self, "_guide_glance", None)

        def waiting() -> bool:
            return self._guide is guide and getattr(self, "_guide_advanced", None) is not guide

        def changed(was: Image.Image, now: Image.Image) -> bool:
            # For a scroll, only a scroll counts: a hovered row's tint, a tooltip or a video
            # frame is a change too, and each one used to start a turn.
            if last_resort:
                return view_replaced(was, now)
            return view_scrolled(was, now) if guide.action == "scroll" else not _same_view(was, now)

        async def watch() -> None:
            await asyncio.sleep(1.2)  # the mark draws itself and the app settles
            while self._lock.locked() and waiting():
                await asyncio.sleep(0.3)  # Pyxi is still saying the step
            before = first
            if before is None and waiting():
                before = await self._view_of(view)
            if before is None:
                return
            age = idle() if idle else None
            # At it already, while Pyxi was still talking: that counts as touched.
            touched = first is not None and age is not None and age < time.monotonic() - drawn
            looked = time.monotonic()
            held, held_at = 0, 0.0  # a scroll that hasn't brought its words into view yet
            for _ in range(900):  # up to ~9 minutes
                await asyncio.sleep(0.6)
                if not waiting():
                    return
                if self._lock.locked():
                    continue  # a turn is under way: its answer decides what comes next
                age = idle() if idle else None
                if held_at and time.monotonic() - held_at > 2.5 and (age is None or age >= quiet):
                    # They scrolled, what they were scrolling to isn't in view, and they have
                    # stopped: waiting for Pyxi, then. It looks and says what is next.
                    self._spawn(self.guide_clicked("seen"))
                    return
                if age is not None:
                    if age < quiet:
                        touched = True  # still at it
                        continue
                    if not touched:
                        continue  # nothing done since the last look
                    # A look blanks Pyxi's drawings for an instant when screen shares can see
                    # them: not after every pause of the mouse, then.
                    if self.overlay_in_capture and time.monotonic() - looked < 2.5:
                        continue
                    touched = False
                looked = time.monotonic()
                now = await self._view_of(view)
                if now is None or not changed(before, now):
                    continue
                if age is None:  # no clock to go by: wait until it holds still
                    await asyncio.sleep(quiet)
                    again = await self._view_of(view)
                    if again is None or not _same_view(now, again):
                        continue
                if not waiting():
                    return
                unsure = guide.action == "scroll" and guide.words and held < 2
                if unsure and await self._words_showing(view, guide.words) is False:
                    # A notch of the wheel, and the thing is still out of view: no turn
                    # (and no "a bit more") while they are still on their way to it.
                    held, held_at, before = held + 1, time.monotonic(), now
                    continue
                self._spawn(self.guide_clicked("seen"))
                return

        self._step_watcher = asyncio.ensure_future(watch())

    # ------------------------------------------------------------------ memories (Settings)
    def _memory_stores(self) -> list[tuple[str, Any]]:
        """Pyxi's own memories, and what teammates remembered in their runs (Otto's store)."""
        stores = [("pyxi", self.memory)]
        otto_db = self.settings.data_dir / "otto" / "otto.db"
        if otto_db.exists():
            stores.append(("teammates", MemoryStore(otto_db)))
        return stores

    def memories_public(self) -> list[dict[str, Any]]:
        return [
            {
                "store": name,
                "scope": m.scope,
                "key": m.key,
                "content": m.content,
                "at": m.created_at,
            }
            for name, store in self._memory_stores()
            for m in store.all(None, 500)
        ]

    async def _get_to_know(self) -> None:
        if line := await knowthem.get_to_know(self):
            self._speak(line)

    def forget_memory(self, store: str, scope: str, key: str) -> int:
        target = dict(self._memory_stores()).get(store)
        return target.forget(scope, key) if target is not None else 0

    async def wipe_everything(self) -> str:
        """Settings' "Wipe everything", after a confirm card: every memory (Pyxi's and the
        teammates'), the Memory Palace, and the conversations with their screenshots."""
        mems = self.memories_public()
        ok = await self.hub.request(
            "confirm",
            timeout=300,
            job_id="",
            agent="Pyxi",
            action="Wipe everything Pyxi remembers?",
            reason=(
                f"This forgets {len(mems)} memor{'y' if len(mems) == 1 else 'ies'}, your Memory "
                "Palace history, your conversations with Pyxi (with their screenshots), the "
                "copies of Google Sheets Pyxi read, the 3D models it kept, and the details you saved for forms and "
                "bookings (name, email, date of birth and the rest). It can't be undone. Your "
                "settings, connected accounts, files and the activity log stay."
            ),
        )
        if not ok:
            return "Okay, nothing was wiped."
        for _, store in self._memory_stores():
            for scope in {m.scope for m in store.all(None, 100000)}:
                store.forget(scope)
        # The saved details too (what the first-run tour asked for, and Settings' own form).
        booking.save(self.settings.data_dir, {})
        self.spatial.forget_all()
        self.activity.forget_all()
        if (learned := self._learned()) is not None:
            learned.forget()  # what the hands learned about apps and sites
        addresscheck.Book(self.settings.data_dir).clear()  # addresses confirmed on the check card
        self.turns.prune(0)
        self.history = []
        # The copy of each Google Sheet read to answer about it (companion/sheetsource.py):
        # Google user data, which the privacy policy says this deletes.
        import shutil

        shutil.rmtree(Path(self.settings.data_dir) / "sheet-reads", ignore_errors=True)
        shutil.rmtree(Path(self.settings.data_dir) / "drawings", ignore_errors=True)  # how pictures were drawn
        self._drawing = None
        self._shelf.forget_all()  # the 3D models kept to show again
        self.audit.add(
            "wrote", "Wiped every memory, the Memory Palace and the conversations", agent="You"
        )
        return "Done: Pyxi has forgotten everything it remembered."

    async def stop_everything(self) -> str:
        """The "Stop everything" hotkey and tray item: every teammate job, the hands, Scout's
        browser, open cards (answered "no") and anything queued to go out, all at once."""
        in_tab = await tabwork.stop(self)  # before its job is cancelled: the tab is told too
        try:  # nothing is heard from this moment: captions, a meeting being noted
            heard = await self.listening.stop_all()
        except Exception:
            log.exception("stopping the listening failed")
            heard = []
        jobs = await self.jobs.stop_all()
        hands_on = self._operator is not None
        if hands_on:
            self._operator.cancelled = True
        self.hub.cancel_all()  # every open card answers "no"
        queued = 0
        for task in list(self._bg):  # errands, sends waiting for a card, a drive starting
            if task is not asyncio.current_task() and not task.done():
                task.cancel()
                queued += 1
        self._prefetch = None
        # Live, 3 December: results waiting for the floor were said after a stop. Their tasks
        # were cancelled above; what they waited on goes too (the notices and cards stay).
        for waiting in getattr(self, "_results_waiting", []):
            waiting["told"] = True
        self._results_waiting = []
        self.interrupt()
        # Stopped, not talked over: the request that was running is not picked up again.
        self._stopped_turn, self._dropped = (self._turn_id if self._lock.locked() else ""), None
        # A walk-through is something running, and stop ends it: its mark and its pill come
        # off the screen. The turn that works out its next step is one of the tasks
        # cancelled above, and a cancelled turn never gets to the line that ends a
        # walk-through with no next step, so the step would have stayed up with nothing
        # behind it. And "Nothing was running" was the answer with a step marked on screen.
        guiding = self._guide is not None
        if guiding:
            await self._end_guide()
        await self.set_state("idle")
        parts = [f"{jobs} teammate job{'s' if jobs != 1 else ''}"] if jobs else []
        if guiding:
            parts.append("the walk-through")
        if hands_on:
            parts.append("the mouse and keyboard")
        if in_tab:
            parts.append("the work in your browser tab")
        parts += heard
        if not parts and not queued and time.monotonic() - self._cut_at < 15:
            # Live, 25 December: a whole article being read aloud, "Stop", and "Nothing was running."
            parts.append("what I was saying")
        if queued:
            parts.append(f"{queued} waiting action{'s' if queued != 1 else ''}")
        message = "Stopped everything" + (
            f": {', '.join(parts)}." if parts else ". Nothing was running."
        )
        self.audit.add("clicked", message, agent="You (Stop everything)")
        await self.hub.emit("notice", message=message)
        return message

    def interrupt(self, *, hold: bool = False) -> None:
        """``hold``: talk was pressed. Pyxi's voice stops, and her hands wait for the words
        (see _release_hands); without it (the stop button) the hands stop for good."""
        self._speech_gen += 1
        now = time.monotonic()
        if self._talking_until > now:  # quiet from here: nothing waits for the words not said
            self._talking_until, self._cut_at = now, now
        if self._operator is not None:
            if hold:
                self._operator.held = True
            else:
                self._operator.cancelled = True
        if not hold:
            artist.stop(self)
        self._spawn(self.hub.emit("stop_audio"))

    def _steer_hands(self, words: str) -> str:
        """Said or typed while the mouse and keyboard are at work: the words go into that
        work (Operator.steer), unless they stop it. Returns the note for this turn's model,
        so that it does not start other work for words the hands are taking."""
        op = self._operator
        words = words.strip()
        if op is None or getattr(op, "cancelled", False) or not words or _HANDS_OFF.match(words):
            return ""
        steer = getattr(op, "steer", None)
        if steer is None:
            return ""
        steer(words)
        task = str(getattr(op, "_task", "") or "")[:160]
        return (
            f"Your hands are at work on the mouse and keyboard ({task!r}) and were given these "
            "words too. If they are about that work (a correction, \"not that one\", \"go "
            "back\", \"a bit more\"), the hands take them: say a few words at most (\"Okay.\"), "
            "and do not start other work or use_computer for them. If they are about "
            "something else, answer that as usual."
        )

    def _release_hands(self, words: str = "") -> None:
        """Their words are in (or they let go without any): hands that were waiting stop for
        "stop", "no", "wait" and the like, and carry on for anything else."""
        if _HANDS_OFF.match(words.strip()):
            artist.stop(self)
        op = self._operator
        if op is None or not getattr(op, "held", False):
            return
        if _HANDS_OFF.match(words.strip()):
            op.cancelled = True
        op.held = False

    async def in_own_tab(self, job_id: str) -> None:
        """"Do it in my browser" on the card of a job a site turned Scout away from: the same
        task, in a tab of their own browser. They are asked about the site first, as for any
        work in a tab."""
        job = self.jobs.jobs.get(job_id)
        if job is None or job.role != "browser":
            return
        args: dict[str, Any] = {"task": job.task[:1500]}
        if job.start_url:
            args["url"] = job.start_url
        note = await tabwork.handle(self, "use_tab", args)
        if note:  # it could not start: said, not swallowed
            await self.hub.emit("notice", message=note.split(": ", 1)[-1][:300])

    def _stop_tab_work(self, words: str) -> None:
        """"Stop", "no, not that", "wait": the same words that end the mouse's work end what
        Pyxi is doing in their browser tab. Live: a tab job they had told to stop ran on for
        most of a minute and then read its failure out over a later request."""
        op = getattr(self, "_tab_operator", None)
        if op is not None and not getattr(op, "cancelled", False) and _HANDS_OFF.match(words.strip()):
            op.cancelled = True
            op.by_user = True

    def _done_so_far(self) -> list[str]:
        """What this turn's tool calls started or did, a few words each (not speech, not lookups)."""
        lookups = INFO_TOOLS | {t.spec.name for t in self.connectors.tools() if t.info}
        done = []
        for c in self._calls:
            if c["tool"] == "say" or c["tool"] in lookups or c.get("outcome"):
                continue  # words, a lookup, or a tool that said no or broke: nothing was done
            args = ", ".join(f"{k}: {str(v)[:80]}" for k, v in (c.get("arguments") or {}).items())
            done.append(f"{c['tool']} ({args})" if args else str(c["tool"]))
        return done[:6]

    def _not_done(self) -> list[str]:
        """What this turn's tools refused or failed at, in their own words (lookups aside: a
        search that found nothing left nothing undone)."""
        lookups = INFO_TOOLS | {t.spec.name for t in self.connectors.tools() if t.info}
        return [
            str(c.get("note") or c["tool"])
            for c in self._calls
            if c.get("outcome") not in (None, "", "looked") and c["tool"] not in lookups
        ][:4]

    def _left_undone(self) -> bool:
        """The rounds are used up and the job isn't done: a tool said no and never got its
        second go, or Pyxi said it would do it and only looked things up."""
        if self._synthetic:
            return False
        lookups = INFO_TOOLS | {t.spec.name for t in self.connectors.tools() if t.info}
        work = [c for c in self._calls if c["tool"] != "say" and c["tool"] not in lookups]
        did = [c for c in work if not c.get("outcome")]
        if any(c.get("outcome") == "refused" and not any(d["tool"] == c["tool"] for d in did) for c in work):
            return True
        return undone_promise(self._said, [c for c in self._calls if not c.get("outcome")], self._user_text or "") is not None

    def _promise_nudge(self, round_no: int) -> str | None:
        """The turn is about to end. If Pyxi said it would do something that no tool call this
        turn carried out ("Heading to Display to lower the brightness.", and only Settings
        opened), the note that sends the model back to do it or say plainly that it can't.
        Once a turn at most, and never past the round limit, so it cannot loop."""
        if self._promise_nudged or round_no >= self.settings.budget.max_tool_rounds:
            return None
        if not self._synthetic and (gap := unmet_part(self._user_text or "", self._calls, self._said)):
            # A part they asked for that only opening something did not do (Live, 3 December:
            # "open Facebook on Chrome" opened Chrome only, and was reported as done).
            self._promise_nudged = True
            return gap
        if not self._synthetic and not self.guide_mode.on and (gap := unpressed(self._user_text or "", self._calls, self._said)):
            self._promise_nudged = True
            return gap
        if who := filework.nobody_started(self):
            self._promise_nudged = True
            return (
                f"You told them {who} is on it, but no job was started: {who} has nothing. Start it now (delegate, "
                "or the tool for that kind of work, with the files and what they asked for), or tell them plainly "
                "that it isn't done. Don't repeat what you have already said."
            )
        found = undone_promise(self._said, self._calls, self._user_text or "")
        if found is None:
            return None
        self._promise_nudged = True
        line, opened = found
        if any(c.get("tool") == "arrange_windows" for c in self._calls):
            return only_arranged(line, said=True)
        return (
            f'You told them: "{line}" Nothing in this turn has done that yet'
            + (" (opening it is not doing it)" if opened else "")
            + ". Do it now with the right tool (use_computer for clicks and settings inside an "
            "app), or tell them plainly, in one short line, that you can't and why. Don't repeat "
            "what you have already said."
            # "Writing one now." and then the haiku itself: the words were the job.
            + ("" if opened else " If what you said was itself the whole job, add nothing.")
        )

    def _empty_nudge(self, round_no: int) -> str | None:
        """The turn is about to end on "Looking for the minutes in your Docs folder.": the look
        found nothing, and they were never told (live, 25 December). Once a turn."""
        if self._empty_look is None or len(self._said) > self._empty_look or self._quiet() or self._synthetic:
            return None
        if round_no >= self.settings.budget.max_tool_rounds:
            return None
        self._empty_look = None
        return (
            "You looked, it found nothing, and you haven't told them: all they heard is that you are looking. "
            "Say in one or two short sentences what you looked for and where, that it isn't there, and ask the "
            "one thing that would help (its name, or where it is). Never make up what it says."
        )

    def _told_nudge(self, round_no: int) -> str | None:
        """The turn is about to end. They asked to be told something as well as to have things
        done ("download it, tell me what it's about, and email me a summary"), Pyxi read what
        it needed, and everything said aloud was about the work (it is starting, where the
        files went). Live, the summary went into the email and was never said. Once a turn."""
        if (
            self._told_nudged
            or not getattr(self, "_wants_told", False)
            or round_no >= self.settings.budget.max_tool_rounds
        ):
            return None
        lookups = INFO_TOOLS | {t.spec.name for t in self.connectors.tools() if t.info}
        read = any(c["tool"] in lookups and not c.get("outcome") for c in self._calls)
        if not read or not self._done_so_far():
            return None  # nothing was read to tell them about, or nothing was done besides
        if not only_about_the_work(getattr(self, "_told", [])):
            return None
        self._told_nudged = True
        return (
            "They also asked you to TELL them something, and so far you have only said what "
            f'you did. Their words: "{(self._user_text or "")[:300]}". Say it to them now, '
            "aloud, in one or two sentences, from what you read this turn: the thing itself "
            "(what it is about, what it says), not where it was saved or sent. It goes in your "
            "spoken line even when the same thing is also in an email or a document. Call no "
            "other tool, and don't repeat what you have already said."
        )

    def _cant_nudge(self, text: str, round_no: int, acted: bool) -> str | None:
        """A reply that turns a job down because Pyxi "can't open" or "can't launch" an app, with
        nothing done. It can (quick_action open_app), and a spreadsheet, document or deck is
        built by Ledger as a file, whatever app they named. Live: a 15-sheet workbook "in
        Microsoft Excel" was refused with "I can't launch Excel or capture a screenshot of the
        finished file myself". Once a turn: do the job, and say at the end the one part that
        really can't be done."""
        if self._cant_nudged or acted or round_no >= self.settings.budget.max_tool_rounds:
            return None
        if not false_cant(text):
            return None
        self._cant_nudged = True
        return (
            "Your reply was not said: it turned the job down for a reason that isn't true. You "
            "CAN open any app on this PC (quick_action open_app), and a spreadsheet, document "
            "or deck is built by edit_document as a real file (or a new Google file), whatever "
            "app they named and whether or not that app is open: the file opens in it "
            "afterwards. Start the job now, with their whole brief in the task. If one part of "
            "it really can't be done (a screenshot of the finished file, say), do everything "
            "else and name that one part plainly, in a few words, at the end of your line."
        )

    def _to_model(self, text: str) -> bool:
        """Would these words go to the model, with nothing done before it answers? Then the
        turn may start on the PC's words while the cloud's are still coming. Anything that
        acts at once (the instant routes, alarms, stop, the fast path) or answers something
        waiting (a card, a guide, the address check) waits for the final words instead.
        (Mirrors the routes in ``turn``: a route missed here only means acting on the PC's
        words, as when the cloud can't be reached.)"""
        if not text.strip() or self._lock.locked() or self._guide is not None:
            return False
        if getattr(self.hub, "_pending", None) or self._ditto_watching() or self._quiet():
            return False
        if addresscheck.waiting(self) or sheetsource.offered(self) is not None:
            return False
        if getattr(self, "_object_shut", False) and _PART_CLICKED.match(text):
            return False
        if asks_quiet(text) or only_polite(text) or instant.noise(text) or instant.is_stop(text):
            return False
        if guidemode.asks(text) is not None or triage.parse(text) is not None or mcpbridge.asks(text) is not None:
            return False
        if (
            workflows.save_ask(text) is not None
            or workflows.list_ask(text)
            or workflows.delete_ask(text) is not None
            or self.workflows.match(text) is not None
        ):
            return False  # the saved request is what runs, so the final words are waited for
        if listening.command(self, text) is not None:
            return False
        if (
            alarms.reminder_request(text) is not None
            or alarms.list_request(text)
            or alarms.cancel_request(text) is not None
            or alarms.alarm_request(text) is not None
            or alarms.timer_request(text) is not None
        ):
            return False
        if instant.match(text) or weather.simple_question(text) or instant.play_request(text):
            return False
        from pyxi.companion import shortcuts

        if numbers.parse(text, self._numbers_on()) is not None:
            return False
        if shortcuts.said(text) is not None or (shortcuts.again(text) is not None and getattr(self, "_last_keys", None)):
            return False
        return fastpath.parse(text) is None

    async def _words_hold(self) -> bool:
        """Started on the PC's words: wait for the final ones. True when they agree (or there
        was nothing to wait for), and the request is shown in the chat then. False when the
        cloud heard something else: the turn stops, having said and done nothing, and
        ``hear`` begins it again on the final words."""
        v = getattr(self, "_turn_verdict", None)
        if v is None:
            return getattr(self, "_words_changed", None) is None
        task, heard = v
        try:
            final = await asyncio.shield(task)
        except Exception:
            final = None
        ok = not (final or "").strip() or same_words(final, heard)
        if ok:
            if (event := getattr(self, "_user_event", None)) is not None:
                self._user_event = None
                await self.hub.emit("user", **event)
        else:
            self._words_changed = final
        return ok

    def _misheard(self, user_text: str) -> str:
        """What to say to a word or two that asks for nothing ('' when the words mean
        something): with work under way they are taken as "are you done?", else Pyxi asks
        to hear it again. Only for words that were heard, never typed ones."""
        heard = str(getattr(self, "_heard_text", "") or "").strip().lower()
        if not heard or not instant.noise(user_text):
            return ""
        working = [j for j in self.jobs.active() if j.role != "model"]
        if working:
            return f"Not yet. {working[-1].agent_name} is still working on it."
        if self._operator is not None:
            return "Not yet. I'm still on it."
        return "Sorry, say that again?"

    def _pick_up(self, user_text: str, behind: str) -> tuple[str, list[str]]:
        """They kept talking, or paused mid-sentence and the request arrived in two parts: the
        turn that had started on the first part was cut off. If it had done nothing yet, its
        words go in front of the new ones, so both are answered as one request (and its own row
        in the turn log is marked as carried: this turn is the one that answers it). If it had already acted,
        the words stay where they are and this turn is told what was done. Returns the words
        to answer and any notes for the model."""
        left, self._dropped = self._dropped, None
        if left is None or instant.is_stop(user_text):  # "stop" is never "do that, and stop"
            return user_text, []
        if (
            not (left["by_words"] or left["turn_id"] == behind)  # cut off by Escape, not words
            or time.monotonic() - left["at"] > _CARRY_S
        ):
            if not left["done"]:  # asked and never answered: the conversation still says so
                self.history = [*self.history[-11:], (left["text"], left.get("said") or "")]
            return user_text, []
        # A tool that said no or broke did nothing: it is passed on as that, never as done.
        failed = (
            [
                "Before they spoke again, this did not go through (it is NOT done): "
                + "; ".join(left["refused"])
            ]
            if left.get("refused")
            else []
        )
        if left["done"]:
            return user_text, [
                f'Your last turn was cut off because they spoke again. They had asked: "{left["text"]}". '
                f"Already started or done before the cut: {'; '.join(left['done'])}. Their new "
                "words may carry on from that request: finish what is left of it too, and never "
                "redo what is already done.",
                *failed,
            ]
        log.info("turn %s was talked over: its words go with the next turn", left["turn_id"])
        self.turns.carried(left["turn_id"])
        if left.get("said"):  # it had begun to answer: the turn that carries on knows what was said
            failed.append(
                f'Before they went on, you had already said aloud: "{left["said"][-400:]}". Carry '
                "on from there: don't say it again, reworded or not."
            )
        # They said the same thing again because nothing had happened yet (live: "Create a
        # sample sales data. Create a sample sales data."): once is the request.
        was, now = (re.sub(r"[^\w ]+", "", t.lower()).split() for t in (left["text"], user_text))
        if was and " ".join(was) in " ".join(now):
            return user_text, failed
        return f"{left['text']} {user_text}", failed

    def _quiet(self) -> bool:
        """Have they asked her not to talk (and not yet said she can again)?"""
        return time.monotonic() < getattr(self, "_quiet_until", 0.0)

    def _hushed(self) -> bool:
        """Is the PC's own sound being listened to (meeting notes, captions)? Then her words
        are shown, not spoken: her voice would be captioned, or written into the notes."""
        ls = getattr(self, "listening", None)
        return ls is not None and ls.hears_speakers()

    async def _narration(self, text: str) -> Any:
        """A narration line's voice (a model's steps, a walk-through). While the PC's sound is
        being listened to it is words only, like everything else she says then."""
        if self._hushed():
            from pyxi.voice.tts import Speech

            return Speech(text=text, wav=None, duration_s=max(1.5, len(text) / 16))
        return await self.tts.synthesize(text)

    def object_closed(self, by_them: bool = True) -> None:
        """The 3D model has left the screen. Closed by them: nothing more is said about it,
        the answer under way about one of its parts stops, and the ones waiting behind it are
        dropped (live: "I crossed the 3D demonstration, even after that you..." kept
        explaining it). Gone by itself when its story ended: Pyxi just knows it is no longer
        showing (live: "the earbud cutaway is still up", a minute after it had gone)."""
        self._object_showing = False
        self._placed.put("model", None, 0)  # its spot is free again for cards and diagrams
        if not by_them:
            return
        self._object_shut = True
        if self._lock.locked() and _PART_CLICKED.match(self._user_text or ""):
            self.interrupt()

    async def _card_in_the_way(self, words: str) -> bool:
        """Something said or typed while the turn before it waits on its own Allow card. Live, 24
        December: "Let Pyxi search your files?" was up, and an Instagram post and a form asked
        for after it sat behind that card for up to three minutes, as did "stop".

        "No" answers the card. "Yes" does not press Allow (only their own click does): it says
        where to press. Anything else is a new request: the card closes unanswered, which never
        does what it asked about, and the new request goes ahead. True when the words were for
        the card and there is no turn to run."""
        if not self._lock.locked():
            return False
        cards = self.hub.cards_of(self._turn_id)
        if not cards:
            return False
        if addresscheck.says_yes(words) or addresscheck.says_no(words):
            self._turn_gen = self._speech_gen  # an answer, not a new request: the turn goes on
            self._prefetch = None
            await self.set_state("thinking")
            if addresscheck.says_no(words):
                for rid in cards:
                    self.hub.resolve(rid, False)
            else:
                await self.hub.emit("notice", message="Press Allow on the card and I'll go ahead.")
            return True
        self._speech_gen += 1  # the turn behind the card ends here ...
        self._stopped_turn = self._turn_id  # ... and is not carried into this one
        for rid in cards:
            self.hub.resolve(rid, None)
        return False

    async def turn(
        self,
        user_text: str,
        *,
        shown: str | None = None,
        synthetic: bool = False,
        picture: Any = None,
        picture_problem: str = "",
    ) -> None:
        """``synthetic``: a routine or a guide step, not words the user actually said (so an
        address in it never counts as the user naming that person). ``picture``: a picture they
        put in the chat box with these words (a scenes.photo.Picture); ``picture_problem``: why
        the one they put there could not be used, in words."""
        let_go, self._let_go_at = getattr(self, "_let_go_at", None), None  # said: when they let go
        heard_gen, self._heard_gen = getattr(self, "_heard_gen", None), None  # said, and more is coming (_more_words)
        verdict, self._words_verdict = getattr(self, "_words_verdict", None), None  # see hear
        if getattr(self, "_object_shut", False) and _PART_CLICKED.match(user_text or ""):
            return  # a click on a model they have since closed
        if not synthetic and self._guide is not None and step_said_done(user_text):
            # Mid walk-through, "done", "okay" and "what's next" are the step done, like a
            # press on its Done button: Pyxi looks and gives the next one.
            await self._step_said(user_text.strip())
            return
        if not synthetic and await addresscheck.heard(self, user_text or ""):
            return  # "yes", or a correction, for the address card that is waiting
        if not synthetic and not self._lock.locked() and await sheetsource.agreed(self, user_text or ""):
            return  # "yes" to "want me to download it and answer from the download?"
        if not synthetic and await self._card_in_the_way(user_text or ""):
            return  # "yes" or "no" to the Allow card that is up
        self.warm_voice()  # the voice loads while the model thinks, if it was let go
        behind = self._turn_id if self._lock.locked() else ""  # sent while that turn still ran
        async with self._lock:
            self._ctx, self._images, self._usage, self._said, self._calls = (
                None,
                [],
                Usage(),
                [],
                [],
            )
            self._scene_retry = False
            self._turn_card = None
            self._visual_turn = False
            self._say_in_board = False  # the reply became a drawing's narration
            self._noted: set[int] = set()  # cue-card points the spoken lines have named
            self._narrated_card = ""
            self._visual_retry = False
            self._user_text = user_text
            self._synthetic = synthetic
            self._turn_verdict, self._user_event = verdict, None
            self._whole_page = ""  # all of what is in front, when they ask about all of it
            self._attached, self._attached_problem = picture, picture_problem
            if not synthetic:
                self._guide_fresh = True  # a new request: a guide in it counts from step 1
            self._pending_say = ""  # an answer held back during a lookup round
            self._spoken = {"all": 0, "answer": 0, "one": int(bool(_ONE_LINE.search(user_text)))}  # sentences said this turn (fit_to_say)
            self._day_asked = None  # the later day they want a place for (dayhours.py)
            self._day_hours = {}
            self._day_notes: list[str] = []
            self._day_told = False
            self._price_sent_back = False  # a pick's price was sent to be checked at a shop
            self._price_nudged = False  # ... and it was told once more to go and look
            self._claim_nudged = False  # said it was on it with nothing started: told once
            self._card_sent_back = False  # an explaining call with nothing in it: asked again once
            self._started: dict[str, int] = {}  # teammate tools started this turn, and in which round
            self._started_sent_back: set[str] = set()  # ... a second start was sent back once
            self._more_groups: set[str] = set()  # tool groups brought in this turn (toolgroups.py)
            self._round_kind = "answer"  # what the model is doing this round: see _note_kind
            self._answer_before_round = 0
            from pyxi import onboarding as _tour

            # The tour's first question is answered in two sentences, whatever its words.
            self._long_form = asks_long(user_text) and _tour.FIRST_ANSWER not in user_text
            if _ALOUD.search(user_text or ""):
                self._long_form = "aloud"
            self._more_rounds = 0
            self._promise_nudged = False  # "you said you'd do it, so do it": once a turn at most
            self._cant_nudged = False  # said it can't open an app, which it can: told once
            self._gave_up = False  # a tool said no twice and was not tried a third time: told once
            self._silent_nudged = False  # a long brief's job started without a word: told once
            self._empty_look: int | None = None  # lines said when a look found nothing
            self._told_nudged = False  # asked to be told something, and only did things: told once
            self._wants_told = False  # set below, from the words this turn answers
            self._told: list[str] = []  # what was said this turn outside a lookup's opener
            self._shops_read: list[str] = []  # shop result pages read as text this turn
            self._refused = False  # a tool that can refuse did, this turn
            self._letter_back = False
            self._end_turn = False  # a tool told them itself why it can't: nothing more is said
            self._unsaid_pick = None  # an answer card shown this round, until its pick is said
            self._cut_short = False  # a round was dropped because they spoke again
            self._screens_text: str | None = None  # every screen and what's on it, once a turn
            self._shown_screen: str | None = None  # the screen look_again looked at, if it did
            self._opened_urls: set[str] = set()  # pages opened by this request: each once
            # Mail, pages and documents this turn read: after any, every outward action asks on
            # a fresh card, and its card says what came from them (pyxi/safety.py).
            self._turn_reads: safety.Reads = []
            self._narrated_items: set[int] = set()  # cue-card points already said as they arrived
            self._survey: asyncio.Task | None = None  # finding the parts of a picture
            self._searches = 0
            self._queries: list[str] = []  # this turn's web searches (a reworded one is turned back)
            self._pages: list[pages.Read] = []  # every page really read this turn, with its text
            self._figure_sent_back = False  # a card with an unread live figure went back: once
            self._row_sent_back = False  # a card with another row's figures went back: once
            self._page_price_sent_back = False  # a card whose page says another price: once
            self._looked: dict[tuple[str, str], str] = {}  # lookups this turn, and what they said
            self._lookups: dict[str, int] = {}
            self._repeats = 0
            self._looked_at_opened = False  # what an open_url or open_app brought up was looked at: once
            self._turn_gen = self._speech_gen  # push-to-talk bumps the gen: this turn is then stale
            if heard_gen is not None and self._words_gen > heard_gen:
                self._turn_gen = heard_gen  # they pressed talk again before it began: stale already
            turn_id = "turn_" + secrets.token_hex(4)
            self._turn_id = turn_id
            TURN.set(turn_id)
            started = time.monotonic()
            self._stages = [("start", started)]
            # Their wait is counted from their last word (typed: from the send), and the
            # first thing they see or hear happen is noted (_moved). Pyxi's own follow-ups
            # (a routine, a guide step) had nobody waiting, so they are not timed.
            self._from = None if synthetic else (let_go if let_go and let_go <= started else started)
            self._first_move: tuple[str, float] | None = None
            steered = ""
            if not synthetic:
                self._release_hands(user_text)
                self._stop_tab_work(user_text)
                steered = self._steer_hands(user_text)
            if verdict is not None:  # shown once the final words agree (_words_hold)
                self._user_event = {"text": shown or user_text, "turn_id": turn_id}
            else:
                await self.hub.emit("user", text=shown or user_text, turn_id=turn_id)
            error = None
            cut_off: list[str] = []  # what a turn they talked over had already done, if it had
            if not synthetic:
                from pyxi import wakename

                user_text = wakename.normalize(user_text)  # typed or heard: "Your pixxit..." -> "Pyxi, ..."
                user_text, cut_off = self._pick_up(user_text, behind)
                self._user_text = user_text
                self._wants_told = asks_told(user_text)
                if (flow := self.workflows.match(user_text)) is not None:
                    user_text = flow[0].with_words(flow[1])
                    self._user_text = user_text
                    self._wants_told = asks_told(user_text)
                    self.workflows.ran(flow[0])
                    log.info("workflow %r: %r", flow[0].name, user_text)
            # "Again" means the shortcut of the request just before, and only that one: any
            # other request in between (or a routine) and it means something else.
            last_keys, self._last_keys = getattr(self, "_last_keys", None), None
            if synthetic:
                self._last_keys, last_keys = last_keys, None
            last_said = without_did_note(self.history[-1][1]) if self.history else ""
            try:
                # A quiz on screen hears its own answers first: "B", "the second one", "next".
                quizzed = None if synthetic else await quizcard.heard(self, user_text)
                hit = None if synthetic or quizzed else instant.match(user_text)
                if hit and hit.action == "clear" and instant.means_an_app(user_text, last_said):
                    hit = None  # "ok, go ahead and close it", about the app they were talking of
                asked = None if synthetic or quizzed or hit else weather.simple_question(user_text)
                song = None if synthetic or hit or asked else instant.play_request(user_text)
                # (Not while a card is waiting for an answer or Ditto is watching: "okay" and
                # "done" mean something then.)
                busy = bool(getattr(self.hub, "_pending", None)) or self._ditto_watching()
                polite = None if synthetic or hit or asked or song or busy else only_polite(user_text)
                voice_back = not synthetic and self._quiet() and asks_voice(user_text)
                if voice_back:
                    self._quiet_until = 0.0  # from this turn on, whatever else it asks for
                sorting = None if synthetic else triage.parse(user_text)
                if quizzed is not None:
                    self._calls.append({"round": 1, "tool": "quiz", "arguments": quizzed, "instant": True})
                elif sorting is not None:
                    # Quiet hours and "tell me right away when ...": kept, said back, no model.
                    self._calls.append(
                        {"round": 1, "tool": "triage", "arguments": {"kind": sorting.kind, "words": sorting.words}, "instant": True}
                    )
                    self._speak(self.triage.apply(sorting) or "Okay.")
                elif not synthetic and (bridged := mcpbridge.asks(user_text)) is not None:
                    # "Let coding tools use Pyxi": the MCP bridge on or off (pyxi/mcpbridge.py).
                    self._calls.append({"round": 1, "tool": "mcp_bridge", "arguments": {"on": bridged}, "instant": True})
                    if bridged:
                        command = mcpbridge.enable(self.settings.data_dir, self.settings.host, self.settings.port)
                        await self._notify(
                            "mcp_bridge",
                            ok=True,
                            title="Coding tools can use Pyxi",
                            body="Run this once in a terminal to add me to Claude Code. You'll see each thing a "
                            "tool asks me, and anything that sends, pays or deletes still waits for you.",
                            changes=[command],
                        )
                        self._speak("Done. Coding tools can use my eyes and hands now. The command to add me is on the card.")
                    else:
                        was = mcpbridge.disable(self.settings.data_dir)
                        self._speak("Okay, coding tools can't use me any more." if was else "They weren't able to.")
                elif not synthetic and asks_quiet(user_text):
                    # Kept to from now on: her words are shown, not spoken, and nothing is said
                    # for the sake of saying something. "Stop" in the same breath still stops.
                    self._quiet_until = time.monotonic() + QUIET_FOR_S
                    self._speech_gen += 1
                    self._spawn(self.hub.emit("stop_audio"))
                    if instant.is_stop(user_text):
                        await self.stop_everything()
                    self._calls.append({"round": 1, "tool": "quiet", "arguments": {}, "instant": True})
                    await self._notify(
                        "quiet",
                        ok=True,
                        title="Okay, not a word",
                        body='I will show what I do instead of saying it. Say "you can talk again" for my voice.',
                    )
                elif voice_back and not more_than_voice(user_text):
                    self._calls.append({"round": 1, "tool": "say", "arguments": {"text": "Okay."}, "instant": True})
                    self._speak("Okay.")
                elif polite == "thanks":
                    # One word back, with no model call and nothing tacked on (live: "Thanks."
                    # got "Anytime. The earbud cutaway is still up if you want to poke around
                    # it. Good luck with the hunt.").
                    line = random.choice(["Anytime.", "You're welcome.", "Any time."])
                    self._calls.append({"round": 1, "tool": "say", "arguments": {"text": line}, "instant": True})
                    self._speak(line)
                elif polite == "heard" and not (
                    self.history and without_did_note(self.history[-1][1]).rstrip().endswith("?")
                ):
                    # "Okay, got it." asks for nothing, so nothing is said (unless it answers a
                    # question of hers: then it is a yes, and the model takes it).
                    self._calls.append({"round": 1, "tool": "say", "arguments": {"text": ""}, "instant": True})
                elif not synthetic and (line := self._misheard(user_text)):
                    # A word or two that asks for nothing ("Pyxi, get."): a mishearing. Never
                    # a new job. Live, 1 December: "are you done yet?" was heard as that and
                    # three more rounds were spent on the sheet question before it.
                    self._calls.append({"round": 1, "tool": "say", "arguments": {"text": line}, "instant": True})
                    self._speak(line)
                elif not synthetic and (pick := bookcards.pressed(self, user_text)) is not None:
                    # Book here on a place's card. (Its own Allow card still comes first.)
                    note = await self._book(pick)
                    self._calls.append({"round": 1, "tool": "book", "arguments": pick, "instant": True, "note": note})
                    self._speak(bookcards.after_press(pick["where"], note))
                elif not synthetic and (called := recent.asks_again(user_text)) is not None and await self.hub.show_again(words=called):
                    # "Show me those salons again": a card they missed or closed, back at once.
                    self._calls.append({"round": 1, "tool": "show_again", "arguments": {"what": called}, "instant": True})
                    self._speak("Here it is again.")
                elif not synthetic and (named := workflows.save_ask(user_text)) is not None:
                    await self._save_workflow(named)
                elif not synthetic and workflows.list_ask(user_text):
                    self._calls.append({"round": 1, "tool": "workflows", "arguments": {}, "instant": True})
                    self._speak(self.workflows.spoken())
                elif not synthetic and (gone := workflows.delete_ask(user_text)) is not None:
                    self._calls.append({"round": 1, "tool": "workflows", "arguments": {"delete": gone}, "instant": True})
                    self._speak(
                        f"Deleted the {gone} workflow." if self.workflows.remove(gone) else f"I don't have a workflow called {gone}."
                    )
                elif not synthetic and (guiding := guidemode.asks(user_text)) is not None:
                    self.guide_mode.set(guiding)
                    await self._notify(
                        "guide_mode",
                        ok=True,
                        title="Guide mode on" if guiding else "Guide mode off",
                        body='I point and teach, and you click. Say "guide mode off" when you want me to do things again.'
                        if guiding
                        else "I can click and type for you again.",
                    )
                    self._calls.append({"round": 1, "tool": "guide_mode", "arguments": {"on": guiding}, "instant": True})
                    self._speak(
                        "Guide mode's on. I'll show you where things are and leave the clicking to you."
                        if guiding
                        else "Guide mode's off. I can click for you again."
                    )
                elif not synthetic and (heard_cmd := listening.command(self, user_text)) is not None:
                    # "Take notes on this meeting", "caption this", "stop the captions": at
                    # once and with no model call (and no voice into the call).
                    await listening.run_command(self, heard_cmd)
                elif not synthetic and instant.is_stop(user_text):
                    # A spoken "stop" stops for real: jobs, the hands, cards and anything queued,
                    # like the hotkey. Before, it only made the model say "Stopping."
                    message = await self.stop_everything()
                    self._calls.append(
                        {"round": 1, "tool": "stop_everything", "arguments": {}, "instant": True}
                    )
                    self._speak("Stopped." if "Nothing was running" not in message else "Okay.")
                elif not synthetic and (remind := alarms.reminder_request(user_text)) is not None:
                    # "Remind me in 10 minutes to stretch": once, not every day at that time.
                    if isinstance(remind, alarms.Timer):
                        await self._set_timer(remind)
                    else:
                        await self._set_alarm(remind)
                elif not synthetic and self._ditto_watching() and _DONE_SHOWING.match(user_text):
                    # Ditto is watching and they say "done": stop and let it work out the rest,
                    # at once (the model sometimes asked "what were you working on?").
                    note = await specialists.handle(self, "watch_me", {"action": "stop"})
                    self._calls.append(
                        {"round": 1, "tool": "watch_me", "arguments": {"action": "stop"}, "instant": True}
                    )
                    self._speak(
                        "Got it. Ditto's working out the rest, and the plan comes on a card before anything changes."
                        if note and note.startswith("Started")
                        else "Okay, I've stopped watching."
                    )
                elif not synthetic and alarms.list_request(user_text):
                    self._list_alarms()
                elif not synthetic and (which := alarms.cancel_request(user_text)) is not None:
                    await self._cancel_alarm(which)
                elif not synthetic and (alarm := alarms.alarm_request(user_text)) is not None:
                    await self._set_alarm(alarm)  # about a second: no model, no Clock app
                elif not synthetic and (timer := alarms.timer_request(user_text)) is not None:
                    await self._set_timer(timer)
                elif asked is not None and await self._weather_now(*asked):
                    pass  # answered from the forecast in about a second
                elif song is not None:
                    self._calls.append(
                        {
                            "round": 1,
                            "tool": "play_music",
                            "arguments": {"query": song[0], "app": song[1]},
                            "instant": True,
                        }
                    )
                    self._speak(random.choice(["Putting on {0}.", "{0}, coming up.", "Cueing up {0}."]).format(song[0]))
                    await self._play_music({"query": song[0], "app": song[1]})
                elif (
                    hit is None
                    and not synthetic
                    and not busy
                    and self._guide is None
                    and (numbered := numbers.parse(user_text, self._numbers_on())) is not None
                    and await self._numbers_turn(numbered, cut_off)
                ):
                    pass  # "show numbers", "click 3": done, with no model
                elif (
                    hit is None
                    and not synthetic
                    and not busy
                    and self._guide is None
                    and await self._said_keys(user_text, last_keys)
                ):
                    pass  # "scroll down", "again", "a bit more": pressed, with no model
                elif (
                    hit is None
                    and not synthetic
                    and not busy
                    and self._guide is None  # "where is X" mid-guide is the guide's
                    and (fast := fastpath.parse(user_text)) is not None
                    and await self._fast(fast)
                ):
                    pass  # pressed, switched or pointed at by name, with no model
                elif not synthetic and knowthem.asked_for(user_text):
                    # "Get to know me": asked for on a card, looked at on this PC, kept if they say so.
                    self._calls.append({"round": 1, "tool": "get_to_know", "arguments": {}, "instant": True})
                    self._speak("I'd love to. Have a look at the card first.")
                    self._spawn(self._get_to_know())
                elif (
                    hit is None
                    and not synthetic
                    and not busy
                    and self._guide is None
                    and (known := asked_for(user_text)) is not None
                ):
                    # A question the gallery already answers, told by the scene made for it.
                    self._calls.append({"round": 1, "tool": "show_scene", "arguments": {"name": known}, "instant": True})
                    self._speak("Here, let me show you.")
                    self._moved("show_scene")
                    await self.show_scene(get_scene(known))
                elif hit is None or not await self._instant(hit):
                    await self._graph.ainvoke(
                        {
                            "user_text": user_text,
                            "turn_id": turn_id,
                            "round": 0,
                            "notes": [*cut_off, *([steered] if steered else [])],
                            "needs_more": False,
                            "stop": None,
                        }
                    )
            except asyncio.CancelledError:
                # "Stop everything" cancels the turn itself. It still goes in the history, with
                # what it did and cost: a stopped turn used to vanish, its spend with it.
                self.history = [*self.history[-11:], (user_text, " ".join(self._said))]
                self._record_turn(turn_id, user_text, started, "stopped")
                self._spawn(
                    self.hub.emit(
                        "turn_done",
                        turn_id=turn_id,
                        cost_usd=round(self._usage.cost_usd, 5),
                        tokens=self._usage.total_tokens,
                        spent_today=round(self.turns.spent_today(), 4),
                        daily_budget=self.settings.budget.daily_cost_usd,
                    )
                )
                raise
            except Exception as exc:
                log.exception("turn failed")
                error = f"{type(exc).__name__}: {exc}"
                # A failure with a known cause is said, with what to do about it: the beta
                # allowance used up, no internet, the key refused. "My brain hiccupped, try
                # again" for those sent people round in circles. (Its card goes up too.)
                known = plainwords.explain(exc)
                # Nothing was done before it failed (no tool had run, and it was their own
                # request, not a routine): the card may offer to ask the same words again.
                untouched = not synthetic and not self._calls and not picture
                await self.say_line(
                    await self.failure_card(exc, again=user_text if untouched else "")
                    if known is not None
                    else "Oops, my brain hiccupped. Mind trying that again?"
                )
            if self._guide is not None and not any(
                c.get("tool") == "guide" and c.get("outcome") not in ("refused", "failed")
                for c in self._calls
            ):
                # A reply with no next step ends the coaching: an arrow and "3/3 Press Escape"
                # left on screen for 15 minutes after "I can't confirm it from here" was worse.
                # A step that was refused (not found on screen, or the same one again) is no
                # next step either: the old one stayed live and deaf to every click and Done.
                await self._end_guide()
            misheard = not await self._words_hold()
            self._turn_verdict = None
            said = " ".join(self._said)
            if misheard:
                error = f"heard again as: {str(self._words_changed)[:120]}"
            elif not error and self._speech_gen != self._turn_gen and (not said or self._cut_short):
                # They spoke again (or pressed talk) before the answer came: the answer was
                # dropped on purpose, so a silent or half-answered turn isn't a bug then.
                error = "interrupted"
            heard: str | None = said  # what the conversation keeps as Pyxi's answer
            if error == "interrupted" and not synthetic and self._stopped_turn != turn_id:
                # Talked over, not stopped: the turn their new words start gets these words too
                # (or, if this one had already acted, is told what it did). See _pick_up.
                done = self._done_so_far()
                self._dropped = {
                    "turn_id": turn_id,
                    "text": user_text,
                    "done": done,
                    "refused": self._not_done(),
                    "said": said,
                    "by_words": self._words_gen == self._speech_gen,
                    "at": time.monotonic(),
                }
                # A half nobody answered is not left in the conversation: it is carried forward.
                heard = (
                    f"{said} (Cut off here: they spoke again before you finished. Already "
                    f"started or done: {'; '.join(done)}.)".strip()
                    if done
                    else None
                )
            if heard is not None and error != "interrupted" and (note := did_note(self._calls)):
                # What the tools did and refused, in a few words: the history held only what was
                # said. Live, 3 December: "are you done?" after "Opening Facebook in Firefox"
                # couldn't tell that only Firefox had opened.
                heard = f"{heard} {note}".strip()
            if heard is not None and not misheard:  # a start on misheard words is not kept
                self.history = [*self.history[-11:], (user_text, heard)]
            self._record_turn(turn_id, user_text, started, error)
            if self._speech:
                await asyncio.gather(self._speech, return_exceptions=True)
            self._timed(turn_id)
            await self.hub.emit(
                "turn_done",
                turn_id=turn_id,
                cost_usd=round(self._usage.cost_usd, 5),
                tokens=self._usage.total_tokens,
                spent_today=round(self.turns.spent_today(), 4),
                daily_budget=self.settings.budget.daily_cost_usd,
            )
            await self.set_state("idle")

    def _record_turn(
        self, turn_id: str, user_text: str, started: float, error: str | None
    ) -> None:
        """The turn, into the history: what was asked, seen, done, said and spent."""
        ctx = self._ctx
        image_path = None
        if ctx and self._images:
            image_path = self.turns.save_image(turn_id, self._images[0])
        self.turns.record(
            {
                "id": turn_id,
                "ts": time.time(),
                "user_text": user_text,
                "app": ctx.window.app if ctx else None,
                "window": ctx.window.title if ctx else None,
                "screen_text": ctx.render(60) if ctx else None,
                "image_path": image_path,
                "tool_calls": self._calls,
                "said": " ".join(self._said),
                "rounds": len({c["round"] for c in self._calls}),
                "input_tokens": self._usage.input_tokens + self._usage.cache_read_tokens,
                "output_tokens": self._usage.output_tokens,
                "cost_usd": self._usage.cost_usd,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error": error,
            }
        )
        took = time.monotonic() - started
        heard = getattr(self, "_heard_s", None)
        self._heard_s = None
        timing = self._where_the_time_went()
        if heard is not None:
            timing = f"heard {heard:.1f}s, " + timing
        if took >= 10:
            # Where a long wait went, kept for support (live: the first answer after every
            # start took over half a minute, and nothing recorded which part of it).
            log.warning("slow turn (%.1fs): %s", took, timing)
        else:
            # Every turn's stages, so each one's speed can be watched (Skydive lesson: the
            # whole is as slow as its slowest part, so each part is measured on its own).
            log.info("turn timing (%.1fs): %s", took, timing)

    # ================================================================== graph
    def _build_graph(self) -> Any:
        async def perceive(state: TurnState) -> TurnState:
            await self.set_state("looking")
            task, self._prefetch = self._prefetch, None
            ctx = None
            if task is not None:
                try:
                    ctx = await task
                except Exception:
                    log.warning("screen prefetch failed; capturing again")
            if ctx is None:
                ctx = await self._capture()
            self._carried = ""
            if named := self._named_window(state.get("user_text", ""), ctx):
                if windows.is_minimized(named):  # "...in Notepad" with Notepad tucked away
                    windows.snap(named, "restore")
                    await asyncio.sleep(0.45)
                ctx = await self._capture(hwnd=named)
            elif (top := self._screen_named_in(state.get("user_text", ""))) is not None:
                # "What's on my right screen?": look at that screen from the start (one model
                # round instead of two, about 5 s sooner).
                ctx = await self._capture(hwnd=top)
                self._shown_screen, self._screens_text = self._named_screen, None
            elif (was := self._still_looking_at(state.get("user_text", ""), ctx)) is not None:
                # "Explain this post" a moment after talking about it, with the mouse left on
                # the other screen: the post they mean, not the window under the mouse.
                pointer = ctx.window.title
                ctx = await self._capture(hwnd=was)
                self._carried = (
                    f"This look is of {ctx.window.title[:80]!r}, what their last ask was about, still "
                    f"open on their other screen. Their mouse is on {pointer[:80]!r}: only when the ask "
                    "is plainly about that window, look_again with that screen."
                )
            self._seen_window = (ctx.window.hwnd, time.monotonic())
            self._ctx = ctx
            await answers.take_down_if_moved_on(self)  # a pick's card from another page goes
            await self.hub.emit(
                "capture",
                app=ctx.window.app,
                window=ctx.window.title[:120],
                excluded=ctx.excluded,
                elements=len(ctx.elements),
            )
            if ctx.excluded and not self.screen.paused:  # said plainly, not left to the model
                await self.hub.emit(
                    "notice", message=f"{ctx.excluded} is private, so I can't see that window."
                )
            if not ctx.excluded:
                sid = self.spatial.record(ctx, force=True)
                self.activity.log(
                    "turn",
                    app=ctx.window.app,
                    title=ctx.window.title,
                    snapshot_id=sid,
                    detail=state.get("user_text", ""),
                )
                if image := ctx.model_image(self.settings.screen.model_image_width):
                    self._images = [image]
                self._whole_page = await self._whole_of(state.get("user_text", ""), ctx)
            self._mark("looked")
            return {}

        async def think(state: TurnState) -> TurnState:
            cfg = state
            budget = self.settings.budget
            if self.turns.spent_today() >= budget.daily_cost_usd:
                line = "I've used up today's budget, so I'm taking a breather. You can raise it in settings."
                await self.say_line(line)
                # The same words on a card, with Open Settings (plainwords.action_for).
                await self._notify("pyxi-budget", ok=False, title="Today's budget is used up", body=line)
                return {"stop": "daily budget", "needs_more": False}
            if self._speech_gen != self._turn_gen:
                # They spoke again before this round began: no model call for an answer that
                # would be dropped. The turn their new words start takes it from here.
                self._cut_short = True
                return {"stop": "interrupted", "needs_more": False}
            await self.set_state("thinking")
            self._say_in_board = False  # a board only takes over the reply of its own round
            if not state.get("round"):
                await pc_case.aid_card(self, cfg["user_text"])  # coffee in the laptop: the steps first, then the model
                if dayhours.day_asked(cfg["user_text"], datetime.now()) is not None:  # "a haircut on Saturday"
                    self._day_notes = await dayhours.for_turn(self, cfg["user_text"], await self._home_city())
            self._lap("did the round's work" if state.get("round", 0) else "told the screen")
            system = self._system()
            self._lap("rules")
            now_t = time.time()
            jobs = "\n".join(
                j.brief()
                for j in self.jobs.recent(6)
                if j.role != "model" and (j.ended_at is None or now_t - j.ended_at < 120)
            )
            # Files made or edited a while ago are still "the file" to them: their paths
            # stay in view for half an hour after the job's own line has gone.
            earlier = [
                str(j.finished()[0])
                for j in reversed(self.jobs.recent(12))
                if j.role != "model" and j.outputs and j.ended_at and 120 <= now_t - j.ended_at < 1800
            ]
            if earlier:
                jobs = f"{jobs}\nFiles made or edited earlier (newest first): {'; '.join(earlier[:5])}".strip()
            if hearing := self.listening.prompt_note():  # notes being taken, captions on
                jobs = f"{jobs}\n{hearing}".strip()
            from pyxi import onboarding

            # What they told Pyxi in the tour (their name, what they like) is always there.
            memories = "\n".join(
                m.render() for m in onboarding.memories_for(self.memory, cfg["user_text"], 6)
            )
            # And what it knows of them from elsewhere (their saved details, this PC's clock),
            # so the basics need no lookup: live, "do you know my name?" was answered "not
            # yet" from an empty memory while the name sat in the saved details.
            known = [f for f, _ in onboarding.basics(self) if "first name" not in f or "Call them" not in memories]
            if known:
                memories = "\n".join(x for x in (memories, " ".join(known)) if x)
            self._lap("jobs and memory")
            clock = (await self._now()) + answers.where_line()
            self._lap("clock")
            text = prompts.turn_prompt(
                user_text=cfg["user_text"],
                history=self.history,
                screen=(
                    self._ctx.render(self.settings.screen.max_elements)
                    if self._ctx
                    else "(no screen)"
                )
                + self._screens_note(),
                jobs=jobs,
                memories=memories,
                notes=[
                    *([self._whole_page] if getattr(self, "_whole_page", "") else []),
                    *getattr(self, "_day_notes", []),
                    *([self._carried] if getattr(self, "_carried", "") else []),
                    *([guidemode.NOTE] if self.guide_mode.on else []),
                    *self._app_notes(),
                    *([] if state.get("round") else longlist.for_turn(self, cfg["user_text"])),
                    *pc_case.for_turn(self, cfg["user_text"]),
                    *([w] if not state.get("round") and (quiz := getattr(self, "study_quiz", None)) and (w := quiz.waiting()) else []),
                    *state.get("notes", []),
                ],
                manner=(
                    "They told you not to talk. Your words are shown, not spoken: answer in the "
                    "fewest words that do the job (a fact is the fact alone; work is done "
                    "without comment), no offers, no questions unless you cannot go on, no "
                    "recap, no apology."
                    if self._quiet()
                    else ""
                ),
                on_screen="\n".join(
                    x
                    for x in (
                        (
                            object_summary(self._object)
                            if self._object and getattr(self, "_object_showing", True)
                            else ""
                        ),
                        answers.on_screen(self),
                        self._attached_note(),
                    )
                    if x
                ),
                now=clock,
                language=self._reply_language(),
                budget_line=f"spent today ${self.turns.spent_today():.3f} of ${budget.daily_cost_usd:.2f}; this turn ${self._usage.cost_usd:.3f} of ${budget.max_cost_usd:.2f}",
            )
            parts: list[TextPart | ImagePart] = [TextPart(text)] + [
                ImagePart(img, "image/jpeg") for img in self._images
            ]
            if getattr(self, "_attached", None) is not None:
                # The picture they put in the chat box, after the screen: "the last image".
                parts.append(ImagePart(self._attached.jpeg(768), "image/jpeg"))
            self._lap("screen text and picture")
            connector_tools = self.connectors.tools()
            early: set[str] = set()

            head = {"text": ""}  # the first sentence(s) of `say`, already being spoken
            live_items = {"n": 0}
            live_cards: dict[int, dict[str, Any]] = {}  # explaining calls of this answer, as they arrive
            scene_preview = {"shown": False}

            held = {"say": None}  # a later round's reply, waiting to go just before its card
            claim = {"say": None}  # a line that says work is under way, until we see what follows
            rest = {"say": None}  # the opener past its first sentence, until we see what follows

            def unsaid_part(call: ToolCall) -> str:
                """A `say` without the first sentence(s) already spoken as they arrived."""
                text = str(call.arguments.get("text", ""))
                if head["text"] and text.startswith(head["text"]):
                    return text[len(head["text"]) :].strip()
                return text

            async def speak_early(call: ToolCall, wait: bool = True, card: bool = False) -> None:
                # Streamed: start talking the moment the spoken line is complete, while the cue
                # card and drawings are still arriving. ``card``: a cue card that talks through
                # its own points follows, so only the opener's first sentence is said.
                if stale_hit["on"] or (
                    call.name == "say" and gone_stale(str(call.arguments.get("text", "")))
                ):
                    return  # about the request before: asked again below, nothing said
                if call.name == "say" and not first_round:
                    held["say"] = call  # may be lookup chatter; only said if a card follows
                    return
                if call.name == "say" and not early and self._speech_gen == self._turn_gen:
                    if wait and claims_work(unsaid_part(call)):
                        # "Putting the table in now.": true only once the tool has agreed. If the
                        # next call is one that can refuse, the line waits for its answer. So does
                        # a claim that follows a first sentence already being spoken ("Got it, five
                        # by five. Putting it in now.").
                        claim["say"] = call
                        return
                    if wait:
                        # What follows the first sentence waits until the next call shows what
                        # it is. If it is a cue card whose points have their own sentences, the
                        # points say it. Live, the opener gave the facts and then every point
                        # gave them again ("8 AM Pacific", twice).
                        rest["say"] = call
                        return
                    early.add(call.id)
                    self._calls.append(
                        {
                            "round": state.get("round", 0) + 1,
                            "tool": "say",
                            "arguments": call.arguments,
                        }
                    )
                    text = unsaid_part(call)  # the rest, after the first sentence
                    if card:
                        keep = opener_only(str(call.arguments.get("text", "")))
                        said = head["text"]
                        text = keep[len(said) :].strip() if keep.startswith(said) else ""
                    if text:
                        await self._act("say", {"text": text})

            async def as_it_streams(i: int, name: str, raw: str) -> None:
                if self._speech_gen != self._turn_gen or stale_hit["on"]:
                    return
                top = partial_string(raw, "title") if name in CARD_TOOLS else None
                if top and top[1] and gone_stale(top[0]):
                    return
                self._note_kind(name, {t.spec.name for t in connector_tools if t.info})
                if claim["say"] is not None and name != "say":
                    waiting, claim["say"] = claim["say"], None
                    if name in ("explain_on_screen", "explain_on_picture"):
                        rest["say"] = waiting  # a cue card: how much of it is said is settled below
                    elif name not in stream_refuse:
                        await speak_early(waiting, wait=False)  # nothing here says no: say it now
                if rest["say"] is not None and name != "say":
                    if name in ("show_answer", "show_places") or (
                        name in WORKS_OUT and pages.live(str(rest["say"].arguments.get("text", "")))
                    ):
                        pass  # the pick's line waits for its card: an unread figure is sent back
                    elif name not in ("explain_on_screen", "explain_on_picture"):
                        waiting, rest["say"] = rest["say"], None
                        await speak_early(waiting, wait=False)  # no card follows: say all of it
                    elif points := complete_items(raw):  # its first point is in: we know now
                        waiting, rest["say"] = rest["say"], None
                        await speak_early(waiting, wait=False, card=self._card_talks(points))
                if name == "say" and first_round and not early and not head["text"]:
                    # The first sentence goes to the voice as soon as it's written.
                    got = partial_string(raw, "text")
                    first = first_chunk(got[0], final=False) if got and not got[1] else ""
                    # (A long one waits until what follows shows what it is: a thought said
                    # before a search is not said at all.)
                    if (
                        first
                        and not gone_stale(first)
                        and not claims_work(first)
                        and len(first.split()) <= EARLY_WORDS
                        and not pages.live(first)  # a price or a rating waits for the card that checks it
                        and self._guide is None  # mid walk-through, the words wait for their step
                    ):
                        head["text"] = first
                        self._noted |= {
                            int(m.group(2))
                            for m in MARKER.finditer(first)
                            if m.group(1).lower() == "note"
                        }
                        self._pending_say = ""
                        self._speak(strip_filler(first, self._first_name()))
                elif name == "explain_in_3d" and not scene_preview["shown"]:
                    # Nodes and edges are in once the steps begin: show the scene now, and let
                    # its narration (half of the JSON) finish arriving while it flies in.
                    if '"steps"' in raw and (scene := self._scene_preview(raw)) is not None:
                        scene_preview["shown"] = True
                        await self.show_scene(scene)
                elif name in ("explain_on_screen", "explain_on_picture"):
                    points = complete_items(raw)
                    if held["say"] is not None and held["say"].id not in early and points:
                        # This round's reply came first: say it before the points (its first
                        # sentence only, when the points have sentences of their own).
                        call, held["say"] = held["say"], None
                        early.add(call.id)
                        self._calls.append(
                            {
                                "round": state.get("round", 0) + 1,
                                "tool": "say",
                                "arguments": call.arguments,
                            }
                        )
                        words = str(call.arguments.get("text", ""))
                        await self._act(
                            "say", {"text": opener_only(words) if self._card_talks(points) else words}
                        )
                    # A picture: start finding its parts the moment we know which picture.
                    head_args = picture_head(raw, on_picture=name == "explain_on_picture")
                    if head_args:
                        self._start_survey(head_args)
                    # Each cue-card point is shown, and said, as soon as it has fully arrived.
                    # Two explaining calls in one answer are one card (the overlay shows one):
                    # the second one's points follow the first one's, they never replace them.
                    title = partial_string(raw, "title")
                    live_cards[i] = {
                        **(head_args or {}),
                        "title": title[0] if title and title[1] else "",
                        "items": complete_items(raw),
                    }
                    so_far = merge_calls([live_cards[k] for k in sorted(live_cards)])
                    items = so_far.get("items") or []
                    if len(items) > live_items["n"]:
                        live_items["n"] = len(items)
                        await self._show_card_so_far(
                            str(so_far.get("title") or ""),
                            items,
                            {k: v for k, v in so_far.items() if k not in ("title", "items")},
                        )

            # What can say no, known before the reply streams in, so a claim held for the next
            # call waits for these too (a card with a price, the plan's tastes), not only for
            # CAN_REFUSE. Live, 3 December: lines said ahead of work that then said no.
            stream_refuse = (
                CAN_REFUSE
                | ({"show_answer"} if answers.price_bound(self._user_text or "") else set())
                | {"show_places"}
                | self._tasted_tools()
            )
            first_round = state.get("round", 0) == 0
            # An answer about the request before, not this one (companion/stale.py): first
            # round of their own request only, so the second answer is taken as it is.
            before = self.history[-1][0] if self.history else ""
            watch_stale = (
                first_round
                and self._from is not None
                and stale.stands_alone(cfg["user_text"], before)
            )
            stale_hit = {"on": False}

            def gone_stale(text: str) -> bool:
                if watch_stale and not stale_hit["on"]:
                    stale_hit["on"] = stale.repeats_before(text, cfg["user_text"], before)
                return stale_hit["on"]

            said_from = len(self._said)  # anything past this was said in this round
            self._round_kind = "answer"
            self._answer_before_round = getattr(self, "_spoken", {}).get("answer", 0)
            extra: dict[str, Any] = {}
            if isinstance(self.llm, StreamingChat):

                async def held_call(call: ToolCall, *a: Any, **k: Any) -> None:
                    if await self._words_hold():  # nothing said on words not yet final
                        await speak_early(call, *a, **k)

                async def held_partial(i: int, name: str, raw: str) -> None:
                    if await self._words_hold():
                        await as_it_streams(i, name, raw)

                extra = {"on_call": held_call, "on_partial": held_partial}
            self._mark("got ready")
            self._model_asked_at = time.monotonic()
            response = await self._chat_llm().complete(
                system=system,
                messages=[Message("user", parts)],
                tools=self._round_tools(connector_tools),
                max_tokens=9000,  # a detailed 3D model is a long tool call
                **extra,
            )
            self._mark("model answered")
            self._usage = self._usage + response.usage
            round_no = state.get("round", 0) + 1
            self._round_now = round_no  # for a teammate started twice in one turn (_started_again)
            if self._speech_gen != self._turn_gen:
                # They pressed talk while this was thinking: drop it, the new question wins.
                self._cut_short = True
                return {"round": round_no, "stop": "interrupted", "needs_more": False}
            if not await self._words_hold():
                # The cloud heard other words: none of this answer is said or done (hear()).
                return {"round": round_no, "stop": "heard again", "needs_more": False}
            answer = " ".join(
                [response.text or ""]
                + [
                    str(c.arguments.get("text") or c.arguments.get("title") or "")
                    for c in response.tool_calls
                    if c.name == "say" or c.name in CARD_TOOLS
                ]
            )
            if watch_stale and (stale_hit["on"] or gone_stale(answer)):
                # Live, 17 December: a headset question got the interview card from the turn
                # before. Nothing of it was said or shown; the model is asked again.
                log.warning("answered the request before again (%r): asked once more", answer[:80])
                return {
                    "round": round_no,
                    "needs_more": True,
                    "notes": [*state.get("notes", []), stale.note(cfg["user_text"], before)],
                }
            if not response.tool_calls:
                text, promised = drop_false_promises(response.text or "")
                if promised and not text and round_no < self.settings.budget.max_tool_rounds:
                    return {
                        "round": round_no,
                        "needs_more": True,
                        "notes": [
                            *state.get("notes", []),
                            "You said you'd search or check, but didn't call a tool. Call web_search "
                            "now, or give your answer without promising anything.",
                        ],
                    }
                if nudge := self._cant_nudge(text, round_no, bool(self._done_so_far())):
                    # "I can't launch Excel": not said. It can, so it is sent back to do the job.
                    return {
                        "round": round_no,
                        "needs_more": True,
                        "notes": [*state.get("notes", []), nudge],
                    }
                if text:
                    self._speak(text)
                if nudge := self._promise_nudge(round_no) or self._told_nudge(round_no) or self._empty_nudge(round_no):
                    return {
                        "round": round_no,
                        "needs_more": True,
                        "notes": [*state.get("notes", []), nudge],
                    }
                return {"round": round_no, "needs_more": False}
            notes: list[str] = []
            needs_more = False
            # Show first, then talk: when a 3D model or scene is on screen its own narration does
            # the explaining, so the spoken reply is kept to one sentence.
            visual = {
                "build_3d_model",
                "model_from_photo",
                "edit_3d_model",
                "explain_in_3d",
                "explode_view",
                "sketch_diagram",
                "draw_diagram",
                "show_scene",
            }
            calls = sorted(response.tool_calls, key=lambda c: c.name not in visual)
            calls = one_card(calls)
            for c in calls:
                self._note_kind(c.name, {t.spec.name for t in connector_tools if t.info})
            card = answers.current(self)
            if any(
                c.name == "quick_action"
                and c.arguments.get("action") == "open_url"
                and answers.shop_results_page(str(c.arguments.get("value") or ""))
                and not (card and card.button and card.button.url == c.arguments.get("value"))
                for c in calls
            ) and not _JUST_OPEN.match(request_part(self._user_text or "")):
                # Opening their shop's search to read its results is a lookup like a web
                # search: the answer isn't known yet, so a line said beside it is a remark
                # (one short line, else "On it."), never a thought about what to look for.
                self._round_kind = "lookup"
                self._spoken["answer"] = self._answer_before_round
            # The spoken reply of this round, in case a drawing arrives without its own steps.
            self._round_say = " ".join(
                str(c.arguments.get("text", "")) for c in calls if c.name == "say"
            )
            retrying, self._visual_retry = self._visual_retry, False
            looks_up = any(
                c.name in INFO_TOOLS
                or any(t.info and t.spec.name == c.name for t in connector_tools)
                for c in calls
            )
            # A line said with a tool that can refuse waits for that tool's answer: "Putting a
            # table into your doc now." is never said and then taken back in the next sentence.
            # A pick whose price is the point waits for its card too: the card is sent back
            # when the price was not seen at a shop they can buy at (answers.unchecked_price).
            # And any card that carries a live figure (a price, a fare, a rating, hours): it
            # is sent back when no page read this turn holds the figure (companion/pages.py).
            # (On a plan with tastes, "Coming up" waits for the plan's answer too: a build or a
            # routine the plan refuses is said as that, in the server's sentence.)
            can_refuse = stream_refuse | {
                c.name for c in calls if c.name == "show_answer" and pages.live_in(c.arguments)
            } | WORKS_OUT
            gate = max((i for i, c in enumerate(calls) if c.name in can_refuse), default=-1)
            waits = [c for c in calls[: max(gate, 0)] if c.name == "say" and c.id not in early]
            if waits:
                rest = [c for c in calls[: gate + 1] if all(c is not w for w in waits)]
                calls = [*rest, *waits, *calls[gate + 1 :]]
            unsaid = False  # the tool refused, or said its own line: this round's line is dropped
            if (
                getattr(self, "_price_sent_back", False)
                and not getattr(self, "_price_nudged", False)
                and not answers.looked_at_shop(self)
                and not any(c.name in ("quick_action", "look_again", "read_tab", "use_tab") for c in calls)
                and round_no < self.settings.budget.max_tool_rounds
            ):
                # A pick sent to their shop for its price, and said again without going there
                # (live: "my pick under $30", with no card this time). Once: go and look.
                self._price_nudged = True
                unsaid = needs_more = True
                notes.append(answers.shop_first(self))
            if (
                not getattr(self, "_claim_nudged", False)
                and says_on_it(self._round_say)
                and all(c.name in QUIET_NOTES for c in calls)
                and self._operator is None
                and not self.jobs.active()
                and not any(k.get("tool") not in QUIET_NOTES for k in self._calls)
                and round_no < self.settings.budget.max_tool_rounds
            ):
                # "Already on it." with a highlight and nothing else (live: half a minute later,
                # "Are you doing the work? I don't see you doing it."). Said only when a job
                # has started: once, the model is told to start it or to say it cannot.
                self._claim_nudged = True
                unsaid = needs_more = True
                notes.append(
                    "You told them you are doing it, and started nothing: pointing at or "
                    "highlighting something shows it, it changes nothing. Call the tool that does "
                    "the work now (use_computer in an app, edit_document for a file or a Google "
                    "doc), with no line of your own before it, or tell them plainly that you can't."
                )
            if all(c.name in QUIET_NOTES for c in calls) and (
                nudge := self._cant_nudge(self._round_say, round_no, bool(self._done_so_far()))
            ):
                # "I can't launch Excel or capture a screenshot", with nothing started.
                unsaid = needs_more = True
                notes.append(nudge)
            for call in calls:
                if self._speech_gen != self._turn_gen:
                    # They spoke again mid-round: the rest of it is not done behind their back.
                    # What was done so far is passed to the turn their new words start.
                    self._cut_short = True
                    return {"round": round_no, "stop": "interrupted", "needs_more": False}
                if call.id in early:
                    continue  # already said, while the rest was still streaming in
                if call.name == "say" and looks_up and self._said:
                    # Mid-lookup chatter ("my first search came up empty"): held back, and only
                    # said if the turn ends before a newer answer.
                    self._pending_say = str(call.arguments.get("text", ""))
                    continue
                if call.name == "say" and retrying and self._said:
                    continue  # a retried drawing mustn't make Pyxi say its reply twice
                if call.name == "say" and said_before(
                    str(call.arguments.get("text", "")), self._said
                ):
                    continue  # the same thing again, in the same or other words: said once
                if (
                    call.name == "say"
                    and any(c.name in WORKS_OUT for c in calls)
                    and round_no < self.settings.budget.max_tool_rounds
                    and pages.unread_figures(str(call.arguments.get("text", "")), [self._user_text or "", *notes])
                ):
                    # A sum said before it was worked out. Live, 25 December: "Each person pays
                    # $43.58", over a card that said $43.57. The model speaks next, from the answer.
                    needs_more = True
                    continue
                if call.name == "say" and unsaid:
                    continue  # it would claim the job is under way; the model speaks next, knowing
                if (
                    call.name == "say"
                    and not self._promise_nudged
                    and not self._synthetic
                    and round_no < self.settings.budget.max_tool_rounds
                    and not any(c.name != "say" for c in calls[next(i for i, c in enumerate(calls) if c is call) + 1 :])
                    and (gap := unmet_part(self._user_text or "", self._calls, [*self._said, str(call.arguments.get("text", ""))]))
                ):
                    # Live, 3 December: "open Facebook on Chrome" opened Chrome only, and Pyxi
                    # said it was done. This round's work has run and a part they asked for is
                    # not done: the line is not said, and the model does that part (or says
                    # plainly why it can't).
                    self._promise_nudged = True
                    unsaid = needs_more = True
                    notes.append(gap)
                    continue
                if call.name in ONE_DRAWING and any(
                    k.get("tool") == call.name and k.get("round", 0) < round_no and not k.get("outcome")
                    for k in self._calls
                ):
                    # One request draws one diagram. Drawn and shown in an earlier round of
                    # this turn (live: a second `draw_diagram` in the round after the first),
                    # the same kind of drawing again would replace what they are looking at.
                    # A first try that was refused (a label too long) was never shown, so its
                    # second try is still the one drawing.
                    notes.append(
                        f"{call.name}: your drawing from earlier in this turn is already on "
                        "screen, so this one was not drawn. Don't draw it again."
                    )
                    continue
                refusals = [
                    k
                    for k in self._calls
                    if k.get("tool") == call.name
                    and k.get("outcome") == "refused"
                    and k.get("round", 0) < round_no
                ]
                if len(refusals) >= 2 and call.name != "say":
                    # It has said no twice this turn. Live (a scenario, 13 November): a new
                    # workbook was asked of edit_document six times, "which file?" six times,
                    # 48 seconds, and then "I couldn't do that just now."
                    notes.append(
                        f"{call.name}: it has said no twice in this turn "
                        f"({str(refusals[-1].get('note') or '')[:160]}), so it was not tried a "
                        "third time. Stop calling it. Tell them plainly, in one short line, "
                        "what is in the way and what you can do instead, or do it another way."
                    )
                    needs_more = needs_more or not self._gave_up
                    self._gave_up = True
                    unsaid = unsaid or call.name in can_refuse  # nothing started: nothing to claim
                    continue
                entry = {"round": round_no, "tool": call.name, "arguments": _kept(call, self._user_text or "")}
                self._calls.append(entry)
                if call.arguments.get("__unparseable__"):
                    # Cut off by the length limit or garbled in transit: ask for it again.
                    entry["outcome"] = "failed"  # it never ran
                    notes.append(
                        f"TOOL_INVALID: your {call.name} call was cut off or malformed. "
                        f"Call {call.name} again, shorter."
                    )
                    needs_more = self._visual_retry = True
                    unsaid = unsaid or call.name in CAN_REFUSE  # it never ran: nothing to claim yet
                    continue
                is_info = any(t.info and t.spec.name == call.name for t in connector_tools)
                lookup = is_info or call.name in INFO_TOOLS
                key = (call.name, json.dumps(call.arguments, sort_keys=True, default=str))
                looks = self._lookups.setdefault(call.name, 0) + 1 if lookup else 0
                if lookup:
                    self._lookups[call.name] = looks
                if lookup and call.name not in shell.TOOLS | pc_fix.TOOLS and (key in self._looked or looks > 3):
                    # The same lookup again (an empty memory, a calendar that said nothing new):
                    # looping on it only makes them wait. Answer with what's known. (Never a
                    # command: the same probe again after a change is how the change is checked,
                    # each one has its own card, and shell.PER_TURN caps them. Nor a repair: it
                    # answers a second try itself, so the claim made with it is held back too.)
                    seen = self._looked.get(key) or "nothing new"
                    notes.append(
                        f"{call.name}: you already looked this turn and got: {seen[:300]}. Don't "
                        "look again: answer them now with what you have, and say plainly if "
                        "that's nothing."
                    )
                    self._repeats += 1
                    needs_more = needs_more or self._repeats <= 1
                    continue
                spoken = len(self._said)
                args = dict(call.arguments)
                if call.name == "say":
                    args["text"] = unsaid_part(call)  # its start may be spoken already (a held claim)
                    if any(
                        c.name in ("explain_on_screen", "explain_on_picture")
                        and self._card_talks(c.arguments.get("items"))
                        for c in calls
                    ):
                        # A cue card that talks through its own points comes with it: the
                        # opener is its first sentence, and the points say the rest once.
                        keep, said = opener_only(str(call.arguments.get("text", ""))), head["text"]
                        args["text"] = keep[len(said) :].strip() if keep.startswith(said) else ""
                # A job for a teammate carries where they are: the teammate sees only its task.
                args = answers.in_their_money(self, call.name, args)
                if call.name in answers.MONEY_TASKS and args.get("task") != call.arguments.get("task"):
                    entry["arguments"] = args  # the record shows the task as the teammate got it
                if (
                    self._guide is not None
                    and not self._synthetic
                    and call.name not in QUIET_NOTES | {"guide", "look_again", "look_closer"}
                ):
                    # They have asked for something else: the walk-through's marks go now,
                    # not when this request ends (a job can run for a minute with a step
                    # pill for another site still on screen).
                    await self._end_guide()
                if group := toolgroups.on_a_guess(
                    call.name, args, COMPANION_TOOLS, getattr(self, "_offered", toolgroups.GATED)
                ):
                    self._more_groups.add(group)
                    entry["outcome"] = "failed"  # it never ran
                    notes.append(
                        f"{call.name}: not run, those arguments aren't its own. Its description is "
                        "here now: call it again with the right ones."
                    )
                    needs_more = True
                    unsaid = unsaid or call.name in CAN_REFUSE
                    continue
                if opened_already(self._calls, entry):
                    # Live, 24 December: "opening the Recycle Bin for you", five times in one turn.
                    entry["outcome"] = "looked"
                    notes.append(f"quick_action: {args.get('value')} is open already, from a moment ago. Don't open it again, and don't say so again.")
                    continue
                if call.name == "quick_action" and pc_check.needless(self, args):
                    entry["outcome"] = "looked"
                    notes.append(
                        f"quick_action: {args.get('value')} not opened: the check just found that part right. Don't say it "
                        "is opening; the next step is one the check can't see for itself."
                    )
                    continue
                if refused := pc_fix.instead(self, call.name, args):
                    entry["outcome"] = "failed"  # it never ran
                    self._more_groups.add("support")
                    notes.append(refused)
                    needs_more = True
                    unsaid = unsaid or call.name in CAN_REFUSE
                    continue
                try:
                    note = await self._act(call.name, args)
                    pages.note_read(self, call.name, args, note)
                    self._note_started(call.name, args, note)
                except Exception as exc:
                    log.exception("tool %s failed", call.name)
                    note = await self._tool_failed(call.name, exc)
                if (
                    call.name == "show_answer"
                    and note
                    and note.startswith("show_answer: not shown")
                    and (url := answers.shop_url_for(self, args))
                ):
                    # The pick's price was not seen where they shop: their shop's own search
                    # for it is read here, not left to the model (live, it was asked to go
                    # and said the pick again half the time), and not opened: they stay on
                    # the page they were on.
                    self._shop_search = url  # built here, at their own shop: not asked about (tabwork.before_fetch)
                    calls.append(ToolCall(id="shop", name="read_page", arguments={"url": url}))
                if isinstance(note, Looked):
                    entry["outcome"] = "looked"  # nothing done yet, and nothing refused
                elif isinstance(note, Worked):
                    pass  # it did it, and has something to say about it
                elif note and note.startswith((f"{call.name}:", f"{call.name} failed:")):
                    # It said no, or broke. Kept on the call, so a turn that picks this one up
                    # is never told the job was "already started or done" (_done_so_far).
                    failed = note.startswith(f"{call.name} failed:")
                    entry["outcome"], entry["note"] = ("failed" if failed else "refused"), note[:200]
                elif note and note.startswith(VISUAL_INVALID):
                    # Drawn wrong and sent back: it was never shown, and the turn's record says
                    # so (live, a refused diagram and its second try read as two diagrams).
                    entry["outcome"], entry["note"] = "refused", note[:200]
                if not lookup and call.name != "say" and not entry.get("outcome"):
                    self._moved(call.name)  # done on screen (a lookup shows them nothing yet)
                if (
                    call.name == "arrange_windows"
                    and not note
                    and not entry.get("opened")
                    and not self._promise_nudged
                    and round_no < self.settings.budget.max_tool_rounds
                    and not any(
                        k.get("tool") == "quick_action" and not k.get("outcome") for k in self._calls
                    )
                    and not any(c.name == "quick_action" for c in calls)  # opened beside it
                    and (line := says_opening(self._round_say))
                ):
                    # "Opening a blank Google Sheet on the left", and the windows that were
                    # already open were moved about: nothing was opened. The line is not said
                    # (it waits for this tool); the model opens the thing, or says what is
                    # really on each side.
                    self._promise_nudged = True
                    unsaid = needs_more = True
                    notes.append(only_arranged(line, said=line in " ".join(self._said)))
                if call.name in can_refuse:
                    if note and note.startswith(f"{call.name} failed:"):
                        needs_more = True  # it broke: the model says so, instead of the claim
                    said_no = bool(
                        note
                        and not isinstance(note, Worked)
                        and note.startswith((f"{call.name}:", f"{call.name} failed:"))
                    )
                    # (A walk-through step that could not be marked is still a step that can
                    # be said in words: it holds its own line back, and no more than that.)
                    self._refused = said_no if call.name != "guide" else self._refused
                    # It said no, or it said its own line (which is then the true one).
                    unsaid = unsaid or said_no or len(self._said) > spoken
                    if call.name == "paste_table" and note and not self._refused:
                        needs_more = True  # it went in changed (formulas made plain): they hear so
                if note and call.name in safety.UNTRUSTED_TOOLS:
                    if call.name in safety.SOURCE_LABEL:
                        self._turn_reads.append((safety.SOURCE_LABEL[call.name], note))
                    note = safety.fence(call.name, note)  # the web, files, mail: data only
                if lookup:
                    self._looked[key] = note or ""
                if note:
                    notes.append(note)
                if (
                    is_info
                    or call.name in INFO_TOOLS
                    or (
                        note
                        and note.startswith(VISUAL_INVALID)
                    )
                ):
                    needs_more = True
                if note and note.startswith(VISUAL_INVALID):
                    self._visual_retry = True
                # A tool that couldn't do its job ("errand: no accounts are connected yet") goes
                # back to the model, so the user hears what happened instead of silence.
                if note and note.startswith(f"{call.name}:") and call.name not in QUIET_NOTES:
                    needs_more = True
                if note and note.startswith(EMPTY_CARD):
                    # An explaining call with nothing in it (live: explain_on_picture with no
                    # arguments at all, one sentence said and nothing drawn). The model is
                    # told so and asked for it again, once a turn.
                    entry["outcome"], entry["note"] = "refused", note[:200]
                    if not getattr(self, "_card_sent_back", False):
                        self._card_sent_back = True
                        needs_more = True
                if note and call.name == "point" and note.startswith("point:"):
                    # A pointer that was not drawn is heard too: the line that went with it
                    # ("it's on the Pivot tab, here") promised something to look at.
                    needs_more = True
                if getattr(self, "_end_turn", False):
                    # The tool said the true reason and the next step itself (ask_sheet, of a
                    # sheet it can't read): the turn ends on those words. Live, the model was
                    # handed the refusal instead, tried twice more, and made up a reason.
                    self._pending_say = ""
                    return {"round": round_no, "notes": [*state.get("notes", []), *notes], "needs_more": False}
            self._narrate_card()
            answers.say_pick(self, said_from)  # a card shown with nothing said: the pick is said
            if needs_more and self._said:
                notes.append(
                    "ALREADY_SAID (out loud, this turn): \"" + " ".join(self._said)[-400:] + "\". "
                    "Don't say any of it again, reworded or not. If you speak next, say only what's new "
                    "(the answer, the result), in one or two short sentences, or nothing."
                )
            opened = any(
                c.name == "quick_action" and c.arguments.get("action") in ("open_url", "open_app")
                for c in calls
            )
            pick_opened = answers.opened_note(self, calls) if opened else ""
            second = _SECOND_PART.search(self._user_text or "")
            # A shop's own search, opened by this round (by the model, or for it after a pick's
            # price was sent back): its results are read as text here and now, every one with
            # its price and rating, so the next round can answer or fill a sheet from them.
            # Live, they were read off a picture of the page, over two more rounds, and one
            # row of three could be filled. ("Show me" on a card's link is not this: there
            # the pick is marked on the page, which needs the look.)
            shop_url = next(
                (
                    str(k["arguments"].get("value") or "")
                    for k in reversed(self._calls)
                    if k.get("round") == round_no
                    and k.get("tool") == "quick_action"
                    and not k.get("outcome")
                    and (k.get("arguments") or {}).get("action") == "open_url"
                    and answers.shop_results_page(str(k["arguments"].get("value") or ""))
                ),
                "",
            )
            if (
                shop_url
                and not pick_opened
                and shop_url not in self._shops_read
                and not _JUST_OPEN.match(request_part(self._user_text or ""))
                and round_no < self.settings.budget.max_tool_rounds
                and (listing := await answers.read_shop(self, shop_url))
            ):
                source = "read_tab" if "tab in their browser" in listing[:160] else "read_page"
                self._calls.append(
                    {"round": round_no, "tool": source, "arguments": {"url": shop_url}, "shop": True}
                )
                self._turn_reads.append((safety.SOURCE_LABEL[source], listing))
                pages.record(self, shop_url, listing, "shop")
                notes.append(safety.fence(source, listing))
                notes.append(
                    "Those results are open in their browser too. The picture you have is from "
                    "before the page opened, so don't mark anything on it and don't look again: "
                    "answer, or hand the rows to a teammate, straight from the list."
                )
                needs_more = True
            if (
                opened
                and all(c.name in ("say", "quick_action") for c in calls)
                and not needs_more
                and not self._looked_at_opened
                # A page of Windows opened after a look at the PC is the next step, not the answer.
                and not any(c.get("tool") == "check_pc" for c in self._calls)
                # The card's own link ("open it", "take me there") is always looked at: the model
                # was told to mark the pick on that page, whatever words asked for it.
                and (
                    pick_opened
                    or second
                    or (
                        not _JUST_OPEN.match(request_part(self._user_text or ""))
                        and _WANTS_ANSWER.search(request_part(self._user_text or ""))
                    )
                )
                and round_no < self.settings.budget.max_tool_rounds
            ):
                # "Find coffee near me": opening Maps isn't the answer. Look at what opened and
                # answer from it, even if the model forgot to ask for a look.
                self._looked_at_opened = True
                await self._act("look_again", {"seconds": 3})
                needs_more = True
                notes.append(
                    pick_opened
                    # "Go to techlandbd.com and look for earphones": live, the site was opened,
                    # the search forgotten, and they had to ask for it again.
                    or (
                        "It's open on their screen now (you're looking at it). That was only the "
                        "first half of what they asked: do the rest on it now (use_tab when their "
                        "browser is connected, else use_computer with the site's own search box "
                        "or buttons). Don't open it again, and don't stop at having opened it."
                        if second
                        else ""
                    )
                    or (
                        # Live, 1 December: with the map's results in front of it the model
                        # searched the web for the same places, had its card sent back, and
                        # drew a cue card over the map instead: six rounds and 28 s.
                        "It's open on their screen now (you're looking at it): the map's results. "
                        "Answer with ONE show_places card from the places you can see there, each "
                        "with the rating, hours and price shown beside it (a place named in these "
                        "results is read: its figures are accepted). For what to order, read_page "
                        "one or two places' own menu pages first, at most. Never explain_on_screen "
                        "for this, and don't open the map again."
                        if _ASKS_PLACES.search(self._user_text or "")
                        else ""
                    )
                    or "It's open on their screen now (you're looking at it). Answer their question "
                    "from it with ONE explain_on_screen card of THREE options, never one: your "
                    "pick first (focus), then the two next best, each as 'Name: price, rating' "
                    "exactly as the page shows them, each marked on the page (quote its name). "
                    "Choose by what they asked for (their budget, the rating with how many "
                    "reviews stand behind it), not by what is listed first. Say which you would "
                    "buy and why in one sentence, and what the runner-up does better in another. "
                    "Don't open it again, and don't read_page its address: you can see it."
                )
            promised = any(
                drop_false_promises(str(c.arguments.get("text", "")))[1]
                for c in calls
                if c.name == "say"
            )
            if (
                promised
                and all(c.name == "say" for c in calls)
                and not needs_more
                and round_no < self.settings.budget.max_tool_rounds
            ):
                # "Checking the news on that one." and then nothing: make it true.
                needs_more = True
                notes.append(
                    "You told them you'd check, so check now: call web_search (or delegate for "
                    "deep research), then answer. Don't say again that you're checking."
                )
            if not needs_more and (nudge := self._promise_nudge(round_no)):
                # "Heading to Display to lower the brightness." and then only Settings opened.
                needs_more = True
                notes.append(nudge)
            if any(c.name != "say" for c in calls):
                # A look that came back with nothing: what was said until now was before that.
                last = next((c for c in reversed(self._calls) if c.get("tool") != "say"), {})
                self._empty_look = len(self._said) if last.get("tool") in INFO_TOOLS and last.get("outcome") else None
            if not needs_more and (nudge := self._empty_nudge(round_no)):
                needs_more = True
                notes.append(nudge)
            if not needs_more and (nudge := self._told_nudge(round_no)):
                # "Download it, tell me what it's about...": downloaded, and nothing told.
                needs_more = True
                notes.append(nudge)
            if not needs_more and round_no < self.settings.budget.max_tool_rounds and (nudge := pc_check.untold(self)):
                needs_more = True
                notes.append(nudge)
            if (
                not needs_more
                and not self._silent_nudged
                and not self._said
                and not self._pending_say
                and not self._quiet()
                and not self._synthetic
                and not self._visual_turn  # a model being built narrates itself
                and len((self._user_text or "").split()) >= LONG_BRIEF_WORDS
                and any(
                    c.get("tool") in _BACKGROUND_TOOLS and not c.get("outcome") for c in self._calls
                )
                and round_no < self.settings.budget.max_tool_rounds
            ):
                # A long brief, a job started, and not a word: "On it." would be all they hear,
                # with nothing about the part of it that can't be done (live, a screenshot of
                # the finished workbook) or where it is being made.
                self._silent_nudged = True
                needs_more = True
                notes.append(
                    "The job is started, and you said nothing. Say one short line now that names "
                    "the job and where it is being made. If any part of what they asked can't "
                    "be done by you or the teammate (a screenshot of the result, something that "
                    "needs their password), say that one part plainly at the end of the line. "
                    "Call no other tool."
                )
            if needs_more and (day := await dayhours.for_round(self)):
                notes.append(day)  # "on Saturday", over a map that shows today's hours
            looking = all(c.name in INFO_TOOLS for c in calls)
            if (needs_more or looking) and round_no == self.settings.budget.max_tool_rounds and self._left_undone():
                # Live, 24 December: "I'll build the sheet", six rounds of price searches, and
                # the turn ended there with no sheet and not a word.
                self._more_rounds, needs_more = 2, True
                notes.append(
                    "You have looked enough: no more searching and no opening pages. The job they "
                    "asked for is still not done. Do it now, in this answer, with what you have: "
                    "call the tool for it. Figures you could not find stay out of it, or, where "
                    "the job is nothing without them, go in marked as estimates in their heading. "
                    "Then say in one short line that it is under way and what is missing or "
                    "estimated. If it truly can't be done, say so plainly in one line."
                )
            return {
                "round": round_no,
                "notes": [*state.get("notes", []), *notes],
                "needs_more": needs_more,
            }

        def route(state: TurnState) -> str:
            b = self.settings.budget
            if (
                state.get("needs_more")
                and state.get("round", 0) < b.max_tool_rounds + self._more_rounds
                and self._usage.cost_usd < b.max_cost_usd
            ):
                return "think"
            return "finish"

        async def finish(state: TurnState) -> TurnState:
            undone = bool(self._more_rounds) and not state.get("stop") and self._left_undone()
            if undone:
                self._pending_say = ""  # "then I'll build the sheet" is no last word when it isn't built
            if self._pending_say and state.get("stop") != "interrupted":
                held, _ = drop_false_promises(self._pending_say)  # never "searching now" at the end
                self._round_kind = "answer"
                if held:
                    self._speak(held)  # the latest answer from a lookup round
                self._pending_say = ""
            if not state.get("stop") and (line := dayhours.left_unsaid(self, " ".join(self._said))):
                self._spoken = {"all": 0, "answer": 0}  # it is part of the answer, however long that was
                self._speak(line)
            if undone and self._said and not re.search(r"(?i)\b(?:can'?t|cannot|couldn'?t)\b", self._said[-1]):
                self._speak("I couldn't finish that one: I didn't find what I needed for it.")
            if not self._said and not state.get("stop"):
                card = self._turn_card
                if card is not None:
                    # Drew a note card but forgot to speak: narrate its own points, in sync.
                    points = " ".join(f"[note:{it.n}] {it.text.rstrip('.')}." for it in card.items)
                    self._speak(f"Here's the gist. {points}")
                elif self._visual_turn:
                    pass  # the drawing or model narrates itself; a canned line would only interrupt
                elif self._refused:
                    # The tool said no, its line was held back, and the model said nothing
                    # after: never "On it." for a job that did not start.
                    self._speak("I couldn't do that just now.")
                elif any(c.get("tool") in shopper.TOOLS for c in self._calls):
                    self._speak("I'm shopping around. The best ones come up here in a moment.")
                elif any(c.get("tool") in dining.TOOLS for c in self._calls):
                    self._speak("I'm looking around. The best places come up here in a moment.")
                elif any(c.get("tool") in longlist.TOOLS for c in self._calls):
                    self._speak("I'm going through all of them. The ones that fit come up here when I'm done.")
                elif any(c.get("tool") in _BACKGROUND_TOOLS for c in self._calls):
                    self._speak("On it.")  # started, not finished: "Done." then a failure misleads
                elif any(
                    c.get("tool") not in INFO_TOOLS | QUIET_NOTES | {"guide"} for c in self._calls
                ):
                    self._speak("Done.")  # something was really done (a looked-at screen or a guide arrow isn't)
                elif step := guide_step_words(self._calls):
                    # A guide step marked on screen with no words (live: the next button was
                    # framed, and Pyxi said "Hmm, I'm not sure what to say to that."): the
                    # step is said as it stands.
                    self._speak(step)
                elif _A_QUESTION.search(self._user_text or ""):
                    self._speak("Sorry, I didn't get that. Say it another way?")
                # (Anything else gets silence: "I don't want you to talk" was once answered
                # "Hmm, I'm not sure what to say to that.")
            return {}

        g = StateGraph(TurnState)
        g.add_node("perceive", perceive)
        g.add_node("think", think)
        g.add_node("finish", finish)
        g.add_edge(START, "perceive")
        g.add_edge("perceive", "think")
        g.add_conditional_edges("think", route, {"think": "think", "finish": "finish"})
        g.add_edge("finish", END)
        return g.compile()

    def _note_kind(self, name: str, lookups: Any = ()) -> None:
        """A tool of this round is known: is the round a lookup, a job being started, or
        neither? What was already said in it was then a remark, not part of the answer."""
        if name == "say":
            return
        was = getattr(self, "_round_kind", "answer")
        if name in INFO_TOOLS or name in lookups:
            self._round_kind = "lookup"
        elif name == "quick_action" and (pc_check.looked(self) or (getattr(self, "_lookups", None) and _QUESTION_IN.search(self._user_text or ""))):
            # The Settings page beside the step that says what to press there: the step is said too. And
            # a question that was looked up is answered, not only opened. Tickets, 25 December: "im
            # still on windows 10, is that a problem" got "it's a problem for security", and no why.
            pass
        elif name in ACTS and was != "lookup":
            self._round_kind = "action"
        if was == "answer" and self._round_kind != "answer" and getattr(self, "_spoken", None):
            self._spoken["answer"] = self._answer_before_round

    # ================================================================== tools
    def _started_again(self, name: str, args: dict[str, Any]) -> str | None:
        """A teammate started in an earlier round of this same turn, started again: sent back
        once. Live, 6 December: one "book me a dentist" became two bookings six seconds
        apart, in two rounds; the first one's browser closing ended the second. Calls in the
        same round are two things asked for at once and both go; a second try after the
        note goes too (they may really want two)."""
        key = _start_key(name, args)
        started = getattr(self, "_started", None)
        if key is None or started is None or key not in started:
            return None
        if started[key] == getattr(self, "_round_now", 0) or key in self._started_sent_back:
            return None
        self._started_sent_back.add(key)
        return (
            f"{name}: that was already started earlier in this turn and is running now; don't "
            "start it again. Tell them in a few plain words what is on its way (\"It's going in "
            "now.\"), never that something was already building, stacked or refused: that was you, "
            "a second ago. Only if they asked for a second, different one, call it again."
        )

    def _tell_job(self, args: dict[str, Any]) -> str:
        """What they say to a job while it runs reaches it (Skydive, 14 December: "no, pause it
        when he's on stage" steered the task in hand). Before, the only way was a text box in
        Settings; said aloud, it started the job again or was lost."""
        job = self.jobs.running_one(str(args.get("job") or ""))
        if job is None:
            return "tell_job: no job of that name is running now. If they want something new, start it."
        action = str(args.get("action") or "message").strip().lower()
        message = " ".join(str(args.get("message") or "").split())
        if action not in {"message", "pause", "resume", "stop"}:
            action = "message"
        if action == "message" and not message:
            return "tell_job: what should it be told?"
        if action != "stop" and not self.jobs.steerable(job.id):
            return (
                f"tell_job: {job.agent_name} can't take changes while it works; it finishes on "
                "its own in a moment. Say so in a few words, and make the change once it's done."
            )
        if not self.jobs.control(job.id, action, message):
            return f"tell_job: that didn't reach {job.agent_name}: it is just finishing. Say so in a few words."
        self.audit.add("steered", f"Told {job.agent_name} ({job.id}): {action} {message}".strip())
        done = {
            "message": f"{job.agent_name} has it and changes course at its next step",
            "pause": f"{job.agent_name} is paused",
            "resume": f"{job.agent_name} carries on",
            "stop": f"{job.agent_name} is stopping",
        }[action]
        return f"Told {job.id}: {done}. Confirm in two or three words."

    def _note_started(self, name: str, args: dict[str, Any], note: str | None) -> None:
        """A teammate that really started (not refused) is remembered for _started_again."""
        key = _start_key(name, args)
        started = getattr(self, "_started", None)
        if key is None or started is None or key in started:
            return
        if note and note.startswith((f"{name}:", f"{name} failed:")):
            return
        started[key] = getattr(self, "_round_now", 0)

    async def _act(self, name: str, args: dict[str, Any]) -> str | None:
        ctx = self._ctx
        if name in TOOL_ALIASES:  # a name the model made up for a real tool
            name, extra = TOOL_ALIASES[name]
            args = {**extra, **args}
        if (again := self._started_again(name, args)) is not None:
            return again
        if (shown := self.guide_mode.refuses(name, str(args.get("action") or ""))) is not None:
            return shown  # guide mode: Pyxi shows, it doesn't click
        if name in ANOTHER_ANSWER:
            # A new answer of another kind: "open it" / "the best one" now means this one, not
            # an earlier shop pick. Live, 2 December: after a diagram of free movie sites, "open
            # the best one" opened the headset picked three questions before.
            self._pick = None
            await answers.take_down(self)  # and its card leaves the screen
        if name == "read_page" and args.get("url"):
            args = {**args, "url": await self._whole_address(str(args["url"])[:500])}
        if name in tabwork.FETCHES and (no := await tabwork.before_fetch(self, name, args)):
            return no  # an address the model wrote after reading something: they're asked first
        if name != "say" and (no := await addresscheck.before(self, name, args)):
            return no  # an email address they gave was not confirmed: nothing is sent or searched
        if name == "say":
            text = addresscheck.spoken(self, strip_filler(str(args.get("text", "")), self._first_name()))
            self._pending_say = ""
            self._noted |= {
                int(m.group(2)) for m in MARKER.finditer(text) if m.group(1).lower() == "note"
            }
            if self._say_in_board:
                self._said.append(split_markers(text)[0])  # said by the drawing, step by step
                return None
            if self._visual_turn:
                text = visual_opener(text)
            self._speak(text)
            return None
        if name in {"point", "circle", "highlight"}:
            if name == "point" and not pressit.opens(self, args, ctx) and (no := self._open_not_shown("point")) is not None:
                return no  # "open Chrome" is done, not pointed at (Live, 3 December)
            if name == "point":
                at = resolve_point(
                    ctx,
                    args.get("element_id"),
                    [args["x"], args["y"]] if "x" in args and "y" in args else None,
                )
                rect = (
                    target_rect(ctx, args)
                    if args.get("quote")
                    else resolve_rect(ctx, args.get("element_id"), None)
                )
                if args.get("quote") and rect:
                    at = (rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
                ann = (
                    Annotation(kind="point", at=at, rect=rect, label=args.get("label"))
                    if at
                    else None
                )
            else:
                rect = target_rect(ctx, args)
                ann = Annotation(kind=name, rect=rect, label=args.get("label")) if rect else None
            if ann is not None and ctx is not None and ann.rect is not None:
                # The look this was read from is seconds old by now (it is taken when they
                # press talk). Live, the words pointed at were in a notification that had
                # gone by the time the ring was drawn. So the words are read again first.
                seen = ann.rect
                there, now = await self._as_it_is_now(ctx, args, ann.rect)
                if not there:
                    return (
                        f"{name}: couldn't find that on screen: it was there when you looked, "
                        "a few seconds ago, and it isn't now. Nothing was drawn. If you speak "
                        "next, say in a few words where it is, or that it has gone."
                    )
                if now is not None and now != ann.rect:
                    ann.rect = now
                    if ann.kind == "point":
                        ann.at = (now[0] + now[2] // 2, now[1] + now[3] // 2)
            if ann is None:
                return f"{name}: couldn't find that on screen."
            await self.hub.emit("annotate", annotations=[ann.model_dump()])
            if name == "point" and ctx is not None and ann.rect and pressit.meant(self, args, _SCREEN_MARKS, INFO_TOOLS):
                self._watch_window()
                return await pressit.press(self, ctx, args, ann.rect, seen)  # "go to my profile": done, not shown
            if name == "point" and args.get("press") and (no := pressit.not_again(self)):
                return no
            self._follow([ann.model_dump()], ctx)
            self._watch_window()
            return None
        if name == "arrow":
            a = resolve_point(ctx, args.get("from_element_id"), args.get("from_xy"))
            b = resolve_point(ctx, args.get("to_element_id"), args.get("to_xy"))
            if not (a and b):
                return "arrow: couldn't resolve both ends."
            arrow = Annotation(kind="arrow", at=a, to=b, label=args.get("label")).model_dump()
            await self.hub.emit("annotate", annotations=[arrow])
            self._follow([arrow], ctx)
            self._watch_window()
            return None
        if name == "clear_drawings":
            await self.hub.emit("clear")
            self._placed.put("card", None, 0)
            return None
        if name == "explain_on_screen":
            found = None
            if args.get("style") == "on_picture":
                self._start_survey(args)
                found = await self._survey_result()
            keep = self._turn_card if self._narrated_items else None
            args = grounded.card_args(self, args)
            card = build_card(ctx, args, self._placed.others("card"), found, keep)
            if not card.items:
                # Nothing is drawn, and nothing already drawn is touched: a card shown
                # earlier this turn stays exactly as it is.
                if self._turn_card is not None:
                    return (
                        "explain_on_screen: that call had no points in it and was left out. "
                        "The card already on screen stays as it is."
                    )
                return EMPTY_CARD_NOTE
            await self._settle_card(ctx, args, card, keep)
            if keep is not None:
                # It was shown point by point while streaming: same card, same spot, now complete.
                self._same_card(card, keep)
            await self.hub.emit("notes", card=card.model_dump(mode="json"), turn=TURN.get())
            if card.place:
                w, h = card_size(
                    [it.text for it in card.items], card.title, card.diagram is not None
                )
                linger = min(22.0, 7.0 + 1.8 * len(card.items)) + 8.0  # reading time, plus speech
                self._placed.put("card", (*card.place, w, h), linger)
            self._turn_card = card
            self._watch_window()
            if args.get("bill"):  # what you owe and what looks off, in the task tray too
                await paperwork.bill_chip(self, args["bill"])
            missing = [it.n for it in card.items if it.mark != "none" and it.rect is None]
            return f"explain_on_screen: points {missing} had nothing to frame." if missing else None
        if name == "guide":
            if args.get("done"):
                last, self._guide = self._guide, None
                at = None
                if last is not None:  # celebrate where they made the last move
                    x, y, w, h = last.rect
                    at = (x + w // 2, y + h // 2)
                await self.hub.emit("guide", active=False, finished=last is not None, at=at)
                return None
            label = str(
                args.get("label")
                or (
                    ctx.element(int(args["element_id"])).name
                    if ctx
                    and args.get("element_id") is not None
                    and ctx.element(int(args["element_id"]))
                    else "here"
                )
            )[:40]
            action = str(args.get("action") or "click")
            if (no := await self._guide_no(ctx, args, label, action)) is not None:
                return no
            rect = await self._guide_target(ctx, args, label)
            if rect is None:
                if action in ("press", "look", "scroll") and ctx is not None:
                    # Keys, looks and scrolling don't need a precise spot: the window will do
                    # (the part of it on screen; the whole screen when no window was read).
                    rect = ctx.view_rect() or ctx.window.rect
                else:
                    from pyxi.companion.notes import known_way

                    return (
                        f"guide: couldn't find '{label}' on screen. Use an element id or the exact "
                        "words on it (quote), or tell them where it is in words."
                    ) + known_way(str(args.get("goal") or ""))
            to = None
            if action == "drag":
                dest = target_rect(
                    ctx,
                    {
                        "element_id": args.get("to_element_id"),
                        "quote": args.get("to_quote"),
                        "box": args.get("to_box"),
                    },
                )
                to = (dest[0] + dest[2] // 2, dest[1] + dest[3] // 2) if dest else None
            words = ""
            if action == "scroll" and ctx is not None:
                words = scroll_words(ctx, args, label)  # read before the row becomes the list
                rect = scroll_area(ctx, args.get("element_id"), rect)  # the list, not the row
            elif ctx is not None and action != "drag":
                # The look this step was read from is seconds old (the model took that long
                # to answer), and they don't wait: live they had clicked on before the mark
                # was drawn, and it went up on a page that was no longer there. The words
                # are read again: moved, the mark moves with them; gone, the step is stale.
                there, now = await self._as_it_is_now(ctx, args, rect)
                if not there:
                    return (
                        f"guide: '{label}' was there when you looked, a few seconds ago, and "
                        "isn't now: the screen has changed (they may have done the step "
                        "already). Nothing was marked. Call look_again with seconds 0.5, "
                        "then give the step for the screen as it is."
                    )
                rect = now or rect
            fresh = getattr(self, "_guide_fresh", False)
            if fresh:
                # They spoke: a fresh count of the turns Pyxi takes by itself.
                self._guide_autos, self._guide_strays, self._guide_how = 0, 0, ""
            # A new request starts a new walk-through at step 1. Words about the one under
            # way ("where is it?", "I can't see it") don't: the count carries on.
            going = self._guide if not fresh or same_goal(self._guide, str(args["goal"])) else None
            same = going is not None and going.label.lower() == label.lower() and going.action == action
            again = (
                same
                and action == "scroll"
                and getattr(self, "_guide_how", "") in ("seen", "within")
                and not going.again
                and going.aimed
            )  # they did scroll, and it isn't in view yet: the same scroll, once more
            if (
                same
                and not again
                and getattr(self, "_synthetic", False)
                and getattr(self, "_guide_how", "") in ("elsewhere", "within", "moved", "seen")
            ):
                # Nothing was done since that step, and here it is again. Live: "start over
                # from the Start button", twice, to someone who had left the walk-through.
                from pyxi.companion.notes import known_way

                return (
                    f"guide: '{label}' is the step you just gave, and they haven't done it. It "
                    "isn't given again. Say one short line (ask if they want to carry on) and "
                    "don't call guide: the walk-through waits for their words."
                ) + known_way(str(args.get("goal") or ""))
            self._guide_fresh = False
            if going is not None and not same and getattr(self, "_guide_how", "") == "seen":
                # They touched something, the screen changed, and there is a new step to
                # give: that is someone following, not Pyxi talking to itself. (A step seen
                # done is how every step goes in a window whose clicks can't be heard, and
                # the third one in a row was "I've lost track of where you are".)
                self._guide_autos = max(0, getattr(self, "_guide_autos", 0) - 1)
            # One guide at a time: keep counting. A scroll asked once more is the same step,
            # and so is a step shown again because they asked where it was, or said "done"
            # when the screen shows it isn't.
            shown_again = same and (fresh or getattr(self, "_guide_how", "") == "said")
            step = (going.step if again or shown_again else going.step + 1) if going else 1
            total = (
                int(args["steps_total"]) if str(args.get("steps_total") or "").isdigit() else None
            )
            if going and not total:
                total = going.total
            total = max(total, step) if total else None
            trail = (getattr(self, "_guide_trail", []) if going else []) + [label.lower()]
            self._guide_trail = trail
            if (
                len(trail) >= 4
                and trail[-1] == trail[-3]
                and trail[-2] == trail[-4]
                and trail[-1] != trail[-2]
            ):
                # Round in circles (View, Word wrap, View, Word wrap): they've done it already.
                # Two different steps, that is: one step four times over (Next, Next, Next,
                # Next) is no circle, and saying "it's done" about it was simply untrue.
                self._guide, self._guide_trail = None, []
                await self.hub.emit("guide", active=False, finished=True, at=None)
                return (
                    f"guide: they've already done '{trail[-2]}' then '{trail[-1]}' twice, so the "
                    "task is done as far as the screen can show. Don't guide again: tell them it's "
                    "done and how to check it."
                )
            # A scroll that only names the list ("Menu panel") has no words to read the
            # screen for, and one that comes straight after a scroll is the second of two,
            # under whatever name: neither is asked for once more (_guide_no).
            from pyxi.companion.notes import aimed_scroll

            aimed = action == "scroll" and aimed_scroll(ctx, args, label)
            after_scroll = action == "scroll" and going is not None and going.action == "scroll"
            words = words if aimed else ""
            again = again or (after_scroll and (going.again or not shown_again))
            self._guide = Guide(
                goal=str(args["goal"])[:200],
                label=label,
                rect=rect,
                step=step,
                action=action,
                total=total,
                hwnd=ctx.window.hwnd if ctx else 0,
                app=ctx.window.app if ctx else "",
                title=ctx.window.title if ctx else "",
                words=words,
                again=bool(again),
                way=str(args.get("direction") or "") if action == "scroll" else "",
                aimed=aimed,
            )
            if self._reads_sites(ctx):
                self._spawn(self._note_site(self._guide))
            # How this part of the screen looks now, to tell later whether anything changed:
            # the window, or the whole picture when no window was read (its tree failed).
            # Taken the way it will be taken again when they click (_view_of), not cut from
            # the look the model got: that one has keys and tokens blacked out, the later one
            # has not, so on a page showing a key every stray click "changed the screen".
            view = ctx.view_rect() if ctx else None
            self._guide_view = view
            self._guide_glance = await self._view_of(view)
            # What was open already: going to one of these later is leaving, a new one is not.
            self._guide_known = (
                {h for h, _, _ in windows.open_windows(minimized=True)}
                if getattr(self.screen, "reads_windows", False) and windows.available()
                else set()
            )
            hint = str(args.get("text") or args.get("direction") or "")[:80] or None
            ann = Annotation(
                kind="click",
                rect=rect,
                to=to,
                label=label,
                ttl_s=900,
                guide=True,
                action=action,
                hint=hint,
                step=step,
                total=total,
            )
            await self.hub.emit("annotate", annotations=[ann.model_dump()])
            await self.hub.emit(
                "guide",
                active=True,
                step=step,
                total=total,
                goal=self._guide.goal,
                label=label,
                action=action,
            )
            self._watch_window()
            self._watch_step(self._guide)
            return None
        if name == "explain_in_3d":
            try:
                scene = parse_scene(args)
            except ValidationError as exc:
                if self._scene_retry:
                    return "explain_in_3d failed twice; explain in words instead."
                self._scene_retry = True
                return f"SCENE_INVALID: fix these and call explain_in_3d again: {exc.errors()[:6]}"
            self._anchor_scene(scene)
            await self.show_scene(scene)
            return f"Showing 3D scene '{scene.title}' ({len(scene.nodes)} nodes, {len(scene.steps)} steps)."
        if name == "sketch_diagram":
            spoken: list[str] = []
            if not args.get("steps") and isinstance(args.get("shapes"), list):
                # No steps: narrate with the spoken reply instead, so nothing is said twice.
                # (Not if the reply was already said, on a retry: it would be heard twice.)
                spoken = (
                    split_sentences(split_markers(self._round_say)[0])
                    if self._round_say and not self._said
                    else []
                )
                args["steps"] = steps_from_speech(
                    spoken, args["shapes"], str(args.get("title", ""))
                )
            try:
                board = Sketchboard.model_validate(args)
            except ValidationError as exc:
                if self._scene_retry:
                    return "sketch_diagram failed twice; explain in words instead."
                self._scene_retry = True
                return (
                    f"SKETCH_INVALID: fix these and call sketch_diagram again: {exc.errors()[:6]}"
                )
            if only_boxes(board) and not self._scene_retry:
                self._scene_retry = True
                return (
                    "SKETCH_INVALID: that is words in boxes with arrows, which is what draw_diagram is for. "
                    "Call draw_diagram now with the same content: the fitting type, every input, stage and "
                    "result as an item, and an icon on each."
                )
            # Only once it's really on screen does the drawing take over the reply.
            self._say_in_board = bool(spoken)
            await self.show_sketch(board)
            note = (
                f"Drawing '{board.title}' ({len(board.shapes)} shapes, {len(board.steps)} steps)."
            )
            return f"{note} Repairs: {'; '.join(board.notes[:4])}" if board.notes else None
        if name == "draw_diagram" and (kept := filework.a_file_not_a_drawing(self._user_text)) and getattr(self, "_kept_nudge", "") != self._turn_id:
            self._kept_nudge = self._turn_id
            return (
                f"draw_diagram: not drawn. They asked for a {kept} to keep and use, so it is a file: call edit_document "
                f"now with files ['new xlsx: <title>'] and everything they said in the task (a week: the days across, "
                "the times down, each thing in its place). Don't say it is being drawn."
            )
        if name == "draw_diagram":
            spoken = []
            if not args.get("steps") and isinstance(args.get("items"), list):
                # No steps: narrate with the spoken reply, the same way a sketch does.
                spoken = (
                    split_sentences(split_markers(self._round_say)[0])
                    if self._round_say and not self._said
                    else []
                )
                args["steps"] = steps_from_speech(
                    spoken, args["items"], str(args.get("title", ""))
                )
            try:
                diagram = parse_diagram(args)
            except DiagramError as exc:
                if self._scene_retry:
                    return "draw_diagram failed twice; explain in words instead."
                self._scene_retry = True
                # Everything to change, in one note: the second try has to be the last.
                return (
                    "DIAGRAM_INVALID: fix these and call draw_diagram again: "
                    + "; ".join(exc.problems[:5])
                )
            self._say_in_board = bool(spoken)
            graphfile.name_axes(diagram, self._user_text or "")
            await self.show_sketch(diagram)
            if graphfile.wanted(self._user_text, diagram):
                self._spawn(graphfile.give(self, diagram))
            note = (
                f"Drawing '{diagram.title}' ({diagram.type}, {len(diagram.items)} items, "
                f"{len(diagram.steps)} steps)."
            )
            return f"{note} Repairs: {'; '.join(diagram.notes[:4])}" if diagram.notes else None
        if name == "model_from_photo":  # a photo made into a 3D model: companion/photomodel.py
            return await photomodel.handle(self, args)
        if name == "build_3d_model" and self._builder_on() and not args.get("parts"):
            # Made before for this same ask: nothing to build, to pay for or to wait for.
            if (kept := await asyncio.to_thread(self._kept_model, args)) is not None:
                self._visual_turn = True
                self._spawn(self._show_kept_model(kept, args))
                return None
            # A model built for them comes off the plan's taste first (pyxi/tastes.py).
            if line := await self.model_taste(str(args.get("subject") or "a model")[:80]):
                return tastes.refused_note(name, line)
            # A brief: the 3D builder makes the model in the background while Pyxi talks.
            self._visual_turn = True
            self._spawn(self._build_from_brief(args))
            return None
        if name == "build_3d_model":
            try:
                model = ObjectScene.model_validate(args)
            except ValidationError as exc:
                if self._scene_retry:
                    return "build_3d_model failed twice; explain in words instead."
                self._scene_retry = True
                return f"MODEL_INVALID: fix these and call build_3d_model again: {exc.errors()[:6]}"
            from pyxi.scenes.check import tidy

            if line := await self.model_taste(model.title[:80]):
                return tastes.refused_note(name, line)
            model, _ = tidy(model)  # the look before showing: what has one right answer
            await self.show_object(model, restart=True)
            self.tastes.done(tastes.MODELS)  # it is up: that was the build
            note = f"Showing 3D model '{model.title}' ({len(model.parts)} parts, {len(model.beats)} beats)."
            return f"{note} Repairs: {'; '.join(model.notes[:6])}" if model.notes else None
        if name == "edit_3d_model":
            if self._object is None:
                return (
                    "edit_3d_model: there's no 3D model on screen; build one with build_3d_model."
                )
            try:
                edit = ObjectEdit.model_validate(args)
                model = apply_edit(self._object, edit)
            except ValidationError as exc:
                return f"MODEL_INVALID: fix these and call edit_3d_model again: {exc.errors()[:6]}"
            await self.show_object(model, restart=edit.beats is not None)
            return None
        if name == "explode_view":
            if ctx is None or ctx.screenshot is None:
                return "explode_view: I don't have a screenshot."
            scene = build_exploded_scene(
                ctx,
                int(args["element_id"]),
                self.settings.crops_dir,
                title=args.get("title"),
                steps=args.get("steps"),
            )
            await self.show_scene(scene)
            return f"Exploded view of [{args['element_id']}] with {len(scene.nodes)} pieces."
        if name == "show_scene":
            key = str(args["name"])
            if key in OBJECT_GALLERY:
                await self.show_object(OBJECT_GALLERY[key](), restart=True)
            else:
                try:
                    scene = get_scene(key)
                except (KeyError, ValueError, LookupError):
                    # A scene the gallery doesn't have (live: "ejection_seat", made up for "show
                    # me how a fighter jet ejects"): nothing came up, and the answer about the
                    # model before it went on being spoken.
                    return (
                        f"show_scene: there is no ready-made scene called {key!r}. Build it "
                        "with build_3d_model instead, in this same turn."
                    )
                await self.show_scene(scene)
            return None
        if name == "tell_job":
            return self._tell_job(args)
        if name == "more_tools":
            group = str(args.get("group") or "").strip().lower()
            if group not in toolgroups.GROUPS:
                return f"more_tools: there is no group {group!r}. Groups: {', '.join(toolgroups.GROUPS)}."
            if not hasattr(self, "_more_groups"):
                self._more_groups = set()
            self._more_groups.add(group)
            # Said back as a note that sends the turn on: the next round has the tools.
            return Looked(f"more_tools: the {group} tools are here now. Do the task with them in this round.")
        if name == "delegate":
            # A file that isn't there is said, not dropped: with the path mistyped by one
            # letter, Quill was started with no file at all, wrote a "draft" from the task
            # line alone, and the card said "Your draft is ready".
            given = [str(f).strip().strip('"') for f in args.get("files", []) or [] if str(f).strip()]
            files = [str(Path(f).expanduser()) for f in given]
            missing = [f for f in files if not Path(f).is_file()]
            if missing:
                return (
                    f"delegate: I can't find {', '.join(Path(f).name for f in missing)}. Find the "
                    "exact path with search_files first, or ask them."
                )
            if str(args["agent"]).strip().lower() == "quill" and filework.comparing_now(self):
                return "delegate: Quill already has this comparison. Nothing more to start."
            if str(args["agent"]).strip().lower() == "ditto":
                # Ditto repeats what it was shown; handed a task in words it has nothing to go on.
                return (
                    "delegate: Ditto repeats what it has watched them do once. Use watch_me so "
                    "they can show it, or do the task another way."
                )
            if (
                str(args["agent"]).strip().lower() == "quill"
                and (not given or _REPLY.search(_FILE_NAMES.sub(" ", self._user_text or "")))
                and not getattr(self, "_letter_back", False)
                and not getattr(self, "_synthetic", False)
                and short_letter(self._user_text)
            ):
                # Live, 24 December: an email to a professor came back as a Word file with
                # "[Assignment Name]" in it, though they had said which assignment.
                self._letter_back = True
                return (
                    "delegate: not started. A short email or message is yours to write: call quick_action copy now "
                    "with the whole of it, from what they said, 'Subject: ...' first if it is an email."
                )
            if not files and not getattr(self, "_synthetic", False):
                # The files the job names, when they are really there (companion/named_files.py).
                from pyxi.companion import named_files

                files = await asyncio.to_thread(named_files.find, self, self._user_text or "", str(args["task"]))
            asked_for = self.registry.get(str(args["agent"]))
            if asked_for is not None and asked_for.role == "writer" and filework.wants_sheet(self._user_text or ""):
                # Quill writes words. Live, 24 December: "put my receipts into an expenses
                # spreadsheet" went to him, and came back as the same text file, "0 fixes".
                return await filework.handle(
                    self, "edit_document",
                    {"files": [f"new xlsx: {filework.sheet_name(self._user_text or '', files)}", *files] if all(Path(f).suffix.lower() in {".txt", ".md"} for f in files) else files, "task": str(args["task"])},
                )  # fmt: skip
            # The teammate after this one (then_agent), or the call sent back once when the
            # line being said promises one and the call names none (companion/filework.py).
            starting = self.registry.get(str(args["agent"]))
            if (
                starting is not None
                and starting.role == "documents"
                and not files
                and not args.get("then_agent")
                and (which := self._google_in_front())
            ):
                # Ledger handed a job in words while a Google Sheet or Doc is in front: that
                # file is the one. Live, 6 December: "add the top 50 AI models" with the sheet
                # open went to Ledger with no file, and it asked "Which file?" and stopped.
                return await filework.handle(self, "edit_document", {"google": [which], "task": str(args["task"])})
            if starting is not None and starting.role == "files" and not files:
                # Live, 24 December: "compare contract v1 and v2" went to Pixel in words alone,
                # and he "couldn't tell which conversion" was meant.
                return (
                    "delegate: not started. Pixel needs the files themselves: find their full paths with search_files, "
                    "then call convert_files with the operation (compare_documents for two versions of a document, the "
                    "old one first)."
                )
            then, note = filework.handoff(
                self, "delegate", starting.name if starting else str(args["agent"]), args
            )
            if note:
                return note
            then = await filework.google_for_next(self, then)
            task = str(args["task"])
            if starting is not None and starting.role == "writer" and not files:
                task, then = await filework.writer_with_google(self, task, then)
                task, then = filework.writer_alone(self, task, then)
            job = await self.jobs.start(
                str(args["agent"]),
                task,
                start_url=args.get("start_url"),
                then=then,
                files=files,
            )
            if then is not None:
                return (
                    f"Started {job.id}: {job.agent_name} is on it, and what it makes goes "
                    f"straight to {then.agent} when it's done."
                )
            return f"Started {job.id}: {job.agent_name} is on it."
        if name == "weather":
            place = str(args.get("place") or "").strip() or await self._home_city()
            if not place:
                return "weather: which city? Ask them in a few words."
            f = await weather.forecast(place)
            return f.describe() if f else f"weather: couldn't find a forecast for {place!r}."
        if name == "web_search":
            query = str(args.get("query", ""))[:200]
            if old := pages.reworded(self, query):
                # The same search in other words. Live, 1 December: five of them for one
                # restaurant's dishes, while its own menu page went unread.
                return pages.search_again_note(old)
            self._searches = getattr(self, "_searches", 0) + 1
            if self._searches > 3:
                return "web_search: that's enough searching. Answer now from what you've found, and say how sure you are."
            # A search for a price, hours or a rating reads the first result's page with it.
            return await pages.search_and_read(self, query, await web.search_text(query))
        if name == "find_fares":
            return await self._find_fares(args)
        if name == "read_page":
            address = str(args.get("url", ""))[:500]
            if answers.shop_results_page(address) and (
                listing := await answers.read_shop(self, address, tab=False)
            ):
                return listing  # a shop's results: every one, with its price and rating
            in_front = await self._page_in_front(address)
            if in_front and (theirs := await self._read_their_tab()):
                return theirs  # the page they are on, read in their own browser: all of it
            try:
                from pyxi import onboarding as _tour

                # Their postal code, when they gave one: a site's region chooser is answered
                # with where they really are, not the big city of their time zone.
                city = _tour.where_they_are(self) or await asyncio.wait_for(self._home_city(), 2)
            except Exception:
                city = ""
            page = await pages.read(address, city=city)
            if in_front and (not page or page.startswith("read_page:")):
                # Live, 1 December: "explain the main point of this page" asked the site for
                # the article, which did not answer, tried again, then searched: four rounds
                # and 16 s for a page that was on the screen all along. Two later requests
                # on that page (a bar chart of four numbers among them) began the same way.
                return (
                    "read_page: that is the page on their screen, and its site would not give "
                    "it to you. You can see it: the screen text and the picture are the part "
                    "in view. Answer from that now, on the page itself (explain_on_screen "
                    "with quotes from it). If they need more than the part in view, say in "
                    "one short sentence that you can read on once they scroll. Don't read "
                    "or search for this page again."
                )
            # Every extra page is another model round (4-5 s): one page answers one fact.
            return (page or "") + (
                "\n(If this answers their question, answer now. Don't read another page for the same fact.)"
                if page and not page.startswith("read_page:")
                else ""
            )
        if name == "recall_screen":
            hits = self.spatial.recall(str(args["query"]), 5)
            if not hits:
                return f"recall_screen({args['query']!r}): nothing in spatial memory."
            lines = [h.describe() for h in hits]
            if ctx:
                for h in hits:
                    now = next(
                        (e for e in ctx.elements if e.name == h.name and e.role == h.role), None
                    )
                    if now and ctx.window.app.lower() == h.app.lower():
                        lines.append(f'"{h.name}" is on screen right now as [{now.id}].')
                        break
            return "recall_screen results:\n" + "\n".join(lines)
        if name == "look_closer":
            rect = resolve_rect(ctx, args.get("element_id"), args.get("box"))
            crop = ctx.crop(rect, pad=8) if ctx and rect else None
            if crop is None:
                return "look_closer: nothing to zoom into."
            scale = min(3.0, 1100 / max(crop.width, 1))
            crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.LANCZOS)
            buf = io.BytesIO()
            crop.convert("RGB").save(buf, format="JPEG", quality=85)
            self._images.append(buf.getvalue())
            return f"Zoomed image of {rect} added below the screenshot."
        if name == "remember":
            from pyxi.memory_guard import SensitiveMemory

            app = str(args.get("app") or "").strip()
            if app.lower() in ("this app", "this site", "here", "this", "it") and self._ctx is not None:
                app = self._ctx.window.app  # "remember this for this app"
            where = appnotes.scope(app) if appnotes.key(app) else "agent:pyxi"
            try:
                self.memory.remember(where, str(args["key"]), str(args["content"]))
            except SensitiveMemory as exc:
                return f"remember: {exc} Tell them, briefly."
            if not any(c["tool"] == "say" for c in self._calls):
                # Live: it was saved in silence, and they had to ask "?" to hear so.
                return Worked("remember: saved. Say so in one short line, with what you'll remember.")
            return None
        if name == "recall_memories":
            q = str(args.get("query") or "").strip()
            found = (
                self.memory.search("agent:pyxi", q, 20) if q else self.memory.all("agent:pyxi", 30)
            )
            from pyxi import onboarding

            # Memories are one place of several: the details they saved, the account they
            # connected and this PC's clock say things about them too, each named as such.
            elsewhere = onboarding.known_about_them(self)
            remembered = (
                "You remember:\n" + "\n".join(f"- {m.key}: {m.content}" for m in found)
                if found
                else "Nothing is in your memories about that yet."
            )
            return remembered + (
                f"\nYou also know, from other places (say where each is from when they ask what you know):\n{elsewhere}"
                if elsewhere
                else ""
            ) if found or elsewhere else "You don't remember anything about them yet."
        if name == "forget":
            app = str(args.get("app") or "").strip()
            if app.lower() in ("this app", "this site", "here", "this", "it") and self._ctx is not None:
                app = self._ctx.window.app
            where = appnotes.scope(app) if appnotes.key(app) else "agent:pyxi"
            if args.get("everything") or (where != "agent:pyxi" and not args.get("key")):
                n = self.memory.forget(where)  # everything, or every note for that app
            elif args.get("key"):
                n = self.memory.forget(where, str(args["key"]))
            else:
                return "forget: say which key, or everything=true."
            return f"Forgot {n} memor{'y' if n == 1 else 'ies'}."
        if (cid := self.connectors.asked_for(tool=name)) and self._in_their_browser():
            return self.connectors.in_tab(cid, name)  # their own signed-in tab instead
        if line := self.connectors.not_yet_tool(name):
            # LinkedIn or Discord, which a customer has no way to connect: one plain line.
            return f'{name}: say exactly this, and nothing about set-up: "{line}"'
        if self.connectors.find(name) is None and name.startswith(("gmail_", "calendar_")):
            # A Google tool that is not on offer (nothing connected, or no mailbox): the way in
            # is their own browser, as for an errand. Live check, 1 December: "find the email
            # from Sam and reply" called gmail_search with no account connected, and the turn
            # ended on words instead of in their Gmail tab.
            from pyxi.companion import tabroute

            link = getattr(self, "browser", None)
            route = tabroute.note(self._user_text or "", bool(link is not None and link.connected))
            if route:
                return self._or_connect(route).replace("errand:", f"{name}:", 1)
        if (connector_tool := self.connectors.find(name)) is not None:
            if name in ("sheets_read", "docs_read"):
                # A Sheet or Doc of their own, named by its name or as "this one": when it is
                # open in their browser its id is in the tab's address, and the Sheets and
                # Docs doors open any file of theirs by id. Live, 1 December: "I couldn't
                # find a Google Sheet called ... among the files I made", of the sheet in
                # front of them: Pyxi may not look a file up by name, and need not.
                from pyxi.connectors.google import OfficeInGoogle

                key = "sheet" if name == "sheets_read" else "doc"
                ref = str(args.get(key) or "").strip()
                if "docs.google.com" not in ref:
                    said = ref or ("this sheet" if key == "sheet" else "this doc")
                    link = await filework._open_google_file(self, said if key in said.lower() else f"{said} ({key})")
                    if "docs.google.com" in link:
                        args = {**args, key: link}
                try:
                    return await connector_tool.handler(args)
                except OfficeInGoogle:
                    return (
                        f"{name}: that file is an Excel or Word file open in Google's editor, "
                        "which this can't read. For a question about its numbers call ask_sheet "
                        "with no file: it has a way. Don't call this again for it."
                    )
            result = await connector_tool.handler(args)
            if isinstance(result, Outgoing):
                reads = list(getattr(self, "_turn_reads", []))
                if origin := safety.provenance(
                    result.recipients, result.preview, getattr(self, "_user_text", ""), reads
                ):
                    result = dataclasses.replace(result, preview=f"{origin}\n\n{result.preview}")
                self._spawn(self._approve(result))
                return f"Waiting for the user to approve: {result.action}. Tell them it's ready to check; don't say it's done."
            return result
        if name == "schedule_routine":
            args = {**args, "task": right_weekdays(str(args.get("task") or ""))}
            days = [str(d) for d in args.get("days", []) or []] or None
            alarm = str(args.get("alarm") or "").lower() in ("true", "1", "yes")
            # The day itself. Live, 24 December: "two days before it's due" came as when =
            # "2027-01-14T09:00", which nothing here read, so Pyxi said 14 January and the
            # reminder was saved for the next morning.
            from pyxi.routines import split_when

            if not args["task"].strip():
                return "schedule_routine: nothing was saved. Give task: what it is for."
            asked = str(self._user_text or "")
            wait = self._from_now(args, asked, alarm)
            if wait is not None and not days and not args.get("every_minutes"):
                kind = f"{asked} {args['task']}"
                if 1 <= wait <= 24 * 3600 and (alarm or re.search(r"(?i)\b(?:remind|timer|countdown)", kind)):
                    label = re.sub(r"(?i)^(?:(?:my|the|a)\s+)?(?:timer|alarm|reminder)\b\W*|\W*\b(?:timer|alarm)\W*$", "", args["task"]).strip()
                    timer = alarms.Timer(seconds=wait, label=label, reminder=bool(re.search(r"(?i)\bremind", asked)))
                    await self._set_timer(timer, say=False)
                    return f"Timer started: {alarms.spoken_span(wait)}{f' ({label})' if label else ''}. It is counting down now. Say so in one line."
                at = datetime.now() + timedelta(seconds=wait + 59)  # to the minute, never early
                args = {**args, "date": at.date().isoformat(), "time": f"{at:%H:%M}"}
            try:
                once, clock = split_when(args.get("date") or args.get("when"), args.get("time"))
            except ValueError:
                return "schedule_routine: nothing was saved. Give date as YYYY-MM-DD and time as HH:MM."
            from pyxi.routines import parse_time

            if clock and parse_time(clock) is None:
                # It was saved for 09:00 without a word, whatever they had asked for.
                return f"schedule_routine: nothing was saved. {clock!r} is no time of day: give time as HH:MM, or in_minutes for so long from now."
            if clock:
                args = {**args, "time": clock}
            elif not once and not args.get("every_minutes") and (alarm or (not days and asked_once(asked))):
                # Live, 25 December: "a ten minute timer called pasta" came with no time at all, was
                # said to be set, and was saved for nine in the morning.
                return (
                    "schedule_routine: nothing was saved: no time was given. For a timer or 'in 20 minutes' call it "
                    "again with in_minutes; for a time of day with time as HH:MM. If they never said when, ask them."
                )
            if once and once < datetime.now().date().isoformat():
                return f"schedule_routine: nothing was saved, {once} has already gone. Check the day with them."
            words = f"{self._user_text or ''} {args['task']}"
            # (An alarm for tomorrow needs no date: it rings the next time it is that hour.)
            soon = alarm and re.search(r"(?i)\btomorrow\b", words)
            if not once and not days and not args.get("every_minutes") and not soon and names_a_day(words):
                return (
                    "schedule_routine: nothing was saved yet. It is for one day: call it again with "
                    f"date as YYYY-MM-DD, worked out from today, {datetime.now():%A %Y-%m-%d}."
                )
            single = alarm or asked_once(self._user_text or "")
            if once:
                days = None
            elif single and not days and not args.get("every_minutes"):
                # "Set an alarm for 7 tomorrow" said to the model: once, at the next 7:00, not
                # every day. A repeating alarm names its days ("every day", "weekdays").
                hhmm = parse_time(str(args.get("time") or "")) or "07:00"
                now = datetime.now()
                at = now.replace(hour=int(hhmm[:2]), minute=int(hhmm[3:]), second=0, microsecond=0)
                once = (at if at > now else at + timedelta(days=1)).date().isoformat()
            from pyxi.routines import new_id

            rid = new_id()
            if not alarm and (line := await self.routine_claim(rid, str(args["task"]))):
                return tastes.refused_note(name, line)  # nothing was saved
            r = self.routines.add(
                str(args["task"]),
                id=rid,
                days=days,
                time=args.get("time"),
                every_minutes=None if alarm or once else args.get("every_minutes"),
                on=once,
                kind="alarm" if alarm else "turn",
                # A label that only says it's an alarm ("Alarm: tomorrow, Monday 9 November")
                # rings as "Time to get up."; a real one ("Gym") is said.
                message=(None if re.match(r"(?i)\W*(?:my\s+)?alarm\b", str(args["task"])) else str(args["task"]))
                if alarm
                else None,
            )
            await self.hub.emit("routines", routines=self.routines.public())
            first = datetime.fromtimestamp(r.next_run)
            when = f"{first:%A} {first.day} {first:%B %Y} at {first:%H:%M}"
            return f"Routine saved ({r.describe()}); first run {when}. It runs while Pyxi is open."
        if name == "list_routines":
            items = self.routines.public()
            rows = [f"- {i['id']}: {i['when']}: {i['task']}" for i in items]
            for j in self._timers():
                left = max(1, round(float((j.data or {}).get("due") or 0) - time.time()))
                rows.append(f"- {j.task}, running now, {alarms.spoken_span(left)} left")
            return "Routines:\n" + "\n".join(rows) if rows else "No routines yet."
        if name == "cancel_routine":
            ref = str(next((args[k] for k in ("routine", "id", "label", "task", "name", "query") if args.get(k)), ""))
            hits = self.routines.matching(ref)
            if not hits and (gone := await self._stop_timers(ref, every=bool(args.get("all")))):
                return gone
            if not hits:
                there = "; ".join(f"{i['id']}: {i['when']}: {i['task'][:80]}" for i in self.routines.public())
                return f"cancel_routine: nothing saved matches {ref!r}. " + (f"Saved: {there}" if there else "None are saved.")
            if len(hits) > 1 and not args.get("all"):
                there = "; ".join(f"{r.id}: {r.describe()}: {r.task[:80]}" for r in hits)
                return (
                    f"cancel_routine: {len(hits)} match, nothing deleted yet: {there}. If they meant all of "
                    "them, or these are the same thing saved twice, call it again with all=true; else ask which."
                )
            for r in hits:
                self.routines.remove(r.id)
            await self.hub.emit("routines", routines=self.routines.public())
            return "Deleted: " + "; ".join(f"'{r.task[:60]}'" for r in hits) + "."
        if name == "errand":
            task = str(args.get("task", "")).strip()
            if not task:
                return "errand: say what to do."
            if (cid := self.connectors.asked_for(task)) and self._in_their_browser():
                return self.connectors.in_tab(cid, "errand")  # their own signed-in tab instead
            if line := self.connectors.not_yet(task):
                # A LinkedIn post or a Discord message, with no way to send one from here.
                return (
                    f'errand: not started. Say exactly this, and nothing about set-up: "{line}" '
                    "If they want it, write the text in a note they can copy."
                )
            googles = ("gmail_", "calendar_", "docs_", "sheets_", "drive_")
            names = [t.spec.name for t in self.connectors.tools()]
            if not self.connectors.google.connected() and not any(n.startswith(googles) for n in names):
                # Their mail, calendar and Google files are still within reach: in a tab of
                # their own browser, which is signed in already (companion/tabroute.py).
                from pyxi.companion import tabroute

                link = getattr(self, "browser", None)
                if route := tabroute.note(task, bool(link is not None and link.connected)):
                    return self._or_connect(route)
            elif not any(n.startswith("gmail_") for n in names):
                # Google is connected, but not for mail (connectors/google.py, AUDITED): the
                # calendar and their files go the direct way, mail goes to their Gmail tab.
                from pyxi.companion import tabroute

                link = getattr(self, "browser", None)
                if route := tabroute.note(
                    task,
                    bool(link is not None and link.connected),
                    mail_only=True,
                    account=tabroute.account_of(self.connectors.google),
                ):
                    return self._or_connect(route)
            if not self.connectors.tools():
                return "errand: no accounts are connected yet; tell the user to connect one in Settings."
            if self.turns.spent_today() >= self.settings.budget.daily_cost_usd:
                return (
                    "errand: today's budget is used up, so I can't start it. Tell the user, "
                    "and that they can raise the daily limit in Settings."
                )
            # Google is the only account there is: if its sign-in has run out, say so now,
            # with the button, not "On it" and a failure a second later.
            if not any(c.connected() for c in self.connectors.all if c.id != "google") and (
                note := await self.google_run_out("errand")
            ):
                return note
            words = "" if getattr(self, "_synthetic", False) else self._user_text
            reads = list(getattr(self, "_turn_reads", []))
            self._spawn(self._run_errand(task, words, **({"reads": reads} if reads else {})))
            return None
        if name in ("subscriptions", "returns"):
            if not self.connectors.google.connected():
                return f"{name}: Gmail isn't connected yet; tell the user to connect Google in Settings."
            if not self.connectors.google.has_mail():
                return (
                    f"{name}: not started. Pyxi can't read a whole mailbox yet, so it can't look "
                    "through their receipts. Say so in one short sentence, and that this is coming "
                    "later. Don't tell them to connect Google: it is connected."
                )
            if note := await self.google_run_out(name):
                return note
            if name == "returns":
                self._spawn(self._watch_returns())
            elif args.get("action") == "cancel" and args.get("service"):
                self._spawn(self._cancel_subscription(str(args["service"])))
            elif args.get("action") == "not_one":
                # "The Startup Club isn't something I pay for": remembered, so it stays off
                # this list and every later one. Live, the only answer Pyxi had was to run
                # the same search again and bring the same list back.
                gone = self.mailwatch.not_a_subscription(str(args.get("service") or ""))
                if gone is None:
                    return (
                        "subscriptions: nothing on the last list matches that name. Say so, "
                        "and ask which one they mean."
                    )
                from pyxi.mailwatch import subscriptions_report

                title, _, _ = subscriptions_report(self.mailwatch.subscriptions())
                return Worked(
                    f"subscriptions: {gone} is off the list for good. What is left: {title}. "
                    "Tell them in one short line."
                )
            else:
                self._spawn(self._watch_subscriptions())
            return None
        if name == "arrange_windows":
            return await self._arrange_windows(args)
        if name == "play_music":
            return await self._play_music(args)
        if name == "book":
            return await self._book(args)
        if name == "use_computer":
            return await self._use_computer(args)
        if name == "tidy_folder":
            return await self._tidy(args)
        if name == "look_again":
            # Something they asked for just opened (Maps, a site, an app): wait for it to load,
            # then look at it, so the answer comes from what's really on screen now.
            try:
                secs = max(0.5, min(float(args.get("seconds") or 2.5), 8.0))
            except (TypeError, ValueError):
                secs = 2.5
            await asyncio.sleep(secs)
            pointed = bool(windows.POINTER_SCREEN.search(self._user_text or "")) and not getattr(self, "_synthetic", False)
            if pointed and windows.available():
                # "The screen I'm hovering on", "this screen", "where my mouse is": the screen
                # the pointer is on, whichever one the model named. Live, 1 December: it
                # asked for "right", the other monitor.
                ctx = await self._capture(follow_mouse=True)
                under = windows.pointer_screen(uia.cursor_pos())
                self._shown_screen, self._screens_text = (under["name"] if under else None), None
            elif args.get("screen") and windows.available():
                # "What's on my left screen?": its top window, read like the one under the mouse.
                where = windows.screen_named(str(args["screen"]))
                if where is None:
                    return f"look_again: there's no {args['screen']!r} screen."
                top = next(
                    (
                        h
                        for h, t, _ in windows.open_windows()
                        if not windows._NOT_CONTENT.match(t)
                        and (r := windows.rect_of(h))
                        and r[2] > 80
                        and windows.screen_of(r, [where]) is not None
                    ),
                    None,
                )
                if top is None:
                    return f"look_again: nothing is open on the {where['name']} screen (just the desktop)."
                ctx = await self._capture(hwnd=top)
                self._shown_screen, self._screens_text = where["name"], None  # the note says so now
            else:
                ctx = await self._capture(follow_mouse=False)  # what just opened is in front
            if ctx.excluded:
                return f"look_again: that's a private app ({ctx.excluded}), so I can't look."
            self._ctx = ctx
            if image := ctx.model_image(self.settings.screen.model_image_width):
                self._images = [image]
            listed = ""
            if "google maps" in ctx.window.title.lower():
                listed = await answers.places_listed(self)
            return f"look_again: this is the screen now ({ctx.window.title[:80]!r}).{listed}"
        if name == "quick_action":
            if pc_fix.takes_back(self, name, args):
                return await pc_fix.handle(self, "undo_pc_fix", {})
            note = await self._quick_action(str(args.get("action", "")), str(args.get("value", "")))
            # Whatever it has to say is that the thing was not done as asked (not opened, not
            # typed, done another way). Marked as the tool's own "no", so the line that claimed
            # it is not spoken and the model says what happened instead. Live: "GenOffice,
            # coming up", three times, while the opener had answered that it couldn't.
            return f"quick_action: {note}" if note else None
        if name == "paste_table":
            if note := filework.guessed_table(self, args.get("rows")):
                return note
            if (note := await filework.table_here(self, args)) is not None:
                return note
            return await self._paste_table(args)
        if name == "start_walkthrough":
            await self.start_walkthrough(args.get("job_id"))
            return None
        if name == "get_activity":
            events = self.activity.recent(float(args.get("minutes") or 30))
            if not events:
                return "get_activity: no activity recorded yet (the Memory Palace builds up as the user works)."
            return "Recent activity (oldest first):\n" + "\n".join(
                e.describe() for e in events[-40:]
            )
        if name == "time_travel":
            return await self.time_travel(str(args.get("query", "")), str(args.get("when") or ""))
        if name == "causal_replay":
            ids = [int(i) for i in args.get("event_ids", [])][:10]
            events = sorted(self.activity.get(ids), key=lambda e: e.ts)
            if not events:
                return "causal_replay: none of those event ids exist; call get_activity first."
            snaps = {
                e.snapshot_id: snap
                for e in events
                if e.snapshot_id and (snap := self.spatial.snapshot(e.snapshot_id))
            }
            scene = causal_scene(
                events,
                args.get("links") or [],
                title=str(args.get("title", "How you got here")),
                summary=str(args.get("summary", "")),
                what_ifs=args.get("what_ifs"),
                crops_dir=self.settings.crops_dir,
                snapshots=snaps,
            )
            await self.show_scene(scene)
            return f"Showing the causal chain of {len(events)} events."
        if name == "pin_note":
            e = ctx.element(int(args["element_id"])) if ctx else None
            if e is None:
                return "pin_note: that element isn't on screen."
            self.activity.add_pin(ctx.window.app, e.name, e.role, str(args["note"]))
            await self.emit_pins(ctx.window.app, ctx)
            return None
        if name == "create_agent":
            extra = {"voice": args["voice"]} if args.get("voice") else {}
            agent = self.registry.create(
                str(args["name"]), args["role"], str(args["persona"]), **extra
            )
            await self.hub.emit("agents", agents=[a.model_dump() for a in self.registry.all()])
            return f"Created {agent.name} ({agent.role})."
        if name in specialists.TOOLS:  # Atlas and the other specialists: companion/specialists.py
            return await specialists.handle(self, name, args)
        if name in listening.TOOLS:  # live meeting notes and captions: companion/listening.py
            return await listening.handle(self, name, args)
        if name in shell.TOOLS:  # a command in PowerShell, cmd or Python: companion/shell.py
            return await shell.handle(self, name, args)
        if name == "format_assignment":  # a paper in APA, MLA or tidied up: companion/coursework.py
            return await coursework.handle(self, name, args)
        if name in FILE_TOOLS:  # Pixel, Ledger and file search: companion/filework.py
            return await filework.handle(self, name, args)
        if name in PAPER_TOOLS:  # forms, flight check-in, showing a bill: companion/paperwork.py
            return await paperwork.handle(self, name, args)
        if name in artist.TOOLS:  # a picture, drawn in Paint: companion/artist.py
            return await artist.handle(self, name, args)
        if name in tabwork.TOOLS:  # their own browser tabs: companion/tabwork.py
            return await tabwork.handle(self, name, args)
        if name in pricecheck.TOOLS:  # cheaper elsewhere: companion/pricecheck.py
            return await pricecheck.handle(self, name, args)
        if name in shopper.TOOLS:  # something to buy, found in the background: companion/shopper.py
            return await shopper.handle(self, name, args)
        if name in longlist.TOOLS:  # every entry of a long list, in the background: companion/longlist.py
            return await longlist.handle(self, name, args)
        if name in pc_check.TOOLS:  # what is wrong with their PC: companion/pc_check.py
            return await pc_check.handle(self, name, args)
        if name in pc_fix.TOOLS:  # mending it, from a list, asked and looked at again: companion/pc_fix.py
            return await pc_fix.handle(self, name, args)
        if name in pc_case.TOOLS:  # written up for a person: companion/pc_case.py
            return await pc_case.handle(self, name, args)
        if name in bookshop.TOOLS:  # one certain book, the cheapest: companion/bookshop.py
            return await bookshop.handle(self, name, args)
        if name in dining.TOOLS:  # somewhere to eat, found in the background: companion/dining.py
            return await dining.handle(self, name, args)
        if name in answers.TOOLS:  # the answer, on a card: companion/answers.py
            return await answers.handle(self, name, args)
        if name in places.TOOLS:  # where to go and what to get there: companion/places.py
            return await places.handle(self, name, args)
        # Phrased as a problem note, so the model hears it and tries a real tool.
        return f"{name}: there's no tool by that name. Use one of the tools you have."

    # ================================================================== speech
    def _speak(
        self,
        text: str,
        *,
        agent: str = "Pyxi",
        voice: str | None = None,
        record: bool = True,
        result: bool = False,
    ) -> None:
        """Queue speech behind anything already being said. ``record=False`` for background
        lines (a finished build, an error) that aren't part of the current turn. ``result``:
        what came of a job, which is never dropped as a repeat of the line that started it."""
        if agent == "Pyxi" and not result:
            text = in_their_tongue(answers.as_they_wrote(self, text), self._user_text or "")
            text = grounded.as_the_page_says(self, text)
        if agent == "Pyxi":
            text = drop_self_talk(text)
        if record and agent == "Pyxi":
            kind = "answer" if result else getattr(self, "_round_kind", "answer")
            if kind == "action" and getattr(self, "_wants_told", False):
                # "Download it, tell me what it's about, and email me a summary": the line said
                # beside the job is also the answer they asked to hear. Live, it was cut to its
                # first sentence (where the files went), and what the mail was about went unsaid.
                kind = "answer"
            spoken = getattr(self, "_spoken", None)
            if spoken is not None:
                text, n = fit_to_say(text, kind, spoken, getattr(self, "_long_form", False))
                spoken["all"] += n
                spoken["answer"] += n if kind == "answer" else 0
            text = trim_chatter(text, said_before=bool(self._said))
            text = strip_filler(text, self._first_name())  # "There you go, I have done this."
            text = hide_secrets(text)
            if not result:
                text = drop_repeats(text, self._said)
            text = vary_ack(text, self._recent_acks)
        if not text.strip():
            return
        if record:
            self._said.append(split_markers(text)[0])
            if agent == "Pyxi" and getattr(self, "_round_kind", "answer") != "lookup":
                told = getattr(self, "_told", None)
                if told is not None:
                    told.append(split_markers(text)[0])  # not a lookup's opener: see _told_nudge
        previous, gen, ctx = self._speech, self._speech_gen, self._ctx

        async def run() -> None:
            if previous:
                await asyncio.gather(previous, return_exceptions=True)
            await self._stream_speech(text, agent=agent, voice=voice, gen=gen, ctx=ctx)

        self._speech = asyncio.create_task(run())

    async def _home_city(self) -> str:
        """Where they are, for "is it going to rain?": the calendar's time zone, else this PC's."""
        from pyxi.localzone import local_zone

        if self.connectors.google.connected():
            try:
                if city := weather.city_of(await self.connectors.google.time_zone()):
                    return city
            except Exception:
                pass
        return weather.city_of(local_zone())

    async def _weather_now(self, place: str, when: str) -> bool:
        """'What's the weather tomorrow?' answered straight from the forecast, no model and no
        web search. False when the place isn't known or found, so the model takes it."""
        place = place or await self._home_city()
        if not place:
            return False
        f = await weather.forecast(place)
        if f is None:
            return False
        self._calls.append(
            {
                "round": 1,
                "tool": "weather",
                "arguments": {"place": place, "when": when},
                "instant": True,
            }
        )
        self._speak(f.say(when))
        return True

    async def _instant(self, hit: instant.Instant) -> bool:
        """A simple request done at once, without the model (pyxi/companion/instant.py). False
        when it didn't work, so the model takes it from there."""
        note = await self._quick_action(hit.action, hit.value)
        self._calls.append(
            {
                "round": 1,
                "tool": "quick_action",
                "arguments": {"action": hit.action, "value": hit.value},
                "instant": True,
            }
        )
        if note:
            log.info("instant route didn't work (%s), asking the model", note)
            return False
        self._moved(f"quick_action {hit.action}")
        if hit.action != "media":  # music stopping or skipping says it all
            self._speak(hit.line or "On it.")
        return True

    async def _whole_of(self, user_text: str, ctx: ScreenContext) -> str:
        """All of what is open in front of them, when they ask to have it summarised,
        explained, gone through or checked: the page or document the window holds, the parts
        scrolled out of sight too (screen/pagetext.py). '' otherwise.

        Live, 17 December, twice in a row: "summarize everything ChatGPT wrote me here" and
        "go through the entire thing" were answered from the lines on screen ("the rest is
        further down"). The window had the whole chat, 15,777 characters, readable in 0.09 s."""
        if getattr(self, "_synthetic", False) or not _WHOLE_ASK.search(user_text or ""):
            return ""
        if sys.platform != "win32" or not isinstance(self.screen, ScreenReader) or self.screen.paused:
            return ""
        window = getattr(ctx, "window", None)
        hwnd = getattr(window, "hwnd", None)
        if not hwnd:
            return ""
        from pyxi.companion import tabroute
        from pyxi.screen import pagetext

        if tabroute.mail_not_in_front(user_text, window.title):
            return ""  # "go through my email", with some other page open: that page isn't it

        try:
            text = await asyncio.wait_for(asyncio.to_thread(pagetext.read, hwnd, window.title), 3)
        except Exception:
            return ""
        text = (text or "").strip()
        if len(text) < WHOLE_MIN_CHARS:  # no more than the screen shows: nothing to add
            return ""
        self._turn_reads.append((safety.SOURCE_LABEL["read_tab"], text))
        log.info("read all of %r: %d characters", window.title[:60], len(text))
        return (
            "ALL OF WHAT IS OPEN IN FRONT OF THEM, read just now from the window itself (every "
            "part, the ones scrolled out of sight too). Answer from all of it, never only the "
            "part on screen, and never say the rest is further down. Counted here, for a "
            f"question about its length: {words_in(text)} words, {len(text)} characters (the page's "
            "own menus and buttons included; a document's text alone is a little less):\n"
            + safety.fence("read_tab", text[:WHOLE_MAX_CHARS])
        )

    def _desk(self) -> fastpath.Desk | None:
        """What the fast path may touch: the window a look would read now, its controls and
        the open windows. None unless this is the real screen of this PC (never a pretend
        one in a test or a replay), it isn't paused, and pressing controls is allowed."""
        if not getattr(self.settings, "hands_fast", True) or sys.platform != "win32":
            return None
        from pyxi.screen.context import ScreenReader

        if not isinstance(self.screen, ScreenReader) or self.screen.paused:
            return None
        controls = self._controls()
        if controls is None:
            return None
        from pyxi.screen import uia

        try:
            hwnd, _ = uia.window_to_read(True, None)
            hwnd = hwnd or windows.foreground()
        except Exception:
            log.debug("fast path: no window to read", exc_info=True)
            return None
        if not hwnd:
            return None
        return fastpath.Desk(
            hwnd, controls, lambda: windows.open_windows(minimized=True), windows.focus
        )

    async def _fast(self, ask: fastpath.Ask) -> bool:
        """A one-step command done at once by the control's name (pyxi/companion/fastpath.py).
        False when it isn't one Pyxi can be sure of: then the model takes it, as before."""
        desk = self._desk()
        if desk is None:
            return False
        if self.guide_mode.on and ask.verb != "where":
            if ask.verb == "switch":
                return False
            ask = fastpath.Ask("where", ask.what)  # guide mode: shown, not pressed
        self._mark("fast path")
        done = await fastpath.run(desk, ask)
        if done is None:
            log.info("fast path: %s %r not done; asking the model", ask.verb, ask.what)
            return False
        self._calls.append({"round": 1, "tool": done.tool, "arguments": done.arguments, "instant": True})
        if done.mark is not None:
            x, y, w, h = done.mark
            point = Annotation(kind="point", at=(x + w // 2, y + h // 2), rect=done.mark)
            await self.hub.emit("annotate", annotations=[point.model_dump()])
            self._moved("point")
        else:
            self._moved(done.tool)
        if done.line:
            self._speak(done.line)
        return True

    def _mark(self, stage: str) -> None:
        """Note when a stage of the turn ended, for the line a slow turn leaves in the log."""
        stages = getattr(self, "_stages", None)
        if stages is not None and len(stages) < 40:
            stages.append((stage, time.monotonic()))

    def _moved(self, how: str) -> None:
        """The first thing they saw or heard happen in this turn: something done on screen
        (a click, a window opened, a mark drawn), the first word shown or the first sound.
        Skydive (OpenAI, December 2026) clicks about a second after the last word; this is
        how far Pyxi is from that, every turn, live and in the replays."""
        if getattr(self, "_from", None) is not None and getattr(self, "_first_move", None) is None:
            self._first_move = (how, time.monotonic())

    def _timed(self, turn_id: str) -> None:
        """The turn's speed from their last word: to the first thing that happened, and to
        the end of it (all done and said). Logged, kept on the turn's record, and left on
        ``last_speed`` for the replays."""
        start, self._from = getattr(self, "_from", None), None
        if start is None:
            return
        move = getattr(self, "_first_move", None)
        speed = {
            "first": move[0] if move else None,
            "first_s": round(move[1] - start, 2) if move else None,
            "done_s": round(time.monotonic() - start, 2),
        }
        self.last_speed = speed
        try:
            self.turns.timed(
                turn_id,
                None if speed["first_s"] is None else int(speed["first_s"] * 1000),
                int(speed["done_s"] * 1000),
                speed["first"],
            )
        except Exception:  # the history is never in the way of the answer
            log.debug("couldn't keep the turn's speed", exc_info=True)
        log.info("speed from their last word: %s", speed_line(speed))

    def _lap(self, stage: str) -> None:
        """A piece of getting a round ready, noted only when it was slow (a quarter of a
        second or more), so the log line of a slow turn names it. Live, 1 December, every
        round spent about a second "getting ready" on the founder's PC and nothing in the
        line said on what; the same code takes a hundredth of that in the tests."""
        stages = getattr(self, "_stages", None)
        if stages and time.monotonic() - stages[-1][1] >= 0.25:
            self._mark(stage)

    def _where_the_time_went(self) -> str:
        """'looked 5.8s, asked the model 0.1s, model answered 2.2s, spoke 21.0s'."""
        stages = getattr(self, "_stages", None) or []
        return ", ".join(
            f"{name} {at - stages[i][1]:.1f}s" for i, (name, at) in enumerate(stages[1:])
        )

    async def say_line(
        self,
        text: str,
        *,
        agent: str = "Pyxi",
        voice: str | None = None,
        record: bool = True,
        result: bool = False,
    ) -> None:
        self._speak(text, agent=agent, voice=voice, record=record, result=result)
        if self._speech:
            await asyncio.gather(self._speech, return_exceptions=True)
            self._mark("spoke")
        # Said outside a turn: don't stay "speaking" forever. But if they pressed talk while the
        # line was being voiced, they are the one talking now: "listening" is not overwritten.
        if not self._lock.locked() and self.state not in ("listening", "transcribing"):
            await self.set_state("idle")

    async def _stream_speech(
        self, text: str, *, agent: str, voice: str | None, gen: int, ctx: ScreenContext | None
    ) -> None:
        sentences: list[str] = []
        chunks = split_sentences(text)
        for chunk in chunks:  # a marker alone belongs with the words before it
            if sentences and not split_markers(chunk)[0]:
                sentences[-1] += " " + chunk
                continue
            # "...a failing test. [note:1] Then..." : a note marker trailing a sentence belongs
            # to that sentence, so the point appears while it is being said.
            lead = LEADING_NOTES.match(chunk)
            if sentences and lead:
                sentences[-1] += " " + lead.group(0).strip()
                chunk = chunk[lead.end() :]
            sentences.append(chunk)
        # Smoother speech: the first sentence goes alone (so Pyxi starts talking fast), then
        # sentences without drawing markers are voiced together, so the voice flows instead of
        # resetting at every full stop.
        merged: list[str] = []
        for sentence in sentences:
            joinable = (
                len(merged) >= 2  # never into the first sentence
                and not MARKER.search(sentence)
                and not MARKER.search(merged[-1])
                and len(merged[-1]) + len(sentence) < 260
            )
            if joinable:
                merged[-1] += " " + sentence
            else:
                merged.append(sentence)
        sentences = merged
        # The next sentences are voiced while this one plays. A voice that is asked over the
        # network takes a second or two a sentence: asked one at a time, each sentence waited
        # for the one before to be sent, and a reply had gaps of 1 to 1.5 s inside it (live,
        # 1 December, with Google's voice: a five-second line took fourteen).
        quiet = self._quiet() or self._hushed()
        ahead: dict[int, asyncio.Task[Any]] = {}

        def voiced(k: int) -> None:
            if quiet or k >= len(sentences) or k in ahead:
                return
            words = split_markers(sentences[k])[0]
            if words:
                ahead[k] = asyncio.ensure_future(self.tts.synthesize(words, voice))

        try:
            await self._say_in_turn(sentences, ahead, voiced, gen=gen, agent=agent, voice=voice, ctx=ctx)
        finally:
            for task in ahead.values():
                if not task.done():
                    task.cancel()

    async def _say_in_turn(
        self, sentences: list[str], ahead: dict[int, Any], voiced: Any, *, gen: int, agent: str, voice: str | None, ctx: ScreenContext | None
    ) -> None:
        for i, sentence in enumerate(sentences):
            if gen != self._speech_gen:
                return
            for k in range(i, i + SPEAK_AHEAD):
                voiced(k)
            clean, markers = split_markers(sentence)
            anns = [a.model_dump() for kind, eid in markers if (a := from_marker(ctx, kind, eid))]
            notes = [eid for kind, eid in markers if kind.lower() == "note"]
            if not clean and not anns and not notes:
                continue
            if self._quiet() or self._hushed():
                # Shown in the notch, not spoken: they asked her not to talk (or the PC's
                # sound is being listened to, and her voice must not end up in the notes).
                await self.hub.emit(
                    "say",
                    agent=agent,
                    index=i,
                    total=len(sentences),
                    text=clean,
                    audio=None,
                    duration_s=round(max(1.5, len(clean) / 16), 2),
                    annotations=anns,
                    notes=notes,
                    turn=TURN.get(),
                )
                self._moved("first words")  # shown, not spoken
                self._follow(anns, ctx, life_s=20.0)
                continue
            speech = await ahead.pop(i) if i in ahead else await self.tts.synthesize(clean, voice)
            if gen != self._speech_gen:
                return
            if i == 0:
                await self.set_state("speaking")
                self._mark("first sound")  # how long they waited to hear anything
                self._moved("first sound")
            await self.hub.emit(
                "say",
                agent=agent,
                index=i,
                total=len(sentences),
                text=speech.text,
                audio=base64.b64encode(speech.wav).decode() if speech.wav else None,
                duration_s=round(speech.duration_s, 2),
                annotations=anns,
                notes=notes,
                turn=TURN.get(),
            )
            # A mark sent with a line is drawn when the line is spoken, which may be a while.
            self._follow(anns, ctx, life_s=20.0)
            # Lines play one after another: remember when the last one will have finished.
            now = time.monotonic()
            self._talking_until = max(self._talking_until, now) + speech.duration_s

    # ================================================================== scenes & walkthroughs
    def _anchor_scene(self, scene: SceneSpec) -> None:
        if scene.anchor and scene.anchor.element_id is not None:
            rect = resolve_rect(self._ctx, scene.anchor.element_id, None)
            scene.anchor = SceneAnchor(
                element_id=scene.anchor.element_id, rect=list(rect) if rect else None
            )

    def _scene_preview(self, raw: str) -> SceneSpec | None:
        """An explain_in_3d scene from its streaming JSON once its nodes and edges are complete:
        one silent step until the real steps arrive (under its own id, so the full scene that
        replaces it is narrated from the top)."""
        data: dict[str, Any] = {
            "nodes": complete_items(raw, "nodes"),
            "edges": complete_items(raw, "edges"),
        }
        for key in ("title", "subtitle", "layout", "mode", "theme"):
            got = partial_string(raw, key)
            if got and got[1]:
                data[key] = got[0]
        if m := re.search(r'"anchor"\s*:\s*(\{[^{}]*\})', raw):
            try:
                data["anchor"] = json.loads(m.group(1))
            except ValueError:
                pass
        if not data["nodes"] or "title" not in data:
            return None
        data["steps"] = [{"title": data["title"], "narration": "", "focus": []}]
        try:
            scene = parse_scene(data)
        except ValidationError:
            return None
        scene.id += "_preview"
        self._anchor_scene(scene)
        return scene

    async def show_scene(self, scene: SceneSpec) -> None:
        self._visual_turn = True
        self._placed.put("model", None, 0)  # a plate takes a 3D model's place on screen
        place = (
            None
            if scene.anchor
            else place_stage(self._ctx, self._placed.others("plate"), PLATE_SIZE)
        )
        self._placed.put("plate", place, 90.0)
        await self.hub.emit(
            "scene",
            scene=scene.model_dump(by_alias=True, mode="json"),
            place=list(place) if place else None,
        )
        self._spawn(self._narrate(scene))

    async def show_sketch(self, board: Sketchboard | Diagram) -> None:
        """Put a self-drawing diagram on screen, in empty space, threaded to what it explains.
        A typed diagram goes the same way: the same board, with content for it to lay out."""
        self._visual_turn = True
        ctx = self._ctx
        if board.anchor and ctx is not None:
            rect = target_rect(ctx, board.anchor.model_dump())
            board.anchor.rect = list(rect) if rect else None
        avoid = self._placed.others("stage")
        if board.anchor and board.anchor.rect:
            avoid = [*avoid, tuple(board.anchor.rect)]  # never cover the thing it explains
        # A diagram has to be readable: size counts for a lot more than covering a sidebar.
        place = place_stage(ctx, avoid, BOARD_SIZES, size_weight=2.0)
        self._placed.put("stage", place, 60.0)
        audio_key = f"{board.id}:{secrets.token_hex(3)}"
        await self.hub.emit(
            "sketch",
            board=board.as_board() if isinstance(board, Diagram) else board.model_dump(mode="json"),
            audio_key=audio_key,
            place=list(place) if place else None,
        )
        self._watch_window()
        self._spawn(self._narrate_beats(audio_key, [s.narration for s in board.steps]))

    async def show_object(
        self,
        model: ObjectScene,
        *,
        restart: bool,
        background: bool = False,
        keep_place: bool = False,
    ) -> None:
        """Put a 3D model on screen. Edits keep the id (the view keeps its camera); new beats get
        a new audio key so old narration can't play over the new explanation. ``keep_place``:
        the same stage as last time (a model still assembling), without re-reading the screen."""
        self._object = model
        self._object_shut = False  # showing again: clicks on its parts count once more
        self._object_showing = True
        if not background:  # a finished background build mustn't reshape the turn in progress
            self._visual_turn = True
        place = getattr(self, "_object_place", None) if keep_place else None
        if place is None:
            place = await self._place_model()
        # The model has its own entry: a card or a diagram drawn later keeps clear of it.
        self._placed.put("model", place, 90.0)
        self._object_place = place
        audio_key = (
            f"{model.id}:{secrets.token_hex(3)}"
            if restart
            else getattr(self, "_object_audio", model.id)
        )
        self._object_audio = audio_key
        await self.hub.emit(
            "object",
            scene=model.model_dump(mode="json"),
            audio_key=audio_key,
            restart=restart,
            place=list(place) if place else None,
        )
        if restart:
            self._spawn(self._narrate_beats(audio_key, [b.narration for b in model.beats]))

    async def _place_model(self) -> tuple[int, int, int, int] | None:
        """Where a 3D model goes: clear of any card or diagram Pyxi has up. A diagram and a
        model asked for in one breath ("draw the cycle first, then build it in 3D") used to
        land on the same spot, the model's tags over the diagram's words, because both were
        the one "stage". If the screen has no room left for both, what is in the way is put
        away: the model is what was asked for last."""
        self._placed.put("plate", None, 0)  # a model takes an explain_in_3d plate's place
        taken = self._placed.others("model")
        place = place_stage(self._ctx, taken)
        if place is not None and any(_overlap(place, r) > 0.15 for r in taken):
            await self.hub.emit("clear")
            self._placed.put("card", None, 0)
            self._placed.put("stage", None, 0)
            place = place_stage(self._ctx, self._placed.others("model"))
        return place

    async def _narrate_beats(self, key: str, lines: list[str]) -> None:
        for i, line in enumerate(lines):
            if not line:
                continue
            speech = await self._narration(line)
            await self.hub.emit(
                "scene_audio",
                scene_id=key,
                step=i,
                text=speech.text,
                audio=base64.b64encode(speech.wav).decode() if speech.wav else None,
                duration_s=round(speech.duration_s, 2),
            )

    async def _narrate(self, scene: SceneSpec) -> None:
        for i, step in enumerate(scene.steps):
            if not step.narration:
                continue
            speech = await self._narration(step.narration)
            await self.hub.emit(
                "scene_audio",
                scene_id=scene.id,
                step=i,
                text=speech.text,
                audio=base64.b64encode(speech.wav).decode() if speech.wav else None,
                duration_s=round(speech.duration_s, 2),
            )

    async def _scene_for_job(self, task: str, context: str, agent: AgentProfile) -> dict[str, Any]:
        explain = next(t for t in COMPANION_TOOLS if t.name == "explain_in_3d")
        response = await self.llm.complete(
            system=f"You are {agent.name}. {agent.persona} Build one excellent 3D scene with the explain_in_3d tool.",
            messages=[Message.user(f"Topic: {task}\n\nContext:\n{context}")],
            tools=[explain],
            max_tokens=6000,
        )
        self.turns.add_spend(f"job:{agent.id}", response.usage.cost_usd)
        call = next((c for c in response.tool_calls if c.name == "explain_in_3d"), None)
        if call is None:
            raise RuntimeError("No scene was produced.")
        scene = parse_scene(call.arguments)
        await self.show_scene(scene)
        return scene.model_dump(by_alias=True, mode="json")

    async def time_travel(self, query: str, when: str = "", snapshot_id: int | None = None) -> str:
        """Rebuild a past interface as a 3D hologram, with the surrounding moments on a scrubber."""
        if snapshot_id is None:
            window = parse_when(f"{when} {query}")
            topic = strip_when(query)
            hits = self.spatial.find_snapshots(
                topic, start=window[0] if window else None, end=window[1] if window else None
            )
            if not hits and window:
                hits = self.spatial.find_snapshots(
                    topic
                )  # right thing, wrong day: still better than nothing
            if not hits:
                return f"time_travel: nothing in the Memory Palace matches {query!r}."
            snapshot_id = hits[0]["id"]
        snap = self.spatial.snapshot(snapshot_id)
        if snap is None:
            return "time_travel: that moment has been forgotten."
        scene = snapshot_scene(snap, self.settings.crops_dir, highlight=query)
        timeline = self.spatial.neighbours(snapshot_id)
        await self.hub.emit(
            "palace",
            snapshot_id=snapshot_id,
            timeline=timeline,
            scene=scene.model_dump(by_alias=True, mode="json"),
        )
        self._spawn(self._narrate(scene))
        return f"Time-travelled to {snap['app']} ({snap['title'][:60]}) with {len(scene.nodes)} ghost elements."

    async def emit_pins(self, app: str, ctx: ScreenContext | None = None) -> None:
        """Re-place pinned notes on their elements if they're on screen now."""
        pins = self.activity.pins_for(app)
        if not pins:
            return
        ctx = ctx or await self.screen.capture(pixels=False)
        placed = []
        for pin in pins:
            e = next(
                (
                    x
                    for x in ctx.elements
                    if x.name == pin.element_name and x.role == pin.element_role
                ),
                None,
            )
            if e:
                placed.append({"id": pin.id, "note": pin.note, "color": pin.color, "rect": e.rect})
        await self.hub.emit("pins", app=app, pins=placed)

    async def start_walkthrough(self, job_id: str | None = None) -> None:
        candidates = [j for j in self.jobs.recent(20) if j.role == "browser" and j.run_id]
        job = self.jobs.jobs.get(job_id) if job_id else (candidates[-1] if candidates else None)
        if job is None or not job.run_id:
            await self.say_line("I don't have a finished browser job to walk you through yet.")
            return
        walk = build_walkthrough(self.otto_store, job.run_id)
        await self.hub.emit("walkthrough", walkthrough=walk.model_dump(mode="json"))
        for step in walk.steps:
            speech = await self._narration(step.narration)
            await self.hub.emit(
                "walkthrough_audio",
                walkthrough_id=walk.id,
                step=step.index - 1,
                text=speech.text,
                audio=base64.b64encode(speech.wav).decode() if speech.wav else None,
            )

    async def _hand_over(self, job: Job, data: dict[str, Any]) -> bool:
        """Ledger was sent straight into Excel, Word or PowerPoint and changed nothing, because
        the app stopped answering or the request isn't one the direct route can make. That is
        not the end of it: it is done the way it was before, with the mouse and keyboard,
        after the usual card. Said in one line, so nobody waits on a job that has moved."""
        if job.role != "documents" or job.status != "failed" or not data.get("handover"):
            return False
        if not hands.available() or self._operator is not None:
            return False  # nothing to hand it to: the notice says why it wasn't done
        from pyxi.agents import ledger_live

        ref = next((r for r in data.get("live") or [] if isinstance(r, dict)), {})
        label = ledger_live.APPS.get(str(ref.get("app")), {}).get("label", "the app")
        log.info("ledger: handing %s to the hands: %s", job.id, str(data["handover"])[:160])
        # Live, 3 December: background lines were said over the founder's next request. This
        # one waits for the floor like any other, and is not said once the work has moved on.
        self._spawn(
            self._say_when_free(
                f"I can't do that one straight in {label}, so I'll use the mouse and keyboard.",
                about="Pyxi", ended=time.monotonic(), fresh=EDIT_NEWS_S,
            )
        )
        self._spawn(self._drive(f"In {label}: {job.task}"[:600], int(ref.get("hwnd") or 0) or None))
        return True

    async def _job_done(self, job: Job) -> None:
        self.turns.add_spend(f"job:{job.agent_id}", job.cost_usd)
        self.activity.log(
            "job", app=job.agent_name, detail=f"{job.agent_name} {job.status}: {job.task[:60]}"
        )
        if job.then and job.status == "done":
            return  # the next teammate takes it from here
        await self._give_result(job)

    async def _give_result(self, job: Job) -> None:
        """What came of a job, put in front of them: the notice, the card, the spoken line."""
        if job.status == "failed" and job.summary:
            # One gate before anything of a failure is shown, said or kept for later turns.
            # Live, 1 December: "Ledger couldn't finish that. Google said 400: This operation
            # is not supported for this document..." was on the card and read out. The
            # provider's own words go to the log (plainwords.for_person).
            job.summary = plainwords.for_person(job.summary)
        before = self.jobs.jobs.get(job.parent) if job.parent and job.status in ("failed", "stopped") else None
        if before is not None and before.then is not None and before.outputs and before.status == "done":
            # The second step failed, the first one's work is there: they get that, after this
            # card. Live, 24 December: an essay was written and nobody was given it. Stopped,
            # the same, but without a word: they had just asked for quiet.
            before.then = None
            if job.status == "stopped":
                self.__dict__.setdefault("_told_jobs", set()).add(before.id)
            self._spawn(self._give_result(before))
        if job.status == "stopped" and self.jobs.they_stopped(job):
            # They pressed Stop: "Quill couldn't finish" on a card is not news to them.
            self.history = [*self.history[-11:], (f"(job {job.id}: {job.shown()})", "(they stopped it before it was done)")]
            return
        # Background work never talks over you, but it is never missed either: a notification
        # with the result and the files, one short spoken line once nobody is talking, and the
        # whole result on a card when the notification can't hold it (_announce).
        data = job.data if isinstance(job.data, dict) else {}
        if await self._hand_over(job, data):
            return  # the open app couldn't take it directly: the mouse and keyboard do it
        for name in data.get("edited") or []:  # a document changed where it's open, unsaved
            self.audit.add("wrote", f"Changed {name}", agent=job.agent_name, detail=job.task[:200])
        if (note := paperwork.notice(job, data)) is not None:  # a check-in or a filled form
            await self.hub.emit(
                "job_ready",
                job_id=job.id,
                agent=job.agent_name,
                files=[],
                changes=[],
                notes=[],
                **note,
            )
            self.history = [
                *self.history[-11:],
                (
                    f"(job {job.id} finished: {answers.for_later(job)})",
                    "(notified the user: " + " ".join(f"{note['title']}. {note['body']}".split()) + ")",
                ),
            ]
            self._announce(
                job,
                ok=bool(note.get("ok", True)),
                title=str(note["title"]),
                body=str(note["body"]),
                own_card=True,
            )
            return
        fixed = data.get("fixed") or []
        if job.role == "writer" and job.status == "done" and not fixed and await self._an_email(job):
            return
        files = [str(f) for f in (fixed or job.outputs)]
        if job.role == "writer" and job.status == "done" and files and all(f.lower().endswith(".md") for f in files):
            # Quill's working draft is Markdown; they get a copy under the draft's own name
            # that opens on their PC: Word, or a Google Doc when they have no Word app and
            # Google is connected, or plain text (agents/draft_copy.py).
            from pyxi.agents.doc_looks import ONE_PAGE
            from pyxi.agents.draft_copy import asked_name, hand_over, put_where_asked
            from pyxi.agents.jobs import draft_title

            md = Path(files[0])
            try:
                name = asked_name(job.task) or draft_title(md.read_text(encoding="utf-8"), job.task)
            except OSError:
                name = "Draft"
            files, draft_doc = await hand_over(md, name, getattr(self.connectors, "google", None), one_page=bool(ONE_PAGE.search(job.task)))
            files = await asyncio.to_thread(put_where_asked, files, job.task, str(data.get("beside") or ""))
            job.theirs = [draft_doc] if draft_doc else list(files)
        else:
            draft_doc = ""
        retry = ""  # what Try again on the card would run (only for a job that did nothing)
        # A Google file Ledger edited: its address is a button on the notice, not part of the
        # sentence. Live, the address in the sentence made the notice "too long", so the same
        # words came up a second time on a card beside it.
        link = data.get("link") if job.role in specialists.ROLES else None
        link = draft_doc or link
        if not link and job.role == "browser" and job.status == "done" and getattr(job, "last_url", ""):
            # Where Scout ended up, as a button: "which seats are free?" is answered, and the
            # seat map is one press away. Live: the result was read out with no way to get there.
            link = job.last_url
        shown = job.summary or ""
        if job.role == "documents" and data.get("links"):
            link = str(data["links"][0])
            shown = _LINK_TAIL.sub(
                lambda m: " It's a new file in your Google Drive." if "new file" in m.group(0) else "",
                shown,
            ).strip()
        if job.status == "done":
            for f in files:
                self.audit.add("wrote", f"Saved {Path(f).name}", agent=job.agent_name, detail=f)
        booked = job.kind == "booking" and job.status == "done" and bool(data.get("booked"))
        if booked:
            what = str(data.get("what") or "Your booking")
            when = str(data.get("when") or "").replace("T", " at ")
            where = str(data.get("where") or "")
            code = str(data.get("confirmation") or "")
            title = f"Booked: {what}"[:70]
            body = (
                " ".join(
                    x
                    for x in (
                        f"{when}." if when else "",
                        f"{where}." if where else "",
                        f"Confirmation {code}." if code else "",
                    )
                    if x
                )
                or (job.summary or "Done.")[:220]
            )
            actions = ["calendar"]
        elif job.status == "done" and data.get("requested"):
            # A request form (a clinic that calls back), not a booking: it went in, but
            # nothing is fixed until they confirm. Said so, and not to send it twice.
            what = str(data.get("what") or "")
            title = (f"Request sent: {what}" if what else "Your request went in")[:70]
            said = str(data.get("confirmation") or "")
            body = (
                (f'The page said: "{said}" ' if said else "")
                + "They will contact you to confirm. No need to send it again."
            )[:240]
            actions = []
        elif job.status == "done" and fixed:
            names = ", ".join(Path(f).name for f in fixed)
            n = int(data.get("count") or len(data.get("changes") or []))
            if all("(corrections by Pyxi)" in Path(f).name for f in fixed):
                # A scan has no text in it to change: what Quill made is the list of
                # corrections, not a fixed file. (A typed PDF comes back as a fixed Word copy.)
                title = "Corrections for your PDF"
                body = (
                    f"It's a scan, so there is no text in it to change: the corrections to "
                    f"make are listed in {names}. The PDF itself is unchanged."
                )
            else:
                title = "Your document is fixed"
                # A PDF comes back as Word: said, so the new file's type is no surprise.
                copy = ", a Word copy of your PDF" if data.get("from_pdf") else ""
                # (Counted by paragraph: live, 25 December, a letter with twelve mistakes put
                # right in three paragraphs was told as "3 fixes".)
                body = f"{n} paragraph{'s' if n != 1 else ''} corrected in {names}{copy}. The original is untouched."
                if added := [str(c)[7:] for c in data.get("changes") or [] if str(c).startswith("Added: ")]:
                    # Live: an answer written into an assignment was told as "1 fix".
                    more = f" and {n - len(added)} fix{'es' if n - len(added) != 1 else ''}" if n > len(added) else ""
                    title = "Written in for you"
                    body = f"Added {', '.join(added)[:140]}{more}, in {names}{copy}. The original is untouched."
                if data.get("title"):  # a paper laid out (agents/papers.py)
                    title, body = str(data["title"]), str(data.get("body") or body)
            actions = ["open", "folder"]
            if any(came_by_mail(f) for f in job.files):
                actions.append("send_back")
        elif job.status == "done":
            title = f"{job.agent_name} finished"
            # Two whole sentences (a line of a list is one), or as much of them as the notice
            # holds. Not "speech chunks": those break one long sentence at a comma, so a
            # result of a single sentence counted as cut, and the same words went up again
            # on a card.
            body = clip(" ".join(whole_sentences(shown)[:2]), 320) if shown.strip() else "Done."
            if job.role == "writer":
                title, body = "Your draft is ready", clip(job.summary or "", 220)
                from pyxi.companion import claims

                if left := len(set(claims.left_open(job.summary or ""))):
                    body = clip(f"{left} thing{'' if left == 1 else 's'} in [brackets] {'is' if left == 1 else 'are'} yours to fill in. " + re.sub(r"(?m)^#+\s*", "", job.summary or ""), 220)
                if draft_doc:
                    body = clip(f"It's a new Google Doc in your Drive. {job.summary or ''}", 220)
            elif job.role == "documents" and data.get("new_look"):
                title = "Your deck has a new look" if data.get("slides") else "Your file has a new look"
            elif job.role == "documents" and data.get("slides"):
                title = "Your deck is ready"  # a deck Ledger built (agents/deck_build.py)
            actions = (["open"] if files else []) + (
                ["walkthrough"] if job.role == "browser" else []
            )
        elif (
            job.status == "failed"
            and (mend := plainwords.action_for(job.summary))
            # Try again only where the job did nothing before it failed (job_untouched).
            and (mend != plainwords.RETRY or (retry := self.job_retry(job)))
        ):
            # Not a dead end: the card carries the button that mends it.
            title = plainwords.title_for(job.summary) or f"{job.agent_name} couldn't finish"
            body, actions = job.summary, [mend]
            await self.account.noticed(body)  # the trial, the plan, the allowance: Settings too
            if job.summary == GOOGLE_EXPIRED:
                self.connectors.google.expired = True
                await self.hub.emit("connectors", connectors=self.connectors.statuses())
        else:
            title = f"{job.agent_name} couldn't finish"
            body = clip(job.summary or job.status, 220)
            actions = []
        turned_away = job.status == "failed" and job.role == "browser" and plainwords.shut_out(job.summary)
        if turned_away:
            # A bot check turned Scout away. Not a dead end: their own browser gets through.
            # Live: Expedia blocked Scout, and the card ended on "wait a while, then try again".
            tabs = getattr(self, "browser", None)
            there = bool(tabs is not None and tabs.connected)
            actions = ["own_tab" if there else "browser_setup"]
            body = plainwords.SHUT_OUT_TAB if there else plainwords.SHUT_OUT_SETUP
        if job.role in specialists.ROLES and data.get("title"):  # a specialist's own card
            title, body = str(data["title"])[:70], str(data.get("body") or body)[:300]
            actions = [str(a) for a in data.get("actions") or actions]
        if job.status == "done" and (also := str(job.params.get("also") or "")):
            body = f"{body} {also}"  # a figure remembered from before is in it: never without a word
        own_card = booked or bool(files) or (job.role in specialists.ROLES and bool(data.get("title")))
        # One place for the words. When the whole result goes up on a card (_announce), the
        # notice beside it is the title and the first sentence, not the same paragraph again.
        first = next(iter(whole_sentences(shown)), "")
        # A job a site turned away says its one plain line and shows its button: not Scout's
        # own account of the bot check on a second card.
        on_card = False if turned_away else self._gets_card(job, body, shown, own_card)
        from pyxi.agents.jobs import said_once

        # The notice says a thing once. Live, 1 December: "Formatted A1:F1 on Sheet1." and,
        # as the list under it, "Formatted A1:F1 on Sheet1": Ledger's sentence is made of
        # its list of edits, so a short job's list was the sentence over again.
        noticed, listed = said_once(
            title, clip(first, 160) if on_card and first else body, (data.get("changes") or [])[:8]
        )
        await self._will_open(files)
        await self.hub.emit(
            "job_ready",
            job_id=job.id,
            agent=job.agent_name,
            ok=job.status == "done",
            title=title,
            body=noticed,
            files=files,
            changes=listed,
            notes=(data.get("notes") or [])[:3],
            actions=[*actions, "link"] if link and "link" not in actions else actions,
            retry=retry if plainwords.RETRY in actions else None,
            link=link,
            calendar=(
                f"Add this booking to my Google Calendar, with a reminder the day before: {title}. {body}"
                f" Address: {data.get('address') or data.get('where') or ''}"
                if booked
                else None
            ),
        )
        # The model still gets the full result (file paths included) for "send it back", and
        # every item of a long one for "what did Scout find?".
        self.history = [
            *self.history[-11:],
            (
                f"(job {job.id} finished: {answers.for_later(job)})",
                "(notified the user: " + " ".join(f"{title}. {body}".split()) + ")",
            ),
        ]
        self._announce(
            job, ok=job.status == "done", title=title, body=body, own_card=own_card, whole=shown
        )
        if job.role in specialists.ROLES:  # reminders, check-ins, the next monthly summary
            await specialists.after_job(self, job)

    async def _an_email(self, job: Job) -> bool:
        """A finished email is for pasting: it is copied and shown whole, like a short one Pyxi
        writes itself, never handed over as a Word file unless they asked for a file."""
        from pyxi.agents.jobs import an_email

        text = an_email(job.summary or "")
        said = str((job.params or {}).get("said") or "") or job.task
        if not text or re.search(r"(?i)\b(?:word|docx?|document|pdf|file|google docs?|save (?:it|this)|folder)\b", said):
            return False
        await self.hub.emit("action", kind="copy", value=text)
        await self.hub.emit("answer", card=answers.written(text))
        self.history = [
            *self.history[-11:],
            (f"(job {job.id} finished: {answers.for_later(job)})", "(the email was copied and shown to the user on a card)"),
        ]
        self._announce(job, ok=True, title="Your email is ready", body="It's copied, ready to paste.", own_card=True)
        return True

    async def google_expired_card(self) -> None:
        """The card that mends an expired Google sign-in: one button, which opens Google's own
        sign-in page. Settings shows the same button from now on."""
        self.connectors.google.expired = True
        await self.hub.emit("connectors", connectors=self.connectors.statuses())
        await self.hub.emit(
            "job_ready",
            job_id="google-sign-in",
            agent="Pyxi",
            ok=False,
            title="Sign in to Google again",
            body=GOOGLE_EXPIRED,
            files=[],
            changes=[],
            notes=[],
            actions=["google"],
            link=None,
            calendar=None,
        )

    async def google_run_out(self, tool: str) -> str | None:
        """Before anything of Google's is started: if Google has already refused the sign-in
        this session, put up the card that mends it and give the model the line to say. Not
        "Atlas is on it" and a failure half a second later. None when the sign-in is fine."""
        if not getattr(self.connectors.google, "expired", False):
            return None
        await self.google_expired_card()
        return (
            f"{tool}: their Google sign-in has run out, so Pyxi can't reach their Google "
            "account until they sign in again. A card with a Sign in to Google button is on "
            "screen now. Tell them in one short line to press it and then ask again. Don't "
            f"say anyone is working on it, and don't call {tool} again in this reply."
        )

    async def failure_card(
        self, exc: BaseException, job_id: str = "pyxi-problem", *, again: str = ""
    ) -> str:
        """What a failure is, in plain words (plainwords.py). When pressing a button mends
        it, the card with that button goes up as well. Returns the line.

        ``again``: their own words, given only when the request failed before anything was
        done (no tool had run). Then a failure that passes by itself (no internet, the model
        busy, a timeout) gets a card with Try again, which asks exactly those words again."""
        line = friendly_error(exc)
        mend = plainwords.action_for(line)
        if mend == plainwords.RETRY:
            if again.strip():
                what = self.offer_retry(job_id, again, lambda: self.turn(again))
                await self._notify(
                    job_id, ok=False, title="That didn't go through", body=line, retry=what
                )
        elif mend.startswith(plainwords.SETTINGS):
            await self._notify(job_id, ok=False, title="Couldn't do that yet", body=line)
        elif mend == "google":
            if line == GOOGLE_EXPIRED:
                await self.google_expired_card()
            else:
                await self._notify(
                    job_id, ok=False, title=plainwords.title_for(line), body=line, actions=["google"]
                )
        elif (gate := self.account.gate_card(line)) is not None:
            # The trial, the plan, the allowance or the sign-in (pyxi/account.py): the
            # server's own sentence, and the one button that fixes it.
            await self._notify(gate, ok=False, title=plainwords.title_for(line), body=line)
        return line

    async def _tool_failed(self, name: str, exc: BaseException) -> str:
        """A tool that broke mid-turn, as a note for the model. A failure Pyxi knows is given
        in the words to say, and its card (with the button) is already up. Anything else is
        for the model only: live, a raw Google error was read out word for word."""
        if plainwords.explain(exc) is not None:
            line = await self.failure_card(exc)
            mend = plainwords.action_for(line)
            button = (
                " A card with a Sign in to Google button is on screen now: tell them to press it."
                if mend == "google"
                else " A card with the button that fixes it is on screen now: tell them to press it."
                if mend and mend != plainwords.RETRY  # (no Try again once a tool has run)
                else ""
            )
            return (
                f"{name} failed: {line}{button} Tell them that in one short line, in those "
                f"words. Don't say it is being worked on, and don't call {name} again in this reply."
            )
        return (
            f"{name} failed: {hide_secrets(str(exc))[:200] or type(exc).__name__} (That is the "
            "raw error, for you only: never read it out or show it. If calling the tool another "
            "way can't fix it, tell them in plain words that it didn't work and what they can "
            "try instead.)"
        )

    def _gets_card(self, job: Job, body: str, whole: str | None, own_card: bool) -> bool:
        """Does a finished job's result go up on a card as well as on the notice? Only when
        the notice really had to cut it (and it has no card of its own, wasn't stopped by
        them, and hasn't been told already)."""
        full = " ".join((job.summary if whole is None else whole or "").split())
        return (
            bool(full)
            and full != " ".join(body.split())
            and not own_card
            and job.status != "stopped"
            and job.id not in getattr(self, "_told_jobs", set())
        )

    def _announce(
        self, job: Job, *, ok: bool, title: str, body: str, own_card: bool, whole: str | None = None
    ) -> None:
        """A finished or failed job is told once: the whole result on a card whenever the
        notification had to cut it (a list of nine stays nine), and one short spoken line,
        held until neither Pyxi nor the user is talking. A job they stopped themselves needs
        neither."""
        told = getattr(self, "_told_jobs", None)
        if told is None:
            told = self._told_jobs = set()
        if job.id in told or job.status == "stopped":
            return
        told.add(job.id)
        whole = " ".join((job.summary if whole is None else whole or "").split())
        cut = bool(whole) and whole != " ".join(body.split())
        card = None
        if cut and not own_card:
            generic = title in (f"{job.agent_name} finished", f"{job.agent_name} couldn't finish")
            card = result_card(
                job.agent_name, job.summary, ok=ok, title="" if generic else title
            )
            self._spawn(answers.show(self, card))
        from pyxi.agents.jobs import made_line

        # Said with record=False (it is no part of a turn), which skips the scrub: done here.
        line = hide_secrets(
            answers.spoken_line(
                job.agent_name,
                ok=ok,
                title=title,
                summary=job.summary,
                on_card=card is not None,
                role=job.role,
                # What it made and where it is, from the job's own record: one sentence.
                made=made_line(job) if ok else "",
            )
        )
        if not hasattr(self, "_results_waiting"):
            self._results_waiting = []
        since = self._turn_id
        ended = time.monotonic()
        fresh = fresh_for(job, ok=ok)

        async def tell() -> None:
            said = await self._result_in_words(job, line) if ok else line
            # Its own entry, so a batch that tells it marks it told (_say_when_free).
            entry = {"line": said, "agent": job.agent_name, "ok": ok, "ended": ended, "fresh": fresh, "told": False}
            self._results_waiting.append(entry)
            await self._say_when_free(
                said, about=job.agent_name, since=since, result=f"{title} {body} {job.summary}",
                ended=ended, fresh=fresh, entry=entry,
            )

        self._spawn(tell())

    async def _result_in_words(self, job: Job, plain: str) -> str:
        """A finished job told the way a person would tell it, in one short sentence: what is
        now true and where to find it. Written by the chat model from the job's own record,
        and kept only when it says nothing the record does not.

        Live, 2 December: a new deck in Google Slides was announced as "Set the title text
        on slide 1, and 4 more changes." The record (``plain``) is said when the model is
        not to hand, slow, or writes something the record does not hold."""
        if job.role not in answers.DOERS or not isinstance(self.llm, StreamingChat):
            return plain
        record = " ".join(str(x) for x in (job.task, job.summary, plain) if x)[:1600]
        ask = (
            f"{job.agent_name}, a teammate of Pyxi's, just finished work the user asked for.\n"
            f"What they asked: {str(job.task)[:600]}\nWhat the job reports: {str(job.summary)[:700]}\n\n"
            "Write the one sentence Pyxi says out loud now, the way a sharp, warm friend would "
            "tell them: what is ready and where to find it. Under 18 words. Plain words: no cell "
            "ranges, no counts of edits, no 'Done', 'Okay' or 'I', no file paths, no web "
            "addresses, no em dashes. Only facts from the lines above. Name only what the job "
            "reports was made: when it made something other than what they asked (a table for a "
            "chart, say), name what it made. Reply with the sentence alone."
        )
        try:
            response = await asyncio.wait_for(
                self.llm.complete(system="You write one spoken sentence.", messages=[Message("user", [TextPart(ask)])], max_tokens=60),
                RESULT_WORDS_S,
            )
        except Exception:
            log.info("the result's sentence wasn't written; saying the record", exc_info=True)
            return plain
        self.turns.add_spend("result_line", getattr(response.usage, "cost_usd", 0.0) or 0.0)
        said = " ".join(str(getattr(response, "text", "") or "").split()).strip().strip('"')
        made = " ".join(str(x) for x in (job.summary, plain) if x)
        return said if result_words_ok(said, record, made) else plain

    def _talking(self) -> bool:
        """Is anyone mid-sentence: a turn under way, the user speaking, or Pyxi's voice still
        playing?"""
        return (
            self._lock.locked()
            or self.state in ("listening", "transcribing")
            or time.monotonic() < self._dictating_until
            or (self._speech is not None and not self._speech.done())
            or time.monotonic() < self._talking_until
        )

    # How long nobody may have spoken before a background line starts, once someone has.
    QUIET_BEFORE_SPEAKING_S = 2.5

    async def _say_when_free(
        self,
        line: str,
        about: str = "",
        since: str = "",
        result: str = "",
        *,
        ended: float = 0.0,
        fresh: float = 0.0,
        entry: dict[str, Any] | None = None,
    ) -> None:
        """Say a background line once the floor is free. If they press talk while it is being
        voiced it is cut off unheard, so it waits its turn once more (two tries, then the
        card and the notification have to do). If they asked in the meantime and that answer
        already gave this job's result ("Scout's back: the GLADOM is the best value."), it has
        been told; the teammate's name alone ("Scout's on the flights.", a new job) is not
        that. ``since``: the turn that was the latest one when the work ended. ``result``:
        the job's own words (its title, notification and summary).

        After anyone has been talking it waits for a real silence, not the first gap. Live:
        the founder pressed talk as a job's line began, paused mid-sentence, and the line came
        back in the pause, and again: "Just when I'm talking, don't talk."

        ``ended`` and ``fresh``: when the job ended, and for how long its line is still news
        (fresh_for). A line that waited longer is not said: the notice and the card have it.
        Live, 3 December: the founder kept asking for sheet and doc edits, each done in two
        seconds, and five minutes later Pyxi said "Your new total column is ready on the
        sales sheet" out of nowhere: "Why are you talking? I'm not asking you anything."

        ``entry``: a finished job's place in ``_results_waiting`` (_announce). Results that
        wait together are said together, once, and every entry so told is marked told."""
        try:
            await self._say_when_free_once(line, about, since, result, ended=ended, fresh=fresh, entry=entry)
        finally:
            # Told, old news, quiet, timed out or cancelled: it no longer waits. Live, 3
            # December: an entry left behind (or taken by a batch) let its task say its own
            # line after the batch's.
            if entry is not None:
                waiting = getattr(self, "_results_waiting", [])
                self._results_waiting = [w for w in waiting if w is not entry]

    async def _say_when_free_once(
        self,
        line: str,
        about: str,
        since: str,
        result: str,
        *,
        ended: float,
        fresh: float,
        entry: dict[str, Any] | None,
    ) -> None:
        """_say_when_free's work; the caller takes ``entry`` off the waiting list after."""
        if self._quiet():
            return  # they asked her not to talk: the notice and the card carry it
        tri = getattr(self, "triage", None)
        if tri is not None:
            # Sorted first: a line they don't want is never said, and in quiet hours it
            # waits, card and all, until they're over (tell_held).
            decision = tri.decide(" ".join([line, about, result]))
            if decision == "silent":
                log.info("not saying %r: they asked not to hear about it", line[:80])
                return
            if decision == "later":
                log.info("holding %r for after quiet hours", line[:80])
                tri.hold(line)
                return
        batch: list[dict[str, Any]] = []
        voiced_in = ""  # the turn that was the latest when the line was cut off
        for attempt in range(2):
            quiet, talked = 0.0, attempt > 0
            for _ in range(2400):  # ten minutes at most
                if self._talking():
                    quiet, talked = 0.0, True
                elif quiet >= (self.QUIET_BEFORE_SPEAKING_S if talked else 0.0):
                    break
                else:
                    quiet += 0.25
                await asyncio.sleep(0.25)
            else:
                return  # they never stopped: the card and the notification have to do
            if entry is not None and entry.get("told") and not batch:
                return  # told with the others, while this one waited
            if attempt and (self._quiet() or (self._turn_id != voiced_in and stops_talk(self._user_text or ""))):
                return  # what cut it off was "stop" or "be quiet": not said again
            now = time.monotonic()
            if len(batch) < 2 and fresh and now - ended > fresh:
                log.info("not saying %s's result: it waited %.0fs, it's old news", about, now - ended)
                return
            if (
                len(batch) < 2
                and about
                and self._turn_id != since
                and told_already(" ".join(self._said), about, result)
            ):
                return
            if batch:
                # Said once and cut off: said again only for the results that are still news.
                batch = [w for w in batch if still_news(w, now)]
                if not batch:
                    return
                line = batch[0]["line"] if len(batch) == 1 else results_together(batch)
            elif entry is not None:
                # Results that waited together are told together. Live, 1 December: three
                # sheet jobs ended while they were asking about dinner, and when the floor was
                # free Pyxi read out three results in a row. Live, 3 December: the batch said
                # "Ledger finished both. They're on the cards." and then each job said its own
                # line as well: every entry in the batch is marked told, and its task stops.
                waiting = getattr(self, "_results_waiting", [])
                batch = [entry] + [
                    w for w in waiting if w is not entry and not w.get("told") and still_news(w, now)
                ]
                for w in batch:
                    w["told"] = True
                if len(batch) > 1:
                    line = results_together(batch)
            gen, voiced_in = self._speech_gen, self._turn_id
            await self.say_line(line, record=False)
            if gen == self._speech_gen:
                return

    # ================================================================== misc
    def _spawn(self, coro: Any) -> None:
        apart = copy_context()
        apart.run(TURN.set, "")  # background work: its cards don't hold up a turn (_card_in_the_way)
        task = asyncio.get_running_loop().create_task(coro, context=apart)
        self._bg.add(task)

        def done(t: asyncio.Task[Any]) -> None:
            self._bg.discard(t)
            if not t.cancelled() and (exc := t.exception()):
                log.error("background task failed", exc_info=exc)

        task.add_done_callback(done)

    def _reply_language(self) -> str:
        # Their own words first: typed, there is no voice to go by, and the ear can be wrong (live, 25
        # December: Bangla was heard as Bangla, and answered out loud in English).
        if written := language_of(getattr(self, "_user_text", "") or ""):
            return written
        studio = self.studio
        if not studio:
            return ""
        code = (
            studio.prefs.language if studio.prefs.language != "auto" else studio.detected_language
        )
        return "" if code == "en" else LANGUAGES.get(code, code)

    @property
    def studio(self) -> VoiceStudio | None:
        primary = getattr(self.tts, "primary", self.tts)
        return primary if isinstance(primary, VoiceStudio) else None

    def public_state(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "agents": [a.model_dump() for a in self.registry.all()],
            "jobs": [j.model_dump(mode="json") for j in self.jobs.recent(20)],
            "spent_today": round(self.turns.spent_today(), 4),
            "daily_budget": self.settings.budget.daily_cost_usd,
            "model": self.settings.brain_model,
            "local_mode": self.settings.local_mode,
            "tts": self.studio.engine_name if self.studio else self.tts.name,
            "voice": self.studio.public() if self.studio else None,
            "privacy_paused": self.screen.paused,
            "ambient_memory": self.settings.screen.ambient_memory,
            "keep_screenshots": self.settings.screen.keep_screenshots,
        }


def dumps(obj: Any) -> str:
    return json.dumps(obj, default=str)


_FILLER = re.compile(
    r"^(sure|okay|ok|alright|great question|good question|there you go|here you go|"
    r"let me show you|let me draw (that|it)|here'?s how|watch this)\b[^.!?]*[.!?]?\s*$",
    re.IGNORECASE,
)


# Tools whose notes are advice for next time, not a problem worth another round.
# "Open YouTube", "go to my bank": opening it is the whole request, nothing to answer after.
_JUST_OPEN = re.compile(
    r"^\W*(hey,? )?(pyxi,? )?(can you |could you |please )?(open|go to|launch|start|bring up|pull up)\b"
    r"(?!.*\b(and|then|find|which|what|best|show me|tell me)\b)",
    re.I,
)
# Tools that start work which finishes later (the notification says how it went).
# "Done", "that's the first one", "now you": what people say when they've shown Ditto one.
_DONE_SHOWING = re.compile(
    r"(?i)^\W*(?:(?:ok|okay|right|so|alright|yes|yeah)[,.]?\s+)*(?:i'?m\s+)?(?:done|finished|that'?s (?:the first one|one|it|done)|"
    r"now you(?: do (?:it|the rest))?|your turn|there you go|that one'?s done)\b[^?]{0,60}$"
)


_MULTI_SCREEN_NOTE = (
    "The screenshot is of the screen marked above; the list is every screen. Never say you "
    "can only see one screen, and never mention 'the list' or 'the shot': just say what's there. "
    "To see another screen properly, look_again with screen set to it (once: then answer from "
    "the new screenshot). To move or lay out windows on a particular screen, arrange_windows "
    "takes screen ('left', 'middle', 'right'). To play or pause what's on a particular screen "
    "('play the song on my middle screen'), quick_action screen_playpause with value 'middle': "
    "never the mouse for that."
)


# Words from a turn they talked over are carried into their next turn only this soon after.
_CARRY_S = 90.0
# Asked about all of what is open: summarise it, explain it, go through it, check it.
_WHOLE_ASK = re.compile(
    r"(?i)\b(?:summar(?:y|ise|ize|ies)|sum (?:it|this|that) up|tl;?dr|gist|recap|"
    r"explain|go (?:through|over)|read (?:through|it|this|that|all|everything|the (?:whole|entire))|"
    r"entire|whole|everything (?:it|he|she|they|gpt|chatgpt) (?:said|says|wrote|gave)|"
    r"key points|main points|break (?:it|this|that) down|what (?:does|did) (?:it|this|that|he|she|they|\w+) "
    r"(?:say|write|give|mean)|what is (?:it|this|that) (?:about|saying)|review|proofread|"
    r"(?:check|look) (?:it|this|that) (?:over|for)|analy[sz]e|critique|feedback on|"
    # Live sweep, 17 Dec: "how many words is this document?" went to the spreadsheet tool.
    r"how many (?:words|characters|paragraphs|pages)|word count|how long is (?:it|this|that))\b"
)
WHOLE_MIN_CHARS = 600


def words_in(text: str) -> int:
    """Words as a word processor counts them: runs of letters or digits."""
    return len(re.findall(r"[\w'\u2019-]+", text or ""))

WHOLE_MAX_CHARS = 40_000
WRITTEN_CHARS = 80  # text this long, copied, is a piece of writing and not a code or a link


async def _nothing() -> list[Any]:
    return []


CARD_TOOLS = frozenset({"explain_on_screen", "explain_on_picture", "show_answer", "show_places"})
# "Don't talk": kept to, for this long or until they say she can talk again. Live, three times
# in one evening: "Stop, stop. Don't talk. You're still talking too much", "It's done. Just
# don't talk", and "Why are you talking? I don't want you to talk", which was answered
# "Hmm, I'm not sure what to say to that."
QUIET_FOR_S = 30 * 60.0
_ASKS_QUIET = re.compile(
    r"(?i)\b(?:(?:don'?t|do not|stop|no more|quit|without) (?:talk|speak|narrat|explain)\w*|"
    r"be quiet|shut up|hush|too much talk\w*|talk\w* (?:too much|so much)|talk less|less talk\w*|"
    r"why are you (?:still )?talking|(?:don'?t|do not) (?:want|need) you to (?:talk|speak)|"
    r"quiet,? please|stay (?:quiet|silent)|keep quiet|silent mode|mute yourself|zip it)\b"
)
# Quiet said with a "not" in front of it is the opposite. Live, 12 November: "Bro, start
# talking. You don't have to stay quiet. Just find me this thing now" was heard as "stay
# quiet": she muted herself again and the thing was never looked for.
_NOT_QUIET = (
    r"(?:(?:(?:don'?t|do not|no) (?:have|need) to|no need to|(?:don'?t|do not)) (?:be|stay|keep|remain)|"
    r"stop being|why (?:are you|you|so))(?: so| being| that)? (?:quiet|silent)"
)
_UNQUIET = re.compile(rf"(?i)\b{_NOT_QUIET}\b")
_TALK_AGAIN = re.compile(
    r"(?i)\b(?:you (?:can|may) (?:talk|speak)|(?:talk|speak) (?:again|to me|now|up|out loud|normally)|"
    r"unmute|start (?:talking|speaking)|use your voice|i want (?:you )?to hear you|"
    r"say (?:something|it out loud)|(?:can'?t|cannot) hear you|"
    r"why aren'?t you (?:talking|speaking|answering|saying anything)|"
    rf"{_NOT_QUIET})\b"
)
_ADDRESSING = frozenset(["bro", "please", "pyxi", "hey", "just", "come", "on", "man", "dude", "and", "but"])


def asks_quiet(text: str) -> bool:
    """Do these words tell her not to talk? ("You don't have to stay quiet" does not.)"""
    return bool(_ASKS_QUIET.search(_UNQUIET.sub(" ", text)))


def asks_voice(text: str) -> bool:
    """Do these words give her voice back? Not when they also tell her to be quiet ("don't
    talk until I say you can talk again")."""
    return bool(_TALK_AGAIN.search(text)) and not asks_quiet(text)


def more_than_voice(text: str) -> bool:
    """Is there a request in these words beside "you can talk again"? Then the turn goes on
    to it, with her voice, where it used to end at "Okay"."""
    rest = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s and not _TALK_AGAIN.search(s)]
    words = [
        w for s in rest for w in re.findall(r"[a-z']+", s.lower())
        if w not in _ONLY_POLITE and w not in _ADDRESSING
    ]  # fmt: skip
    return len(words) >= 3
# Words that are only thanks, or only "I heard you": nothing in them asks for anything.
_ONLY_POLITE = frozenset(
    ["ok", "okay", "thanks", "thank", "you", "so", "much", "very", "a", "lot", "pyxi", "for", "your", "the", "help", "that", "that's", "thats", "all", "alright", "cool", "great", "perfect", "nice", "got", "it", "yeah", "yes", "yep", "good", "job", "beautiful", "awesome", "fine", "sure", "is", "its", "it's", "done", "now", "well", "then", "right", "i", "appreciate", "cheers", "thx"]
)
_A_QUESTION = re.compile(
    r"(?i)\?\s*$|^\W*(?:what|who|where|when|why|how|which|can|could|would|will|do|does|did|is|are|should)\b"
)
# The same after a comma too: "im still on windows 10, is that a problem".
_QUESTION_IN = re.compile(r"(?i)\?\s*$|(?:^|[,.;:!]\s*)\W*(?:what|who|where|when|why|how|which|do|does|did|is|are|should)\b")
# The words the 3D panel sends when a part of the model is clicked (ObjectPanel.tsx).
_PART_CLICKED = re.compile(r"(?i)^in the .+ model, tell me more about the .+")


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """How much two [x, y, w, h] boxes cover each other: the share of the smaller one, 0..1."""
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / max(1, min(a[2] * a[3], b[2] * b[3]))


_SCREEN_MARKS = {"explain_on_screen", "point", "circle", "highlight", "arrow"}
# The end of Ledger's summary for a Google file: where it is, as an address.
_LINK_TAIL = re.compile(
    r"\s*(?:Edited in Google \([^)]*\)|It's a new file in your Google Drive):\s*(?:https?://\S+\s*)+"
)
HALF_SAID_WAIT_S = 1.2  # how long a sentence that stops mid-way waits for its other half
# Ends on a word that cannot end a request, with nothing to close the sentence.
_HALF_SAID = re.compile(
    r"(?i)\b(?:on|in|to|at|of|for|with|from|into|onto|about|by|and|or|but|so|because|then|"
    r"the|a|an|my|your|which|who|where|if|when|while|is|are|was|can|could|would|"
    r"should|will|also)$"
)
_MOUSE_JUST_S = 120.0  # how long after Pyxi's own mouse work a paste there starts with a click
# The longest task the mouse and keyboard are given. A longer one is refused in words, never
# cut: the hands do a job of some thirty steps, and a brief past this is not one.
HANDS_TASK_CHARS = 2000
OPENED_S = 90.0  # an app opened this lately is what "it" is, while it is still in front
# Where F11 is full screen as people mean it, besides the browsers.
_PLAYERS = {"vlc.exe", "mpc-hc64.exe", "mpc-be64.exe", "video.ui.exe", "microsoft.media.player.exe", "windowsterminal.exe"}
_EMPTIES_CELLS = re.compile(
    r"(?i)\b(?:clear|delet|remov|empt|eras)\w*\b.{0,160}?(?:\bcells?\b|\brange\b|\bcontents?\b|\btable\b|\bdata\b|\brows?\b|\bcolumns?\b|\b[A-Z]{1,2}\d+:[A-Z]{1,2}\d+)"
    r"|\b[A-Z]{1,2}\d+:[A-Z]{1,2}\d+.{0,160}?\b(?:clear|delete|remove|empty|erase)\b"
)
_NOT_CELLS = re.compile(r"(?i)\b(?:chart|pivot|comments?|filter|image|picture|browser tabs?|close|history|cookies|trash|file)\b")

# The longest a dictation is held (the app stops recording at five minutes), with some room.
_DICTATION_S = 330.0
# The longest the words take to be written down and typed after they let go.
_DICTATION_WRITING_S = 90.0
_BACKGROUND_TOOLS = {
    "edit_document",
    "format_assignment",
    "convert_files",
    "delegate",
    "errand",
    "book",
    "use_computer",
    "use_tab",
    "tidy_folder",
    "build_3d_model",
    "model_from_photo",
    "explain_in_3d",
    "subscriptions",
    "returns",
}
# Tools that can say no (a file that isn't there, an account that isn't connected, a card they
# decline): a line said with one waits for its answer, and is dropped if the answer is no.
_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def only_polite(text: str) -> str | None:
    """'thanks' when the words are only thanks, 'heard' when they are only "okay, got it",
    None when anything in them asks for something."""
    words = re.findall(r"[a-z']+", (text or "").lower())
    if not words or len(words) > 12 or "?" in text or any(w not in _ONLY_POLITE for w in words):
        return None
    if any(w in ("thanks", "thank", "thx", "cheers", "appreciate") for w in words):
        return "thanks"
    return "heard"


# Said in the middle of a walk-through, these are "I did it, what's next": the step is taken
# as done and the next one comes. Live, "Done." after a scroll step was taken for "okay, got
# it" (which asks for nothing), answered with nothing, and ended the walk-through in silence.
_STEP_SAID_LEAD = r"(?:(?:ok(?:ay)?|alright|all\s+right|yeah|yes|yep|yup|well|so|and|now|right|hey|pyxi)\W+)*"
_STEP_SAID_ONE = (
    r"(?:(?:all\s+)?done|finished|did\s+(?:it|that|this)"
    r"|i(?:'ve|\s+have)?\s+(?:just\s+)?(?:done|did|clicked|pressed|typed|scrolled|opened|selected|found|pasted|entered)"
    r"(?:\s+(?:it|that|this|them|there|down|up|on\s+it))?(?:\s+(?:now|already))?"
    r"|i(?:'?m|\s+am)\s+(?:done|there|here|in)|(?:it'?s|that'?s)\s+(?:done|open|there|on)"
    r"|(?:the\s+)?next(?:\s+(?:step|one))?|what(?:'s|\s+is)?\s+(?:the\s+)?next(?:\s+step)?"
    r"|what\s+now|now\s+what|what\s+then|then\s+what|then|and\s+then|what\s+do\s+i\s+do\s+(?:next|now)"
    r"|carry\s+on|continue|keep\s+going|go\s+on|go\s+ahead|move\s+on"
    r"|got\s+it|ok(?:ay)?|alright|yes|yeah|yep|yup)"
)
_STEP_SAID = re.compile(
    rf"(?i)^\W*{_STEP_SAID_LEAD}{_STEP_SAID_ONE}(?:\W+{_STEP_SAID_LEAD}{_STEP_SAID_ONE})*"
    r"(?:\W+(?:pyxi|now|please))*\W*$"
)


def step_said_done(text: str) -> bool:
    """Are these words, said mid walk-through, only "done", "okay" or "what's next"?"""
    return len(text or "") <= 60 and bool(_STEP_SAID.match(text or ""))


def same_goal(guide: Guide | None, goal: str) -> bool:
    """Is a step asked for in new words still the walk-through under way? Its goal, mostly
    (the model words it a little differently each time)."""
    if guide is None:
        return False
    a, b = (
        {w for w in re.findall(r"[a-z0-9']{3,}", t.lower()) if w not in _SMALL_WORDS}
        for t in (guide.goal, goal)
    )
    return bool(a and b) and len(a & b) / min(len(a), len(b)) >= 0.6


def scroll_words(ctx: ScreenContext, args: dict[str, Any], label: str) -> str:
    """The words a scroll step is scrolling to, to read off the screen whether they are in
    view yet: the quote, else the control's name when it is short enough to be found as it
    is written, else the label when the control's name has it. Empty when there are none.

    They are the thing scrolled TO, never where the scroll starts from: empty too when the
    step's own label names something else ("System page, Recovery below" on the control
    "System"), when a quote comes with an id that is no control on screen (what the step is
    for was not read off this screen at all), or with the id of another control and no
    label to say which is meant. Words that are in view then say nothing about whether the
    scroll is needed (_guide_no, _showing_now)."""
    from pyxi.companion.notes import names_more, same_thing

    quote = str(args.get("quote") or "").strip()
    by_id = str(args.get("element_id") or "").isdigit()
    e = ctx.element(int(args["element_id"])) if by_id else None
    name = (e.name if e else "").strip()
    own = "" if label == "here" or (name and label == name[:40]) else label  # the model's own
    if quote:
        if names_more(own, quote) or (by_id and (e is None or (not own and not same_thing(e, quote)))):
            return ""
        return quote[:60]
    if name and len(name.split()) <= 4:
        return "" if names_more(own, name) else name[:60]
    plain = re.sub(r"\s*\([^)]*\)\s*$", "", label).strip()
    return plain if len(plain) >= 3 and plain.lower() in name.lower() else ""


def guide_step_words(calls: list[dict[str, Any]]) -> str:
    """A guide step said in words, from what the model marked, when it gave no words of its
    own: "Click Advanced startup: Restart now." Empty when this turn marked no step."""
    step = next((c.get("arguments") or {} for c in reversed(calls) if c.get("tool") == "guide"), None)
    if not step:
        return ""
    if step.get("done"):
        return "That's it, you're done."
    label = re.sub(r"\s*\((?:scroll|click|press)[^)]*\)\s*$", "", str(step.get("label") or "").strip()).rstrip(".")
    action = str(step.get("action") or "click")
    text = str(step.get("text") or "").strip()
    if action == "scroll":
        way = str(step.get("direction") or "down")
        return f"Scroll {way} to {label}." if label else f"Scroll {way} a little."
    if action == "press" and text:
        return f"Press {text}."
    if not label:
        return ""
    if action == "type":
        return f"Type {text} in {label}." if text else f"Type in {label}."
    verb = {"double_click": "Double-click", "right_click": "Right-click", "drag": "Drag", "look": "Look at"}
    return f"{verb.get(action, 'Click')} {label}."


def same_errand(old: str, new: str) -> bool:
    """Is the new errand the old one asked again (a corrected name, a changed line)? The same
    words, mostly, and not addressed to someone else. Two different errands stay two."""
    a, b = old.lower(), new.lower()
    to_a, to_b = set(_ADDRESS.findall(a)), set(_ADDRESS.findall(b))
    if (to_a - to_b) and (to_b - to_a):
        return False  # each names an address the other doesn't: two people, two errands
    words_a, words_b = (
        {w for w in re.findall(r"[a-z']{3,}", _ADDRESS.sub(" ", t)[:240]) if w not in _SMALL_WORDS}
        for t in (a, b)
    )
    if not words_a or not words_b:
        return False
    return len(words_a & words_b) / min(len(words_a), len(words_b)) >= 0.6


_SMALL_WORDS = {"the", "and", "for", "from", "with", "that", "this", "his", "her", "their", "you", "your"}


_AUTHUSER = re.compile(r"([?&])authuser=([^&#]+)(&?)")


def _no_made_up_account(url: str, user_text: str, own: set[str]) -> str:
    """A Google address with an account on it, when nobody said that account and it isn't
    theirs: the account is taken off, so Google shows the page for the one they are in (or its
    own chooser). Live: "switch my account to..." was misheard, and Gmail was opened for an
    address the model had put together itself."""
    from urllib.parse import unquote

    m = _AUTHUSER.search(url)
    if not m:
        return url
    account = unquote(m.group(2)).strip().lower()
    if "@" not in account or account in {a.lower() for a in own} or addresscheck.said(account, user_text):
        return url  # a number ("authuser=1"), their own address, or one they said in full
    cut = m.group(1) if m.group(3) else ""
    return (url[: m.start()] + cut + url[m.end() :]).rstrip("?&")


_QUESTION = re.compile(r"(?i)^\W*(?:(?:hey|ok(?:ay)?|so|pyxi|and)\W+)*(?:how (?:do|does|would|to|many|much|is|are)|what(?:'s| is| are| does| was)|who|when|where|why|which)\b")
_TO_HAVE = re.compile(r"(?i)\b(?:cop(?:y|ied)|paste|clipboard|write|draft|make|give me|send|post|reply|respond|caption|message|email|say (?:to|back)|pass ?word|code|command|formula|link|type)\b")


def only_a_question(user_text: str) -> bool:
    """Asked to know something, with nothing in it about having the words to use."""
    return bool(_QUESTION.match(user_text or "")) and not _TO_HAVE.search(user_text)


_LETTER = re.compile(r"(?i)\b(?:write|draft|compose|make|prepare)\b[^.?!]{0,40}\b(?:e-?mail|message|text|dm|note)\b")
_AS_FILE = re.compile(r"(?i)\b(?:word|docx?|document|file|pdf|google|save|template|newsletter|campaign|sequence)\b")


# "Read 'angry client.txt' and write my reply": the reply is a message, whatever it answers.
_REPLY = re.compile(r"(?i)\b(?:write|draft|compose|give me)\b[^.?!]{0,30}\b(?:reply|response|answer)\b(?! (?:key|sheet)s?\b)")
_FILE_NAMES = re.compile(r"""(?i)["'\u201c\u2018][^"'\u201c\u201d\u2018\u2019\n]{1,120}\.\w{2,5}["'\u201d\u2019]|(?:[a-z]:|desktop|documents|downloads)\\[^"'\n,;]*?(?=\s+and\b|[,;.]\s|$)""")


def short_letter(user_text: str) -> bool:
    """An email or message to be written and not as a file."""
    said = _FILE_NAMES.sub(" ", user_text or "")
    return bool(_LETTER.search(said) or _REPLY.search(said)) and not _AS_FILE.search(said)


_SECRET_ASK = re.compile(r"(?i)\b(pass ?word|pass ?phrase|passcode|pin\b|secret)")


def _kept(call: ToolCall, user_text: str) -> dict[str, Any]:
    """A tool call's arguments as they go into the record of the turn. A password Pyxi made
    and copied for them is used, never kept: live, "make a password" left the password itself
    in the turn's record on the PC."""
    args = call.arguments
    if call.name == "quick_action" and args.get("action") == "copy" and _SECRET_ASK.search(user_text):
        return {**args, "value": "(not kept)"}
    return args


# Said while Pyxi is using the mouse: these end that work. Anything else lets it carry on.
# The stop word may follow a few polite words ("you can stop now", "okay, please stop"). Live:
# "You can stop now" was answered "Stopping now" and the mouse carried on, because only a
# sentence that began with the word counted.
# A hands-free session ("Pyxi, stay with me"): started, and ended ("that's all").
# The whole ask, nothing after it: "keep listening to the meeting" is notes, not this.
_SESSION_STARTS = re.compile(
    r"(?i)^\W*(?:(?:hey|ok(?:ay)?)\W+)?(?:pyxi\W+)?(?:(?:can you|could you|please|just|now)\W+)*"
    r"(?:stay with me|keep listening(?: to me)?|(?:go |be )?hands[- ]?free(?: mode)?|"
    r"listen to me until i say [^.?!]{1,30}|stay listening)"
    r"(?:\W+(?:please|for a while|pyxi))*\W*$"
)
_SESSION_ENDS = re.compile(
    r"(?i)^\W*(?:(?:ok(?:ay)?|alright|thanks?|thank you|great|cool)\W+)*(?:pyxi\W+)?"
    r"(?:that'?s all|that is all|that'?ll be all|stop listening|we'?re done|i'?m done|"
    r"(?:good)?bye)(?:\W+(?:thanks?|thank you|pyxi|for now|bye))*\W*$"
)
FOLLOW_UP_S = 8.0  # seconds after Pyxi's last words in which an answer needs no name

_HANDS_OFF = re.compile(
    r"(?i)^\W*(?:(?:hey\s+)?pyxi\W+)?"
    r"(?:(?:ok(?:ay)?|alright|all right|please|just|now|so|yeah|yes|well|you can|you may|you should|"
    r"can you|could you|i said|i want you to|i need you to|that's|that is)\W+)*"
    r"(?:stop|wait|no|nope|don'?t|do not|cancel|hold on|hang on|"
    r"not that|never\s?mind|leave it|pause|enough|quit|hands off|that's wrong|wrong)\b"
)
CAN_REFUSE = {
    "edit_document",
    "format_assignment",
    "convert_files",
    "delegate",
    "book",
    "errand",
    "use_computer",
    "paste_table",
    "quick_action",
    "draw_picture",
    "find_products",
    "find_book",
    "find_food",
    "go_through_list",
    # "Opening a blank sheet on the left" waits for the windows too: a pane that would not
    # open is said as that, not as done and then taken back.
    "arrange_windows",
    # "Working it out from every row." waits for the sheet to be found and read: live, it was
    # said three turns running of a sheet that was never read.
    "ask_sheet",
    # "Scroll up inside the menu." waits for its step to be accepted: live, it was said of a
    # step that was refused, with the words it was hunting for in plain view.
    "guide",
    # Live, 3 December: lines said ahead of work that then said no. Each of these answers
    # "<name>: ..." when it can't (no browser connected, an unknown folder, nothing to fill
    # the form from).
    "use_tab",
    "tidy_folder",
    "fill_form",
    # "Checking your disk now." waits for the command's card: it may be refused (a command
    # Pyxi never runs, a routine asking for a change) or declined, and then nothing ran.
    "run_command",
    # "Clearing it now." waits for their yes, and for the second look that says it helped.
    "fix_pc",
    "undo_pc_fix",
}
LONG_BRIEF_WORDS = 25  # a request this long, started in silence, gets its one line asked for
# The drawing tools of which one request gets one: see the turn loop.
ONE_DRAWING = {"draw_diagram", "sketch_diagram"}
# "Find coffee near me": opening Maps isn't the answer, so Pyxi looks at what opened and
# answers from it. "I said open Gmail, not GL" asks nothing: one model call, not two.
# "Go there AND look for earphones": something to do on the page once it is open.
_SECOND_PART = re.compile(
    r"(?i)\b(?:and|then)\s+(?:then\s+)?(?:look for|look up|search|find|add|click|check|buy|"
    r"order|book|play|sort|filter|type|fill|sign|log|pick|choose|select|scroll|download)\b"
)
# "How are you?", "hope you're well", "what's up": small talk said with a request. Live, "how
# are you? Also open a blank spreadsheet" counted as a question, so the opened sheet was looked
# at and answered from, three rounds and 15 s, and the line that said it was opening was lost.
_SMALL_TALK = re.compile(
    r"(?i)\b(?:hi|hello|hey|yo|good (?:morning|afternoon|evening))\b[,.!]?\s*"
    r"|\b(?:how (?:are|r) (?:you|u)(?: doing)?|how'?s it going|how is everything|how'?s everything|"
    r"how have you been|what'?s up|hope you'?re (?:well|good|doing well))"
    r"(?: (?:today|tonight|this morning|buddy|pyxi))?\s*(?:[.?!,]+\s*|$)"
)


# Pyxi's answer to that small talk: "Doing well, thanks for asking.", "I'm good, thanks!"
_SMALL_REPLY = re.compile(
    r"(?i)^\W*(?:(?:i'?m|all|doing|i'?m doing|all's|everything's)\s+(?:really\s+|pretty\s+)?"
    r"(?:well|good|great|fine)|(?:well|good|great|fine|not bad),?\s+(?:thanks|thank you))\b"
    r"(?:[^.!?\d]{0,40})[.!?]+\s*$"
)


def request_part(text: str) -> str:
    """What they asked for, without the small talk around it ('' when it is only small talk)."""
    rest = _SMALL_TALK.sub(" ", text or "").strip()
    return re.sub(r"(?i)^(?:also|and|so|now|then)\b,?\s*", "", rest) if rest != (text or "").strip() else rest


_WANTS_ANSWER = re.compile(
    r"\b(find|best|which|what|where|who|when|how|show me|tell me|near me|nearby|cheapest|"
    r"compare|reviews?|open now|rating|price|look up|search|check)\b",
    re.I,
)
# Names models sometimes invent for a real tool (from its options), and what they mean.
# Tools that start a teammate's job in the background (see Brain._started_again).
STARTS_A_TEAMMATE = frozenset({"book", "delegate", "find_fares", "errand", "paste_table"})


def opened_already(calls: list[dict[str, Any]], this: dict[str, Any]) -> bool:
    """Has this very app or page been opened earlier in the turn?"""
    how = this.get("arguments") or {}
    if this.get("tool") != "quick_action" or how.get("action") not in ("open_app", "open_url"):
        return False
    same = (how["action"], str(how.get("value") or "").strip().lower())
    return any(
        c is not this and c.get("tool") == "quick_action" and not c.get("outcome")
        and ((a := c.get("arguments") or {}).get("action"), str(a.get("value") or "").strip().lower()) == same
        for c in calls
    )  # fmt: skip


def _start_key(name: str, args: dict[str, Any]) -> str | None:
    """Which teammate job a call starts: one per tool, and per teammate for delegate."""
    if name not in STARTS_A_TEAMMATE:
        return None
    if name == "delegate":
        return f"delegate:{str(args.get('agent') or '').strip().lower()}"
    return name


TOOL_ALIASES: dict[str, tuple[str, dict[str, Any]]] = {
    "explain_on_picture": ("explain_on_screen", {"style": "on_picture"}),
    "explain_picture": ("explain_on_screen", {"style": "on_picture"}),
}
QUIET_NOTES = {"say", "explain_on_screen", "point", "circle", "highlight", "arrow", "remember"}
# Answers that are not a shop pick: once one is up, an earlier pick is no longer "it".
ANOTHER_ANSWER = {"draw_diagram", "sketch_diagram", "show_places", "explain_in_3d"}
# A visual the model drew wrong: the note says what to fix, and it gets one more try.
VISUAL_INVALID = ("SCENE_INVALID", "MODEL_INVALID", "SKETCH_INVALID", "DIAGRAM_INVALID")
THREE_D_TOOLS = {"build_3d_model", "model_from_photo", "edit_3d_model", "explain_in_3d", "explode_view"}
_ASKS_3D = re.compile(
    r"\b(3d|3-d|three[- ]?d|in three dimensions|(build|make|show) (me )?(a |the )?model|render|build (it|this|me|one|a|an|the)|"
    r"cut (it |this )?open|cutaway|cross[- ]section|inside of|show me (the )?inside|what'?s inside|"
    r"take (it )?apart|exploded?|assembl\w*|how (do|to) (i )?(attach|connect|install|fit|plug))",
    re.IGNORECASE,
)
_EDITS_3D = re.compile(
    r"\b(spin|rotate|turn it|zoom|casing|inside|bigger|smaller|again|replay|that part|the model)\b",
    re.IGNORECASE,
)


_COUNTER = re.compile(r"^\s*[\(\[]\d+\+?[\)\]]\s*|^\s*[•●]\s*|\s*[\(\[]\d+\+?[\)\]]\s*$")


def friendly_error(exc: BaseException) -> str:
    """'Google said 400: {"error": ...}' becomes 'Google said the request was invalid.'"""
    text = str(exc)
    # A failure Pyxi knows (the sign-in ran out, the beta allowance is used up, no internet,
    # the file is open elsewhere...) is said one way everywhere, with its next step.
    if (known := plainwords.explain(exc)) is not None:
        return known.line
    if plainwords.is_raw(text):
        # A provider's own words, or Python's: the plain line for them, and nothing of
        # theirs. Live, 1 December: "Google said 400: This operation is not supported for
        # this document..." was read out, and the 400 below used to pass Google's message on.
        return plainwords.for_person(text)
    m = re.search(r'"message":\s*"([^"]{3,140})"', text)
    detail = plainwords.safe_line(m.group(1), "") if m else ""
    service = next((s for s in ("Google", "LinkedIn", "Discord") if s in text), "The service")
    if re.search(r"\b40[13]\b", text):
        return (
            f"{service} says I'm not allowed to do that. Connecting the account again in "
            "Settings may fix it."
        )
    if re.search(r"\b400\b", text):
        return f"{service} rejected the request{f': {detail}' if detail else ''}."
    if re.search(r"\b5\d\d\b|timed? ?out|Timeout", text):
        return f"{service} didn't answer in time. Want me to try again?"
    # Never Python's own words, a path with their Windows name in it, or anything like a key.
    return detail or plainwords.safe_line(text, plainwords.UNKNOWN, 140)


_FILLER_LEAD = re.compile(
    # (Live, 2 December: "Will do. Free and legal for La Liga: ..." for a question, not a job.
    # These only go when a stop or comma ends them: "Of course the bank closes at five" stays.)
    r"^\s*(there you go|here you go|sure thing|sure|okay so|alright|"
    r"(?:will do|absolutely|of course|certainly)(?=\s*[,.!]))\b[,.!]?\s*"
    r"(i(?:'ve| have) done (this|that|it)[.!]?\s*)?",
    re.IGNORECASE,
)


_PROMISE = re.compile(
    r"\b(i'?m|i am|i'?ll|i will|let me|give me a (sec|second|moment))\b[^.!?]{0,60}"
    r"\b(search|searching|look(ing)? (it |that )?up|check(ing)?|dig(ging)?|find(ing)? out|research)"
    # ...or with no "I": "Checking the news on that one.", "Looking it up now."
    r"|^\W*(checking (the|on|that|it|now)|searching|looking (it |that )?(up|into)|digging|"
    r"pulling (it |that )?up|researching)\b",
    re.IGNORECASE,
)


def clip(text: str, limit: int) -> str:
    """At most ``limit`` characters, ending on a whole sentence when one fits, else a whole
    word with an ellipsis: never "the deadline for written n"."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    head = text[:limit]
    end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "))
    if end >= limit // 2:
        return head[: end + 1]
    return head[: head.rfind(" ")].rstrip(",;:") + "…" if " " in head else head


def drop_false_promises(text: str) -> tuple[str, bool]:
    """Sentences like "I'm searching for it now" in a reply that makes no tool call are false:
    nothing is going to happen. Remove them; say whether any were there."""
    kept, promised = [], False
    for s in split_sentences(text):
        if _PROMISE.search(s):
            promised = True
        else:
            kept.append(s)
    return " ".join(kept).strip(), promised


def strip_filler(text: str, name: str = "") -> str:
    """Drop stock openers ("There you go, I have done this.") when there's a real sentence after.
    ``name``: their first name. "Sure, Sam. The post is..." lost its "Sure," and was said "Sam."
    on its own, like a question (live, 17 December): the name goes with its opener. Only
    their name: "Sure, Paris. That's the capital." keeps its answer."""
    rest = _FILLER_LEAD.sub("", text, count=1)
    if rest != text and name.strip():
        rest = re.sub(rf"^\s*{re.escape(name.strip())}\s*[.!?]\s+(?=\S)", "", rest, count=1, flags=re.I)
        if re.fullmatch(rf"\s*{re.escape(name.strip())}\s*[.!?,]*\s*", rest, re.I):
            return text  # nothing after it yet: "Sure, Sam." is whole, "Sam." is not
    return rest[0].upper() + rest[1:] if rest.strip() and rest != text else text


# "On it." and its kin: said once a turn at most.
_ACK = re.compile(r"^\W*(on it|got it|sure thing|on my way)\W*$", re.IGNORECASE)
# Short running commentary on the work ("I'll look at what's on your desktop first.", "Looking up
# your Skyward booking."). Not "I'll check you in 24 hours before...": that's the result.
_NARRATION = re.compile(
    r"^\W*(?:(?:okay|ok|alright),?\s+)?"
    r"(?:(?:i'?ll|i will|let me|i'?m going to)\s+(?:first\s+)?(?:have a\s+|take a\s+)?"
    r"(?:look|check|scan|search|go through|dig|see|pull|grab|read|find)"
    r"(?!\s+(?:you|them|him|her|us)\s+in\b)"
    r"|(?:looking|checking|searching|scanning|digging|going through|pulling)"
    r"\s+(?:up|at|for|through|into|on|your|the)\b)"
    r"[^,;:]{0,70}(?:,\s*then\b[^;:]{0,60})?$",
    re.IGNORECASE,
)


# A bare acknowledgement, varied so it isn't "On it" every time. Plain words a person says, not
# stock phrases ("Roger that", "Aye aye" sounded like a call centre). Pyxi's prompt asks for a
# line that names the job; these only cover the model's bare "On it.".
ACKS = [
    "On it",
    "Got it",
    "Okay",
    "Will do",
]
# The model's own acknowledgement at the start of a line ("On it.", "On it, I'll let you know.").
# English only: a reply in another language keeps its own words.
_ACK_LEAD = re.compile(
    r"^(\W*)(on it|got it|sure thing|will do|roger that|you got it|copy that|on my way)(?=[\s,.!]|$)",
    re.IGNORECASE,
)


_TOOL_TAG = re.compile(r"\[(?:say|[a-z]+_[a-z_]+)\]\s*")
_WORD = re.compile(r"[a-z0-9']+")


# Words that carry no news: a sentence made only of these plus words already said says nothing new.
_PLAIN = set(
    ["a", "an", "the", "and", "or", "but", "so", "then", "now", "just", "also", "too", "very", "really", "okay", "ok", "right", "yes", "no", "not", "it", "its", "it's", "this", "that", "these", "those", "there", "here", "is", "are", "was", "were", "be", "been", "being", "am", "i", "i'm", "i'll", "i've", "me", "my", "you", "your", "you're", "we", "our", "us", "they", "them", "their", "he", "she", "him", "her", "his", "to", "of", "in", "on", "at", "for", "with", "from", "by", "as", "up", "down", "out", "off", "over", "into", "onto", "about", "all", "any", "some", "one", "more", "most", "can", "could", "will", "would", "should", "do", "does", "did", "done", "have", "has", "had", "get", "got", "go", "going", "let", "let's", "make", "made", "what", "which", "who", "when", "where", "how", "why", "if", "already", "still", "again", "sure", "guess", "guessing", "think", "mean", "meant", "way", "bit", "little", "quick", "fresh", "new", "open", "opening", "opened", "up", "coming", "now", "ready", "here"]
)


_MONTHS = {
    "jan": "january", "feb": "february", "mar": "march", "apr": "april", "jun": "june",
    "jul": "july", "aug": "august", "sep": "september", "sept": "september", "oct": "october",
    "nov": "november", "dec": "december",
}
_ORDINAL = re.compile(r"^(\d+)(?:st|nd|rd|th)$")


def _norm(word: str) -> str:
    """'Nov' and 'November', '28th' and '28', "Altman's" and 'Altman' are the same word."""
    if word.endswith("'s"):
        word = word[:-2]
    if m := _ORDINAL.match(word):
        return m.group(1)
    return _MONTHS.get(word, word)


def _content(sentence: str) -> set[str]:
    words = (_norm(w) for w in _WORD.findall(split_markers(sentence)[0].lower()))
    return {w for w in words if w and w not in _PLAIN}


_LOOKING = re.compile(r"(?i)^\W*(?:(?:okay|ok|sure|alright)\W+)?(?:let me (?:look|check|see|take a look|have a look)|(?:looking|checking)(?: now)?|one (?:moment|second|sec)|just a (?:moment|second))\W*$")


# Letters that belong to one language here. Han, Arabic, Cyrillic and Devanagari serve several.
_LETTERS = {"Bengali": "\u0980-\u09ff", "Tamil": "\u0b80-\u0bff", "Telugu": "\u0c00-\u0c7f", "Gujarati": "\u0a80-\u0aff", "Punjabi": "\u0a00-\u0a7f", "Thai": "\u0e00-\u0e7f", "Korean": "\uac00-\ud7af", "Japanese": "\u3040-\u30ff", "Greek": "\u0370-\u03ff", "Hebrew": "\u0590-\u05ff"}


def language_of(text: str) -> str:
    """The language their words are written in, where the letters alone settle it: most of the
    letters, so that a name or a quoted word in another script doesn't turn the whole reply."""
    letters = sum(c.isalpha() for c in text)
    for name, span in _LETTERS.items():
        if letters and 2 * len(re.findall(f"[{span}]", text)) > letters:
            return name
    return ""


def in_their_tongue(text: str, asked: str) -> str:
    """The line said while Pyxi looks, in Bangla to someone who asked in Bangla. Live, 25 December:
    "Let me look." and then the whole answer in Bangla."""
    if re.search(r"[\u0980-\u09ff]", asked) and _LOOKING.match(text or ""):
        return "\u09a6\u09c7\u0996\u099b\u09bf\u0964"
    return text


# Tools that work a sum out: an amount said beside one is a guess until it has answered.
WORKS_OUT = frozenset({"split_bill", "money", "subscriptions", "ask_sheet"})

_FIGURE = re.compile(r"(?i)(\d[\d,.]*\d|\d|\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|thousand|million)\b)[\s-]*([a-z]{3,})?")


def _figures_said(sentence: str, earlier: list[str]) -> bool:
    """A card's point about figures the line before it gave already, in other words. Live, 25
    December: "... 600 saplings, now over five metres tall, with 214 species" and then "Six years on,
    the trees are already over five metres tall. The council counted 214 plant and insect kinds
    there." The point is on the card to be read all the same. A figure of one digit counts as said
    only with the same word after it ("five metres")."""
    if "[note:" not in sentence or not earlier or _TURNS.search(sentence):
        return False
    body = split_markers(sentence)[0]
    lead, comma, rest = body.partition(",")
    if comma and len(lead.split()) <= 4:  # "Six years on, ..."
        body = rest

    def figures(text: str) -> set[tuple[str, str]]:
        found = set()
        for n, unit in _FIGURE.findall(text.lower()):
            n = n.replace(",", "")
            found.add((n, "") if len(re.sub(r"\D", "", n)) >= 2 else (n, unit))
        return found

    mine = figures(body)
    return bool(mine) and mine <= figures(" ".join(earlier))


_SAYS_NO = re.compile(r"(?i)\b(?:no|not|never|none|nothing|neither|nor|cannot)\b|n['\u2019]t\b")


def drop_repeats(text: str, earlier: list[str]) -> str:
    """Say each thing once. A model sometimes writes its line in the reply and again in `say`,
    reworded ("I'll fill the blank sheet..." then "I'll fill the open sheet..."), says it again in
    the next round ("New doc, opening a blank one." then "Got you, opening a new blank doc."), or
    leaks a tool's name ("[say] Ledger can't..."). A sentence is dropped when it mostly repeats one
    sentence already said, or when everything it says (its words that carry meaning) was already
    said this turn. A short line goes too when it is one already said word for word ("Opening
    Settings." twice), or the start line again in other words ("Putting the 5 by 5 table in
    now." then "The table's going in now."); what came of it ("The table is in.") always stays."""
    text = _TOOL_TAG.sub("", text)
    lines = [s for e in earlier for s in split_sentences(e)]
    seen = [set(_WORD.findall(s.lower())) for s in lines]
    said_words: set[str] = set().union(*(_content(s) for e in earlier for s in split_sentences(e)))
    said_parts = [_content(s) for e in earlier for s in split_sentences(e)]
    kept = []
    for sentence in split_sentences(text):
        words = set(_WORD.findall(split_markers(sentence)[0].lower()))
        content = _content(sentence)
        again = (
            len(words) >= 4 and any(len(words & w) / len(words | w) >= 0.6 for w in seen if len(w) >= 4)
        ) or (
            said_words
            and len(content) >= 2
            # all of it said already, or (in a longer sentence) three quarters of it
            and len(content - said_words) <= (len(content) // 4 if len(content) >= 4 else 0)
        ) or (
            # still only "it's under way", about the one thing already named
            len(content) == 1
            and content <= said_words
            and bool(_UNDERWAY.search(sentence))
            and not _SETTLED.search(sentence)
        ) or (bool(words) and words in seen)  # the same line, word for word, however short
        again = again or _figures_said(sentence, earlier)
        if again and words not in seen and _reports(sentence, content - said_words, said_words):
            again = False  # what came of it: "Lowered the brightness..." after "Lowering the..."
        if again and _SAYS_NO.search(sentence) and not any(_SAYS_NO.search(s) and _content(s) & content for s in lines):
            # The opposite in the same words. Live, 25 December: "Looking for the minutes in your Docs
            # folder.", then the line that there were none there was dropped, and the turn ended.
            again = False
        if again:
            marks = " ".join(m.group(0) for m in MARKER.finditer(sentence))
            if marks:
                kept.append(marks)  # the card point or pointer still appears; only the words go
            continue
        # New on the whole, with a part that is not: the part goes, the news stays.
        kept.append(without_restated(sentence, said_parts))
        lines.append(sentence)
        seen.append(words)
        said_words |= content
        said_parts.append(content)
    return " ".join(kept)


# A part of a sentence: up to a comma, a semicolon or a colon.
_PART = re.compile(r"[^,;:]+(?:[,;:]+\s*|$)")
# "..., so this is his own post": the joining word goes with the part it joins on.
_JOINER = re.compile(r"^\s*(?:and|so|but|which means|meaning|that is)\s+", re.IGNORECASE)
# A part that turns it round ("so it is not his own post") says something new with old words.
_TURNS = re.compile(r"\b(?:not|no|never|neither|nor|without|hardly|barely|only|except|unless)\b|n't\b", re.I)
RESTATED_WORDS = 4  # a part this long, with two words that carry meaning, can be a restatement


def without_restated(sentence: str, said: list[set[str]]) -> str:
    """A sentence without the parts of it that say again what one earlier sentence said.

    Live, 13 November: "Facebook is a social feed, and WriteHumanly is a text tool, so they just
    share your screen." and then the card's first point, "On the left, Facebook is a social
    feed, where you see...". And on a post: "this is his own verified post pitching..." and
    then "It's his verified page, posted four hours ago, so this is his own post." Each point
    was new on the whole, so it was said whole, and they heard the opener twice. A part goes
    when every word of it that carries meaning was in ONE sentence already said (words from
    here and there do not make a restatement), and it turns nothing round. What is left has
    to still say something: otherwise the sentence stays as it was written."""
    # A card point arrives as "[note:1] It's a ..., ...": the colon inside the marker split it
    # into "[note:" and "1] It's a ...", and the restated part was never found. Live, 2
    # December: "It's a Sadcasm meme about..." then "It's a Sadcasm meme, the joke being...".
    lead = LEADING_NOTES.match(sentence)
    if lead and lead.end() < len(sentence):
        rest = without_restated(sentence[lead.end() :], said)
        return f"{lead.group(0).strip()} {rest}"
    parts = _PART.findall(sentence)
    if len(parts) < 2 or not said:
        return sentence
    keep: list[str] = []
    marks: list[str] = []
    dropped = False
    for part in parts:
        plain = split_markers(part)[0]
        content = _content(part)
        if (
            len(content) >= 2
            and len(_WORD.findall(plain.lower())) >= RESTATED_WORDS
            and not _TURNS.search(plain)
            and any(content <= earlier for earlier in said)
        ):
            dropped = True
            marks += [m.group(0) for m in MARKER.finditer(part)]  # its mark still draws
            continue
        keep.append(part)
    left = set().union(*(_content(p) for p in keep)) if keep else set()
    if not dropped or len(left) < 2:
        return sentence
    body = "".join(keep).strip()
    if re.match(r"(?i)(?:which|who|whose|where)\b", split_markers(body)[0].strip()):
        # Live, 25 December: "Critics say it takes from old woodland, which stores far more carbon"
        # lost its first part, and "Which stores far more carbon." was said by itself.
        return sentence
    end = sentence.rstrip()[-1:] if sentence.rstrip()[-1:] in ".!?" else "."
    body = body.rstrip(",;: ")
    body = body if body[-1:] in ".!?" else body + end
    lead = LEADING_NOTES.match(body)
    head, tail = (lead.group(0), body[lead.end():]) if lead else ("", body)
    tail = _JOINER.sub("", tail, count=1)
    tail = tail[:1].upper() + tail[1:]
    return " ".join([*marks, f"{head}{tail}"]).strip()


# A line that only says the work is under way: "Putting it in now.", "The table's going in.",
# "Ledger is drawing the pivot.", "A new doc, coming up.", "I'll add it."
_UNDERWAY = re.compile(
    r"^\W*[a-z]{2,}ing\b"
    r"|(?:\b(?:is|are|am)|'s|'re|'m)\s+(?:(?:now|just|already|still)\s+)?"
    r"(?!(?:no|some|any|every)thing\b)[a-z]{2,}ing\b"
    r"|\b(?:coming (?:right )?up|on (?:its|the|their) way|i'?ll|i will|let me)\b",
    re.IGNORECASE,
)
# ...unless it reports how things turned out, which is news.
_SETTLED = re.compile(
    r"\b(?:done|finished|ready|not|no|never|cannot|failed|sorry|but|instead|because|since)\b|n't\b",
    re.IGNORECASE,
)


# "Sent" is what came of "sending": the finished forms that don't follow the pattern.
_DID = {
    "sent": "sending", "made": "making", "built": "building", "wrote": "writing",
    "written": "writing", "found": "finding", "took": "taking", "taken": "taking",
    "ran": "running", "drew": "drawing", "drawn": "drawing", "got": "getting",
    "done": "doing", "did": "doing", "paid": "paying", "gone": "going", "went": "going",
    "began": "beginning", "chose": "choosing", "chosen": "choosing", "kept": "keeping",
    "left": "leaving", "brought": "bringing", "bought": "buying", "shut": "shutting",
}  # fmt: skip


def _doing(word: str) -> set[str]:
    """The "-ing" words this one could be the finished or plain form of: lowered and lower
    give lowering, set gives setting, changed gives changing, sent gives sending."""
    stems = {word}
    if word.endswith("ed"):
        stems |= {word[:-2], word[:-1]}  # lowered -> lower, changed -> change
        if len(word) > 4 and word[-3] == word[-4]:
            stems.add(word[:-3])  # dropped -> drop
    out = {_DID[word]} if word in _DID else set()
    for stem in stems:
        if len(stem) >= 2:
            out |= {f"{stem}ing", f"{stem}{stem[-1]}ing"}
            if stem.endswith("e"):
                out.add(f"{stem[:-1]}ing")
    return out


def _reports(sentence: str, new: set[str], said: set[str]) -> bool:
    """Does this sentence say what came of a job whose start was already said? Its one piece
    of news is then the verb: "lowered" where "lowering" was said, "set" where "setting" was."""
    if _UNDERWAY.search(sentence) and not _SETTLED.search(sentence):
        return False  # still only on its way
    return any(not w.endswith("ing") and _doing(w) & said for w in new)


def told_already(said: str, agent: str, result: str) -> bool:
    """Has a turn's answer already told a finished job? It has to name the teammate and carry
    something of that job's own result. The name alone can be about new work ("Scout's on
    the flights."), which must not swallow the announcement of the job that just ended."""
    if agent.lower() not in said.lower():
        return False
    name = _content(agent)
    words = _content(result) - name
    return len((_content(said) - name) & words) >= min(2, len(words))


# Other ways a line says a job has started: "...now.", "back in a minute", "Scout's on the flights."
_STARTED = re.compile(
    r"\b(?:now|right away|in a (?:sec|second|moment|minute)|back (?:in|with|soon)|off to|on it)\b"
    r"|(?:\bis|'s) on (?:it|the|your|that|those)\b",
    re.IGNORECASE,
)


# Saying it is already done: "Here's Facebook.", "Chrome is open.", "Done.", "All set.",
# "Sure, Facebook in Chrome." Live, 3 December: such a first sentence was voiced before any
# tool had arrived, and only Firefox opened. Short "here's" lines only: "Here's what I found:
# ..." is an answer.
_HERE = re.compile(
    r"(?i)^\W*(?:(?:okay|ok|sure|alright|all right|right|yep|yes)[,.!]?\s+)?"
    r"(?:here'?s|here (?:is|are|comes|you go)|there you go)\b(?!\s+(?:what|how|why|where|who|when)\b)[^:]*$"
)
_SAYS_DONE = re.compile(
    r"(?i)^\W*(?:(?:okay|ok|alright|all right|right|yep|yes)[,.!]?\s+)?(?:all\s+)?(?:done|all set)\b"
    r"|^\W*sure[,!]?\s+[\w.'-]+(?:\s+[\w.'-]+)?\s+(?:in|on)\s+[\w.'-]+(?:\s+[\w.'-]+)?[\s.!]*$"
    r"|\b(?:is|are)\s+(?:now\s+)?(?:open|up)(?:\s+(?:now|for you|(?:in|on)\s+[\w.'-]+(?:\s+[\w.'-]+)?))?[\s.!]*$"
    r"|'s\s+(?:now\s+)?(?:open|up)(?:\s+(?:now|for you|(?:in|on)\s+[\w.'-]+(?:\s+[\w.'-]+)?))?[\s.!]*$"
)


def claims_work(text: str) -> bool:
    """Does this line say a job has started, is about to, or is done ("Putting the table in
    now.", "Scout's on the flights.", "A new doc, coming up.", "Here's Facebook.")? Said with
    a tool that can refuse, such a line waits for the tool's answer. A plain answer ("Real.
    Only the B version hovers.") does not, and starts being spoken as it arrives."""
    return any(
        _UNDERWAY.search(s)
        or _STARTED.search(s)
        or _SAYS_DONE.search(s)
        or (_HERE.search(s) and len(s.split()) <= 8)
        for s in split_sentences(text)
    )


def _verb_forms(verbs: str, *, doing_only: bool = False) -> str:
    """'lower set change' as a regex: lower, lowers, lowering, set, sets, setting, change..."""
    forms = []
    for v in verbs.split():
        stem = v[:-1] if v.endswith("e") else v
        doing = f"{stem}{stem[-1]}?ing"
        forms.append(doing if doing_only else f"{v}s?|{doing}")
    return "|".join(forms)


# Getting somewhere, which opening an app or a page really does...
_GO_VERBS = "open launch start pull bring head go navigate switch"
# ...and doing something there, which it does not.
_DO_VERBS = (
    "set change turn lower raise dim brighten increase decrease reduce mute unmute put add "
    "insert create make build draft write send email reply book schedule cancel delete remove "
    "move rename copy paste type click press scroll close save download upload convert merge "
    "split fill play pause install update fix run arrange snap drop select enable disable "
    "toggle adjust tidy clean organize organise resize crop rotate share post format print "
    "sign attach forward archive unsubscribe order sketch"
)
# "I'll lower the brightness.", "Let me add that row.", "Lowering the brightness now."
_WILL_DO = re.compile(
    r"^\W*(?:(?:okay|ok|alright|right|sure|got it|on it)[,.!]?\s+)?(?:"
    r"(?:i'?ll|i will|i'?m going to|i am going to|let me|i'?m|i am)\s+"
    r"(?:(?:just|now|quickly|go ahead and|going ahead and)\s+)?"
    # ways of talking, not jobs: "I'll put it this way", "let me start with the catch"
    r"(?!put it\b|make (?:sure|it (?:quick|short|simple|easy|clear))\b|go(?:ing)? (?:with|out on)\b|"
    r"start (?:with|by|off)\b|add (?:that|one thing)\b|save you\b|fill you in\b|run you\b|"
    r"drop the\b|play along\b|turn to\b)"
    rf"(?:{_verb_forms(_GO_VERBS + ' ' + _DO_VERBS)})\b"
    r"|(?!putting it\b|making (?:sure|it)\b|turning to\b|running (?:the|through)\b|playing it\b)"
    rf"(?:{_verb_forms('open launch pull bring head navigate switch ' + _DO_VERBS, doing_only=True)})\b)",
    re.IGNORECASE,
)
# "Perseverance coming up, Sam. It's a car-sized rover.", "One jet engine on its way.": the
# thing itself, promised. (Not "your exam is coming up", "there's a sale coming up".)
_COMING_UP = re.compile(
    r"(?i)^(?!.*(?:\b(?:is|are|was|were|be|been|has|have|got|with|any|before)\b|'(?:s|re|ve)\b)[^,.;:]*\b(?:coming|on (?:its|the|their) way))"
    r"[^,.;:]{2,80}?,?\s*\b(?:coming (?:right )?up|on (?:its|the|their) way)(?:\s+(?:now|for you))?\s*(?:[,.!;:]|$)"
)
# "Show me a rover in 3D", "sketch Einstein", "play some jazz": something to put in front of them.
_ASKED_TO_SEE = re.compile(
    r"(?i)\b(?:show|give|get|find|bring|draw|paint|sketch|play|demonstrat\w+|visuali[sz]e|animate|3-?d|diagram|drawing|picture)\b"
)
_SEE_IT = re.compile(r"(?i)\b(?:3-?d|diagram|draw(?:ing)?|sketch|picture)\b")
# "...to lower the brightness", "...and turning it down": more than getting there.
_THEN_DO = re.compile(
    r"\b(?:to|and|then|so i can)\s+(?:(?:i'?ll|then|just)\s+)?"
    rf"(?:{_verb_forms(_DO_VERBS)})\b",
    re.IGNORECASE,
)
_ASKED_TO_DO = re.compile(rf"\b(?:{_verb_forms(_GO_VERBS + ' ' + _DO_VERBS)})\b", re.IGNORECASE)
# "How do I change it?", "What's going on?": a question to answer, not a job to do.
_ASKS_A_QUESTION = re.compile(
    r"^\W*(?:hey,? )?(?:pyxi,? )?(?:how|what|why|who|when|where|which|is|are|was|does|do|did|should)\b",
    re.IGNORECASE,
)
# An offer, a question or a "can't" is not a promise.
_NO_PROMISE = re.compile(
    r"\?\s*$|\b(?:if you|want me to|shall i|should i|would you like|do you want|once you|when "
    r"you|after you|you can|you could|you'll need|you need to|cannot|unable|not able|say the "
    r"word|let me know|tell me)\b|n't\b",
    re.IGNORECASE,
)


# "Opening a blank Google Sheet on the left", "a new tab on the right": something that was not
# there before. ("Your open tabs on the right" is not: "open" there is what they already are.)
_SAYS_OPENING = re.compile(
    r"(?i)\b(?:opening|launching|starting up|i'?ll open|i'?ve opened|i opened|let me open|now open(?:s|ed)?)\b"
    r"|\b(?:a|an|one|another)\s+(?:brand[- ])?(?:new|blank|fresh|empty)\s+"
    r"(?:\w+\s+){0,2}(?:tab|window|sheet|spreadsheet|doc|document|deck|page|file|note)\b"
)


def says_opening(text: str) -> str:
    """The sentence of this line that says something new is being opened, or ''."""
    return next(
        (
            s
            for s in split_sentences(text or "")
            if _SAYS_OPENING.search(s) and not _NO_PROMISE.search(s)
        ),
        "",
    )


def only_arranged(line: str, *, said: bool) -> str:
    """The note for a line that says something is being opened, when arrange_windows only
    moved windows that were already open."""
    lead = f'You told them: "{line}" But' if said else f'Your line "{line}" was not said:'
    return (
        f"{lead} arrange_windows only moved windows that were already open, and nothing new "
        "was opened. Open it now (quick_action open_url, e.g. https://sheets.new for a blank "
        "sheet; quick_action tabs 'new' for a new tab in the browser in front; or "
        "arrange_windows again with that address, an app's name or 'new tab' as the pane), "
        "or tell them plainly, in one short line, what is on each side now. Don't repeat what "
        "you have already said."
    )


def undone_promise(
    said: list[str], calls: list[dict[str, Any]], user_text: str
) -> tuple[str, bool] | None:
    """The line in which Pyxi said it would do something that no tool call this turn carried
    out, and whether something was at least opened. Two shapes only, to stay sure of it:
    nothing was done at all (the request was for an action or for something to look at, and the
    line says "I'll...", "Lowering..." or "One rover, coming up": live, 27 December, the second
    "show me the rover in 3D" got the words of the first and no rover), or the only thing done was opening an app or a page while the line promised
    more than getting there ("Heading to Display to lower the brightness."). Any other tool
    call (a teammate, an errand, a drawing, the mouse) counts as carrying it out."""
    did = [c for c in calls if c.get("tool") != "say" and c.get("tool") not in INFO_TOOLS]
    opened = bool(did)
    if did and all(c.get("tool") in _SCREEN_MARKS for c in did):
        # A mark on it is not a click. Live, 27 December: "Clicking it for you", over a pointer.
        line = "" if _SHOW_WHERE.search(user_text) or any(map(_SAYS_CANT.search, said)) else pressit.says(said)
        return (line, False) if line else None
    if did and all(c.get("tool") == "arrange_windows" for c in did):
        # Windows were only moved about. A line that says something is being opened ("Opening
        # a blank sheet on the left") is true only if a pane was opened by that call.
        if any(c.get("opened") or c.get("outcome") for c in did):
            return None  # something was opened, or it said no and the model has been told
        line = next((found for text in said if (found := says_opening(text))), "")
        return (line, False) if line else None
    # A new tab, a media key or a shortcut gets somewhere too, and is no more the job than
    # opening an app is (Live, 3 December: "open a new tab and search cheap flights", and only
    # the tab opened).
    if any(
        c.get("tool") != "quick_action"
        or (c.get("arguments") or {}).get("action") not in _OPENING_ACTIONS
        for c in did
    ):
        return None
    if opened and _JUST_OPEN.match(request_part(user_text)):
        return None  # opening it was the whole request
    if did and all((c.get("arguments") or {}).get("action") in ("media", "keys") for c in did) and not re.search(
        r"(?i)\b(?:and|then)\b", user_text
    ):
        return None  # "zoom in", "pause it": the key was the whole request
    if not opened:
        asked = _ASKED_TO_DO.search(user_text) or _ASKED_TO_SEE.search(user_text)
        if not asked or (_ASKS_A_QUESTION.match(user_text) and not _SEE_IT.search(user_text)):
            return None  # a chat, not a job: "I'll be honest" promises nothing
    for line in (s for text in said for s in split_sentences(text)):
        if _NO_PROMISE.search(line):
            continue
        if (_THEN_DO if opened else _WILL_DO).search(line) or (not opened and _COMING_UP.search(line)):
            return line, opened
    return None


def said_before(text: str, earlier: list[str]) -> bool:
    """Is all of this `say` something already said this turn, in the same or other words? Then
    the whole call goes. A line with a pointer or note marker never counts: its mark still draws."""
    return bool(earlier and text.strip()) and not drop_repeats(strip_filler(text), earlier).strip()


def vary_ack(text: str, recent: list[str], pick: Any = random.choice) -> str:
    """Swap a stock acknowledgement at the start of what Pyxi says for a fresh one (remembered in
    ``recent``, so the next few differ)."""
    m = _ACK_LEAD.match(text)
    if not m:
        return text
    used = {r.lower() for r in recent}
    ack = pick([a for a in ACKS if a.lower() not in used] or ACKS)
    recent.append(ack)
    del recent[:-3]
    return m.group(1) + ack + text[m.end() :]


# ---------------------------------------------------------------- how much is said
# Live, 12 November: "Pyxi, stop, stop, don't talk. You're talking too much." The prompt asks
# for one or two short sentences; that evening it gave four, five and nine in a turn: a
# thought before every search ("For $30 IEMs I'm looking for a tuned set with real reviews,
# not just a cheap shell with a big bass boost."), a remark between rounds, and answers with
# a second and third choice in them. So the length is no longer only asked for. This is what
# is spoken, whatever was written.
#
# Tools that start work. A line said beside one is about that work: its first sentence.
# A job that worked, with something they still need to hear: a real "but", or a question.
_RESERVATION = re.compile(
    r"(?i)\?|\b(?:but|however|although|except|instead|couldn'?t|can'?t|didn'?t|wasn'?t|won'?t|"
    r"failed|unable|warn\w*|errors?|wrong|mistake|only|not (?:able|sure|found|saved|changed|done))\b"
)
# Saying the work is under way: "On it." as a sentence of its own (not "her name is on it"),
# or a job named as being done right now.
_ON_IT = re.compile(
    r"(?i)^\W*(?:(?:okay|ok|sure|yes|yep|right|got it)[,.!]?\s+)*"
    r"(?:(?:i'?m|i am)\s+)?(?:(?:already|right)\s+)?on it\b[\s.!]*$"
)
_DOING_NOW = re.compile(
    r"(?i)\b(?:doing (?:it|that|this)(?: right)? now|working on (?:it|that|this)\b|"
    r"i'?ll (?:do|get) (?:it|that|this) (?:done )?(?:now|right away)|"
    r"(?:making|changing|fixing|adding|setting|renaming|bolding|formatting|moving|deleting) "
    r"(?:it|that|them|those|the \w+)(?: \w+){0,6} now)\b"
)


def says_on_it(text: str) -> bool:
    """Does this line tell them, in so many words, that Pyxi is doing the job right now? Narrower
    than claims_work on purpose: an answer with "now" in it is not a promise of work."""
    return any(_ON_IT.match(part) or _DOING_NOW.search(part) for part in split_sentences(text or ""))


ACTS = (CAN_REFUSE - {"ask_sheet", "guide", "run_command"}) | {
    "subscriptions", "returns", "fill_form", "check_in_flight", "play_music", "tidy_folder",
    "arrange_windows", "schedule_routine", "travel", "money", "meeting_notes", "make_flashcards",
    "fix_code", "watch_me", "check_prices", "create_agent", "live_notes", "captions",
}  # fmt: skip
_HAS_PRICE = re.compile(r"[$£€]\s?\d|\d\s?(?:dollars|bucks)", re.I)
OPENER_WORDS = 10  # a line said before a lookup: this short, or it is "On it."
# "Where should I eat", "coffee near me", "good places for dinner": answered on the places card.
_ASKS_PLACES = re.compile(
    r"(?i)\b(dinner|lunch|breakfast|brunch|restaurants?|cafes?|coffee|eat|food|cuisines?|"
    r"bars?|pubs?|bakery|bakeries|hotels?|places? (?:to|for|near)|near me|nearby)\b"
)
MAX_MODEL = "anthropic/claude-sonnet-5.5"  # the conversation model on the Max plan (_chat_llm)
SPEAK_AHEAD = 3 # sentences voiced at once: the one to say now and the two after it
ZONE_KEPT_S = 600 # the calendar's time zone is asked of Google once in ten minutes (_now)
WARM_AFTER_S = 55 * 60 # the model's cache lasts an hour from its last read (stream_llm.cache_for)
EARLY_WORDS = 12# a first sentence this short is spoken as it arrives; a longer one waits
_ONE_LINE = re.compile(r"(?i)\bin (?:just )?(?:one|a|a single) (?:short |quick )?(?:line|sentence)\b")  # "what's this about, in one line?"
SAY_LIMIT = {False: (3, 2), True: (6, 5), "aloud": (150, 150)}  # sentences a turn, and of them the answer's
# "Read this whole article out loud to me": the reading is the answer. Live, 25 December: it stopped
# after five sentences with nothing said, and once was told that 223 words were too many.
_ALOUD = re.compile(
    r"(?i)\bread\b.{0,60}\b(?:out loud|aloud|word for word|to me|for me)\b|\bread (?:me|out)\b.{0,30}\b(?:whole|entire|all|full|page|article|chapter|story|letter|essay|text|paragraphs?|poem|recipe)\b|"
    r"\bread (?:the |this )?(?:whole|entire|full)\b.{0,30}\bout\b|পড়ে শোনাও|পড়ে শোনান"
)
_ASKS_LONG = re.compile(
    r"(?i)\b(?:explain|describe|summar(?:y|ise|ize|ies)|tell me (?:more|about|everything|a story|"
    r"how|why|what happened)|(?:walk|talk) me through|read (?:it|this|that|them|me|out)|"
    r"what does (?:it|this|that|he|she|they) say|how (?:do|does|did|can|could|should|would|to)|"
    r"why|what happened|compare|difference|pros and cons|in detail|details|elaborate|go on|"
    # A comparison is two halves: live, 17 December, "is it close to what I've made?" was cut
    # after the half about the other product, and what was said of theirs went unsaid.
    r"(?:close|similar|related|comparable) to|same as|better than|worse than|versus|vs\.?|"
    r"how (?:is|does) (?:it|this|that) (?:differ|compare)|"
    r"teach me|step by step|steps|understand|meaning|what am i looking at|"
    # Live, 2 December: "what's on my screen?" got "It's a Facebook feed." and nothing more,
    # its card's points left unsaid: it asks the same as "what am I looking at".
    r"what(?:'s| is) (?:on|in front of me on) (?:my|the|this) (?:screen|monitor|display)|"
    r"what(?:'s| is| are| does| do) (?:this|that|these|those|it|they)\b[^?.!]{0,40}(?:mean|do|for|about)?)\b"
)


# Said beside a job: where its result went, when that is somewhere they can't see.
_WHERE_PART = re.compile(r"(?i)\b(?:copied|clipboard|paste it|ready to paste|in your downloads|saved (?:it )?(?:to|in))\b")
# Said beside a job that started: the part of the request that is out of reach.
_CANT_PART = re.compile(
    r"(?i)\b(?:can'?t|cannot|couldn'?t|won'?t be able to|not able to|unable to|"
    r"the one (?:part|thing|bit) (?:i|that)|out of (?:my )?reach)\b"
)


def asks_long(text: str) -> bool:
    """Did they ask for something that takes more than two sentences to say?"""
    return bool(_ASKS_LONG.search(text or ""))


# Asked to be told something, as well as to have things done: "download it, tell me what it's
# about, and email me a summary". Not "tell me when it's done" (that is the job's own ending),
# and not "email me a summary" (that is a thing to do).
_ASKS_TOLD = re.compile(
    r"(?i)\b(?:tell|show|give|remind)\s+me\s+(?:(?:again|quickly|briefly|first|also)\s+)?"
    r"(?:what|who|whose|why|how|where|which|whether|if|about|the|a|an|its|their|his|her|your)\b"
    r"|\blet me know\s+(?:what|who|why|how|where|which|whether|if|about)\b"
    r"|\b(?:and|then|also)\s+(?:tell|explain|describe|summari[sz]e)\b(?!\s+(?:it|this|that|them)\s+(?:in|into|to|as)\s+(?:an?\s+)?(?:email|mail|doc|document|sheet|file|note|message)\b)"
    r"|\bwhat(?:'s| is| are| was)?\s+(?:it|this|that|they|he|she)(?:'s| is| are| was)?\s+(?:all\s+)?(?:about|saying|says|say)\b"
    r"|\b(?:read|say) (?:it|this|that|them) (?:out|aloud|to me)\b"
)
_TOLD_LATER = re.compile(r"(?i)\b(?:tell|let) me (?:know )?(?:when|once|as soon as|if (?:it|that|this) (?:fails|breaks))\b")


def asks_told(text: str) -> bool:
    """Did they ask to be told, shown or summarised something (aloud, to them)? Then the spoken
    reply carries it, even when the same thing also goes into an email or a document."""
    text = text or ""
    return bool(_ASKS_TOLD.search(_TOLD_LATER.sub(" ", text)))


# "I can't launch Excel", "I'm not able to open Word from here", "I have no way to start it".
_CANT_OPEN = re.compile(
    r"(?i)\b(?:can'?t|cannot|can not|couldn'?t|am not able to|'m not able to|unable to|"
    r"not able to|have no way (?:to|of)|don'?t have a way to|no way for me to)\s+"
    r"(?:just\s+|actually\s+|really\s+)?(?:launch|open|start|run|bring up|fire up)(?:ing)?\b"
)
# ...unless it is a real "no" from this turn: a file that isn't there, a private app, their say-so.
_REAL_NO = re.compile(r"(?i)\b(?:private|password|locked|permission|isn'?t installed|not installed|said no|declined)\b")


def false_cant(text: str) -> bool:
    """Does this reply turn the job down by saying Pyxi cannot open or launch something?"""
    return any(
        _CANT_OPEN.search(s) and not _REAL_NO.search(s) for s in split_sentences(text or "")
    )


def only_about_the_work(lines: list[str]) -> bool:
    """Is everything in these spoken lines about the work itself (it is starting, it is done,
    where a file went), with nothing that tells them what they asked to be told?"""
    parts = [s for line in lines for s in split_sentences(line)]
    return all(
        _WILL_DO.search(s)
        or _ACK.match(s)
        or _ON_IT.match(s)
        or _TEAMMATE_ON_IT.search(s)
        or _WHERE_IT_WENT.search(s)
        for s in parts
    )


# "Quill's on the summary.", "Scout is off to check."
_TEAMMATE_ON_IT = re.compile(r"(?i)^\W*\w+(?:'s| is) (?:on (?:it|the|your|that|those)|off to)\b")


# "The files are saved in your Documents folder.", "Done.", "It's in your Downloads."
_WHERE_IT_WENT = re.compile(
    r"(?i)^\W*(?:done|all done|finished|sent|saved|downloaded)\b[^,]{0,40}$"
    r"|^[^,;]{0,60}\b(?:is|are|it's|they're|were|was)\s+(?:now\s+)?(?:saved|downloaded|stored|in your|in the)\b[^,;]{0,60}$"
)


def fit_to_say(text: str, kind: str, spoken: dict[str, int], long_form: bool | str) -> tuple[str, int]:
    """What of ``text`` is said, and how many of its sentences that is.

    ``kind`` is what the model is doing in the round the line came in: "lookup" (it is about
    to search or read: the answer isn't known yet, so this is a remark; one short line a
    turn, else "On it."), "action" (it started a job: the line's first sentence), "answer"
    (anything else: two sentences, five when they asked for an explanation). ``spoken``
    counts this turn's sentences so far ("all", and "answer"). The answer's first sentence is
    always said. A sentence that carries a mark for a drawing stays and is not counted."""
    parts = split_sentences(text, max_chars=10_000)
    plain = [i for i, part in enumerate(parts) if not MARKER.search(part)]
    if not plain:
        return text, 0
    most, of_answer = SAY_LIMIT[long_form] if not spoken.get("one") else (1, 1)
    room = most - spoken.get("all", 0)
    if kind == "lookup":
        if spoken.get("all", 0) or room <= 0:
            keep: list[int] = []
        elif len(parts[plain[0]].split()) <= OPENER_WORDS:
            keep = plain[:1]
        else:
            return "On it.", 1
    elif kind == "action":
        keep = plain[:1] if room > 0 or not spoken.get("all", 0) else []
        if keep and len(plain) > 1 and _SMALL_REPLY.match(parts[plain[0]]):
            # "Doing well, thanks for asking. Opening a blank spreadsheet now.": the answer to
            # "how are you?" is not the job's line. Live, only that was said, twice, and what
            # was being done went unsaid.
            keep.append(plain[1])
        # ...and the one part of the request that can't be done, when the line names it: that
        # is not chatter. Live, "the screenshot is the one part I can't take" was cut off a
        # line whose first sentence said the workbook was being built.
        if keep and (cant := next((i for i in plain[1:] if _CANT_PART.search(parts[i])), None)) is not None:
            keep.append(cant)
        # ...and where the result is, when only that says it ("I've copied it, ready to paste"):
        # live, "Here's the first paragraph in French." was all that was said, and nothing showed.
        if keep and not _WHERE_PART.search(parts[keep[0]]) and (
            where := next((i for i in plain[1:] if i not in keep and _WHERE_PART.search(parts[i])), None)
        ) is not None:
            keep.append(where)
    else:
        n = min(of_answer - spoken.get("answer", 0), room)
        if spoken.get("answer", 0) == 0:
            n = max(n, 1)
        keep = plain[: max(n, 0)]
    if len(keep) == len(plain):
        return text, len(keep)
    kept = set(keep)
    return " ".join(part for i, part in enumerate(parts) if i in kept or i not in plain), len(keep)


# Pyxi talking about its own workings: a tool called, a line "already said", a note it was
# given. Live, 17 December: "Getting Netflix cancellation started. The 'Getting Netflix
# cancellation started' line was already said, and the subscriptions tool has been called."
_SELF_TALK = re.compile(
    # Never "function": explaining code, "this function was called with null" is the answer.
    r"\btools?\b[^.!?]{0,40}\b(?:has|have|had|was|were)\s+(?:already\s+)?(?:been\s+)?(?:called|invoked)\b"
    r"|\b(?:called|calling|invoked|invoking)\s+(?:the\s+)?[\w\"' -]{0,30}?\btool\b"
    r"|\b(?:line|sentence|opener)\s+(?:was|has\s+been|is|had\s+been)\s+already\s+(?:been\s+)?(?:said|spoken)\b"
    r"|\balready\s+(?:said|spoken)\s+(?:aloud\s+)?this\s+turn\b"
    r"|\b(?:system\s+(?:note|prompt)|internal\s+(?:note|prompt|instruction))s?\b"
    r"|\bthis\s+turn\b[^.!?]{0,30}\b(?:tool|round|nudge)\b",
    re.IGNORECASE,
)
_TOOL_NAMES: set[str] = set()


def drop_self_talk(text: str) -> str:
    """The sentences of a line that talk about Pyxi's own workings (its tools, its notes,
    what it "already said"), taken out: they are never meant for their ears. A sentence with
    a marker stays; the rest of the line is said as it was."""
    if not _TOOL_NAMES:
        names = [getattr(t, "name", t) for t in [*COMPANION_TOOLS, *INFO_TOOLS]]
        _TOOL_NAMES.update(n for n in names if isinstance(n, str) and "_" in n)
    sentences = split_sentences(text)
    kept = [
        s for s in sentences
        if MARKER.search(s)
        or not (_SELF_TALK.search(s) or any(w in _TOOL_NAMES for w in re.findall(r"\b[a-z]+(?:_[a-z0-9]+)+\b", s)))
    ]
    return " ".join(kept) if len(kept) < len(sentences) else text


# An ask that points back at what was just talked about, not at whatever the mouse is on.
_POINTS_BACK = re.compile(
    # Named things and "it". Never "this page", "over here" or a bare "this": those are where
    # the mouse is, and moving it there is how they say so.
    r"(?i)\b(?:this|that|the)\s+(?:[a-z]+\s+){0,2}?(?:post|article|video|ad|tweet|thread|comment|reel|story|"
    r"picture|photo|image|email|product|feature|news)\b|"
    r"\b(?:explain|about|of|on)\s+it\b"
)


def trim_chatter(text: str, said_before: bool) -> str:
    """Pyxi says one short line while it works, not a running commentary: a second "On it" in a
    turn goes, and so does commentary once something else has been or is being said. Sentences
    with markers (a note or a pointer) always stay."""
    sentences = split_sentences(text)
    kept: list[str] = []
    for i, s in enumerate(sentences):
        others = said_before or kept or i < len(sentences) - 1
        if not MARKER.search(s) and (
            (_ACK.match(s) and said_before) or (_NARRATION.match(s) and others)
        ):
            continue
        kept.append(s)
    return " ".join(kept) if len(kept) < len(sentences) else text


def _same_view(a: Image.Image, b: Image.Image) -> bool:
    """The window looks the same as before (nothing their click did)."""
    from pyxi.companion.operator import _same

    size = (480, 270)
    return _same(a.convert("L").resize(size), b.convert("L").resize(size))


def view_scrolled(before: Image.Image, after: Image.Image) -> bool:
    """Did this part of the screen scroll (and not merely change)? `_same_view` calls six
    pixels a change, which is right for "did that click do anything" and wrong here: a row's
    hover tint, a tooltip or a video frame is a change, and each one started a turn. A scroll
    is the same content moved: what changed runs through a good part of the view, top to
    bottom, and sliding one picture along the other makes most of the difference go away.
    A view that is mostly new (a page down, a jump to the end) counts too."""
    import numpy as np

    size = (320, 180)
    a = np.asarray(before.convert("L").resize(size, Image.BOX), dtype=np.int16)
    b = np.asarray(after.convert("L").resize(size, Image.BOX), dtype=np.int16)
    moved = np.abs(a - b) > 20
    share = float(moved.mean())
    if share >= 0.25:
        return True
    if share < 0.004:
        return False
    for axis in (0, 1):  # up and down, then sideways
        m = moved if axis == 0 else moved.T
        lines = np.where(m.any(axis=1))[0]
        lo, hi = int(lines[0]), int(lines[-1]) + 1
        if hi - lo < 0.25 * m.shape[0]:
            continue  # one row lit up, a tooltip: too little of the view for a scroll
        # A list scrolled by whole rows: every row lands where another row was, so the
        # boxes are the same and only the words in them differ. That is a little change in
        # each of many rows, all the way down, and it is what a scrolled list really looks
        # like (live, in Windows Settings: 2% of the view changed, in ten thin stripes, and
        # it was called no scroll; so was a jump too far for the two pictures to overlap).
        # A hover is one stripe, a highlight that moved is two, a video is one thick one.
        stripes = _stripes(lines)
        if axis == 0 and hi - lo >= 0.4 * m.shape[0] and stripes >= 4:
            return True
        if stripes in (2, 3):
            # The highlight went from one row to the next (and a tooltip came with it). In
            # a small window two rows are a good part of the view, and sliding one picture
            # by a row lines the two highlights up: it passed for a scroll.
            continue
        bands = [m[i : i + 9].any() for i in range(lo, hi, 9)]
        if sum(bands) < 0.7 * len(bands):
            continue  # two spots far apart (the highlight went from one row to another)
        across = np.where(m.any(axis=0))[0]
        # The slide is tried line by line at (nearly) full size along the way it scrolls,
        # so a move of any number of pixels lines up exactly; across, 32 strips will do.
        x, y = (_strips(p, axis) for p in (before, after))
        n, strips = x.shape
        top, end = lo * n // m.shape[0], max(hi * n // m.shape[0], 1)
        left = int(across[0]) * strips // m.shape[1]
        right = max((int(across[-1]) + 1) * strips // m.shape[1], left + 1)
        x, y = x[top:end, left:right], y[top:end, left:right]
        still = float(np.abs(x - y).mean())
        best = still
        for d in range(1, int(len(x) * 0.8)):
            best = min(
                best,
                float(np.abs(x[d:] - y[:-d]).mean()),
                float(np.abs(x[:-d] - y[d:]).mean()),
            )
        if best < 0.4 * still:
            return True
    return False


def view_replaced(before: Image.Image, after: Image.Image) -> bool:
    """Is this plainly another page (or the same one scrolled), and not something that came
    and went on it? Most of it is new; or a little of it changed in many places all the way
    down, which is what words replaced by other words look like. A row lit by the mouse, a
    tooltip and a video are one stripe, and a highlight that moved is two."""
    import numpy as np

    size = (320, 180)
    a = np.asarray(before.convert("L").resize(size, Image.BOX), dtype=np.int16)
    b = np.asarray(after.convert("L").resize(size, Image.BOX), dtype=np.int16)
    moved = np.abs(a - b) > 20
    if float(moved.mean()) >= 0.5:
        return True
    lines = np.where(moved.any(axis=1))[0]
    if not len(lines):
        return False
    return int(lines[-1]) + 1 - int(lines[0]) >= 0.4 * moved.shape[0] and _stripes(lines) >= 4


def _stripes(lines: Any) -> int:
    """How many separate stripes these changed lines make (a gap of two lines or more
    between them starts a new one)."""
    rows = [int(v) for v in lines]
    return 1 + sum(1 for a, b in itertools.pairwise(rows) if b - a > 2) if rows else 0


def _strips(picture: Image.Image, axis: int) -> Any:
    """A picture as lines of 32 grey strips: its rows (axis 0) or its columns (axis 1), at
    full size along that way (halved, and halved again, past about a thousand lines)."""
    import numpy as np

    grey = picture.convert("L")
    w, h = grey.size
    lines = h if axis == 0 else w
    lines //= -(-lines // 1100)  # a whole-number step down, so lines stay lines
    small = grey.resize((32, lines) if axis == 0 else (lines, 32), Image.BOX)
    out = np.asarray(small, dtype=np.int16)
    return out if axis == 0 else out.T


def ctypes_foreground() -> int:
    try:
        import ctypes

        return int(ctypes.windll.user32.GetForegroundWindow())  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return 0


def same_page(a: str | None, b: str | None) -> bool:
    """Is this still the page Pyxi drew on? Tab titles flicker with notification counters
    ("Facebook" -> "(1) Facebook", "Inbox (42,575)"), which isn't the user going anywhere."""

    def norm(t: str | None) -> str:
        t = _COUNTER.sub("", t or "")
        t = re.sub(r"\(\d[\d,]*\)", "", t)  # counts inside the title: "Inbox (42,575) - Gmail"
        return re.sub(r"\s+", " ", t).strip().lower()

    return norm(a) == norm(b)


RESULT_WORDS_S = 4.0  # how long a finished job's sentence may take to write (_result_in_words)


# Kinds of thing a job makes. Live, 3 December: a chart asked for in a Google Doc was made
# as a table, the job said so, and the spoken line still said "Your chart is in the doc"
# because the request held the word.
_MADE_THINGS = re.compile(
    r"(?i)\b(chart|graph|table|pivot|formula|image|picture)s?\b"
)


def result_words_ok(said: str, record: str, made: str | None = None) -> bool:
    """Is this sentence fit to say for that job: short, one or two sentences, no address or
    range or em dash, every number and capitalised name in it found in the job's record, and
    every kind of thing it names (chart, table) found in what the job reports it ``made``,
    not only in what was asked?"""
    if made is not None:
        done = made.casefold()
        for thing in {m.casefold() for m in _MADE_THINGS.findall(said)}:
            if thing not in done:
                return False
    if not said or len(said) > 160 or "—" in said or re.search(r"https?://|[A-Z]{1,2}\d+:[A-Z]{1,2}\d+|\\", said):
        return False
    if re.match(r"(?i)(okay|ok|done|i\b|i'm|i've)", said) or len(re.findall(r"[.!?](?:\s|$)", said)) > 2:
        return False
    low = record.casefold()
    for n in re.findall(r"\d[\d,.]*", said):
        if n.rstrip(".,") not in record:
            return False
    names = re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-zA-Z]+", said)
    known = {"Google", "Slides", "Sheets", "Docs", "Drive", "Pyxi", "Ledger", "Pixel", "Scout", "Quill", "Penny", "Atlas", "Excel", "Word", "PowerPoint", "PDF"}
    return all(w in known or w.casefold() in low for w in names)


_BROWSER_WORDS = r"(?:mozilla\s+)?firefox|(?:google\s+)?chrome|(?:microsoft\s+)?edge|brave|opera|vivaldi"
_SITE_IN_BROWSER = re.compile(
    rf"(?i)\b(?:open|go\s+to|visit|pull\s+up|bring\s+up|load)\s+(?:up\s+)?(?P<site>[\w.\- ]{{2,40}}?)\s+"
    rf"(?:on|in|with|using)\s+(?:my\s+|the\s+)?(?P<browser>{_BROWSER_WORDS})\b"
)
# Live, 3 December: "open Firefox and go to Facebook" said the other way round.
_BROWSER_THEN_SITE = re.compile(
    rf"(?i)\b(?:open|launch|start|pull\s+up|bring\s+up)\s+(?:up\s+)?(?:my\s+|the\s+)?(?P<browser>{_BROWSER_WORDS})"
    r"(?:\s+browser)?\s*,?\s+(?:and|then)\s+(?:then\s+)?(?:go\s+to|open(?:\s+up)?|visit|load|pull\s+up|"
    r"bring\s+up|navigate\s+to|head\s+to)\s+(?P<site>[\w.\- ]{2,40}?)"
    r"(?=\s+(?:and|then|for me|please|on it|in it)\b|[\s.!?,]*$)"
)
_NOT_A_SITE = re.compile(
    rf"(?i)^(?:a\s+|the\s+|my\s+)?(?:new\s+)?(?:tab|window|browser|private window|incognito|it|that|this|{_BROWSER_WORDS})$"
)


def _site_and_browser(words: str) -> tuple[str, str]:
    """The website and the browser it was asked for in ("open Facebook on Chrome", "open
    Chrome and go to Facebook"), or ('', '')."""
    for pattern in (_SITE_IN_BROWSER, _BROWSER_THEN_SITE):
        m = pattern.search(words or "")
        if m and not _NOT_A_SITE.match(site := m.group("site").strip()):
            return site, m.group("browser")
    return "", ""


def site_in_browser(words: str, app: str) -> str:
    """The website they asked to have opened in a browser, when ``app`` is that browser:
    "open Facebook on Mozilla Firefox" (or "open Firefox and go to Facebook", "Facebook in
    Firefox browser") gives "Facebook". Empty when it's the browser itself they asked for
    ("open Firefox", "open a new window in Chrome")."""
    if not re.fullmatch(rf"(?i)\s*(?:{_BROWSER_WORDS})(?:\.exe)?\s*", app or ""):
        return ""
    return _site_and_browser(words)[0]


EDIT_NEWS_S = 20.0  # how long "your edit is done" is worth saying out loud (fresh_for)
RESULT_NEWS_S = 600.0  # a result with no limit of its own, when it joins another's line
RETRY_NEWS_S = 60.0  # how long "that didn't work, want me to try again?" still makes sense


def still_news(entry: dict[str, Any], now: float) -> bool:
    """Is a waiting result (an _announce entry) still worth saying out loud? One with a limit
    of its own (fresh_for) within it; any other ended under ten minutes ago."""
    age = now - float(entry.get("ended") or 0.0)
    fresh = float(entry.get("fresh") or 0.0)
    return age <= fresh if fresh > 0 else age < RESULT_NEWS_S


def stops_talk(words: str) -> bool:
    """Do these words ask Pyxi to stop or to be quiet? A background line they cut off with
    them is not said again (_say_when_free)."""
    return bool(_HANDS_OFF.match((words or "").strip())) or asks_quiet(words or "")


def fresh_for(job: Any, *, ok: bool) -> float:
    """For how many seconds a finished job's spoken line is still news (0: no limit).

    An edit made where they are looking (a Google file changed in place, a document open on
    screen) shows for itself in a second or two: said straight away it confirms, said
    minutes later it is Pyxi talking out of nowhere. A finding, a booking, a new file and
    anything that went wrong is worth saying whenever the floor is free."""
    data = getattr(job, "data", None)
    data = data if isinstance(data, dict) else {}
    in_place = bool(data.get("edited")) or "Edited in Google" in str(getattr(job, "summary", "") or "")
    # Live, 3 December: a file on the PC changed in the file itself (Ledger's in-place route,
    # jobs.py: data["same_file"], each record's "in_place" "yes") is the same kind of edit.
    in_place = in_place or any(
        isinstance(s, dict) and s.get("in_place") == "yes" for s in data.get("same_file") or []
    )
    return EDIT_NEWS_S if ok and in_place else 0.0


def results_together(batch: list[dict[str, Any]]) -> str:
    """One spoken line for several background results that waited for the floor together.
    The cards carry each one's details; the voice says how it went, once."""
    n = len(batch)
    count = {2: "both", 3: "all three", 4: "all four"}.get(n, f"all {n}")
    agents = {str(b.get("agent") or "") for b in batch}
    who = next(iter(agents)) if len(agents) == 1 and "" not in agents else ""
    failed = sum(1 for b in batch if not b.get("ok"))
    if not failed:
        return f"{who} finished {count}. They're on the cards." if who else f"{count.capitalize()} of those are done. They're on the cards."
    done = n - failed
    start = f"{who} finished {done} of {n}" if who else f"{done} of those {n} are done"
    return f"{start}, and {'one' if failed == 1 else failed} didn't go through. The cards say which."


# ---------------------------------------------------------------- said versus done
DID_NOTE_CHARS = 200  # the note of a turn's tool calls kept in the history (did_note)
_DID_KEYS = ("action", "value", "app", "url", "what", "where", "query", "task", "name", "path")
_DID_NOTE = re.compile(r"\s*\((?:did|refused): .*\)\s*$", re.S)


_CONTROL_NUMBER = re.compile(r"(?i)\s*[(\[]\s*(?:element|el|control|id)(?:\s*id)?\s*[#:]?\s*\d+\s*[)\]]")


def without_numbers(task: str) -> str:
    """A job in words for the person who is asked about it: '"Seven" (element 183)' names the
    button by the number it has in the look, which means nothing to them (live, 24 December)."""
    return _CONTROL_NUMBER.sub("", task)


def _did_one(call: dict[str, Any]) -> str:
    """One tool call in a few words: its name and its key values ("quick_action open_app Firefox")."""
    args = call.get("arguments") or {}
    if call.get("tool") in CARD_TOOLS and args.get("title"):
        # "showed a card: Interview invitation": shown and done. A bare tool name read as
        # nothing having happened yet (live, 17 December, the next request was answered
        # with the same card again).
        return f"showed a card: {' '.join(str(args['title']).split())[:60]}"
    vals = [" ".join(str(args[k]).split())[:40] for k in _DID_KEYS if args.get(k) not in (None, "", [])]
    return " ".join([str(call.get("tool")), *vals[:2]])


def did_note(calls: list[dict[str, Any]]) -> str:
    """'(did: quick_action open_app Firefox; refused: quick_action open_url)': what a turn's
    tools did and refused, kept short, for the history. Words and lookups are left out."""
    did = [_did_one(c) for c in calls if c.get("tool") not in ("say", "quiet") and c.get("tool") not in INFO_TOOLS and not c.get("outcome")]
    refused = [_did_one(c) for c in calls if c.get("tool") != "say" and c.get("tool") not in INFO_TOOLS and c.get("outcome") not in (None, "", "looked")]
    parts = [f"{label}: {'; '.join(dict.fromkeys(items))}" for label, items in (("did", did), ("refused", refused)) if items]
    if not parts:
        return ""
    note = " | ".join(parts)
    return f"({note[: DID_NOTE_CHARS - 5].rstrip()}...)" if len(note) > DID_NOTE_CHARS - 2 else f"({note})"


def came_by_mail(path: Any) -> bool:
    """Was this file an email's attachment? One Pyxi took out of an email, or one the browser saved
    from a mail site (Windows notes where a download came from). Live, 25 December: "Send it back" was
    offered on a letter they had written themselves."""
    from pyxi.connectors import google

    try:
        if str(Path(path).resolve()).lower() in google.FROM_MAIL:
            return True
        with open(f"{path}:Zone.Identifier", encoding="utf-8", errors="replace") as f:
            return bool(re.search(r"(?i)^(?:HostUrl|ReferrerUrl)=https?://[^/\s]*(?:mail|outlook)", f.read(4000), re.M))
    except (OSError, ValueError):
        return False


def without_did_note(answer: str) -> str:
    """A history answer without its did_note: the words that were said."""
    return _DID_NOTE.sub("", answer or "")


# "Can you open Google Chrome": a thing to open, not a thing to be shown. (Not "how do I open",
# "show me where", "open this one", "open a new doc".)
_OPEN_REQUEST = re.compile(
    r"(?i)^\W*(?:(?:hey|hi|okay|ok|so)\W+)?(?:pyxi\W+)?"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|please\s+|just\s+|go\s+ahead\s+and\s+)*"
    r"(?:open|launch|start)\s+(?:up\s+)?(?P<what>[\w.'&+ -]{2,40}?)"
    r"(?:\s+(?:for me|please|now|real quick))*[\s.!?]*$"
)
_SHOW_WHERE = re.compile(r"(?i)\b(?:how|show me|where(?:'s)?|walk me|guide me|teach me|find)\b")
_NOT_NAMED = re.compile(
    r"(?i)^(?:it|this|that|these|those|here|there)$|^(?:this|that|these|those|the|a|an|new|another)\s|\band\b"
)


def open_request(words: str) -> str:
    """What they asked to have opened, when the request is only that ("can you open Google
    Chrome" gives "Google Chrome"); '' for anything else."""
    if _SHOW_WHERE.search(words or ""):
        return ""
    m = _OPEN_REQUEST.match((words or "").strip())
    what = m.group("what").strip() if m else ""
    return "" if not what or _NOT_NAMED.search(what) else what


_KEPT = re.compile(
    r"(?i)\s+(?:from|in|on|off|under)\s+(?:my\s+|the\s+)?(?:(?P<marks>bookmarks?|favou?rites?)(?:\s+(?:bar|tab|toolbar|menu|list))?"
    r"|desktop|start\s+menu|task\s?bar)\s*$"
)


def where_kept(what: str) -> tuple[str, str]:
    """What to open, without where they keep it, and "bookmarks" when that is where: "Starwire
    from my bookmarks" is ("Starwire", "bookmarks"), "Steam on my desktop" is ("Steam", "")."""
    m = _KEPT.search(what or "")
    if not m or not what[: m.start()].strip():
        return what, ""
    return re.sub(r"(?i)^(?:my|the)\s+", "", what[: m.start()].strip()), "bookmarks" if m["marks"] else ""


def bookmark_named(ctx: ScreenContext, name: str) -> Any:
    """The bookmark of that name on the browser's bar: a button, in the strip over the page,
    called that (or near it: what was heard is not always how it is spelled). None when no
    one bookmark is."""
    from difflib import SequenceMatcher

    def plain(s: str) -> str:
        return re.sub(r"[\W_]+", "", s.lower())

    want = plain(name)
    _x, top, _w, _h = ctx.window.rect
    if len(want) < 2:
        return None
    bar = [
        e
        for e in ctx.elements
        if e.role in ("Button", "MenuItem", "Hyperlink", "ToolbarItem", "SplitButton")
        and e.name.strip()
        and 0 <= e.rect[1] - top <= 260  # (the browser's own strips; a page's links are under them)
        and e.rect[3] <= 60
    ]
    for close in (
        lambda n: n == want,
        lambda n: len(want) >= 4 and n.startswith(want),
        lambda n: len(want) >= 5 and SequenceMatcher(None, n, want).ratio() >= 0.8,
    ):
        hits = [e for e in bar if close(plain(e.name))]
        if hits:
            # The bar is one row: of two that are called that, the one in the fullest row.
            return max(hits, key=lambda e: sum(abs(o.rect[1] - e.rect[1]) <= 4 for o in bar))
    return None


# The parts of a request that opening something does not do. Each is matched against the
# opening calls that ran (unmet_part).
_TAIL_STOP = r"(?=\s+(?:on|in|from|into|and|then|for me|please|with)\b|[\s.!?,]*$)"
_ASKED_PLAY = re.compile(
    rf"(?i)\bplay(?:\s+me)?\s+(?:some\s+|a\s+|the\s+|my\s+)?(?P<what>[\w'&.\- ]{{2,50}}?){_TAIL_STOP}"
)
_ASKED_SEARCH = re.compile(
    rf"(?i)\b(?:search(?:\s+for)?|look\s+up)\s+(?P<what>[\w'&.$\- ]{{2,60}}?){_TAIL_STOP}"
)
_ASKED_WRITE = re.compile(
    rf"(?i)\b(?:write|type|draft|jot\s+down)\s+(?:me\s+)?(?P<what>[\w'&.,\- ]{{2,60}}?){_TAIL_STOP}"
)
_NEW_TAB_SITE = re.compile(
    r"(?i)\bnew\s+tab\s*,?\s+(?:and|then)\s+(?:then\s+)?(?:go\s+to|open|visit|load|pull\s+up)\s+"
    r"(?P<site>[\w.\- ]{2,40}?)(?=\s+(?:and|then|for me|please)\b|[\s.!?,]*$)"
)
_ANY_PLAY = re.compile(r"(?i)^(?:it|that|this|music|something|anything|a song|songs?|the music|the song|the video|again)$")
_OPENING_ACTIONS = ("open_app", "open_url", "tabs", "media", "keys")
_SAYS_CANT = re.compile(r"(?i)\b(?:can'?t|cannot|couldn'?t|unable|won'?t|not able)\b")


def _opened_words(c: dict[str, Any]) -> str:
    """What an opening call did, for the note: "Chrome opened", "a new tab opened"."""
    args = c.get("arguments") or {}
    action, value = str(args.get("action") or ""), " ".join(str(args.get("value") or "").split())[:60]
    if action == "open_app":
        return f"{value} opened"
    if action == "open_url":
        return f"{urlsplit(value).netloc or value} opened"
    if action == "tabs":
        return "a new tab opened" if value.lower().startswith("new") else f"the tabs key '{value}' was pressed"
    return f"the {action} key '{value}' was pressed"


def _key(words: str) -> list[str]:
    """The words of a name or a query worth finding in an address ("Facebook" gives facebook)."""
    flat = words.lower().removeprefix("www.")
    flat = flat.split(".")[0] if re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", flat) else flat
    return [w for w in re.findall(r"[a-z0-9]+", flat) if len(w) >= 3] or [re.sub(r"\W", "", flat)]


def _in_urls(words: str, urls: list[str]) -> bool:
    keys = _key(words)
    joined = re.sub(r"[^a-z0-9]", "", "".join(keys))
    for url in urls:
        flat = unquote_plus(url).lower()
        if joined and joined in re.sub(r"[^a-z0-9]", "", flat):
            return True
        if keys and keys[0] and keys[0] in flat:
            return True
    return False


# "Press play on my recording, then set a timer": what presses nothing, however many of them ran.
_NO_HANDS = QUIET_NOTES | {"timer", "schedule_routine", "cancel_routine", "draw_diagram", "sketch_diagram"}
_ASKED_PRESS = re.compile(
    r"(?i)(?:^\W*|\b(?:and|then|please|can you|could you|just)\s+|[,.;]\s*)(?:press|click|tap|hit|push)\s+(?:on\s+)?(?:the\s+)?(?P<what>[^,.;!?]{2,60})"
)


def unpressed(words: str, calls: list[dict[str, Any]], said: list[str]) -> str:
    """The note when they asked for a button to be pressed and nothing this turn could press one.
    Live, 25 December: "press play on my rain recording, then set a 25 minute timer" set the timer,
    pointed at Play, and said "Pressing Play"; the next time it said "Done." A timer that ran took
    the turn past every check that asks whether anything was done."""
    m = _ASKED_PRESS.search(" ".join(words.split()))
    if not m or (_ASKS_A_QUESTION.match(words.strip()) and not re.match(r"(?i)\W*(?:can|could) you\b", words)):
        return ""
    if any(c.get("tool") not in _NO_HANDS and c.get("tool") not in INFO_TOOLS for c in calls if not c.get("outcome")):
        return ""
    lines = [s for text in said for s in split_sentences(text or "")]
    if any(s.rstrip().endswith("?") or _SAYS_CANT.search(s) for s in lines):
        return ""
    what = re.sub(r"(?i)\s+(?:and|then)\b.*$", "", m.group("what")).strip()
    return (
        f'They asked you to press "{what}", and nothing was pressed: pointing at a button only shows it. '
        "Press it now with use_computer (only that one step; the rest is done, don't do it again), with no line before it, "
        "or tell them plainly that it isn't pressed."
    )


def unmet_part(user_text: str, calls: list[dict[str, Any]], said: list[str]) -> str:
    """The note for a request only half done: a part they asked for that the opening calls of
    this turn did not do (only Chrome opened for "open Facebook on Chrome"); '' when all of it
    was done, or it is not plainly so.

    Live, 3 December, in the founder's words: "sometimes it says it does the work but it
    didn't, e.g. open Facebook on Chrome opens Chrome but not Facebook." Judged only when
    every call that did something was an opening one (an app, a page, a tab, a media or
    shortcut key): any other tool (a teammate, the mouse, an edit) is taken as doing the work.
    Never when a tool said no (its note already told the model), or when Pyxi asked them a
    question or said it can't."""
    words = " ".join((user_text or "").split())
    if not words or _ASKS_A_QUESTION.match(words):
        return ""
    acted = [c for c in calls if c.get("tool") not in ("say",) and c.get("tool") not in INFO_TOOLS and c.get("tool") not in QUIET_NOTES]
    if not acted or any(c.get("outcome") for c in acted):
        return ""
    if any(
        c.get("tool") != "quick_action" or (c.get("arguments") or {}).get("action") not in _OPENING_ACTIONS
        for c in acted
    ):
        return ""
    lines = [s for text in said for s in split_sentences(text or "")]
    if any(s.rstrip().endswith("?") or _SAYS_CANT.search(s) for s in lines):
        return ""
    urls = [str((c.get("arguments") or {}).get("value") or "") for c in acted if (c.get("arguments") or {}).get("action") == "open_url"]
    media = any((c.get("arguments") or {}).get("action") == "media" for c in acted)
    did = " and ".join(dict.fromkeys(_opened_words(c) for c in acted))
    missing, fix = "", ""
    site, browser = _site_and_browser(words)
    site = site or ((m := _NEW_TAB_SITE.search(words)) and m.group("site").strip()) or ""
    if site and not _NOT_A_SITE.match(site) and not _in_urls(site, urls):
        missing = f"{site} in {browser}" if browser else site
        fix = f"Call quick_action open_url with {site}'s web address now"
    elif (m := _ASKED_PLAY.search(words)) and not (_ANY_PLAY.match(m.group("what").strip()) and media):
        what = m.group("what").strip()
        if not _in_urls(what, urls) and not _ANY_PLAY.match(what):
            missing = f'"{what}" playing'
            fix = (
                "Play it now: play_music, or quick_action open_url with a search for it on the app "
                "or site they named, then use_computer to start it"
            )
    elif (m := _ASKED_SEARCH.search(words)) and not urls:  # (any page opened may be the search)
        missing = f'a search for "{m.group("what").strip()}"'
        fix = "Call quick_action open_url with a search page for it now (in the tab they asked for)"
    elif (m := _ASKED_WRITE.search(words)) and not urls:
        missing = f'"{m.group("what").strip()}" written'
        fix = "Write it now: quick_action insert with the text (it types into the app in front), or edit_document for a file"
    if not missing:
        return ""
    return (
        f"They asked for {missing}; only {did} so far. {fix}. Don't say it is done until a tool "
        "has done it, and don't repeat what you have already said."
    )


def make_chat_llm(settings: PyxiSettings) -> LLMProvider:
    """The conversation model: streamed and prompt-cached on OpenRouter, else Otto's client."""
    from otto.config import infer_provider

    if not settings.local_mode and infer_provider(settings.model) == "openrouter":
        return StreamingChat(  # type: ignore[return-value]
            settings.model, reasoning=thinking_for(settings.thinking), cache_ttl=cache_for(settings.model)
        )
    return make_llm(settings)


def thinking_for(how: str) -> dict[str, Any] | None:
    """OpenRouter's reasoning setting for the chat model (config.thinking): None leaves the
    model to decide, which is to think before every answer."""
    if how == "default":
        return None
    if how == "off":
        return {"enabled": False}
    return {"effort": how}


def wants_3d(user_text: str, *, has_model: bool = False) -> bool:
    """Did they ask for something 3D? (Or, with a model on screen, ask to change it?)"""
    return bool(_ASKS_3D.search(user_text)) or (has_model and bool(_EDITS_3D.search(user_text)))


def whole_sentences(text: str) -> list[str]:
    """A result's sentences as written: never half of a long one (the voice's chunks break
    those at a comma), and each line of a list on its own."""
    return [
        s
        for ln in str(text or "").splitlines()
        if ln.strip()
        for s in split_sentences(ln, max_chars=10_000)
    ]


CARD_TOOLS = ("explain_on_screen", "explain_on_picture", "explain_picture")


def one_card(calls: list[ToolCall]) -> list[ToolCall]:
    """Several explaining calls in one answer become one, in the first one's place.

    The overlay shows one card at a time. Live, an answer had two explain_on_screen calls,
    one with four points and one with none, and the user saw nothing. So an empty call
    beside a real one is dropped (it is never run, so it can neither refuse nor replace),
    and the points of two real ones go onto one card, in order (notes.merge_calls). A lone
    call is left alone, empty or not: the tool answers that one itself."""
    cards = [c for c in calls if c.name in CARD_TOOLS]
    if len(cards) < 2:
        return calls

    def as_given(c: ToolCall) -> dict[str, Any]:
        on_picture = c.name != "explain_on_screen"
        return {**({"style": "on_picture"} if on_picture else {}), **c.arguments}

    real = [c for c in cards if has_points(c.arguments) and not c.arguments.get("__unparseable__")]
    if not real:
        return [c for c in calls if c not in cards[1:]]  # one empty call says it all
    merged = ToolCall(
        id=real[0].id, name=real[0].name, arguments=merge_calls([as_given(c) for c in real])
    )
    return [merged if c is real[0] else c for c in calls if c is real[0] or c not in cards]


def card_talks(items: Any) -> bool:
    """Do a cue card's points have spoken sentences of their own?"""
    return any(
        isinstance(it, dict) and str(it.get("say") or "").strip()
        for it in (items if isinstance(items, list) else [])
    )


def opener_only(text: str) -> str:
    """What Pyxi says before a cue card that talks through its own points: the first real
    sentence (the verdict), with any "Sure." before it and the markers that belong to it.
    The rest of the reply is what the points are about to say."""
    out: list[str] = []
    real = False
    for chunk in split_sentences(text, max_chars=10_000):  # whole sentences, never half of one
        words = split_markers(chunk)[0].strip()
        if real and words:
            if lead := LEADING_NOTES.match(chunk):  # "... twice. [note:1] Then ..."
                out.append(lead.group(0).strip())
            break
        out.append(chunk)
        real = real or bool(words and not (_FILLER.match(words) and len(words) < 40))
    return " ".join(out) or text


def visual_opener(text: str, limit: int = 200) -> str:
    """What Pyxi says before a drawing or model takes over: the verdict and a hook (two short
    sentences at most), minus empty openers like "There you go." that say nothing."""
    sentences = [
        s for s in split_sentences(text) if not (_FILLER.match(s.strip()) and len(s.strip()) < 40)
    ]
    out = ""
    for s in sentences[:2]:
        if out and len(out) + 1 + len(s) > limit:
            break
        out = f"{out} {s}".strip()
    return out or (split_sentences(text) or [text])[0]
