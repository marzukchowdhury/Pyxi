"""The basics about the person are simply known (pyxi/onboarding.py, basics).

Live, 1 December: "Do you know my name?" was answered "Not yet. I don't have your name saved"
after a lookup of the memories, which were empty. The first name was in the details the tour
and Settings save on the PC.
"""

from __future__ import annotations

from otto.types import ToolCall

from pyxi import booking, localzone, onboarding
from test_answer_card import Scripted, make_brain, say, settle


async def test_the_first_name_is_in_every_turn_without_a_lookup(settings, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "America/Vancouver")
    booking.save(settings.data_dir, {"first_name": "Sam", "email": "sam@example.com", "date_of_birth": "1990-04-02"})
    llm = Scripted([say("Yes, you're Sam.")])
    brain, _ = make_brain(settings, llm=llm)
    assert brain.memory.all("agent:pyxi", 10) == []  # nothing in the memories, as on the day
    await brain.turn("Do you know my name?")
    await settle(brain)
    assert len(llm.prompts) == 1  # one round: no recall_memories first
    assert "Their first name is Sam." in llm.prompts[0] and "They are in or near Vancouver." in llm.prompts[0]
    # The email address and the date of birth never go into a model request by this road.
    assert "sam@example.com" not in llm.prompts[0] and "1990" not in llm.prompts[0]


async def test_what_do_you_know_about_me_answers_from_every_place_and_says_which(settings, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "America/Vancouver")
    booking.save(settings.data_dir, {"first_name": "Sam", "email": "sam@example.com", "date_of_birth": "1990-04-02"})
    llm = Scripted([ToolCall(id="r", name="recall_memories", arguments={})], [say("You're Sam, in Vancouver, and you like chess.")])
    brain, _ = make_brain(settings, llm=llm)
    brain.memory.remember("agent:pyxi", onboarding.LIKES_KEY, "Likes chess.")
    await brain.turn("What do you know about me?")
    await settle(brain)
    told = llm.prompts[1]
    assert "Likes chess." in told
    assert "Their first name is Sam. (from their saved details)" in told
    assert "They are in or near Vancouver. (from this PC's clock)" in told
    assert "email and date of birth" in told and "sam@example.com" not in told and "1990" not in told
    # With nothing anywhere, it still says so plainly.
    monkeypatch.setattr(localzone, "local_zone", lambda: "")
    (settings.data_dir / booking.FILE).unlink()
    brain.memory.forget("agent:pyxi")
    assert await brain._act("recall_memories", {"query": "name"}) == "You don't remember anything about them yet."


async def test_the_name_from_the_tour_is_not_said_twice(settings, monkeypatch):
    monkeypatch.setattr(localzone, "local_zone", lambda: "")
    booking.save(settings.data_dir, {"first_name": "Sam"})
    llm = Scripted([say("Hi Sam.")])
    brain, _ = make_brain(settings, llm=llm)
    brain.memory.remember("agent:pyxi", onboarding.CALL_KEY, "Call them Sam.")
    await brain.turn("hello there, how are you today?")
    await settle(brain)
    assert "Call them Sam." in llm.prompts[0] and "Their first name is Sam." not in llm.prompts[0]
