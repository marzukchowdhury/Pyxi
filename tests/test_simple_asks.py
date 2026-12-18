"""Everyday asks that went wrong in a sweep on 17 Dec: words lost while a line streamed in,
small talk taken for the request, a video skip that scrolled the page, a result's whereabouts
cut from what was said, and the whiteboard's sticky note."""

from pyxi.companion.brain import fit_to_say, request_part, words_in
from pyxi.companion.shortcuts import parse
from pyxi.partial_json import first_chunk
from pyxi.scenes.diagram import Diagram
from pyxi.scenes.sketch import Sketchboard


def test_a_full_stop_still_arriving_ends_nothing():
    # "0." was said while "18" was on its way, and "carlos." before ".amador".
    assert first_chunk("18 percent of 240 is 43.2. That is 240 times 0.", final=False) == (
        "18 percent of 240 is 43.2."
    )
    assert first_chunk("Found one from your recruiter carlos.", final=False) == ""
    assert first_chunk("Found one from your recruiter carlos.amador, at 7. Then", final=False) == (
        "Found one from your recruiter carlos.amador, at 7."
    )
    # A finished line still ends at its last full stop.
    assert first_chunk("Found one from your recruiter carlos.") == "Found one from your recruiter carlos."


def test_small_talk_is_not_the_request():
    assert request_part("How are you? Also open a blank spreadsheet for me.") == "open a blank spreadsheet for me."
    assert request_part("Hi, how are you, can you open Docs?") == "can you open Docs?"
    # A real question that starts the same way is kept whole.
    assert request_part("How are you able to see my screen?") == "How are you able to see my screen?"
    assert request_part("What is up with this chart?") == "What is up with this chart?"


def test_a_job_line_after_small_talk_keeps_the_job():
    text, n = fit_to_say("Doing well, thanks for asking. Opening a blank spreadsheet now.", "action", {"all": 0, "answer": 0}, False)
    assert text == "Doing well, thanks for asking. Opening a blank spreadsheet now." and n == 2
    # Not small talk: the first sentence alone, as before.
    text, _ = fit_to_say("Good news, the sheet has 12 rows. Making it bold now.", "action", {"all": 0, "answer": 0}, False)
    assert text == "Good news, the sheet has 12 rows."


def test_where_the_result_went_is_said():
    text, _ = fit_to_say(
        "Here's the first paragraph in French. I've copied it so you can paste it. Enjoy.",
        "action",
        {"all": 0, "answer": 0},
        False,
    )
    assert text == "Here's the first paragraph in French. I've copied it so you can paste it."


def test_a_video_skip_is_the_arrow_keys():
    assert parse("skip ahead 30 seconds") == ("skip ahead", ["right"] * 6)
    assert parse("rewind 10 seconds") == ("skip back", ["left"] * 2)
    assert parse("skip ahead") == ("skip ahead", ["right"])
    assert parse("zoom in 5 seconds") is None  # seconds only mean something in a video
    assert parse("page down") == ("page down", ["pagedown"])


def test_words_are_counted_as_a_word_processor_does():
    assert words_in("It's a well-known fact: 3 cats, 2 dogs.") == 8


def test_both_boards_carry_a_sticky_note():
    sketch = Sketchboard.model_validate(
        {
            "title": "Why a jet can hover",
            "takeaway": "  Push air down, go up  ",
            "steps": [{"narration": "It blows air down."}],
            "shapes": [{"kind": "text", "text": "Lift", "at": [40, 10], "step": 0}],
        }
    )
    assert sketch.model_dump(mode="json")["takeaway"] == "Push air down, go up"
    diagram = Diagram.model_validate(
        {
            "type": "steps",
            "title": "Noise cancelling",
            "takeaway": "Fight sound with its mirror",
            "items": [{"id": "a", "label": "Mic hears", "step": 0}, {"id": "b", "label": "Chip flips", "step": 0}],
            "steps": [{"narration": "A mic hears the noise."}],
        }
    )
    assert diagram.as_board()["takeaway"] == "Fight sound with its mirror"


def test_pyxi_never_says_its_own_workings_aloud():
    """Live, 17 December: "...line was already said, and the subscriptions tool has been
    called." was said to them, after the line it was about."""
    from pyxi.companion.brain import drop_self_talk

    leaked = (
        'Getting Netflix cancellation started. The "Getting Netflix cancellation started" line '
        "was already said, and the subscriptions tool has been called."
    )
    assert drop_self_talk(leaked) == "Getting Netflix cancellation started."
    assert drop_self_talk("Opening it now. I called the show_answer tool already.") == "Opening it now."
    assert drop_self_talk("Done. Per the system note, I kept it short.") == "Done."
    # Talk about their code, their screen and their files is the answer, never workings.
    for fine in (
        "This function was called with a null value, so it crashes.",
        "That system message means your disk is full.",
        "Use the Snipping Tool to take a screenshot.",
        "Saved as sales_report.xlsx in your Downloads.",
    ):
        assert drop_self_talk(fine) == fine


def test_this_post_is_the_one_just_talked_about_not_the_window_under_the_mouse(monkeypatch):
    """Live, 17 December, two screens: "explain this post" a minute after talking about a
    Facebook post read the Claude window the mouse had wandered to, and explained that."""
    import time
    from types import SimpleNamespace

    from pyxi import windows
    from pyxi.companion.brain import Brain

    screens = [{"n": 1, "name": "left", "rect": (0, 0, 1920, 1080)}, {"n": 2, "name": "right", "rect": (1920, 0, 1920, 1080)}]
    rects = {11: (0, 0, 1900, 1000), 22: (1920, 0, 1900, 1000), 33: (100, 100, 800, 600)}
    monkeypatch.setattr(windows, "available", lambda: True)
    monkeypatch.setattr(windows, "screens", lambda: screens)
    monkeypatch.setattr(windows, "rect_of", lambda h: rects.get(h))
    monkeypatch.setattr(windows, "is_minimized", lambda h: False)
    monkeypatch.setattr(windows, "same_app", lambda a, b: a == b)
    on_top = {11: 11}
    me = SimpleNamespace(
        _seen_window=(11, time.monotonic() - 30),  # Facebook, on the left, 30 s ago
        screen=SimpleNamespace(window_at_point=lambda x, y: on_top.get(11)),
        STILL_LOOKING_S=Brain.STILL_LOOKING_S,
    )
    now_on = SimpleNamespace(window=SimpleNamespace(hwnd=22))  # the mouse: Claude, on the right

    def check(text, ctx=now_on):
        return Brain._still_looking_at(me, text, ctx)

    assert check("Explain me this post, what type of product is this?") == 11
    assert check("how does this new feature of Claude work?") == 11
    # Where the mouse is meant: "this page", "over here", a bare "this".
    assert check("explain what's on this page") is None and check("what is this") is None
    # Moved on: the same screen, a minute too late, or covered since.
    assert check("explain this post", SimpleNamespace(window=SimpleNamespace(hwnd=33))) is None
    me._seen_window = (11, time.monotonic() - 400)
    assert check("explain this post") is None
    me._seen_window = (11, time.monotonic() - 30)
    on_top[11] = 44
    assert check("explain this post") is None
