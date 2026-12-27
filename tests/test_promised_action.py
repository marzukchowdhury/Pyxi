"""Says it, then does it: a turn that promised an action no tool call carried out gets one
nudge to do it or say plainly that it can't ("You haven't completed the work")."""

from __future__ import annotations

import asyncio

from pyxi.companion.brain import undone_promise
from test_brain_and_server import make_brain
from test_connectors_and_docs import Script

PROMISE = "Heading to Display to lower the brightness."
ASK = "Go to display and lower the brightness"
OPENED = {"tool": "quick_action", "arguments": {"action": "open_app", "value": "settings"}}
SAID = {"tool": "say", "arguments": {"text": PROMISE}}


def test_opening_the_app_is_not_doing_the_thing_in_it() -> None:
    assert undone_promise([PROMISE], [SAID, OPENED], ASK) == (PROMISE, True)
    line = "Opening Settings and turning the brightness down."
    assert undone_promise([line], [OPENED], ASK) == (line, True)
    # it only said it would open it, and it did
    assert undone_promise(["Opening Display settings."], [OPENED], ASK) is None
    # opening it was the whole request
    assert undone_promise([PROMISE], [OPENED], "open settings") is None


def test_a_promise_with_nothing_done_at_all() -> None:
    for line in [
        "I'll lower the brightness now.",
        "Okay, let me turn that down.",
        "Lowering the brightness now.",
        "I'm going to add a totals row.",
    ]:
        assert undone_promise([line], [{"tool": "say", "arguments": {}}], ASK) == (line, False), line
    # a lookup is not the action either
    looked = [{"tool": "look_again", "arguments": {}}]
    assert undone_promise(["I'll lower the brightness now."], looked, ASK) is not None


def test_what_is_not_a_promise_or_was_kept() -> None:
    nothing: list[dict] = []
    for line in [
        "Want me to lower the brightness?",  # an offer
        "I can't change the brightness from here.",
        "I'll lower it if you allow the mouse.",
        "Open Display, then drag the brightness slider down.",  # telling them how
        "The brightness is at 40 percent.",
        "I'll put it this way: it's bright.",
    ]:
        assert undone_promise([line], nothing, ASK) is None, line
    # a chat, not a job
    assert undone_promise(["I'll be honest, forty tabs is a lot."], nothing, "what about my tabs?") is None
    assert undone_promise(["I'll change it for you."], nothing, "how do I change the brightness?") is None
    # something did carry it out: the mouse, a teammate, an errand
    for tool in ("use_computer", "delegate", "errand", "edit_document", "play_music"):
        done = [OPENED, {"tool": tool, "arguments": {"task": "x"}}]
        assert undone_promise([PROMISE], done, ASK) is None, tool


async def test_a_turn_that_only_opened_the_app_is_sent_back_to_finish(settings):
    llm = Script(
        [("say", {"text": PROMISE}), ("quick_action", {"action": "open_app", "value": "settings"})],
        [("use_computer", {"task": "In Display settings, lower the brightness"})],
    )
    brain, rec = make_brain(settings, llm=llm)
    did: list[str] = []

    async def fake_quick(action: str, value: str) -> None:
        did.append(f"{action} {value}")

    async def fake_hands(args: dict) -> None:
        did.append(f"hands: {args['task']}")

    brain._quick_action = fake_quick  # type: ignore[method-assign]
    brain._use_computer = fake_hands  # type: ignore[method-assign]
    await brain.turn(ASK)
    await asyncio.sleep(0.05)
    assert did == ["open_app settings", "hands: In Display settings, lower the brightness"]
    nudge = llm.prompts[1]
    assert f'You told them: "{PROMISE}"' in nudge and "opening it is not doing it" in nudge
    assert "say plainly" in nudge or "tell them plainly" in nudge
    assert [s["text"] for s in rec.of("say")] == [PROMISE]  # not said again


async def test_the_nudge_comes_once_a_turn_at_most(settings):
    llm = Script(
        [("say", {"text": PROMISE}), ("quick_action", {"action": "open_app", "value": "settings"})],
        [("say", {"text": "I'll set the slider lower now."})],  # promises again, does nothing
        [("say", {"text": "Never asked for."})],
    )
    brain, _ = make_brain(settings, llm=llm)

    async def fake_quick(action: str, value: str) -> None:
        return None

    brain._quick_action = fake_quick  # type: ignore[method-assign]
    await brain.turn(ASK)
    await asyncio.sleep(0.05)
    assert len(llm.prompts) == 2
    assert sum("You told them:" in p for p in llm.prompts) == 1


async def test_a_plain_reply_that_only_promises_is_nudged_too(settings):
    llm = Script(
        "I'll lower the brightness now.",  # no tool call at all
        [("say", {"text": "That one's out of my reach: the slider is in Display settings."})],
    )
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("lower the brightness")
    await asyncio.sleep(0.05)
    assert len(llm.prompts) == 2 and "You told them:" in llm.prompts[1]
    assert "out of my reach" in " ".join(s["text"] for s in rec.of("say"))
    # nothing was opened, so the words may have been the job ("Writing one now." and the poem)
    assert "If what you said was itself the whole job, add nothing." in llm.prompts[1]
    assert "opening it is not doing it" not in llm.prompts[1]


