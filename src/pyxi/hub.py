"""The hub: one place that fans events out to every connected window (overlay + panel) and
turns "ask the user" moments into awaitable requests."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from pyxi.recent import Recent

log = logging.getLogger(__name__)

Sender = Callable[[str], Awaitable[None]]


# The turn the running code belongs to. A turn's rounds run in tasks of their own, which inherit
# this; work it leaves running in the background (Brain._spawn, a teammate) is no longer the turn.
TURN: ContextVar[str] = ContextVar("pyxi_turn", default="")


class Hub:
    def __init__(self) -> None:
        self._clients: dict[str, Sender] = {}
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._asked_by: dict[str, str] = {}  # each open card: the turn waiting on it, if one is
        self._job_of: dict[str, str] = {}  # each open card: the job it belongs to, if it has one
        self.history: list[dict[str, Any]] = []  # recent non-bulky events, replayed to new clients
        # The lines sent out to be spoken, with when: (monotonic time, words, seconds long).
        # The stop listener (companion/stopear.py) knows Pyxi's own voice by them.
        self.voiced: list[tuple[float, str, float]] = []
        self._recent = Recent()  # cards and files, to open again (recent.py)

    def connect(self, send: Sender) -> str:
        cid = secrets.token_hex(4)
        self._clients[cid] = send
        return cid

    def disconnect(self, cid: str) -> None:
        self._clients.pop(cid, None)

    @property
    def connected(self) -> int:
        return len(self._clients)

    async def emit(self, type: str, **data: Any) -> None:
        event = {"type": type, "ts": time.time(), **data}
        if type == "say" and data.get("audio"):
            now = time.monotonic()
            spoken = (now, str(data.get("text") or ""), float(data.get("duration_s") or 0.0))
            self.voiced = [*(v for v in self.voiced[-11:] if now - v[0] < 120), spoken]
        if type not in _BULKY:
            self.history = [*self.history[-199:], event]
        text = json.dumps(event, default=str)
        for cid, send in list(self._clients.items()):
            try:
                await send(text)
            except Exception as exc:
                log.warning("client %s went away (%s)", cid, exc)
                self.disconnect(cid)
        if type != "recent" and self._recent.add(type, data):
            await self.emit("recent", items=self.recent())

    async def remember(self, type: str, **data: Any) -> None:
        """Something they were given with no card of its own (a drawing in Paint): only listed."""
        if self._recent.add(type, data):
            await self.emit("recent", items=self.recent())

    def recent(self) -> list[dict[str, Any]]:
        """What was put on screen lately, newest first: a line for each."""
        return self._recent.items()

    def kept(self, type: str) -> list[dict[str, Any]]:
        """The cards of one kind shown lately, newest first."""
        return self._recent.cards(type)

    async def show_again(self, id: str = "", words: str = "") -> bool:
        """Put a card they missed or closed back up. By its id, or by what they called it."""
        got = self._recent.get(id or self._recent.meant(words))
        if got is None:
            return False
        await self.emit(got[0], **got[1])
        return True

    async def request(self, type: str, timeout: float = 300, **data: Any) -> Any:
        """Emit a request (approval, question) and wait for a client to answer it."""
        rid = "req_" + secrets.token_hex(4)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[rid] = future
        self._asked_by[rid] = TURN.get() if type == "confirm" and not data.get("job_id") else ""
        self._job_of[rid] = str(data.get("job_id") or "")
        await self.emit(type, request_id=rid, **data)
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return None
        finally:
            self._pending.pop(rid, None)
            self._asked_by.pop(rid, None)
            self._job_of.pop(rid, None)
            # Answered here, in another window, or timed out: every screen drops the card.
            await self.emit("request_closed", request_id=rid)

    def resolve(self, request_id: str, value: Any) -> bool:
        future = self._pending.get(request_id)
        if future is None or future.done():
            return False
        future.set_result(value)
        return True

    def cards_of(self, turn_id: str) -> list[str]:
        """The open Allow cards that this turn itself is waiting on (not a teammate's)."""
        return [r for r, turn in self._asked_by.items() if turn and turn == turn_id]

    def cancel_job(self, job_id: str) -> int:
        """That job was stopped: its open cards answer "no" and come down."""
        return sum(self.resolve(r, None) for r, job in list(self._job_of.items()) if job and job == job_id)

    def cancel_all(self) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_result(None)


# (Captions are words from whatever the PC plays: shown, and kept nowhere.)
_BULKY = {"recent", "say", "job_frame", "scene_audio", "screen_preview", "caption"}
