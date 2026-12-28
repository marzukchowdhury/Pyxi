"""What Pyxi says it did is what its tools did.

Live, 3 December, in the founder's words: "sometimes it says it does the work but it didn't,
e.g. open Facebook on Chrome opens Chrome but not Facebook; it goes for a lot of types of
things." And "are you done?" could not be answered, because the history kept only the words.
"""

from __future__ import annotations

import asyncio

from otto.types import ToolCall

from pyxi.companion import brain as brain_mod
from pyxi.companion.brain import (
    CAN_REFUSE,
    claims_work,
    did_note,
    open_request,
    unmet_part,
    without_did_note,
)
from pyxi.companion.instant import match
from test_answer_card import Scripted, make_brain, say


def qa(action: str, value: str, outcome: str | None = None) -> dict:
    call = {"round": 1, "tool": "quick_action", "arguments": {"action": action, "value": value}}
    if outcome:
        call["outcome"] = outcome
    return call


# ---------------------------------------------------------------- B6: the whole request, judged
def test_only_the_browser_opened_for_a_site_in_it():
    note = unmet_part("open Facebook on Chrome", [qa("open_app", "Chrome")], ["Opening Facebook in Chrome."])
    assert "Facebook in Chrome" in note and "only Chrome opened" in note and "open_url" in note


def test_the_app_opened_and_play_pressed_is_not_the_song_they_named():
    note = unmet_part(
        "open Spotify and play Drake", [qa("open_app", "Spotify"), qa("media", "playpause")], ["Playing Drake on Spotify."]
    )
    assert '"Drake" playing' in note and "Spotify opened" in note


def test_a_new_tab_is_not_the_search():
    note = unmet_part("open a new tab and search cheap flights", [qa("tabs", "new")], ["Here you go."])
    assert 'a search for "cheap flights"' in note and "a new tab opened" in note


def test_the_app_open_is_not_the_poem_written():
    note = unmet_part("open Word and write a poem", [qa("open_app", "Word")], ["Word's open."])
    assert '"a poem" written' in note and "quick_action insert" in note


def test_all_of_it_done_is_not_sent_back():
    assert not unmet_part(
        "open Facebook on Chrome", [qa("open_url", "https://www.facebook.com")], ["Facebook's up in Chrome."]
    )
    assert not unmet_part(
        "open a new tab and search cheap flights",
        [qa("tabs", "new"), qa("open_url", "https://www.google.com/search?q=cheap+flights")],
        ["Here are the results."],
    )
    assert not unmet_part(
        "open Spotify and play Drake",
        [qa("open_app", "Spotify"), qa("open_url", "https://open.spotify.com/search/drake")],
        [],
    )
    assert not unmet_part("open Spotify", [qa("open_app", "Spotify")], ["Spotify, coming up."])
    assert not unmet_part("pause the music", [qa("media", "playpause")], [])


def test_it_stays_out_of_the_way_when_the_model_already_knows():
    words, calls = "open Facebook on Chrome", [qa("open_app", "Chrome")]
    # A tool said no: its note told the model what to do.
    assert not unmet_part(words, [qa("open_app", "Chrome", outcome="refused")], [])
    # Pyxi asked them something, or said it can't.
    assert not unmet_part(words, calls, ["Chrome's open. Want Facebook too?"])
    assert not unmet_part(words, calls, ["I can't open sites in Chrome from here."])
    # Another tool did work (a teammate, the mouse): that is taken as the job.
    assert not unmet_part(words, [*calls, {"tool": "use_computer", "arguments": {"task": "go to facebook"}}], [])
    # A question, not a job.
    assert not unmet_part("what does Facebook on Chrome look like?", calls, [])


async def test_a_half_done_turn_does_not_say_it_is_done_and_goes_back_for_the_rest(settings, monkeypatch):
    llm = Scripted(
        [
            ToolCall(id="a", name="quick_action", arguments={"action": "open_app", "value": "Spotify"}),
            ToolCall(id="b", name="quick_action", arguments={"action": "media", "value": "playpause"}),
            say("Playing Drake on Spotify."),
        ],
        [
            ToolCall(id="c", name="quick_action", arguments={"action": "open_url", "value": "https://open.spotify.com/search/drake"}),
            say("Drake's search is up on Spotify."),
        ],
    )
    brain, rec = make_brain(settings, llm=llm)
    act = brain._act

    async def acting(name, args):
        if name in ("quick_action", "look_again"):
            return None  # nothing is really opened or looked at here
        return await act(name, args)

    monkeypatch.setattr(brain, "_act", acting)
    await brain.turn("open Spotify and play Drake")
    await asyncio.sleep(0.05)
    said = " ".join(s["text"] for s in rec.of("say"))
    assert "Playing Drake on Spotify." not in said  # never claimed while only the app opened
    assert 'They asked for "Drake" playing' in llm.prompts[1]


