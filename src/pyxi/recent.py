"""What Pyxi put on screen lately, to open again: a card leaves by itself after a while, and a
person who was in the kitchen never saw it. Kept in memory only, for as long as Pyxi runs."""

from __future__ import annotations

import re
import time
from pathlib import PureWindowsPath
from typing import Any

MOST = 20
CARDS = {"booking": "places to book", "dining": "places to eat", "places": "places", "products": "products", "answer": "answer", "quiz": "quiz"}


def _line(text: Any, limit: int) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def entry(type: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """The line that stands for this event, or None when it is nothing to come back to."""
    if type in CARDS:
        card = data.get("card")
        if not isinstance(card, dict) or not card.get("id"):
            return None
        if type == "quiz":
            return {"id": str(card["id"]), "kind": "quiz", "title": _line(card.get("title"), 70) or "Quiz", "note": f"Quiz, {card.get('total')} question{'' if card.get('total') == 1 else 's'}", "files": [], "link": ""}
        items = card.get("items") or card.get("places") or []
        written = card.get("kind") == "written"
        title = _line(card.get("note") or card.get("title"), 70) if written else _line(card.get("title"), 70)
        note = "Written for you" if written else f"{len(items)} {'place' if type != 'products' else 'product'}{'' if len(items) == 1 else 's'}" if items else "Answer"
        if isinstance(card.get("check"), dict):  # how their PC is doing (companion/pc_check.py)
            note = _line(card["check"].get("verdict"), 40) or "PC check"
        return {"id": str(card["id"]), "kind": "written" if written else type, "title": title or "A card", "note": note, "files": [], "link": ""}
    if type == "job_ready" and data.get("ok"):
        files = [str(f) for f in data.get("files") or [] if f]
        link = str(data.get("link") or "")
        link = link if link.startswith(("https://", "http://")) else ""
        if not files and not link:
            return None
        named = [{"name": PureWindowsPath(f).name, "path": f} for f in files[:6]]
        return {"id": str(data.get("job_id")), "kind": "file" if files else "link", "title": _line(named[0]["name"] if named else data.get("title"), 70),
                "note": _line(re.sub(r"^(\w+) finished$", r"From \1", str(data.get("title") or "")), 90) if named else "", "files": named, "link": link}  # fmt: skip
    return None


class Recent:
    def __init__(self) -> None:
        self._kept: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {}  # id -> (type, data, entry)

    def add(self, type: str, data: dict[str, Any]) -> bool:
        """Keep it. True when the list changed (a picture arriving for a card changes only the card)."""
        e = entry(type, data)
        if e is None or data.get("again"):
            return False
        old = self._kept.get(e["id"])
        if old:
            self._kept[e["id"]] = (type, data, {**e, "at": old[2]["at"]})
            return {k: v for k, v in old[2].items() if k != "at"} != e
        self._kept[e["id"]] = (type, data, {**e, "at": time.time()})
        while len(self._kept) > MOST:
            self._kept.pop(next(iter(self._kept)))
        return True

    def items(self) -> list[dict[str, Any]]:
        """Newest first."""
        return [e for _, _, e in reversed(self._kept.values())]

    def cards(self, type: str) -> list[dict[str, Any]]:
        return [d["card"] for t, d, _ in reversed(self._kept.values()) if t == type]

    def get(self, id: str) -> tuple[str, dict[str, Any]] | None:
        got = self._kept.get(id)
        if got is None:
            return None
        type, data, _ = got
        # Shown again, it is only to look at: what would run or be added a second time stays off.
        return type, {**data, "again": True, **({"retry": None, "calendar": None} if type == "job_ready" else {})}

    def meant(self, words: str) -> str:
        """The id of the one they mean by "those salons", "the headsets", "that card": the newest
        whose title or kind has a word of theirs, else the newest card. '' when there is none."""
        want = {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", words.lower())} - _ANY
        for e in self.items():
            type, data, _ = self._kept[e["id"]]
            about = f"{e['title']} {e['note']} {CARDS.get(type, 'file document')} {_SAME.get(type, '')} {(data.get('card') or {}).get('what', '')}".lower()
            if want and any(w in about for w in want):
                return str(e["id"])
        return str(self.items()[0]["id"]) if not want and self._kept else ""


_ANY = {"card", "that", "those", "these", "this", "the", "last", "previou", "one", "result", "option", "popup", "pop", "list", "thing", "just", "you", "showed", "had"}
_SAME = {"booking": "salon barber dentist clinic spa appointment booking", "dining": "restaurant dinner lunch food menu", "products": "shopping pick deal pc check computer laptop", "answer": "answer post"}

_AGAIN = re.compile(
    r"^\W*(?:(?:hey|ok|okay|pyxi|please|can you|could you|i missed (?:it|that)|wait|sorry)\W+)*"
    r"(?:(?:show|open|bring|give|put|pull)\s+(?:me\s+|up\s+|back\s+)*(?P<a>(?:the|that|those|these|my|last)\b[\w' -]{0,45}?)\s+(?:again|back|back up|up again|once more|one more time)"
    r"|bring\s+back\s+(?P<b>(?:the|that|those|these|my|last)(?:\s+(?!and\b|you\b|i\b)[\w'-]+){1,3}?)"
    r"|(?:where(?:'s| is| are| did)|what happened to)\s+(?P<c>(?:the|that|those|my)\s+(?:last\s+)?(?:card|cards|popup|pop up|options|list)))(?:\s+(?:go|gone|please|now))*\W*$",
    re.I,
)


def asks_again(text: str) -> str | None:
    """"Show me those salons again", "bring back that card": what they called it, or None."""
    m = _AGAIN.match(" ".join((text or "").split()))
    return next((g for g in m.groups() if g), None) if m else None
