"""Finished 3D models, kept so the same ask is never built (or paid for, or waited for) twice.

"Show me a jet engine in 3D" costs a few cents and half a minute. Asked again tomorrow it is the
same model, so the first one is kept in the data folder (``models3d``) and is on screen at once.
A few that people often ask for come with the app (``premade``, looked at by hand before they
went in).

A wrong model is worse than a slow one, so only the same ask counts:

* What they *said* decides, word for word, less the words any 3D ask has ("show me", "in 3D").
  "The inside of a jet engine" is not "a jet engine", and a V6 is not a V8.
* An ask that leans on the moment ("this", "my car", "the latest one") is never kept or matched.
* "New", "different", "better": built afresh, and the new one takes the old one's place.
* "Again" may leave words out: "show me the rover again" finds the rover.
* Another language, another builder or newer rules (:data:`VERSION`): built afresh.

Wiped with everything else in Settings (``Brain.wipe_everything``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from pyxi.scenes.objects import ObjectScene

log = logging.getLogger(__name__)

VERSION = 1  # up by one when the builder's rules change enough that old models should go
PREMADE = Path(__file__).with_name("premade")
KEEP_DAYS = 90
KEEP_MOST = 80
FOLDER = "models3d"

_SPLIT = re.compile(r"[^\w\u0300-\u036f\u0900-\u0dff]+|_")
# Words any 3D ask may have: they say nothing about which model.
_ANY = frozenset(
    "a an the of in on to me us i we it its is are be do does did how what which can could would will you please "
    "hey hi ok okay pyxi just want like see show showing look give get let lets make draw create render "
    "and for with as at up out so 3d three dimensional dimension dimensions model models work works working "
    "explain".split()
)
_AGAIN = frozenset("again back more once time".split())
# The moment decides what these mean.
_MOMENT = frozenset(
    "this that these those here there my mine our your his her their them him he she they one ones same "
    "screen page tab window picture photo image video selected latest newest current currently today "
    "now recent upcoming next last previous before".split()
)
_AFRESH = frozenset(
    "new newly fresh afresh another different better redo rebuild remake retry scratch".split()
)


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = re.sub(r"['’]s\b", "", text).replace("'", "").replace("’", "")
    return [w for w in _SPLIT.split(text) if w]


def _one(word: str) -> str:
    """'engines' and 'engine' are one word; 'gas', 'lens' and 'glass' keep their s."""
    if len(word) > 4 and word.endswith("s") and word[-2] not in "su":
        return word[:-1]
    return word


@dataclass(frozen=True)
class Ask:
    subject: frozenset[str]
    said: frozenset[str]  # what they said that is about this model
    again: bool = False
    afresh: bool = False
    moment: bool = False

    @property
    def keeps(self) -> bool:
        """Can a model made for this be found again by its words? They have to name the thing:
        "show me in 3D" or "yes, do that" says nothing about which model it was."""
        return bool(self.said & self.subject) and not self.moment


def ask(subject: str, said: str) -> Ask:
    words = _words(said)
    again = "again" in words
    left = {w for w in words if w not in _ANY}
    if again:
        # "Show me that rover again": what "that" is, the subject says.
        left -= _AGAIN | {"that", "this", "it", "one", "same"}
    subjects = frozenset(_one(w) for w in _words(subject) if w not in _ANY)
    return Ask(
        subject=subjects,
        said=frozenset(_one(w) for w in left if w not in _AFRESH),
        again=again,
        afresh=bool(left & _AFRESH),
        moment=bool(left & _MOMENT),
    )


def _alike(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _fits(want: Ask, subject: frozenset[str], asks: Iterable[frozenset[str]]) -> bool:
    if want.moment or want.afresh or _alike(want.subject, subject) < 0.5:
        return False
    if want.again and want.said <= subject | frozenset().union(*asks):
        # Which one, their words or (when they gave none) the subject has to say outright.
        return bool(want.said) or want.subject == subject
    return bool(want.said) and want.said in asks


@dataclass
class Kept:
    scene: ObjectScene
    title: str
    library: str  # the real model it was explained on, or ""


class Shelf:
    """The models kept on this PC, newest first, then the ones that came with the app."""

    def __init__(self, data_dir: Path, builder: str, premade: Path = PREMADE) -> None:
        self.dir = Path(data_dir) / FOLDER
        self.builder = builder
        self.premade = premade

    def _read(self, path: Path) -> dict[str, Any] | None:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) and d.get("version") == VERSION else None

    def _all(self) -> Iterable[dict[str, Any]]:
        mine = []
        oldest = time.time() - KEEP_DAYS * 86400
        for path in self.dir.glob("*.json"):
            d = self._read(path)
            if d and d.get("builder") == self.builder and float(d.get("at") or 0) > oldest:
                mine.append(d)
        yield from sorted(mine, key=lambda d: -float(d["at"]))
        for path in sorted(self.premade.glob("*.json")):
            if d := self._read(path):
                yield d

    def find(self, want: Ask, language: str = "", library: str = "") -> Kept | None:
        """The model already made for this ask. ``library``: the real model it would be
        explained on now; one built from shapes before that model existed is not it."""
        if want.moment or want.afresh:
            return None
        for d in self._all():
            if d.get("language", "") != language or d.get("library", "") != library:
                continue
            if not _fits(want, frozenset(d.get("subject") or ()), [frozenset(a) for a in d.get("asks") or ()]):
                continue
            try:
                scene = ObjectScene.model_validate({k: v for k, v in d["scene"].items() if k != "id"})
            except (KeyError, AttributeError, ValidationError):
                continue
            return Kept(scene=scene, title=scene.title, library=library)
        return None

    def keep(self, made: Ask, scene: ObjectScene, language: str = "", library: str = "") -> None:
        if not made.keeps or not scene.beats:
            return
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            # One file an ask: a model built afresh takes the old one's place.
            key = json.dumps([sorted(made.said), language, library])
            path = self.dir / (hashlib.sha256(key.encode()).hexdigest()[:20] + ".json")
            part = path.with_suffix(".part")
            part.write_text(
                json.dumps(
                    {
                        "version": VERSION,
                        "builder": self.builder,
                        "at": time.time(),
                        "subject": sorted(made.subject),
                        "asks": [sorted(made.said)],
                        "language": language,
                        "library": library,
                        "scene": scene.model_dump(mode="json"),
                    },
                    separators=(",", ":"),
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            part.replace(path)
            files = sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[KEEP_MOST:]:
                old.unlink(missing_ok=True)
        except OSError:
            log.warning("couldn't keep the 3D model", exc_info=True)  # it is on screen all the same

    def forget_all(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
