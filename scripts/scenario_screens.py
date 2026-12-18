"""The screens the scenario replays run on, kept where clearing Pyxi's history can't reach them.

A replay rebuilds a screen Pyxi saw in a recorded turn. Those turns lived only in the dev
history (.pyxi/pyxi.db), and on 3 December the history was cleared: every recorded screen
went, and 228 of 237 replays could no longer run. Now:

- a screen of their own is copied, the first time a replay reads it, into a private folder
  (.pyxi/scenario_screens, never in the repo: it shows their real windows), and read from
  there afterwards, whatever happens to the history;
- a made-up screen (scripts/screens/<name>.txt, made-up names and example.com only) is
  written in the same words a saved screen is;
- a screen whose picture is gone is drawn from its words: every element and line of text,
  where it was.

usage: python scripts/scenario_screens.py keep <history.db> [...]   (copy what old histories hold)
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

HISTORY = Path(".pyxi/pyxi.db")
KEPT = Path(os.environ.get("SCEN_SCREENS", ".pyxi/scenario_screens"))
MADE_UP = Path(__file__).parent / "screens"
EL = re.compile(r'^\s*\[(\d+)\] (\w+)(?: "(.*)")? @\((-?\d+),(-?\d+),(\d+)x(\d+)\)')
OCR = re.compile(r'^\[(\d+)\] "(.*)" @\((-?\d+),(-?\d+),(\d+)x(\d+)\)')
HEAD = re.compile(r"^Foreground app: (.*?) \| window: ['\"](.*)['\"]\s*$")
SIZE = re.compile(r"Screen(?:shot)?: (\d+)x(\d+)")
SCHEMA = "CREATE TABLE IF NOT EXISTS screens (id TEXT PRIMARY KEY, screen_text TEXT, app TEXT, window TEXT)"


@dataclass
class Saved:
    text: str
    app: str
    window: str
    image: Path | None  # None: drawn from the words


def _row(db: Path, turn_id: str) -> tuple[str, str, str, str | None] | None:
    if not db.exists():
        return None
    with closing(sqlite3.connect(db)) as c, c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='turns'").fetchone():
            return None
        return c.execute(
            "SELECT screen_text, app, window, image_path FROM turns WHERE id = ? AND screen_text IS NOT NULL",
            (turn_id,),
        ).fetchone()


def keep(turn_id: str, text: str, app: str, window: str, image: str | None, into: Path = KEPT) -> None:
    """A screen of theirs, copied where a cleared history can't take it."""
    into.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(into / "screens.db")) as c, c:
        c.execute(SCHEMA)
        c.execute("INSERT OR REPLACE INTO screens VALUES (?,?,?,?)", (turn_id, text, app, window))
    if image and Path(image).exists():
        shutil.copyfile(image, into / f"{turn_id}.jpg")


def saved(turn_id: str, history: Path = HISTORY, kept: Path = KEPT, made_up: Path = MADE_UP) -> Saved:
    """The screen a replay runs on: made up, kept, or (kept from now on) from the history."""
    if turn_id.startswith("drawn:"):
        text = (made_up / f"{turn_id[6:]}.txt").read_text(encoding="utf-8")
        head = HEAD.match(text.splitlines()[0])
        app, window = (head.group(1), head.group(2)) if head else ("", "")
        return Saved(text, app, window, None)
    db = kept / "screens.db"
    if db.exists():
        with closing(sqlite3.connect(db)) as c, c:
            c.execute(SCHEMA)
            row = c.execute("SELECT screen_text, app, window FROM screens WHERE id = ?", (turn_id,)).fetchone()
        if row:
            shot = kept / f"{turn_id}.jpg"
            return Saved(row[0], row[1] or "", row[2] or "", shot if shot.exists() else None)
    row = _row(history, turn_id)
    if row is None:
        raise SystemExit(
            f"The screen {turn_id} is in neither {kept} nor {history}. Give the scenario another "
            "screen, or make one up in scripts/screens/."
        )
    text, app, window, image = row
    keep(turn_id, text, app or "", window or "", image, kept)
    return saved(turn_id, history, kept, made_up)


def size_of(text: str) -> tuple[int, int]:
    m = SIZE.search(text)
    return (int(m.group(1)), int(m.group(2))) if m else (1920, 1080)


def parts(text: str) -> tuple[list[tuple[int, str, str, tuple[int, int, int, int]]], list[tuple[int, str, tuple[int, int, int, int]]]]:
    """The elements (id, role, name, rect) and the lines of text read from the pixels."""
    elements, lines, in_ocr = [], [], False
    for line in text.splitlines():
        if line.startswith("Text read from the pixels"):
            in_ocr = True
            continue
        if in_ocr and (m := OCR.match(line)):
            i, t, x, y, w, h = m.groups()
            lines.append((int(i), t, (int(x), int(y), int(w), int(h))))
        elif not in_ocr and (m := EL.match(line)):
            i, role, name, x, y, w, h = m.groups()
            elements.append((int(i), role, name or "", (int(x), int(y), int(w), int(h))))
    return elements, lines


BOXED = {"Button", "Edit", "ComboBox", "TabItem", "ListItem", "MenuItem", "CheckBox", "Hyperlink", "DataItem"}


def drawn(text: str) -> Image.Image:
    """The screen drawn from its words: each line of text where it was read off the pixels,
    and a box round a control with read text inside it. Only what was seen: the
    accessibility tree also lists menus that were shut (a browser's tab and bookmark menus),
    and drawn, they looked open."""
    w, h = size_of(text)
    shot = Image.new("RGB", (w, h), (250, 250, 252))
    draw = ImageDraw.Draw(shot)
    elements, lines = parts(text)
    centres = [(x + ww // 2, y + hh // 2) for _i, _t, (x, y, ww, hh) in lines]
    for _i, role, _name, (x, y, ww, hh) in elements:
        if role in BOXED and any(x <= cx <= x + ww and y <= cy <= y + hh for cx, cy in centres):
            draw.rectangle((x, y, x + ww, y + hh), outline=(190, 190, 200))
    for _i, t, (x, y, _ww, _hh) in lines:
        draw.text((x, y), t, fill=(25, 25, 30))
    return shot


def picture(s: Saved) -> Image.Image:
    w, h = size_of(s.text)
    if s.image is not None:
        return Image.open(s.image).convert("RGB").resize((w, h))
    return drawn(s.text)


def main() -> None:
    if len(sys.argv) < 3 or sys.argv[1] != "keep":
        raise SystemExit(__doc__)
    sys.path.insert(0, str(Path(__file__).parent))
    from scenarios import SCENARIOS

    wanted = {tid for _n, tid, _q, _e in SCENARIOS if str(tid).startswith("turn_")}
    have = set()
    if (KEPT / "screens.db").exists():
        with closing(sqlite3.connect(KEPT / "screens.db")) as c, c:
            have = {r[0] for r in c.execute("SELECT id FROM screens")}
    for db in map(Path, sys.argv[2:]):
        for tid in sorted(wanted - have):
            if row := _row(db, tid):
                keep(tid, row[0], row[1] or "", row[2] or "", row[3])
                have.add(tid)
                print(f"kept {tid} from {db}")
    for tid in sorted(wanted - have):
        print(f"still missing {tid}")


if __name__ == "__main__":
    main()
