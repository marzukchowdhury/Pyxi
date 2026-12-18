"""The replays' screens are kept apart from Pyxi's history, so clearing the history can't take
them (on 3 December it took every one, and 228 of 237 replays stopped running)."""

from __future__ import annotations

import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scenario_screens as screens  # noqa: E402

SCREEN = """Foreground app: firefox | window: 'Example - Mozilla Firefox'
Screenshot: 800x600 px (every position below is in these screenshot px)
UI elements (3 of 3, from the accessibility tree):
  [1] Button "Sign in" @(600,20,120x40)
  [2] MenuItem "Reload Tab" @(100,300,200x30)
  [3] Edit "Search" @(100,100,300x30)

Text read from the pixels (OCR, top to bottom; includes text inside images, so frame or underline these, or quote their exact words):
[10] "Sign in" @(620,30,60x16)
[11] "Welcome to example.com" @(100,200,240x20)
"""


def history(path: Path, turn_id: str, image: str | None = None) -> Path:
    with closing(sqlite3.connect(path)) as c, c:
        c.execute("CREATE TABLE turns (id TEXT, screen_text TEXT, app TEXT, window TEXT, image_path TEXT)")
        c.execute("INSERT INTO turns VALUES (?,?,?,?,?)", (turn_id, SCREEN, "firefox", "Example", image))
    return path


def test_a_screen_read_from_the_history_is_kept_and_outlives_it(tmp_path):
    db, kept = history(tmp_path / "pyxi.db", "turn_1"), tmp_path / "kept"
    first = screens.saved("turn_1", db, kept)
    db.unlink()  # the history is cleared
    again = screens.saved("turn_1", db, kept)
    assert again.text == first.text == SCREEN and again.app == "firefox"


def test_its_picture_is_kept_with_it(tmp_path):
    from PIL import Image

    shot = tmp_path / "turn_1.jpg"
    Image.new("RGB", (800, 600), (10, 20, 30)).save(shot)
    db, kept = history(tmp_path / "pyxi.db", "turn_1", str(shot)), tmp_path / "kept"
    screens.saved("turn_1", db, kept)
    shot.unlink()
    assert screens.saved("turn_1", db, kept).image == kept / "turn_1.jpg"


def test_a_screen_nowhere_says_where_it_was_looked_for(tmp_path):
    with pytest.raises(SystemExit, match="scripts/screens"):
        screens.saved("turn_gone", tmp_path / "none.db", tmp_path / "kept")


def test_a_picture_that_is_gone_is_drawn_from_what_was_read_off_the_pixels():
    shot = screens.drawn(SCREEN)
    assert shot.size == (800, 600)

    def ink(box: tuple[int, int, int, int]) -> bool:
        return any(colour != (250, 250, 252) for _n, colour in shot.crop(box).getcolors(1 << 20))

    assert ink((620, 30, 680, 46))  # "Sign in", where it was read
    assert ink((600, 20, 601, 60))  # and the button round it
    # A shut menu is in the accessibility tree but was never on screen: not drawn.
    assert not ink((100, 300, 300, 330))


@pytest.mark.parametrize("path", sorted((ROOT / "scripts/screens").glob("*.txt")), ids=lambda p: p.stem)
def test_every_made_up_screen_reads_like_a_saved_one(path):
    s = screens.saved(f"drawn:{path.stem}")
    elements, lines = screens.parts(s.text)
    assert s.app and s.window and elements and lines and s.image is None
    # The repo is public: made-up people, and only these sites.
    assert "@" not in re.sub(r"@\(", "", s.text)
    sites = set(re.findall(r"\b[a-z0-9.-]+\.(?:com|ca|org|net)\b", s.text))
    assert sites <= {"facebook.com", "accountscenter.facebook.com", "docs.google.com", "amazon.ca", "example.com"}


def test_every_replay_has_its_screen():
    # (Read as text: importing the replays would swap out parts of Pyxi for the whole run.)
    source = (ROOT / "scripts/scenarios.py").read_text(encoding="utf-8")
    names = set(re.findall(r'"drawn:(\w+)"', source))
    assert len(names) == 9
    for name in names:
        assert (ROOT / "scripts/screens" / f"{name}.txt").exists(), name
