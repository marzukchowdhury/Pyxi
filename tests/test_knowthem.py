"""Getting to know someone from their PC (pyxi/knowthem.py): asked first, names only, kept only if ticked."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from pyxi import knowthem, onboarding
from test_brain_and_server import make_brain
from test_connectors_and_docs import Script


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A made-up PC: a home folder with files in it, and what Windows would say."""
    home = tmp_path / "home"
    for i, name in enumerate(
        ["Biology 101 assignment 3.docx", "Photosynthesis slides.pptx", "Bank statement June.pdf",
         "Passport scan.jpg", "Cricket highlights edit.mp4", "desktop.ini"]
    ):
        f = home / "Documents" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("the words inside", encoding="utf-8")
        os.utime(f, (1_800_000_000 - i, 1_800_000_000 - i))
    hidden = home / "Desktop" / "Medical"
    hidden.mkdir(parents=True)
    (hidden / "results of Tuesday.pdf").write_text("x", encoding="utf-8")
    monkeypatch.setattr(knowthem.Path, "home", lambda: home)
    monkeypatch.setattr(knowthem, "_counts", lambda: [(400, 9, "FF.1"), (30, 3, "Paint!App"), (900, 2, r"D:\odd\thing.exe"), (1, 1, "Zoom")])
    monkeypatch.setattr(knowthem, "_start_menu", lambda: {"ff.1": "Firefox", "paint!app": "Paint", "zoom": "Zoom"})
    monkeypatch.setattr(knowthem, "opens_with", lambda: "Opens PDFs and links in Firefox.")
    monkeypatch.setattr(knowthem, "languages", lambda: ["English", "Bengali"])
    return home


def answering(brain, allow=True, ticks=None):
    shown = []

    async def request(type, timeout=300, **data):
        shown.append({"type": type, **data})
        if type == "confirm":
            return allow
        options = data["fields"][0]["options"]
        return ticks if ticks is None else {"answers": {"facts": [o for o in options if ticks(o)]}}

    brain.hub.request = request
    return shown


def test_only_names_and_never_the_private_ones(pc):
    names = knowthem.recent_names([pc / "Desktop", pc / "Documents", pc / "Nowhere"])
    assert names == ["Biology 101 assignment 3", "Photosynthesis slides", "Cricket highlights edit"]


def test_the_apps_they_use_most_by_the_names_they_know():
    counts = [(5, 1, "A"), (300, 1, "B"), (40, 9, "S"), (0, 1, "C"), (70, 2, "unknown")]
    names = {"a": "Paint", "b": "Firefox", "c": "Zoom", "s": "Settings"}
    assert knowthem.most_used(counts, names) == ["Firefox", "Paint"]


def test_a_guess_is_checked_before_it_is_shown():
    said = "- Studies biology\n2. Has health problems.\nNOTHING\nMy password is hunter22\n" + "x" * 200 + "\nEdits cricket videos."
    assert knowthem.read_guesses(said) == ["Studies biology.", "Edits cricket videos."]
    assert knowthem.read_guesses("NOTHING") == []


async def test_it_asks_looks_shows_and_keeps_what_was_ticked(settings, pc):
    llm = Script("Studies biology.\nEdits cricket videos.")
    brain, _ = make_brain(settings, llm=llm)
    shown = answering(brain, ticks=lambda o: "cricket" not in o)
    line = await knowthem.get_to_know(brain)
    assert "know you better" in line
    ask, card = shown
    assert "won't open any file" in ask["reason"] and "nothing is kept until you say so" in ask["reason"]
    assert card["fields"][0]["options"] == [
        "Studies biology.", "Edits cricket videos.", "Uses Firefox and Paint the most on this PC.",
        "Opens PDFs and links in Firefox.", "Uses English and Bengali.",
    ]
    [prompt] = llm.prompts
    assert "Photosynthesis slides" in prompt and "the words inside" not in prompt
    assert not any(w in prompt for w in ("Bank", "Passport", "Medical", "Tuesday"))
    # Always in front of the model, whatever they ask about, without a word in common.
    texts = [m.content for m in onboarding.memories_for(brain.memory, "what's the weather")]
    assert "Studies biology." in texts and "Edits cricket videos." not in texts
    # A second look replaces the first, and one that is unticked goes.
    answering(brain, ticks=lambda o: "Bengali" in o)
    brain.llm = Script("NOTHING")
    await knowthem.get_to_know(brain)
    assert [m.content for m in onboarding.memories_for(brain.memory, "x")] == ["Uses English and Bengali."]


@pytest.mark.parametrize(("allow", "ticks"), [(False, None), (True, None), (True, lambda o: False)])
async def test_no_means_nothing_is_kept(settings, pc, allow, ticks):
    llm = Script("Studies biology.")
    brain, _ = make_brain(settings, llm=llm)
    shown = answering(brain, allow=allow, ticks=ticks)
    await knowthem.get_to_know(brain, first=True)
    assert brain.memories_public() == [] and len(llm.prompts) == (1 if allow else 0)
    # Offered by itself once, and never again.
    shown.clear()
    assert await knowthem.get_to_know(brain, first=True) == "" and not shown


async def test_offered_after_the_first_tour_only(settings, monkeypatch):
    brain, _ = make_brain(settings)
    spawned = []
    monkeypatch.setattr(brain, "_spawn", lambda c: (spawned.append(c.__name__), c.close()))
    for how, replay, due in (("skipped", False, False), ("finished", True, False), ("finished", False, True)):
        tour = SimpleNamespace(active=True, replay=replay, finish=lambda how: None, speaks=lambda: True)
        spawned.clear()
        await onboarding.handle(tour, brain, brain.hub, {"action": "finish", "how": how})
        assert ("_know_them" in spawned) is due


@pytest.mark.parametrize("words", ["Get to know me", "pyxi, can you get to know me better?", "learn about me from my PC", "Learn more about me please."])
def test_asking_for_it_in_words(words):
    assert knowthem.asked_for(words)


@pytest.mark.parametrize("words", ["get to know me and write a bio", "what do you know about me?", "help me learn about metals", ""])
def test_other_requests_are_not_it(words):
    assert not knowthem.asked_for(words)


async def test_said_to_pyxi_the_card_comes_up_with_no_model(settings, monkeypatch):
    brain, _ = make_brain(settings, llm=Script("no model should be asked"))
    shown = answering(brain, allow=False)
    await brain.turn("Get to know me")
    await __import__("asyncio").sleep(0.05)
    assert [s["action"] for s in shown] == [knowthem.ASK] and not brain.llm.prompts
