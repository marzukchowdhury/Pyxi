"""Background lines are said once, while they are news, and never over someone talking.

Live, 3 December, at 08:09: Pyxi said "Ledger finished both. They're on the cards." and then
"The heading is now in Times New Roman..." and "Your new total column is ready...": the jobs
told together each told themselves as well.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from pyxi.companion import brain as brain_mod
from pyxi.companion.brain import Brain
from test_answer_card import Scripted, make_brain, say


@pytest.fixture(autouse=True)
def no_wait_for_silence(monkeypatch):
    monkeypatch.setattr(Brain, "QUIET_BEFORE_SPEAKING_S", 0.0)


def shown(rec) -> list[str]:
    """What was said, one entry per line (a line's sentences joined again)."""
    said = " ".join(s["text"] for s in rec.of("say"))
    return [said] if said else []


def entry(line: str, *, ended: float, fresh: float = 0.0, ok: bool = True) -> dict:
    return {"line": line, "agent": "Ledger", "ok": ok, "ended": ended, "fresh": fresh, "told": False}


async def tell_all(brain, entries: list[dict]) -> None:
    brain._results_waiting = list(entries)
    await asyncio.gather(
        *(
            brain._say_when_free(
                e["line"], about="Ledger", since=brain._turn_id, result=e["line"],
                ended=e["ended"], fresh=e["fresh"], entry=e,
            )
            for e in entries
        )
    )


async def test_results_told_together_are_not_told_again_one_by_one(settings):
    brain, rec = make_brain(settings, llm=Scripted([say("Okay.")]))
    now = time.monotonic()
    lines = [
        "The heading is now in Times New Roman.",
        "Your new total column is ready.",
        "The pivot is on the Pivot tab.",
    ]
    await tell_all(brain, [entry(line, ended=now) for line in lines])
    assert shown(rec) == ["Ledger finished all three. They're on the cards."]
    assert brain._results_waiting == []  # nothing is left behind to be said later


async def test_a_stale_edit_stays_out_of_the_batch_and_is_not_said(settings):
    brain, rec = make_brain(settings, llm=Scripted([say("Okay.")]))
    now = time.monotonic()
    old = now - brain_mod.EDIT_NEWS_S - 5
    await tell_all(
        brain,
        [
            entry("The heading is bold.", ended=old, fresh=brain_mod.EDIT_NEWS_S),
            entry("Your chart is in.", ended=now),
            entry("Your total column is ready.", ended=now),
        ],
    )
    assert shown(rec) == ["Ledger finished both. They're on the cards."]
    assert brain._results_waiting == []


def test_what_is_still_news():
    now = time.monotonic()
    assert brain_mod.still_news(entry("a", ended=now - 300), now)  # no limit of its own: ten minutes
    assert not brain_mod.still_news(entry("a", ended=now - 700), now)
    assert brain_mod.still_news(entry("a", ended=now - 5, fresh=20.0), now)
    assert not brain_mod.still_news(entry("a", ended=now - 25, fresh=20.0), now)


async def test_while_quiet_the_waiting_result_is_dropped_not_kept(settings):
    brain, rec = make_brain(settings, llm=Scripted([say("Okay.")]))
    await brain.turn("Don't talk.")
    waiting = entry("Your chart is in.", ended=time.monotonic())
    await tell_all(brain, [waiting])
    assert shown(rec) == [] and brain._results_waiting == []


async def test_stop_everything_drops_the_results_waiting_for_the_floor(settings):
    brain, _ = make_brain(settings, llm=Scripted([say("Okay.")]))
    waiting = entry("Your chart is in.", ended=time.monotonic())
    brain._results_waiting = [waiting]
    await brain.stop_everything()
    assert brain._results_waiting == [] and waiting["told"]


def test_a_line_cut_off_by_stop_or_quiet_is_not_said_again():
    assert brain_mod.stops_talk("Stop.") and brain_mod.stops_talk("Be quiet please.")
    assert not brain_mod.stops_talk("What's the weather tomorrow?")


def test_a_file_changed_in_place_is_an_edit_that_goes_stale():
    """Live, 3 December: Ledger's in-place route on a file on the PC (data["same_file"])."""
    in_place = SimpleNamespace(data={"same_file": [{"file": "sales.xlsx", "in_place": "yes"}]}, summary="Added a total column.")
    a_copy = SimpleNamespace(data={"same_file": [{"file": "sales.xlsx", "in_place": "no"}]}, summary="Added a total column.")
    assert brain_mod.fresh_for(in_place, ok=True) == brain_mod.EDIT_NEWS_S
    assert brain_mod.fresh_for(in_place, ok=False) == 0.0
    assert brain_mod.fresh_for(a_copy, ok=True) == 0.0


async def test_a_failed_build_waits_for_the_floor_and_goes_stale(settings, monkeypatch):
    """Live, 3 December: "Want me to try again?" was said at once, over other talk."""
    brain, _ = make_brain(settings, llm=Scripted([say("Okay.")]))
    asked: list[tuple[str, dict]] = []

    async def when_free(line, *args, **kw):
        asked.append((line, kw))

    monkeypatch.setattr(brain, "_say_when_free", when_free)
    await brain._say_failed_build()
    [(line, kw)] = asked
    assert line.endswith("Want me to try again?")
    assert kw["fresh"] == brain_mod.RETRY_NEWS_S and kw["about"] == "Pyxi" and kw["ended"] > 0


async def test_an_old_try_again_is_not_said(settings):
    brain, rec = make_brain(settings, llm=Scripted([say("Okay.")]))
    old = time.monotonic() - brain_mod.RETRY_NEWS_S - 5
    await brain._say_when_free("Want me to try again?", about="Pyxi", ended=old, fresh=brain_mod.RETRY_NEWS_S)
    assert shown(rec) == []


async def test_the_hands_done_line_and_the_tab_result_wait_with_a_limit(settings, monkeypatch):
    """The computer-use "Done." and tab work's result go through _say_when_free with a time
    limit, never straight to the voice."""
    import inspect

    from pyxi.companion import tabwork

    drive = inspect.getsource(Brain._drive)
    assert "fresh=EDIT_NEWS_S if done else 0.0" in drive and 'about="Pyxi"' in drive
    work = inspect.getsource(tabwork._work)
    assert "brain._say_when_free(" in work and "brain.say_line(" not in work
    hand_over = inspect.getsource(Brain._hand_over)
    assert "self._say_when_free(" in hand_over and "self.say_line(" not in hand_over
