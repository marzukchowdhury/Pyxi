"""Saved workflows: ask once, save it by a name, and run it again any day with new words.

"Open YouTube and search for lo-fi beats", then "save that as YouTube search". Next week,
"YouTube search for rain sounds" runs the same request with "rain sounds" in place of
"lo-fi beats"; "run YouTube search" runs it as it was. Opensky (December 2026) records a few
steps and replays them with new search words. Here a workflow is the request itself, not the
clicks it led to: it runs as a fresh request, so it finds the screen as it is now, keeps every
confirm card, and gets each speed-up a request gets (no model for a shortcut, the fast path).

When a workflow is saved, one short model call picks the words in it that would change from
run to run (the search, the name, the file), if any. Saying the workflow's name with new
words puts them there; with none, it runs as saved. "My workflows" lists them; "delete the
YouTube search workflow" removes one. They live in ``workflows.json`` in Pyxi's data folder.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pyxi.companion.instant import _LEAD

log = logging.getLogger(__name__)

MAX = 40

_NAME = r"[\"'“‘]?(?P<name>[a-z0-9][\w '&-]{1,40}?)[\"'”’]?"
_END = r"(?:[,.!]?\s+(?:please|pyxi|for me|for later|for next time))*[\s.!?]*$"
_SAVE = [
    re.compile(
        _LEAD
        + r"(?:save|remember|keep|store)\s+(?:that|this|it|what I (?:just )?(?:asked|said|did))\s+as\s+"
        + r"(?:a\s+)?(?:(?:new\s+)?(?:workflow|shortcut|routine|command)\s+)?(?:called|named)?\s*"
        + _NAME
        + r"(?:\s+(?:workflow|shortcut))?"
        + _END,
        re.I,
    ),
    re.compile(
        _LEAD
        + r"(?:make|turn)\s+(?:that|this|it)\s+(?:into\s+)?(?:a\s+)?(?:workflow|shortcut)\s+(?:called|named)\s+"
        + _NAME
        + _END,
        re.I,
    ),
]
_LIST = re.compile(
    _LEAD
    + r"(?:(?:what|which)\s+(?:workflows|shortcuts)\s+(?:do i have|have i (?:got|saved))|(?:list|show)\s+(?:me\s+)?my\s+(?:saved\s+)?workflows|my\s+(?:saved\s+)?workflows)"
    + _END,
    re.I,
)
_DELETE = [
    re.compile(_LEAD + r"(?:delete|remove|forget|drop)\s+(?:the\s+|my\s+)?" + _NAME + r"\s+workflow" + _END, re.I),
    re.compile(
        _LEAD + r"(?:delete|remove|forget|drop)\s+(?:the\s+|my\s+)?workflow\s+(?:called\s+|named\s+)?" + _NAME + _END,
        re.I,
    ),
]
_RUN = r"(?:(?:run|do|start|use)\s+(?:my\s+|the\s+)?)?"
_WITH = r"(?:\s*(?::|,|\s(?:for|with|on|about|to|using)\s)\s*(?P<words>.+?))?"


@dataclass
class Workflow:
    name: str
    request: str  # what they asked, word for word
    slot: str = ""  # the part of it that changes from run to run ("" when nothing does)
    saved_at: float = 0.0
    runs: int = 0

    def with_words(self, words: str) -> str:
        """The request with these words where the changing part was."""
        words = words.strip(" .!?\"'")
        if not words or not self.slot:
            return self.request
        at = self.request.lower().find(self.slot.lower())
        if at < 0:
            return self.request
        return self.request[:at] + words + self.request[at + len(self.slot) :]


def _key(name: str) -> str:
    return " ".join(re.findall(r"[a-z0-9&']+", name.lower()))


def save_ask(text: str) -> str | None:
    """The name, when these words save the request before under one."""
    t = " ".join(str(text or "").split())
    m = next((m for r in _SAVE if (m := r.match(t))), None)
    return m.group("name").strip() if m else None


def list_ask(text: str) -> bool:
    return bool(_LIST.match(" ".join(str(text or "").split())))


def delete_ask(text: str) -> str | None:
    t = " ".join(str(text or "").split())
    m = next((m for r in _DELETE if (m := r.match(t))), None)
    return m.group("name").strip() if m else None


SLOT_SYSTEM = (
    "You get a request someone made to their computer assistant, which they are saving to run "
    "again later. Pick the words in it that would most likely be different next time (a search, "
    "a name, a topic, a file, a place, an amount), copied exactly as they appear in it. If "
    "nothing would change, give an empty string. Answer with JSON only: {\"slot\": \"...\"}."
)


def slot_from(answer: str, request: str) -> str:
    """The changing part the model picked, if it really is in the request."""
    m = re.search(r"\{.*\}", answer or "", re.S)
    if not m:
        return ""
    try:
        slot = str(json.loads(m.group(0)).get("slot") or "").strip()
    except (ValueError, AttributeError):
        return ""
    if not slot or slot.lower() not in request.lower() or len(slot) >= len(request) * 0.9:
        return ""
    return slot


class Workflows:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "workflows.json"
        self.items: list[Workflow] = []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = [Workflow(**{k: v for k, v in w.items() if k in Workflow.__dataclass_fields__}) for w in raw]
        except (OSError, ValueError, TypeError):
            self.items = []

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps([asdict(w) for w in self.items], indent=1), encoding="utf-8")
        except OSError:
            log.warning("couldn't save the workflows", exc_info=True)

    def get(self, name: str) -> Workflow | None:
        key = _key(name)
        return next((w for w in self.items if _key(w.name) == key), None)

    def add(self, name: str, request: str, slot: str) -> Workflow:
        self.items = [w for w in self.items if _key(w.name) != _key(name)]
        flow = Workflow(name.strip(), request.strip(), slot, time.time())
        self.items = [flow, *self.items][:MAX]
        self._save()
        return flow

    def remove(self, name: str) -> bool:
        before = len(self.items)
        self.items = [w for w in self.items if _key(w.name) != _key(name)]
        if len(self.items) != before:
            self._save()
            return True
        return False

    def ran(self, flow: Workflow) -> None:
        flow.runs += 1
        self._save()

    def match(self, text: str) -> tuple[Workflow, str] | None:
        """(the workflow, the new words) when these words run a saved one: its name, alone or
        after "run"/"do", with new words after ":", "for", "with", "on", "about"."""
        t = " ".join(str(text or "").split())
        if not t or not self.items:
            return None
        for flow in sorted(self.items, key=lambda w: -len(w.name)):
            name = r"\s+".join(re.escape(p) for p in flow.name.split())
            m = re.match(_LEAD + _RUN + rf"(?:the\s+)?{name}(?:\s+workflow)?" + _WITH + r"[\s.!?]*$", t, re.I)
            if m:
                words = re.sub(r"(?i)[,\s]+(?:please|for me|pyxi|now|thanks)[\s.!?]*$", "", m.group("words") or "")
                return flow, words.strip()
        return None

    def spoken(self) -> str:
        if not self.items:
            return 'You have no saved workflows yet. Ask for something, then say "save that as" and a name.'
        names = [w.name for w in self.items[:8]]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return f"You have {len(self.items)} saved: {listed}."

    def public(self) -> list[dict[str, Any]]:
        return [asdict(w) for w in self.items]