# ---------------------------------------------------------------- B1: what the tools did, in the history
def test_the_history_keeps_what_the_tools_did_and_refused():
    note = did_note(
        [
            {"tool": "say", "arguments": {"text": "Opening Facebook in Firefox."}},
            qa("open_app", "Firefox"),
            qa("open_url", "https://www.facebook.com", outcome="refused"),
            {"tool": "web_search", "arguments": {"query": "facebook"}},
        ]
    )
    assert note == "(did: quick_action open_app Firefox | refused: quick_action open_url https://www.facebook.com)"
    long = did_note([qa("insert", "x" * 300)] * 3 + [{"tool": "delegate", "arguments": {"task": "y" * 300}}])
    assert len(long) <= brain_mod.DID_NOTE_CHARS
    assert did_note([{"tool": "say", "arguments": {"text": "Hi."}}]) == ""
    assert without_did_note("Want me to send it? (did: quick_action open_app Outlook)") == "Want me to send it?"


async def test_a_finished_turn_keeps_its_tools_in_the_history(settings, monkeypatch):
    llm = Scripted(
        [ToolCall(id="a", name="quick_action", arguments={"action": "open_app", "value": "Firefox"}), say("Firefox is up.")]
    )
    brain, _ = make_brain(settings, llm=llm)
    act = brain._act

    async def acting(name, args):
        return None if name == "quick_action" else await act(name, args)

    monkeypatch.setattr(brain, "_act", acting)
    opened = []
    # The instant route opens it without asking the model: here, only on paper.
    monkeypatch.setattr("os.startfile", opened.append)
    await brain.turn("open Firefox")
    assert opened == ["firefox.exe"]
    assert brain.history[-1][1].lower().endswith("(did: quick_action open_app firefox)")  # (the instant route)


# ---------------------------------------------------------------- B2: done-claims wait for the tool
def test_lines_that_say_it_is_done_wait_for_the_tool_too():
    for line in [
        "Here's Facebook.",
        "Here comes Chrome.",
        "Facebook is open.",
        "Chrome's up.",
        "Facebook's up in Chrome.",
        "Done.",
        "All set.",
        "Sure, Facebook in Chrome.",
    ]:
        assert claims_work(line), line
    for line in [
        "Here's what I found: three flights under $200.",
        "Costco is open until 9 tonight.",
        "It's up to you.",
        "Real. Only the B version can hover.",
        "Sure, that works.",
    ]:
        assert not claims_work(line), line


# ---------------------------------------------------------------- B3: what can say no
def test_more_tools_that_can_say_no_hold_their_line():
    assert {"use_tab", "tidy_folder", "fill_form"} <= CAN_REFUSE


# ---------------------------------------------------------------- B5: open it, don't point at it
def test_maker_names_take_the_instant_route():
    for words, app in [
        ("can you open Google Chrome", "google chrome"),
        ("open Mozilla Firefox", "mozilla firefox"),
        ("launch Microsoft Edge", "microsoft edge"),
        ("open Microsoft Word", "microsoft word"),
        ("open microsoft excel please", "microsoft excel"),
        ("open Microsoft PowerPoint", "microsoft powerpoint"),
    ]:
        got = match(words)
        assert got is not None and got.action == "open_app" and got.value == app, words


def test_what_is_a_plain_request_to_open():
    assert open_request("can you open Google Chrome") == "Google Chrome"
    assert open_request("Please open Spotify for me.") == "Spotify"
    for words in [
        "how do I open Chrome?",
        "show me where Chrome is",
        "open this one",
        "open a new doc",
        "open Word and write a poem",
        "where's the settings app",
    ]:
        assert open_request(words) == "", words


async def test_pointing_at_an_app_they_asked_to_open_is_refused(settings):
    """Live, 3 December: "can you open Google Chrome" got a pointer on the icon and "Double-click
    it to open"."""
    brain, _ = make_brain(settings, llm=Scripted([say("Okay.")]))
    brain._user_text = "can you open Google Chrome"
    note = brain._open_not_shown("point")
    assert note and note.startswith("point:") and "quick_action open_app with 'Google Chrome'" in note
    brain._user_text = "where is Chrome on my taskbar?"
    assert brain._open_not_shown("point") is None


def test_a_button_they_asked_for_and_only_pointed_at():
    from pyxi.companion.brain import unpressed

    ask = "Press play on my rain recording, then set a 25 minute timer called introduction."
    calls = [
        {"tool": "quick_action", "arguments": {"action": "open_url", "value": "about:blank"}, "outcome": "refused"},
        {"tool": "timer", "arguments": {"seconds": 1500}},
        {"tool": "point", "arguments": {"element_id": 744}},
    ]
    for line in ("Pressing Play on Rain on the window, and your timer is counting down.", "Done."):
        note = unpressed(ask, calls, [line])
        assert '"play on my rain recording"' in note and "use_computer" in note
    assert unpressed("Set a timer, then click Save", calls, ["Done."]) and unpressed("Can you press Save?", [], ["Sure."])
    # Something with hands ran, or it is said plainly, or nobody asked for a press: nothing to put right.
    assert unpressed(ask, [*calls, {"tool": "use_computer", "arguments": {"task": "press Play"}}], ["Done."]) == ""
    assert unpressed(ask, calls, ["Your timer is set. I can't press Play there."]) == ""
    assert unpressed("Where do I press to save?", calls, ["Press Save, up here."]) == ""
    assert unpressed("How do I press flowers?", [], ["Pressing flowers takes two weeks."]) == ""
    assert unpressed("Show me where to click", calls, ["Right here."]) == ""
    assert unpressed("What happens if I click this?", calls, ["It saves."]) == ""
