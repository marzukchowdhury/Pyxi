"""The tour's own setting up: what Google's sign-in told us, the look around, today's calendar,
and adding Pyxi to a browser without asking a model (pyxi/onboarding.py, companion/browsersetup.py)."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta

import pytest

from pyxi import account, knowthem, onboarding, windows
from pyxi.companion import browsersetup
from pyxi.knowthem import Fact
from pyxi.onboarding import SCOPE, Tour
from test_brain_and_server import make_brain
from test_connectors_and_docs import Script


def token(**told) -> str:
    body = base64.urlsafe_b64encode(json.dumps(told).encode()).decode().rstrip("=")
    return f"head.{body}.sign"


def test_the_name_google_gave_is_read_and_nothing_breaks_without_one():
    got = account.who_from(token(given_name=" Sam ", email="sam@example.com", picture="x"))
    assert got == {"first_name": "Sam", "email": "sam@example.com"}
    assert account.who_from(token(email="sam@example.com")) == {"email": "sam@example.com"}
    assert account.who_from("nonsense") == {} and account.who_from("a.!!.c") == {}


@pytest.fixture
def stage(settings):
    brain, _ = make_brain(settings, llm=Script("Studies biology."))
    sent: list[dict] = []

    async def emit(kind, **data):
        sent.append({"type": kind, **data})

    brain.hub.emit = emit
    tour = Tour(settings.data_dir, brain.memory)
    assert tour.start()
    return tour, brain, sent


async def until(sent, event):
    for _ in range(200):
        if hit := next((e for e in sent if e.get("event") == event), None):
            return hit
        await asyncio.sleep(0.01)
    raise AssertionError(f"no {event}: {sent}")


FOUND = [Fact("busy with 1", "Studies biology."), Fact(knowthem.LANGUAGES_KEY, "Uses English and Bengali.")]


async def test_the_look_shows_what_it_found_and_keeps_only_what_stayed_ticked(stage, monkeypatch):
    tour, brain, sent = stage

    async def look(_brain):
        return list(FOUND)

    monkeypatch.setattr(knowthem, "look", look)
    say = lambda **m: onboarding.handle(tour, brain, brain.hub, m)  # noqa: E731
    await say(action="look")
    assert (await until(sent, "found"))["facts"] == [f.text for f in FOUND]
    assert knowthem.offered(tour.data_dir)  # asked now: not again after the tour
    assert not brain.memory.all(SCOPE, 50)  # and nothing kept yet
    await say(action="save", details={"name": "Sam", "facts": ["Studies biology."]})
    kept = [m.content for m in brain.memory.all(SCOPE, 50)]
    assert "Studies biology." in kept and "Uses English and Bengali." not in kept
    # The card can only keep what Pyxi itself found, and only once.
    await say(action="save", details={"facts": ["Owes Pyxi money."]})
    assert not any("money" in m.content for m in brain.memory.all(SCOPE, 50))


async def test_a_look_that_fails_still_answers_the_card_and_a_child_keeps_nothing(stage, monkeypatch):
    tour, brain, sent = stage

    async def broken(_brain):
        raise OSError("no")

    monkeypatch.setattr(knowthem, "look", broken)
    await onboarding.handle(tour, brain, brain.hub, {"action": "look"})
    assert (await until(sent, "found"))["facts"] == []
    tour.found = list(FOUND)
    child = f"{datetime.now().year - 9}-01-01"
    await onboarding.handle(tour, brain, brain.hub, {"action": "save", "details": {"date_of_birth": child, "facts": [f.text for f in FOUND]}})
    assert not brain.memory.all(SCOPE, 50) and not tour.active and tour.found == []


async def test_today_is_what_is_left_of_it_as_this_pc_says_times(stage):
    _, brain, _ = stage
    google = brain.connectors.google
    google._tz = "UTC"
    asked: list[dict] = []

    async def api(method, url, params=None, **kw):
        asked.append(params)
        return {"items": [
            {"summary": "Dentist", "start": {"dateTime": "2026-12-24T15:05:00Z"}},
            {"summary": "", "start": {"date": "2026-12-24"}},
        ]}

    google._api = api
    assert await google.today() == [{"title": "Dentist", "time": "3:05 pm"}, {"title": "Something untitled", "time": ""}]
    start, end = (datetime.fromisoformat(asked[0][k]) for k in ("timeMin", "timeMax"))
    assert timedelta(0) < end - start <= timedelta(days=1) and end.astimezone(UTC).hour == 0


# ------------------------------------------------------------------ the browser
@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A PC with Edge as the browser links open in, Chrome too, and Opera (which needs more steps)."""
    paths = {}
    for exe in ("msedge.exe", "chrome.exe", "opera.exe"):
        paths[exe] = tmp_path / exe
        paths[exe].write_text("")

    def registry(root, path, name=""):
        exe = path.rsplit("\\", 1)[-1]
        return str(paths.get(exe, "")) if root == "HKEY_LOCAL_MACHINE" else ""

    opened: list[tuple[str, ...]] = []
    clip = {"text": "what I had copied"}
    monkeypatch.setattr(browsersetup, "_registry", registry)
    monkeypatch.setattr(windows, "link_opener", lambda: str(paths["msedge.exe"]))
    monkeypatch.setattr(browsersetup, "launch", lambda exe, *args: opened.append((exe, *args)))
    monkeypatch.setattr(browsersetup, "clip_get", lambda: clip["text"])
    monkeypatch.setattr(browsersetup, "clip_set", lambda text: clip.update(text=text) or True)
    monkeypatch.setattr(browsersetup, "addon_stale", lambda: False)
    return opened, clip


