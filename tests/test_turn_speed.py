"""Every turn's speed from their last word: to the first thing they see or hear happen, and to
the end of the turn. Logged, kept on the turn's record and read by the scenario replays, so
Pyxi's wait can be set beside Skydive's (about a second from the last word to its click)."""

from __future__ import annotations

import asyncio
import sqlite3

from otto.types import ToolCall

from pyxi.companion.turns import TurnStore, speed_line
from test_answer_card import Scripted, make_brain, say


def stored(brain, column: str):
    with sqlite3.connect(brain.turns.db_path) as c:
        return c.execute(f"SELECT {column} FROM turns ORDER BY ts DESC LIMIT 1").fetchone()[0]


async def test_a_typed_turn_is_timed_from_the_send_to_its_first_word_and_its_end(settings):
    brain, _ = make_brain(settings)
    await brain.turn("Which one is cheapest?")
    speed = brain.last_speed
    assert speed["first"] in ("first sound", "first words")
    assert 0 <= speed["first_s"] <= speed["done_s"]
    assert stored(brain, "waited_ms") == int(speed["done_s"] * 1000)
    assert stored(brain, "first_move") == speed["first"]


async def test_something_done_on_screen_is_the_first_move_before_any_word(settings, monkeypatch):
    opened = ToolCall(id="q", name="quick_action", arguments={"action": "open_url", "value": "https://example.com"})
    brain, _ = make_brain(settings, Scripted([opened, say("Opened it.")]))

    async def quick(action, value):  # never opens a real page
        return None

    monkeypatch.setattr(brain, "_quick_action", quick)
    await brain.turn("open example.com")
    assert brain.last_speed["first"] == "quick_action"


async def test_a_spoken_turn_is_timed_from_when_they_let_go_not_from_the_words(settings):
    brain, _ = make_brain(settings)

    class Ears:
        hints: list[str] = []
        on_this_pc = False

        async def transcribe(self, audio, language="en", **kw):
            await asyncio.sleep(0.3)  # writing down what they said is part of their wait
            return "What time is it in Tokyo?", 0.3, "en"

    brain.stt = Ears()
    await brain.hear(b"audio")
    assert brain.last_speed["done_s"] >= 0.3
    assert brain._let_go_at is None  # used once: a typed turn after it is timed from its send
    await brain.turn("thanks")
    assert brain.last_speed["done_s"] < 0.3


async def test_pyxis_own_follow_ups_are_not_timed(settings):
    brain, _ = make_brain(settings)
    await brain.turn("A routine's reminder", synthetic=True)
    assert getattr(brain, "last_speed", None) is None
    assert stored(brain, "waited_ms") is None


def test_the_speed_line_says_the_first_move_and_the_end():
    assert speed_line({"first": "click", "first_s": 1.23, "done_s": 3.4}) == "first move 1.2s (click), done 3.4s"
    assert speed_line({"first": None, "first_s": None, "done_s": 2.0}) == "nothing seen or heard before the end, done 2.0s"


def test_an_older_history_gets_the_speed_columns(tmp_path):
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, ts REAL, latency_ms INTEGER)")
    TurnStore(db, tmp_path / "turns")
    with sqlite3.connect(db) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(turns)")}
    assert {"first_ms", "first_move", "waited_ms"} <= cols