async def test_no_nudge_when_it_was_done_or_was_only_talk(settings):
    llm = Script(
        [
            ("say", {"text": "Lowering the brightness now."}),
            ("use_computer", {"task": "Lower the brightness"}),
        ]
    )
    brain, _ = make_brain(settings, llm=llm)

    async def fake_hands(args: dict) -> None:
        return None

    brain._use_computer = fake_hands  # type: ignore[method-assign]
    await brain.turn("lower the brightness")
    assert len(llm.prompts) == 1

    chat = Script([("say", {"text": "I'll be honest, forty tabs is a lot for one small firefly."})])
    brain, _ = make_brain(settings, llm=chat)
    await brain.turn("what do you make of my tabs?")
    assert len(chat.prompts) == 1


def test_the_prompt_says_opening_it_is_not_doing_it() -> None:
    from pyxi.companion import prompts

    assert "the tool call that does it goes in the same reply" in prompts.SYSTEM


# ---------------------------------------------------------------- out of rounds, job undone
SHEET = "Make me a spreadsheet of five fruits with their price per kilo and save it"
WILL = "Checking prices per kilo, then I'll build the sheet."


MAKE = ("edit_document", {"task": "Create a workbook of five fruits", "files": ["new xlsx: Fruit"]})
# What it really did: six rounds, each its own kind of look, and a "no" in the middle.
LOOKS = [
    [("say", {"text": WILL}), ("web_search", {"query": "fruit prices per kilo"})],
    [("read_page", {"url": "https://prices.example.com/fruit"})],
    [("weather", {"place": "Vancouver"})],
    [MAKE],
    [("look_again", {"seconds": 1})],
    [("web_search", {"query": "banana cost supermarket"})],
]


def world(settings, *replies, refuse: int = 1):
    """A brain whose lookups find nothing, and whose sheet tool says no the first times."""
    llm = Script(*replies)
    settings.budget.max_tool_rounds = 6
    brain, rec = make_brain(settings, llm=llm)
    made: list[str] = []

    async def act(name, args):
        if name != "edit_document":
            return f"{name}: nothing with prices on it."
        made.append(name)
        return "edit_document: not started. Some figures are guesses." if len(made) <= refuse else "Started job_1: Ledger is on it."

    brain._act = act  # type: ignore[method-assign]
    return brain, rec, llm, made


async def test_rounds_all_spent_looking_still_leave_two_for_the_job(settings):
    """Live, 24 December: "then I'll build the sheet", six rounds, and it ended with no sheet."""
    brain, rec, llm, made = world(settings, *LOOKS, [MAKE])
    await brain.turn(SHEET)
    await asyncio.sleep(0.05)
    assert len(made) == 2 and len(llm.prompts) >= 7
    assert "still not done" in llm.prompts[6] and not any("still not done" in p for p in llm.prompts[:6])
    assert not any("couldn't finish" in s["text"] for s in rec.of("say"))


async def test_still_undone_after_that_is_said_out_loud(settings):
    more = [[("weather", {"place": f"Town {n}"})] for n in range(5)]
    brain, rec, llm, made = world(settings, *LOOKS, *more)
    await brain.turn(SHEET)
    await asyncio.sleep(0.05)
    assert len(made) == 1 and len(llm.prompts) <= 8  # two more at most
    assert "I couldn't" in rec.of("say")[-1]["text"]  # and never the promise as the last word


async def test_a_question_gets_no_extra_rounds(settings):
    looks = [LOOKS[1], LOOKS[2], LOOKS[4], LOOKS[5], [("read_page", {"url": "https://b.example.com/"})], [("weather", {"place": "Lima"})]]
    brain, _rec, llm, _ = world(settings, *looks, *looks)
    await brain.turn("What is the tallest tower in the world?")
    await asyncio.sleep(0.05)
    assert len(llm.prompts) <= 6 and not any("still not done" in p for p in llm.prompts)


SAY = [{"tool": "say", "arguments": {}}]


def test_the_thing_itself_promised_and_never_made():
    """Live, 27 December: "Show me the Perseverance Mars rover in 3D", asked a second time, got
    the words of the first answer ("Perseverance coming up...") and no model at all."""
    for ask, line in (
        ("Show me the Perseverance Mars rover in 3D.", "Perseverance coming up, Sam. It's a car-sized rover, out collecting rocks."),
        ("Show me how AI chips work", "Building a 3D model of one now."),
        ("How does a jet engine work, in 3D?", "Jet engine coming up."),
        ("Sketch Einstein for me", "Sketching Albert Einstein now, watch Paint."),
        ("play some jazz", "Some jazz, coming right up."),
    ):  # fmt: skip
        assert undone_promise([line], SAY, ask) is not None, line
        assert undone_promise([line], [*SAY, {"tool": "build_3d_model", "arguments": {}}], ask) is None, line


def test_what_is_coming_up_in_their_day_is_no_promise():
    for ask, line in (
        ("Show me my week", "You have an exam coming up on Tuesday."),
        ("Give me the news", "There's a sale coming up."),
        ("What's on my calendar?", "Sam's birthday coming up."),
        ("get me the tracking", "Your parcel is on its way."),
        ("Show me a rover in 3D", "It's already up in 3D, floating over your screen."),
        ("how do I draw a cat?", "Start with a circle."),
    ):
        assert undone_promise([line], SAY, ask) is None, line
