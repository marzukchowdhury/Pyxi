"""The file behind a document that is open in an app on screen.

Ledger edits the workbook open in Excel, Word or PowerPoint where it is (ledger_live.py). Any
other office app (LibreOffice, WPS, OnlyOffice, GenOffice, a viewer) has no such door, and
live that left Pyxi with two bad choices: do the job with the mouse, a cell at a time, or say
it couldn't find the file. But the file is on disk, and Ledger works on files. This finds it.

What names the file, in the window they are looking at:

1. the window's title ("sales (edited by Pyxi).xlsx - SomeOffice");
2. where the title does not say (GenOffice's is just "GenOffice", like WPS's and OnlyOffice's),
   the tab of the file along the top of the window: its name is one of the window's controls,
   or failing that one of the lines of text read off the screen. With several tabs open it is
   the active one: the tab that says it is chosen, else the one whose background stands out
   from the rest of the strip. When neither says, Pyxi asks which; it does not pick;
3. the app's own list of what it has open, for an app that keeps one (GenOffice).

Where that name is on disk, most certain first: a file a teammate saved in the last while;
the app's own record of the path; Windows' list of recently opened files; the files Pyxi's
teammates made; the usual folders (Desktop, Documents, Downloads); Windows Search, by the
exact name. A name found in two places by the looser of those is not guessed between.

A document open in a browser (Google Sheets) is not a file on this PC at all, even when a file
of the same name is: `locate` says so (``web``) and looks no further.

Nothing is found by guesswork: a name that isn't found in one of those places is not found,
and Pyxi says which name it saw and asks.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

SHEETS = (".xlsx", ".xlsm", ".csv")
DOCS = (".docx",)
DECKS = (".pptx",)
ALL = SHEETS + DOCS + DECKS + (".xls", ".ods", ".odt", ".odp", ".doc", ".ppt")
BY_APP = {"excel": (*SHEETS, ".xls", ".ods"), "word": (*DOCS, ".doc", ".odt"), "powerpoint": (*DECKS, ".ppt", ".odp")}
LATELY_S = 1800  # a file a teammate saved this recently is still "the file"
_EXT = r"(?:xlsx|xlsm|xls|csv|docx|doc|pptx|ppt|ods|odt|odp)"
_NAME = re.compile(r"([^\\/:*?\"<>|\r\n]+?\." + _EXT + r")(?=$|[\s\]\)\-–—|*])", re.I)
# A tab's own words: the file's name and nothing else (a star or a dot for "not saved").
_WHOLE = re.compile(r"[*•●\s]*([^\\/:*?\"<>|\r\n]+?\." + _EXT + r")[*•●\s]*", re.I)
_BROWSER = re.compile(r"(?i)chrome|firefox|msedge|brave|opera|vivaldi|iexplore|arc\.exe|zen\.exe")
WEB_DOC = re.compile(r"(?i) - Google (Sheets|Docs|Slides)\b")
TAB_BAND = 150  # a tab strip is within this many pixels of the top of its window
_TAB_ROLES = {"Tab", "TabItem"}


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


def names_in(title: str) -> list[str]:
    """Every file name a title could be showing, longest first. "Q3 - sales.xlsx - SomeOffice"
    may be the file "Q3 - sales.xlsx" or the file "sales.xlsx" in a workbook pane called Q3:
    only the disk can say which, so both are offered and the one that exists is taken."""
    out: list[str] = []
    for m in _NAME.finditer(title or ""):
        run = m.group(1).strip(" -–—|*[(")
        parts = re.split(r"(\s[-–—|]\s)", run)
        for i in range(0, len(parts), 2):
            name = "".join(parts[i:]).strip(" -–—|*[(")
            if name and name not in out:
                out.append(name)
    return sorted(out, key=len, reverse=True)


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
        for o in [*(getattr(job, "theirs", None) or []), *(job.outputs or [])]:
            p = Path(str(o))
            if p.suffix.lower() in kinds and p not in out and p.is_file():
                out.append(p)
    return out


# ------------------------------------------------------------------ where a name is on disk
def genoffice_open(folder: Path | None = None) -> list[Path]:
    """The files GenOffice says it has open: it writes their full paths to a small file of its
    own each time a tab opens or closes. Only those that are still there."""
    folder = folder or Path(os.environ.get("APPDATA", "")) / "GenOffice"
    try:
        data = json.loads((folder / "open-documents.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    paths = data.get("paths") if isinstance(data, dict) else None
    out: list[Path] = []
    for p in paths if isinstance(paths, list) else []:
        try:
            if isinstance(p, str) and Path(p).is_file():
                out.append(Path(p))
        except OSError:
            continue
    return out


# An app that keeps its own list of the files it has open, by its program's name.
APP_RECORDS = {"genoffice": genoffice_open}


def app_records(process: str) -> list[Path]:
    """What the app itself says it has open ([] for an app that keeps no such list)."""
    key = Path(process or "").stem.casefold()
    reader = APP_RECORDS.get(key)
    try:
        return reader() if reader else []
    except Exception:  # another program's file, in whatever state it left it
        log.debug("couldn't read %s's list of open files", key, exc_info=True)
        return []


def usual_folders() -> list[Path]:
    """Where people keep the files they open, on this PC and in its OneDrive."""
    home = Path.home()
    roots = [home, *(Path(v) for k in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial") if (v := os.environ.get(k)))]
    out: list[Path] = []
    for root in roots:
        for sub in ("Desktop", "Documents", "Downloads", "Documents/Pyxi"):
            p = root / sub
            if p not in out:
                out.append(p)
    return out


def search_by_name(name: str, limit: int = 5) -> list[Path] | None:
    """Windows Search for files with exactly this name, anywhere it indexes (None when the
    index can't be asked)."""
    if os.name != "nt":
        return None
    try:
        import comtypes.client  # comes with uiautomation
    except ImportError:
        return None
    sql = (
        f"SELECT TOP {int(limit)} System.ItemPathDisplay FROM SystemIndex WHERE "
        "System.FileName = '" + name.replace("'", "''") + "' AND System.FileAttributes <> 16"
    )
    try:
        conn = comtypes.client.CreateObject("ADODB.Connection")
        conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        try:
            rs = comtypes.client.CreateObject("ADODB.Recordset")
            rs.Open(sql, conn)
            out: list[Path] = []
            while not rs.EOF:
                path = str(rs.Fields.Item(0).Value or "")
                if path and Path(path).is_file():
                    out.append(Path(path))
                rs.MoveNext()
            rs.Close()
            return out
        finally:
            conn.Close()
    except Exception:
        return None


def _made(brain: Any) -> list[Path]:
    """The files Pyxi's teammates made (pyxi/made.py), newest first."""
    data_dir = getattr(getattr(brain, "settings", None), "data_dir", None)
    if data_dir is None:
        return []
    from pyxi import made

    return [Path(p) for p in reversed(made.load(data_dir))]


def made_by_pyxi(brain: Any) -> list[Path]:
    """The files Pyxi's teammates made that are still there, newest first."""
    return [p for p in _made(brain) if p.is_file()]


def _same(paths: list[Path]) -> list[Path]:
    """The same file once, however its path was written."""
    out: dict[str, Path] = {}
    for p in paths:
        out.setdefault(os.path.normcase(os.path.abspath(p)), p)
    return list(out.values())


def resolve(name: str, brain: Any = None, lately: list[Path] | None = None, records: list[Path] | None = None) -> list[Path]:
    """Where the file called ``name`` is. One path: found. None: not found. Several: files of
    that name in more than one place, and nothing on screen says which (the caller asks)."""
    want = name.casefold()
    for p in lately or []:
        if p.name.casefold() == want:
            return [p]
    hits = _same([p for p in records or [] if p.name.casefold() == want])
    if hits:
        return hits
    got = from_recent(name)
    if got is not None:
        return [got]
    loose: list[Path] = [p for p in _made(brain) if p.name.casefold() == want and p.is_file()]
    for folder in usual_folders():
        try:
            if (folder / name).is_file():
                loose.append(folder / name)
        except OSError:
            continue
    if not loose:
        loose = search_by_name(name) or []
    return _same(loose)


# ------------------------------------------------------------------ what the window shows
@dataclass
class Tab:
    name: str
    rect: tuple[int, int, int, int] | None = None
    chosen: bool = False
    guess: bool = False  # read off the picture, as one of the tails of a line of the strip


def _is_browser(window: Any) -> bool:
    return bool(_BROWSER.search(str(getattr(window, "process", "") or "")))


def tabs_shown(ctx: Any, kinds: tuple[str, ...] = ALL) -> list[Tab]:
    """The file tabs along the top of the window that was looked at: each control (or, when the
    window's controls could not be read, each line of text) there that is a file's name. None
    for a browser: a file named on a web page is not a file open on this PC."""
    window = getattr(ctx, "window", None)
    if window is None or getattr(ctx, "excluded", None) or _is_browser(window):
        return []
    hwnd = getattr(window, "hwnd", 0) or 0
    top = (getattr(window, "rect", None) or (0, 0, 0, 0))[1]
    by_id = {e.id: e for e in getattr(ctx, "elements", None) or []}
    out: list[Tab] = []

    def add(name: str, rect: Any, chosen: bool, guess: bool = False) -> None:
        if Path(name).suffix.lower() not in kinds:
            return
        old = next((t for t in out if t.name.casefold() == name.casefold()), None)
        if old is None:
            out.append(Tab(name, tuple(rect) if rect else None, chosen, guess))
        elif chosen:
            old.chosen = True

    for e in by_id.values():
        if getattr(e, "hwnd", 0) not in (0, hwnd):
            continue  # a control of another window in the picture
        m = _WHOLE.fullmatch(e.name or "")
        if not m:
            continue
        in_band = top <= e.rect[1] <= top + TAB_BAND
        if e.role not in _TAB_ROLES and not in_band:
            continue  # a file named down in the document or in a list, not a tab of the window
        parent = by_id.get(e.parent) if e.parent is not None else None
        add(m.group(1).strip(), e.rect, bool(e.chosen or (parent is not None and parent.chosen)))
    if out:
        return out
    for line in getattr(ctx, "text", None) or []:  # read off the picture: the tree said nothing
        if not top <= line.rect[1] <= top + TAB_BAND:
            continue
        for m in _NAME.finditer(line.text or ""):
            # A line of the strip may run several tabs together ("Home  sales 2026.xlsx"), so
            # every tail of it that ends in the file's ending is offered, longest first.
            words = m.group(1).split()
            for i in range(len(words)):
                add(" ".join(words[i:]).strip(" -–—|*[("), line.rect, False, True)
    return out


def _background(ctx: Any, rect: tuple[int, int, int, int]) -> tuple[int, int, int] | None:
    """The colour a tab is drawn on: the commonest colour just around its words."""
    crop = getattr(ctx, "crop", None)
    picture = crop(rect, 5) if callable(crop) else None
    if picture is None or picture.width < 4 or picture.height < 4:
        return None
    colours = picture.convert("RGB").getcolors(picture.width * picture.height) or []
    return max(colours)[1] if colours else None


def _far(a: tuple[int, int, int], b: tuple[int, int, int]) -> bool:
    return max(abs(x - y) for x, y in zip(a, b, strict=True)) > 12


def active_tab(tabs: list[Tab], ctx: Any) -> Tab | None:
    """Which of several file tabs is the one in front. The tab that says it is chosen; else
    the one drawn on a different background from all the others (and, with only two, from the
    empty strip beside them). None when nothing says: then Pyxi asks, it never picks."""
    if len(tabs) == 1:
        return tabs[0]
    chosen = [t for t in tabs if t.chosen]
    if len(chosen) == 1:
        return chosen[0]
    if chosen or any(t.rect is None for t in tabs):
        return None
    grounds = [_background(ctx, t.rect) for t in tabs]  # type: ignore[arg-type]
    if any(g is None for g in grounds):
        return None
    if len(tabs) == 2:
        # The strip itself, past the last tab: the tab that isn't that colour is the lit one.
        last = max(tabs, key=lambda t: t.rect[0])  # type: ignore[index]
        x, y, w, h = last.rect  # type: ignore[misc]
        strip = _background(ctx, (x + w + 160, y, 60, h))
        if strip is None:
            return None
        odd = [t for t, g in zip(tabs, grounds, strict=True) if _far(g, strip)]  # type: ignore[arg-type]
        return odd[0] if len(odd) == 1 else None
    odd = [
        t
        for t, g in zip(tabs, grounds, strict=True)
        if all(_far(g, o) for o in grounds if o is not g)  # type: ignore[arg-type]
    ]
    rest = [g for t, g in zip(tabs, grounds, strict=True) if t not in odd]
    alike = all(not _far(a, rest[0]) for a in rest) if rest else False  # type: ignore[arg-type]
    return odd[0] if len(odd) == 1 and alike else None


@dataclass
class Found:
    """What `locate` worked out. ``path``: the file, when it is sure of one. Else why not:
    ``seen`` is a file name on screen that could not be found on disk, ``choices`` the names
    (or paths) it cannot tell between, ``web`` the title of a document that is open in a
    browser and so is not a file on this PC."""

    path: Path | None = None
    how: str = ""
    seen: str = ""
    choices: list[str] = field(default_factory=list)
    web: str = ""


def _titles(brain: Any) -> list[str]:
    from pyxi import windows

    w = brain._ctx.window if getattr(brain, "_ctx", None) else None
    out = [w.title] if w and w.title else []
    try:
        out += [t for _, t, _ in windows.open_windows() if t and t not in out]
    except Exception:
        pass
    return out


def _open_programs() -> list[str]:
    from pyxi import windows

    try:
        return [exe for _, _, exe in windows.open_windows(minimized=True)]
    except Exception:
        return []


def _locate(brain: Any, kinds: tuple[str, ...], originals: bool = False) -> Found:
    """``originals``: they said "this file, not a separate file", so a copy Ledger made
    ("sales (edited by Pyxi).xlsx") is not what they mean while the file it was made from
    is open beside it. Such a copy is left out of the app's list and of the tabs, and the
    two are then not something to ask about."""
    lately = saved_lately(brain, kinds)
    ctx = getattr(brain, "_ctx", None)
    front = getattr(ctx, "window", None)
    front_title = str(getattr(front, "title", "") or "")
    if front is not None and WEB_DOC.search(front_title):
        # Open in a browser: the file is Google's. A file of the same name on this PC may be
        # an older copy, and the newest thing a teammate saved is some other file altogether.
        return Found(web=front_title)
    process = str(getattr(front, "process", "") or "")
    records = [p for p in app_records(process) if p.suffix.lower() in kinds] if process else []
    from pyxi.agents import ledger_inplace

    if originals:
        keep = ledger_inplace.without_copies([p.name for p in records])
        records = [p for p in records if p.name in keep]
    seen = ""

    def where(name: str) -> Found | None:
        hits = resolve(name, brain, lately, records)
        if len(hits) == 1:
            return Found(hits[0], "name", name)
        if hits:
            return Found(seen=name, choices=[str(p) for p in hits])
        return None

    # 1. The title of the window they are looking at.
    for name in names_in(front_title):
        if Path(name).suffix.lower() in kinds and (got := where(name)):
            return got
    named = named_in(front_title)
    if named and Path(named).suffix.lower() in kinds:
        seen = named
    if not named:
        for p in lately:  # "sales - SomeOffice": only a file Pyxi saved can be matched to it
            if p.stem.casefold() and p.stem.casefold() in front_title.casefold():
                return Found(p, "saved")
    # 2. Its tabs, when the title does not say.
    if not seen and ctx is not None:
        tabs = tabs_shown(ctx, kinds)
        if tabs and tabs[0].guess:
            # A line read off the picture offers every tail of itself: the longest that is a
            # file is the tab, and its own tails are not other tabs.
            real = sorted((t for t in tabs if resolve(t.name, brain, lately, records)), key=lambda t: -len(t.name))
            kept: list[Tab] = []
            for t in real:
                if not any(k.name.casefold().endswith(t.name.casefold()) for k in kept):
                    kept.append(t)
            tabs = kept or [max(tabs, key=lambda t: len(t.name))]
        if originals and len(tabs) > 1:
            keep = ledger_inplace.without_copies([t.name for t in tabs])
            tabs = [t for t in tabs if t.name in keep]
        if tabs:
            tab = active_tab(tabs, ctx) if not tabs[0].guess or len(tabs) == 1 else None
            if tab is None:
                return Found(choices=[t.name for t in tabs])
            if got := where(tab.name):
                return got
            seen = tab.name
    # 3. What the app itself says it has open.
    if not seen and records:
        if len(records) == 1:
            return Found(records[0], "app")
        return Found(choices=[p.name for p in records])
    if seen:
        return Found(seen=seen)  # named on screen and not found: never some other file instead
    # 4. The other windows, from the top.
    for title in _titles(brain)[1 if front_title else 0 :]:
        if WEB_DOC.search(title):
            continue
        names = [n for n in names_in(title) if Path(n).suffix.lower() in kinds]
        if not names:
            for p in lately:
                if p.stem.casefold() and p.stem.casefold() in (title or "").casefold():
                    return Found(p, "saved")
            continue
        for name in names:
            got = where(name)
            if got is not None and got.path is not None:
                return got
    # 5. An app behind, whose title names nothing but which lists the one file it has open.
    for exe in _open_programs():
        if exe and Path(exe).name.casefold() != Path(process).name.casefold():
            behind = [p for p in app_records(exe) if p.suffix.lower() in kinds]
            if len(behind) == 1:
                return Found(behind[0], "app")
    return Found(lately[0], "saved") if lately else Found()


async def locate(brain: Brain, kinds: tuple[str, ...] = ALL) -> Found:
    """The file of the document they are looking at, or why it could not be told (see Found)."""
    return await asyncio.to_thread(_locate, brain, kinds)


async def find_original(brain: Brain, kinds: tuple[str, ...] = ALL) -> Path | None:
    """`find`, for "this file, not a separate file": between a file and the copy of it that
    Ledger made, both open, it is the file. For when `find` could not tell the two apart."""
    found = await asyncio.to_thread(_locate, brain, kinds, True)
    try:
        brain._opendoc = found
    except Exception:
        pass
    return found.path


async def find(brain: Brain, kinds: tuple[str, ...] = ALL) -> Path | None:
    """The file of the document they are looking at (the front window first: its title, then
    its tabs, then the app's own list; then the other windows from the top), else the file a
    teammate saved most lately. None when there is none it is sure of: then Pyxi asks which
    file, it does not guess. What it saw on the way is kept for the asking (`last`)."""
    found = await locate(brain, kinds)
    try:
        brain._opendoc = found
    except Exception:
        pass
    return found.path


def last(brain: Any) -> Found:
    """What the last `find` saw, for saying why it found nothing."""
    got = getattr(brain, "_opendoc", None)
    return got if isinstance(got, Found) else Found()
