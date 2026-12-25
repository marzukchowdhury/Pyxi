"""Tidying a folder (the Desktop, Downloads): look, plan, ask once, move, and keep an undo.

Only ever moves files into folders inside the same folder. Never deletes, never overwrites
(a name that's taken becomes "name (2).ext"), never touches hidden or system files, and writes
every move to an undo log first, so "undo that" puts everything back exactly where it was.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

KNOWN = {  # Windows known-folder ids: the real place, even when OneDrive has moved it
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
}
SKIP = {"desktop.ini", "thumbs.db", ".ds_store"}
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]|^\.+$')


def known_folder(name: str) -> Path | None:
    key = name.strip().lower()
    if sys.platform == "win32" and key in KNOWN:
        try:
            buf = ctypes.c_wchar_p()
            guid = uuid.UUID(KNOWN[key])
            raw = (ctypes.c_byte * 16).from_buffer_copy(guid.bytes_le)
            if ctypes.windll.shell32.SHGetKnownFolderPath(raw, 0, None, ctypes.byref(buf)) == 0:  # type: ignore[attr-defined]
                path = Path(buf.value)
                ctypes.windll.ole32.CoTaskMemFree(buf)  # type: ignore[attr-defined]
                return path
        except OSError:
            pass
    fallback = Path.home() / key.capitalize()
    return fallback if key in KNOWN and fallback.is_dir() else None


_FOLDER_WORDS = re.compile(r"(?i)^(?:my|the|a)\s+|\s+(?:folder|directory)$")
_INSIDE = re.compile(r"(?i)^(.+?)\s+(?:on|in|inside|under)\s+(?:my\s+|the\s+)?(.+)$")


def _bare(name: str) -> str:
    name = name.strip().strip("\"'")
    while (cut := _FOLDER_WORDS.sub("", name).strip()) != name and cut:
        name = cut
    return name


def find_folder(name: str, roots: list[Path] | None = None) -> Path | None:
    """The folder they mean: one of the known ones, a full path, or one inside them, by name
    ("Pyxi test folder on my desktop", "Desktop/Invoices"). Live, 24 December: a folder on
    the Desktop could not be tidied at all; only the Desktop itself was offered."""
    said = name.strip().strip("\"'")
    if not said:
        return None
    if found := known_folder(_bare(said)):
        return found
    try:
        if Path(said).is_absolute():
            return Path(said) if Path(said).is_dir() else None
    except (OSError, ValueError):
        return None
    places = [p for p in (roots or [known_folder(k) for k in KNOWN]) if p and p.is_dir()]
    if (m := _INSIDE.match(said)) and (inside := find_folder(m[2], roots)):
        said, places = m[1], [inside]
    parts = [p for p in re.split(r"[\\/]+", said) if p.strip()]
    if len(parts) > 1 and (top := find_folder(parts[0], roots)):
        parts, places = parts[1:], [top]
    for place in places:
        here: Path | None = place
        for part in parts:
            here = _child(here, part) if here else None
        if here:
            return here
    return None


def the_one_inside(folder: Path, said: str) -> Path:
    """"Tidy the messy folder in work6" is the one called "messy folder", not work6. Live, 24
    December: the plan was for all of work6."""
    try:
        inside = [p for p in folder.iterdir() if p.is_dir() and not _hidden(p)]
    except OSError:
        return folder
    for p in sorted(inside, key=lambda p: -len(p.name)):
        if re.search(rf"(?i)\b{re.escape(p.name)}\b\W+(?:(?:sub)?folder\W+)?(?:in|inside|on|under|from|of)\W+(?:\w+\W+){{0,3}}{re.escape(folder.name)}\b", said):
            return p
    return folder


def _child(folder: Path, name: str) -> Path | None:
    """A folder directly inside, or one level further down, by its name."""
    wants = {name.strip().lower(), _bare(name).lower()}
    try:
        inside = [p for p in folder.iterdir() if p.is_dir() and not _hidden(p)]
    except OSError:
        return None
    for p in inside:
        if p.name.lower() in wants or _bare(p.name).lower() in wants:
            return p
    for p in inside:
        try:
            for q in p.iterdir():
                if q.name.lower() in wants and q.is_dir() and not _hidden(q):
                    return q
        except OSError:
            continue
    return None


def _hidden(p: Path) -> bool:
    if p.name.lower() in SKIP or p.name.startswith("~$"):
        return True
    try:
        return bool(os.stat(p).st_file_attributes & (0x2 | 0x4))  # hidden or system
    except (AttributeError, OSError):
        return p.name.startswith(".")


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def listing(folder: Path, limit: int = 250) -> str:
    """What's in it, for planning: loose files (name, size, date) and the folders already there."""
    files, dirs = [], []
    for p in sorted(folder.iterdir(), key=lambda q: q.name.lower()):
        if _hidden(p):
            continue
        (dirs if p.is_dir() else files).append(p)
    lines = [f"{folder} has {len(files)} loose files and {len(dirs)} folders."]
    if dirs:
        lines.append("Folders already there: " + ", ".join(d.name for d in dirs[:60]))
    for p in files[:limit]:
        st = p.stat()
        when = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
        lines.append(f"- {p.name} ({_size(st.st_size)}, {when})")
    if len(files) > limit:
        lines.append(f"(and {len(files) - limit} more)")
    return "\n".join(lines)


