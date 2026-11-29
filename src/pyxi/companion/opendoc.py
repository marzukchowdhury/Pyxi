"""The file behind a document that is open in an app on screen.

Ledger edits the workbook open in Excel, Word or PowerPoint where it is (ledger_live.py). Any
other office app (LibreOffice, WPS, OnlyOffice, a viewer) has no such door, and live that left
Pyxi with two bad choices: do the job with the mouse, a cell at a time, or say it couldn't find
the file. But the file is on disk, and Ledger works on files. This finds it.

The window's title names the file ("sales (edited by Pyxi).xlsx - SomeOffice"). Where it is:

1. a file a teammate saved in the last while (the one they are looking at is very often the
   one Pyxi just made);
2. Windows' own list of recently opened files (a shortcut for each, in the Recent folder),
   which records the full path of whatever was opened from Explorer or an Open dialog;
3. Pyxi's folder in Documents.

Nothing is searched for by guesswork: a name that isn't found in one of those places is not
found, and Pyxi asks.
"""

from __future__ import annotations

import asyncio
import os
import re
import struct
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

SHEETS = (".xlsx", ".xlsm", ".csv")
DOCS = (".docx",)
DECKS = (".pptx",)
ALL = SHEETS + DOCS + DECKS + (".xls", ".ods", ".odt", ".odp", ".doc", ".ppt")
LATELY_S = 1800  # a file a teammate saved this recently is still "the file"
_NAME = re.compile(r"([^\\/:*?\"<>|\r\n]+?\.(?:xlsx|xlsm|xls|csv|docx|doc|pptx|ppt|ods|odt|odp))(?=$|[\s\]\)\-–—|*])", re.I)


def named_in(title: str) -> str:
    """The file name a window's title shows ("" when it shows none)."""
    best = ""
    for m in _NAME.finditer(title or ""):
        name = m.group(1).strip(" -–—|*[(")
        # "Book - report.xlsx": the name is what follows the last separator before it.
        name = re.split(r"\s[-–—|]\s", name)[-1].strip(" -–—|*[(")
        if len(name) > len(best):
            best = name
    return best


def shortcut_target(lnk: Path) -> Path | None:
    """Where a Windows shortcut points, read from the file itself (no shell needed): the local
    path in its link information. None for anything else (a network place, a broken file)."""
    try:
        data = lnk.read_bytes()
    except OSError:
        return None
    if len(data) < 0x4C or data[:4] != b"\x4c\x00\x00\x00":
        return None
    flags = struct.unpack_from("<I", data, 0x14)[0]
    pos = 0x4C
    if flags & 0x01:  # the item list comes first
        if pos + 2 > len(data):
            return None
        pos += 2 + struct.unpack_from("<H", data, pos)[0]
    if not flags & 0x02 or pos + 0x1C > len(data):
        return None
    size, header, _, _, base, _, suffix = struct.unpack_from("<7I", data, pos)
    if size < 0x1C or pos + size > len(data):
        return None
    info = data[pos : pos + size]

    def ansi(off: int) -> str:
        if not 0 < off < len(info):
            return ""
        end = info.find(b"\x00", off)
        return info[off : end if end != -1 else len(info)].decode("mbcs" if os.name == "nt" else "latin-1", "replace")

    def wide(off: int) -> str:
        if not 0 < off < len(info) - 1:
            return ""
        end = off
        while end + 1 < len(info) and info[end : end + 2] != b"\x00\x00":
            end += 2
        return info[off:end].decode("utf-16-le", "replace")

    path = ""
    if header >= 0x24 and len(info) >= 0x24:  # the same two strings, in full Unicode
        base_w, suffix_w = struct.unpack_from("<2I", info, 0x1C)
        path = wide(base_w) + wide(suffix_w)
    if not path:
        path = ansi(base) + ansi(suffix)
    return Path(path) if path else None


def recent_folder() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Recent"


def from_recent(name: str, folder: Path | None = None) -> Path | None:
    """The file Windows remembers opening under this name, if it is still there."""
    folder = folder or recent_folder()
    want = name.casefold()
    stem = Path(name).stem.casefold()
    hits: list[tuple[float, Path]] = []
    try:
        links = [p for p in folder.iterdir() if p.suffix.lower() == ".lnk"]
    except OSError:
        return None
    for lnk in links:
        shown = lnk.stem.casefold()  # "sales.xlsx.lnk" -> "sales.xlsx"; some show "sales"
        if shown not in (want, stem):
            continue
        target = shortcut_target(lnk)
        if target is None or (target.name.casefold() != want and target.stem.casefold() != stem):
            continue
        try:
            if target.is_file():
                hits.append((lnk.stat().st_mtime, target))
        except OSError:
            continue
    return max(hits)[1] if hits else None


def saved_lately(brain: Any, kinds: tuple[str, ...] = ALL, now: float | None = None) -> list[Path]:
    """Files teammates saved in the last half hour, newest first."""
    now = now or time.time()
    out: list[Path] = []
    jobs = getattr(getattr(brain, "jobs", None), "jobs", None) or {}
    for job in sorted(jobs.values(), key=lambda j: -(j.ended_at or j.created_at)):
        if not job.ended_at or now - job.ended_at > LATELY_S:
            continue
        for o in job.outputs or []:
            p = Path(str(o))
            if p.suffix.lower() in kinds and p not in out and p.is_file():
                out.append(p)
    return out


def _titles(brain: Any) -> list[str]:
    from pyxi import windows

    w = brain._ctx.window if getattr(brain, "_ctx", None) else None
    out = [w.title] if w and w.title else []
    try:
        out += [t for _, t, _ in windows.open_windows() if t and t not in out]
    except Exception:
        pass
    return out


async def find(brain: Brain, kinds: tuple[str, ...] = ALL) -> Path | None:
    """The file of the document they are looking at (the front window first, then the other
    windows from the top), else the file a teammate saved most lately. None when there is
    neither: then Pyxi asks which file, it does not guess."""
    lately = saved_lately(brain, kinds)
    titles = await asyncio.to_thread(_titles, brain)
    for title in titles:
        name = named_in(title)
        if not name or Path(name).suffix.lower() not in kinds:
            # A title with no extension ("sales - SomeOffice"): only a file Pyxi saved can
            # be matched to it safely.
            for p in lately:
                if p.stem.casefold() and p.stem.casefold() in (title or "").casefold():
                    return p
            continue
        for p in lately:
            if p.name.casefold() == name.casefold():
                return p
        got = await asyncio.to_thread(from_recent, name)
        if got is not None:
            return got
        mine = Path.home() / "Documents" / "Pyxi" / name
        if mine.is_file():
            return mine
    return lately[0] if lately else None
