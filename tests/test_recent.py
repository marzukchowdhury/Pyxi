"""Cards and files Pyxi gave lately, to open again when they were missed (pyxi/recent.py)."""

from __future__ import annotations

import json

import pytest

from pyxi import recent
from pyxi.hub import Hub


async def heard() -> tuple[Hub, list[dict]]:
    hub, got = Hub(), []

    async def send(raw: str) -> None:
        got.append(json.loads(raw))

    hub.connect(send)
    return hub, got


SALONS = {"id": "booking_1", "title": "Where to book a haircut", "what": "a haircut", "items": [{"id": "b1", "name": "Corner Hair", "book_url": "https://corner.example/"}]}


async def test_a_missed_card_comes_back_as_it_was():
    hub, got = await heard()
    await hub.emit("booking", card=SALONS)
    assert [e["type"] for e in got] == ["booking", "recent"]
    [item] = got[-1]["items"]
    assert (item["kind"], item["title"], item["note"]) == ("booking", "Where to book a haircut", "1 place")
    got.clear()
    assert await hub.show_again("booking_1")
    # The same card, marked as asked for, and the list has not grown.
    assert [(e["type"], e["again"], e["card"]) for e in got] == [("booking", True, SALONS)]
    assert not await hub.show_again("gone")


async def test_a_picture_arriving_later_is_kept_with_the_card():
    hub, got = await heard()
    await hub.emit("booking", card=SALONS)
    with_photo = {**SALONS, "items": [{**SALONS["items"][0], "photo": "data:image/jpeg;base64,x"}]}
    await hub.emit("booking", card=with_photo)
    assert [e["type"] for e in got] == ["booking", "recent", "booking"]  # one line, not two
    assert hub.kept("booking") == [with_photo]


async def test_files_made_or_edited_are_listed_and_nothing_runs_twice():
    hub, got = await heard()
    await hub.emit("job_ready", job_id="job_1", ok=True, title="Budget updated", files=[r"C:\Users\sam\Budget.xlsx"], retry="ledger", calendar={"x": 1})
    await hub.emit("job_ready", job_id="job_2", ok=False, title="That didn't work", files=[r"C:\Users\sam\x.xlsx"])
    await hub.emit("job_ready", job_id="job_3", ok=True, title="Done", files=[])
    await hub.remember("job_ready", job_id="job_4", ok=True, title="Drawn for you", files=[r"C:\Users\sam\Chess board.png"])
    assert [(i["kind"], i["title"], i["note"]) for i in hub.recent()] == [("file", "Chess board.png", "Drawn for you"), ("file", "Budget.xlsx", "Budget updated")]
    got.clear()
    assert await hub.show_again("job_1")
    assert got[0]["again"] and got[0]["retry"] is None and got[0]["calendar"] is None


def test_a_written_post_is_listed_by_its_own_words():
    e = recent.entry("answer", {"card": {"id": "a1", "kind": "written", "title": "Written", "note": "Fresh sourdough, every Saturday."}})
    assert e and (e["kind"], e["title"]) == ("written", "Fresh sourdough, every Saturday.")
    assert recent.entry("answer", {"card": None}) is None and recent.entry("state", {"value": "idle"}) is None


def test_only_the_newest_are_kept():
    kept = recent.Recent()
    for n in range(recent.MOST + 5):
        kept.add("answer", {"card": {"id": f"a{n}", "title": f"Answer {n}"}})
    items = kept.items()
    assert len(items) == recent.MOST and items[0]["title"] == f"Answer {recent.MOST + 4}"


@pytest.mark.parametrize("words", ["show me those salons again", "bring back that card", "Pyxi, can you open the last card again?", "where did that card go", "bring those options back up", "show me the headsets again please"])
def test_asking_for_a_card_again(words):
    assert recent.asks_again(words)


@pytest.mark.parametrize("words", ["show me salons near me", "open the budget file", "book the salon again", "bring back the paragraph you deleted and make it shorter", "where is the card payment button", "show me how to do that again"])
def test_other_requests_are_left_alone(words):
    assert recent.asks_again(words) is None


def test_which_card_they_mean():
    kept = recent.Recent()
    kept.add("booking", {"card": SALONS})
    kept.add("products", {"card": {"id": "p1", "title": "Gaming headsets under $40", "items": [{}, {}]}})
    assert kept.meant("those salons") == "booking_1"
    assert kept.meant("the headsets") == "p1"
    assert kept.meant("that card") == "p1"  # the newest
    assert kept.meant("the giraffes") == ""