@dataclass
class Plan:
    folder: Path
    moves: list[tuple[str, str]] = field(default_factory=list)  # (file name, into folder)
    problems: list[str] = field(default_factory=list)

    def summary(self) -> str:
        groups: dict[str, int] = {}
        for _, into in self.moves:
            groups[into] = groups.get(into, 0) + 1
        parts = ", ".join(f"{k} ({v})" for k, v in sorted(groups.items(), key=lambda kv: -kv[1]))
        return f"Move {len(self.moves)} files into {len(groups)} folders: {parts}."


def make_plan(folder: Path, groups: list[dict]) -> Plan:
    """Check the model's plan against what's really there before anything moves."""
    plan = Plan(folder)
    seen: set[str] = set()
    for g in groups:
        into = str(g.get("folder") or "").strip().rstrip(". ")
        if not into or BAD_NAME.search(into) or len(into) > 60:
            plan.problems.append(f"skipped a group with a bad folder name {into!r}")
            continue
        for name in g.get("files") or []:
            name = str(name)
            src = folder / name
            if name in seen or "/" in name or "\\" in name:
                continue
            if not src.exists() or src.is_dir() or _hidden(src):
                plan.problems.append(f"{name!r} isn't a loose file there")
                continue
            seen.add(name)
            plan.moves.append((name, into))
    return plan


def _free(target: Path) -> Path:
    if not target.exists():
        return target
    for i in range(2, 1000):
        cand = target.with_name(f"{target.stem} ({i}){target.suffix}")
        if not cand.exists():
            return cand
    raise FileExistsError(target)


def apply(plan: Plan, log_dir: Path) -> tuple[int, list[str], Path]:
    """Move the files, logging each move before it happens. Returns (moved, failures, log)."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"tidy-{time.strftime('%Y%m%d-%H%M%S')}.json"
    record: dict = {"folder": str(plan.folder), "made": [], "moves": []}
    failed: list[str] = []
    for name, into in plan.moves:
        dest_dir = plan.folder / into
        if not dest_dir.exists():
            dest_dir.mkdir()
            record["made"].append(str(dest_dir))
        src, dst = plan.folder / name, _free(dest_dir / name)
        record["moves"].append([str(src), str(dst)])
        log_path.write_text(json.dumps(record, indent=1))
        try:
            shutil.move(str(src), str(dst))
        except OSError as exc:  # open in another app, permissions
            record["moves"].pop()
            failed.append(f"{name}: {exc.strerror or exc}")
    log_path.write_text(json.dumps(record, indent=1))
    return len(record["moves"]), failed, log_path


def undo_last(log_dir: Path) -> str:
    logs = sorted(log_dir.glob("tidy-*.json"))
    if not logs:
        return "There's nothing of mine to undo."
    return undo_log(logs[-1])


def undo_log(log_path: Path) -> str:
    """Put back the moves in one tidy's log (the activity log's Undo for that tidy)."""
    if not log_path.exists():
        return "That tidy was already undone."
    record = json.loads(log_path.read_text())
    back, failed = 0, []
    for src, dst in reversed(record["moves"]):
        if not Path(dst).exists():
            continue
        try:
            shutil.move(dst, _free(Path(src)))
            back += 1
        except OSError:
            failed.append(Path(dst).name)
    for d in record["made"]:
        try:
            Path(d).rmdir()  # only if it's empty again: anything they added stays
        except OSError:
            pass
    if failed:
        # The record is kept, so the same Undo finishes the job once those are closed. It
        # used to be marked undone here, and the files left behind could never go back.
        return (
            f"Put {back} files back where they were. {len(failed)} couldn't move back "
            f"({', '.join(failed[:3])}{' and more' if len(failed) > 3 else ''}): they may be "
            "open in another app. Close them, then undo again."
        )
    log_path.rename(log_path.with_suffix(".undone"))
    return f"Put {back} files back where they were."