def test_the_browser_their_links_open_in_comes_first(pc):
    assert [b.key for b, _ in browsersetup.installed()] == ["edge", "chrome"]


async def test_adding_it_opens_the_store_with_the_code_copied_and_gives_the_clipboard_back(stage, pc):
    tour, brain, sent = stage
    opened, clip = pc
    tour.enter("browser")
    await onboarding.handle(tour, brain, brain.hub, {"action": "browser"})
    assert (await until(sent, "browser"))["browsers"][0] == {"key": "edge", "name": "Edge"}
    await onboarding.handle(tour, brain, brain.hub, {"action": "browser_add", "browser": "chrome"})
    for _ in range(200):
        if opened:
            break
        await asyncio.sleep(0.01)
    assert opened[0][0].endswith("chrome.exe") and opened[0][1] == browsersetup.STORE_URL
    code = next(e["code"] for e in sent if e.get("code"))
    assert clip["text"] == code
    # "Open it again": a new code, and still their own text to come back.
    await onboarding.handle(tour, brain, brain.hub, {"action": "browser_add", "browser": "chrome"})
    for _ in range(200):
        if len(opened) == 2:
            break
        await asyncio.sleep(0.01)
    assert clip["text"] not in (code, "what I had copied")
    # Moving on ends it: what they had copied is back, and no task is left waiting.
    await onboarding.handle(tour, brain, brain.hub, {"action": "step", "step": "demos"})
    assert clip["text"] == "what I had copied" and brain._quick_setup is None


async def test_no_browser_to_add_it_to_is_said_not_waited_for(stage, pc, monkeypatch):
    tour, brain, sent = stage
    monkeypatch.setattr(browsersetup, "_registry", lambda *a, **k: "")
    monkeypatch.setattr(windows, "link_opener", lambda: "")
    await onboarding.handle(tour, brain, brain.hub, {"action": "browser_add", "browser": "chrome"})
    assert await until(sent, "browser") == {"type": "onboarding", "event": "browser", "connected": False, "browsers": []}
    assert pc[0] == []


@pytest.mark.parametrize(("exe", "gives"), [("firefox.exe", True), ("iexplore.exe", False), ("", False)])
def test_the_default_browser_is_the_one_windows_opens_links_in(monkeypatch, exe, gives):
    monkeypatch.setattr(windows, "link_opener", lambda: exe and rf"C:\\Apps\\{exe}")
    assert bool(windows.default_browser()) is gives


async def test_get_to_know_you_is_not_asked_again_after_it_was_passed_by_in_the_tour(stage):
    from pyxi import knowthem

    tour, brain, _ = stage
    tour.enter("about")
    assert not knowthem.offered(tour.data_dir)
    await onboarding.handle(tour, brain, brain.hub, {"action": "step", "step": "google"})
    assert knowthem.offered(tour.data_dir)
    assert await knowthem.get_to_know(brain, first=True) == ""
