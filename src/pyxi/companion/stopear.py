"""Say "stop" while Pyxi talks or works, without the talk key, and everything stops.

Freefall and opensky (December 2026) keep listening while they talk, so "stop" cuts them off
at once. Pyxi only heard "stop" after the talk key: with the hands busy on the mouse, or a long
answer playing, that is one more thing to reach for.

While Pyxi is speaking, a turn is under way or the hands are working, the microphone is heard
here, on this PC, by the speech model push-to-talk already uses (listen/live.py). Nothing is
sent anywhere or kept. Only a stretch that is wholly a stop ("stop", "cancel that", "never
mind", "okay stop stop": instant.is_stop) does anything; any other words are dropped unread.
It is off while Pyxi is idle, while the privacy pause is on, while a call is being listened to
(someone on the call saying "stop" is not them), while they hold the talk key, and when the
setting is off (PYXI_STOP_BY_VOICE=0).

Pyxi's own voice comes back through the speakers into the microphone. A stretch that is a
piece of what Pyxi itself is saying is not a stop ("...so never mind the old one" in its own
answer), and one that is Pyxi's words with a stop at the end (they talked over it) is.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import sys
import time
from typing import TYPE_CHECKING, Any

from pyxi.companion import instant

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

GRACE_S = 2.0  # stays on this long after the work and the voice end (a last "stop" still counts)
WATCH_S = 0.25
LONGEST_S = 6.0  # a stop is a word or two; a longer stretch is Pyxi's voice or talk to someone
ECHO_S = 30.0  # Pyxi's lines this recent can be what the microphone hears back

_WORD = re.compile(r"[a-z0-9']+")


def _words(text: str) -> list[str]:
    return _WORD.findall(str(text or "").lower().replace("’", "'"))


def heard_stop(text: str, voiced: list[str]) -> bool:
    """Is this stretch them telling Pyxi to stop? ``voiced``: what Pyxi said just now, which
    the microphone may have picked up too."""
    words = _words(text)
    if not words or len(words) > 24:
        return False
    own = [_words(line) for line in voiced]
    said = " ".join(words)
    if instant.is_stop(text):
        # Pyxi's own line heard back ("Okay, never mind." in an answer) is not them.
        return not any(said in " ".join(line) for line in own if line)
    # Their stop over the end of Pyxi's own sentence: the words before it are all Pyxi's.
    pool = {w for line in own for w in line}
    if not pool:
        return False
    for k in range(1, min(5, len(words))):
        head, tail = words[:-k], words[-k:]
        if instant.is_stop(" ".join(tail)) and head:
            known = sum(w in pool for w in head)
            if known / len(head) >= 0.75:
                return True
    return False


class StopEar:
    """One per brain. ``poke()`` whenever its state changes; it opens and closes itself."""

    def __init__(self, brain: Brain) -> None:
        self.brain = brain
        self._ears: Any = None
        self._sub: Any = None
        self._task: asyncio.Task[None] | None = None
        self._broken = False  # the microphone or the model failed once: not again this run
        self.stops = 0  # how many times a spoken stop worked (for the report)

    # ------------------------------------------------------------------ when
    def allowed(self) -> bool:
        b = self.brain
        if self._broken or not getattr(b.settings, "stop_by_voice", True) or sys.platform != "win32":
            return False
        from pyxi.screen.context import ScreenReader

        # Only on this PC's real screen and microphone (never in a test or a replay).
        if not isinstance(b.screen, ScreenReader) or b.screen.paused:
            return False
        listening = getattr(b, "listening", None)
        # A call or captions: a "stop" heard then may be someone else's.
        return not (listening is not None and listening.active())

    def busy(self) -> bool:
        b = self.brain
        speech = getattr(b, "_speech", None)
        return bool(
            b._lock.locked()
            or getattr(b, "_operator", None) is not None
            or (speech is not None and not speech.done())
            or time.monotonic() < getattr(b, "_talking_until", 0.0)
        )

    def _muted(self, source: str) -> bool:
        """They are talking to Pyxi with the key (or dictating): those words aren't for this."""
        b = self.brain
        return b.state in ("listening", "transcribing") or time.monotonic() < getattr(b, "_dictating_until", 0.0)

    def poke(self) -> None:
        if self._task is not None and not self._task.done():
            return
        if not (self.allowed() and self.busy()):
            return
        with contextlib.suppress(RuntimeError):  # no running loop (a test's own thread)
            self._task = asyncio.get_running_loop().create_task(self._watch())

    # ------------------------------------------------------------------ the watch
    async def _watch(self) -> None:
        idle_since: float | None = None
        try:
            while True:
                now = time.monotonic()
                if self.allowed() and self.busy():
                    idle_since = None
                    if self._sub is None and not await self._open():
                        return
                else:
                    idle_since = idle_since or now
                    if not self.allowed() or now - idle_since > GRACE_S:
                        return
                await asyncio.sleep(WATCH_S)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("stop listener failed")
            self._broken = True
        finally:
            await self._close()

    async def _open(self) -> bool:
        from pyxi.listen.capture import MIC
        from pyxi.listen.live import LiveEars
        from pyxi.voice import stt as stt_mod

        stt = self.brain.stt
        try:
            if not stt_mod._cached_whisper(stt.model_for("en")):
                return False  # never a download for this: push-to-talk fetches the model first
            if self._ears is None:
                self._ears = LiveEars(stt, gate=self._muted)
            self._sub = await self._ears.add(self._heard, {MIC}, quick=True, longest_s=LONGEST_S)
            log.info("stop listener on")
            return True
        except Exception as exc:
            log.warning("stop listener: can't hear the microphone (%s); off for this run", exc)
            self._broken = True
            return False

    async def _close(self) -> None:
        sub, self._sub = self._sub, None
        if sub is not None and self._ears is not None:
            with contextlib.suppress(Exception):
                await self._ears.remove(sub)
            log.info("stop listener off")

    async def _heard(self, heard: Any) -> None:
        if not heard.final or not heard.text:
            return
        now = time.monotonic()
        voiced = [text for at, text, _ in getattr(self.brain.hub, "voiced", []) if now - at < ECHO_S]
        if not heard_stop(heard.text, voiced):
            return
        log.info("stop listener: heard %r", heard.text)
        self.stops += 1
        await self.brain.stop_by_voice(heard.text)
