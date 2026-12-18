"""An answer about the request before, not the one just asked (companion/stale.py)."""

import pytest
from otto.types import ToolCall

from pyxi.companion import stale
from test_answer_card import Scripted, make_brain, say

EMAIL = (
    "Can you see the last email I got, it was an invitation to an interview for AI developer. "
    "Bring what's written in the interview in a card over here?"
)
HEADSET = (
    "Okay, so I want to buy a new headset, a gaming headset. Can you suggest me some gaming "
    "headset within $50? Go to Amazon or any other website you feel like, see where is the "
    "cheapest I can get, like the best one within 50 bucks and let me know."
)
STALE_LINE = "Right, the interview email from Carlos is the one at 7:03 PM, so I'll bring its details up."


def card(title: str) -> ToolCall:
    return ToolCall(
        id="c",
        name="explain_on_screen",
        arguments={"title": title, "items": [{"text": "Video interview Monday", "say": "It's Monday."}]},
    )


@pytest.mark.parametrize(
    "answer",
    [STALE_LINE, "Interview invite from Carlos", "Opening the interview email now."],
)
def test_an_answer_about_the_request_before_is_caught(answer):
    assert stale.repeats_before(answer, HEADSET, EMAIL)


@pytest.mark.parametrize(
    "answer",
    [
        "On it.",
        "Checking Amazon for gaming headsets under fifty dollars.",
        "My pick is the HyperX Cloud Stinger 3 at CA$49.98.",
        # Says something of both: it is about this request too.
        "Unlike the interview email, this is easy: checking Amazon for headsets.",
    ],
)
def test_an_answer_about_this_request_is_left_alone(answer):
    assert not stale.repeats_before(answer, HEADSET, EMAIL)


@pytest.mark.parametrize(
    "asked",
    [
        "add it to my calendar",  # points back: about the email
        "when is that interview again?",
        "is there anything else in this email I should know",
        "okay thanks",  # too few words of its own
        "Can you open the interview email itself",  # nothing new: same subject
    ],
)
def test_a_request_that_carries_on_from_the_one_before_is_never_checked(asked):
    assert not stale.stands_alone(asked, EMAIL)
    assert not stale.repeats_before("The interview is Monday at 9:30 PM.", asked, EMAIL)


def test_with_no_request_before_nothing_is_checked():
    assert not stale.stands_alone(HEADSET, "")


def test_plurals_count_as_the_same_word():
    assert stale.words("headsets batteries") == stale.words("headset battery")


async def test_a_stale_answer_is_not_said_and_the_model_is_asked_again(settings):
    llm = Scripted(
        [say(STALE_LINE), card("Interview invite from Carlos")],
        [say("Checking Amazon for gaming headsets under fifty.")],
    )
    brain, _ = make_brain(settings, llm)
    brain.history = [(EMAIL, "Opening the interview email from Carlos now.")]
    await brain.turn(HEADSET)
    assert len(llm.prompts) == 2
    assert "You answered their previous request" in llm.prompts[1]
    said = " ".join(brain._said)
    assert "Amazon" in said and "Carlos" not in said
    assert not any(c["tool"] == "explain_on_screen" for c in brain._calls)


async def test_the_second_answer_is_taken_as_it_is(settings):
    llm = Scripted([say(STALE_LINE)])  # the same answer every time
    brain, _ = make_brain(settings, llm)
    brain.history = [(EMAIL, "Opening the interview email from Carlos now.")]
    await brain.turn(HEADSET)
    assert len(llm.prompts) == 2


async def test_a_follow_up_answered_about_the_request_before_is_not_asked_again(settings):
    llm = Scripted([say("The interview is Monday at 9:30 PM.")])
    brain, _ = make_brain(settings, llm)
    brain.history = [(EMAIL, "Opening the interview email from Carlos now.")]
    await brain.turn("add it to my calendar")
    assert len(llm.prompts) == 1


async def test_a_right_answer_is_asked_once(settings):
    llm = Scripted([say("Checking Amazon for gaming headsets under fifty.")])
    brain, _ = make_brain(settings, llm)
    brain.history = [(EMAIL, "Opening the interview email from Carlos now.")]
    await brain.turn(HEADSET)
    assert len(llm.prompts) == 1


async def test_a_card_that_is_not_read_aloud_keeps_its_whole_line(settings):
    # Live, 17 December: the line was cut to its first sentence for points that were never said.
    line = "Opening the interview email from Carlos now. It's the AI Developer one, at 7:03 PM."
    llm = Scripted([say(line), card("Interview invitation, AI Developer")])
    brain, _ = make_brain(settings, llm)
    await brain.turn("Bring what's written in the interview email into a card over here")
    said = " ".join(brain._said)
    assert "7:03 PM" in said


async def test_an_explanation_card_still_says_only_its_opener_then_its_points(settings):
    llm = Scripted([say("This is a GPU. It has many cores and memory beside it."), card("What a GPU is")])
    brain, _ = make_brain(settings, llm)
    await brain.turn("explain what this is")
    said = " ".join(brain._said)
    assert "This is a GPU." in said and "many cores" not in said
    assert "It's Monday." in said  # the point's own sentence


def test_the_history_says_a_card_was_shown():
    from pyxi.companion.brain import did_note

    note = did_note([{"tool": "explain_on_screen", "arguments": {"title": "Interview invitation", "items": []}}])
    assert note == "(did: showed a card: Interview invitation)"


async def test_a_card_is_read_aloud_when_they_asked_to_be_told(settings):
    # Live, 17 December: "tell me what this video is about" got the card, then silence.
    llm = Scripted([say("It's an OpenAI video about calling an assistant from a car."), card("What this video is about")])
    brain, _ = make_brain(settings, llm)
    await brain.turn("Pyxi, can you tell me what do I have on my screen, what this video is about?")
    assert "It's Monday." in " ".join(brain._said)  # the point's own sentence is said
