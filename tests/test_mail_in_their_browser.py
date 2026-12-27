""" "Can you go through my email now?" (live, 27 December): with Google connected but no
mailbox, and no browser connected, Pyxi said "I can't read your mail from here", opened Gmail
and left them to it. The way in is their own browser: the card that connects it goes up at
once, and the job starts by itself when it is connected."""

from __future__ import annotations

import asyncio
import types

import pytest

from pyxi.companion import browsersetup, tabroute
from test_brain_and_server import make_brain

ASKED = "Can you go through my email now?"
# What the model really wrote for it (the address is made up here).
TASK = (
    "Open Gmail in the user's browser (dana@example.com inbox) and summarise the most recent emails: sender, "
    "subject and a one-line gist for each of the latest unread or important messages. Do not send, reply, "
    "delete or change anything."
)


def test_what_a_task_says_to_leave_alone_is_not_what_it_is_for():
    for reading in (
        TASK,
        "Read the latest emails. Don't reply to any message.",
        "Find the invoice in their mail without sending a message",
        "Summarise the inbox; never forward an email",
    ):
        assert not tabroute.sends_mail(reading), reading
        assert tabroute.place_for(reading)[0] == "Gmail"
    for writing in (
        "Send an email to dana@example.com, and don't mention the price",
        "Don't forget to send an email to Dana",
        "Reply to the landlord's email without agreeing to the rent",
        "Email dana@example.com that I'm running late",
    ):
        assert tabroute.sends_mail(writing), writing


@pytest.fixture
def ready(settings, monkeypatch):
    """A brain with Google connected but not for mail, Firefox in front, and a card that is
    answered the way the test says."""
    brain, _ = make_brain(settings)
    google = brain.connectors.google
    monkeypatch.setattr(google, "connected", lambda: True)
    monkeypatch.setattr(google, "has_mail", lambda: False)
    monkeypatch.setattr(brain.connectors, "tools", lambda: [])
    monkeypatch.setattr(browsersetup, "front", lambda key="", open_windows=None: (browsersetup.BROWSERS["firefox.exe"], "firefox.exe"))

    async def addon(*a, **k):
        return ""

    monkeypatch.setattr(browsersetup, "firefox_addon", addon)
    state = types.SimpleNamespace(answer=True, cards=[], started=[], turns=[], said=[])

    async def request(kind, **data):
        state.cards.append(data)
        return state.answer

    async def turn(words, **kw):
        state.turns.append(words)

    async def say_line(text, **kw):
        state.said.append(text)

    brain.hub.request = request
    brain.turn = turn
    brain.say_line = say_line
    monkeypatch.setattr(browsersetup, "start", lambda b, key="": state.started.append(key))
    brain._user_text = ASKED
    return brain, state



async def test_the_card_goes_up_and_the_job_starts_by_itself_once_connected(ready):
    brain, state = ready
    note = brain._or_connect(tabroute.note(TASK, False, mail_only=True, account="dana@example.com"))
    assert "on their screen now" in note and "Don't say you can't" in note
    await brain._job_card
    assert len(state.cards) == 1 and "Set up Pyxi in" in state.cards[0]["action"]
    assert "starts on what you just asked for" in state.cards[0]["reason"] and state.started == ["firefox"]
    await browsersetup._connected(brain, browsersetup.BROWSERS["firefox.exe"])
    await asyncio.sleep(0)
    assert state.turns == [ASKED] and state.said == ["Firefox is connected."]
    await browsersetup._connected(brain, browsersetup.BROWSERS["firefox.exe"])  # once, not again
    await asyncio.sleep(0)
    assert state.turns == [ASKED] and state.said[-1].endswith("Ask me to do something in a tab.")


async def test_a_page_read_first_does_not_stop_what_they_asked_for_themselves(ready):
    """Live, an hour after the first fix: "go through" had the page in front read, and the card
    that should have come up didn't."""
    brain, state = ready
    brain._user_text = "Can you go through my email now and find an email from Dana, a developer from Example Talent?"
    brain._turn_reads = [("a page", "Any page at all")]
    assert "on their screen now" in brain._or_connect(tabroute.note(TASK, False, mail_only=True, account=""))
    await brain._job_card
    assert state.started == ["firefox"] and brain._browser_job[0] == brain._user_text


async def test_another_page_in_front_is_not_read_for_their_mail(ready, monkeypatch):
    from pyxi.companion import brain as brain_mod
    from pyxi.screen import pagetext

    brain, _ = ready
    read: list[str] = []
    monkeypatch.setattr(pagetext, "read", lambda hwnd, title: read.append(title) or "words " * 3000)
    monkeypatch.setattr(brain_mod, "ScreenReader", type(brain.screen))
    monkeypatch.setattr(brain_mod.sys, "platform", "win32")
    brain.screen.paused, brain._turn_reads = False, []

    def front(title):
        return types.SimpleNamespace(window=types.SimpleNamespace(hwnd=7, title=title))

    await brain._whole_of(ASKED, front("A blog - Firefox"))
    assert not read
    await brain._whole_of(ASKED, front("Inbox (3) - Gmail - Firefox"))
    await brain._whole_of("Go through this whole page", front("A blog - Firefox"))
    assert read == ["Inbox (3) - Gmail - Firefox", "A blog - Firefox"]


async def test_asked_twice_in_one_request_the_card_goes_up_once(ready):
    brain, state = ready
    brain._turn_id = "turn_1"
    route = tabroute.note(TASK, False, mail_only=True, account="")
    for _ in range(2):
        assert "on their screen now" in brain._or_connect(route)
        await brain._job_card
    assert len(state.cards) == 1
    brain._turn_id = "turn_2"
    brain._or_connect(route)
    await brain._job_card
    assert len(state.cards) == 2


async def test_no_is_remembered_and_the_next_time_it_is_said_in_words(ready):
    brain, state = ready
    state.answer = False
    route = tabroute.note(TASK, False, mail_only=True, account="")
    brain._or_connect(route)
    await brain._job_card
    assert not state.started and brain._browser_job is None
    assert brain._or_connect(route) == route and len(state.cards) == 1


async def test_nothing_goes_up_for_a_routine_or_after_reading_or_for_a_new_mail(ready):
    brain, state = ready
    route = tabroute.note(TASK, False, mail_only=True, account="")
    brain._synthetic = True
    assert brain._or_connect(route) == route
    brain._synthetic, brain._turn_reads = False, [("a page", "read their email")]
    brain._user_text = "Go through this page"
    assert brain._or_connect(route) == route
    brain._turn_reads = []
    written = tabroute.note("Send an email to dana@example.com saying hello", False, mail_only=True, account="")
    assert "view=cm" in written and brain._or_connect(written) == written
    assert not state.cards


async def test_a_request_from_long_ago_is_not_started(ready, monkeypatch):
    brain, state = ready
    brain._browser_job = (ASKED, browsersetup.time.monotonic() - browsersetup.JOB_KEEPS_S - 1)
    await browsersetup._connected(brain, browsersetup.BROWSERS["firefox.exe"])
    await asyncio.sleep(0)
    assert not state.turns
