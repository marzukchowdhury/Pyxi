"""An address heard by voice with a name said right before it (companion/addresscheck.py).

Live, 1 December: "a meeting with <first name> <surname> <three letters>@gmail.com". The card
showed only the three letters as the address, and the person had to press Fix it and type the
rest. The check itself worked and is unchanged; the name joined to the address is now offered
on the card, ready to tap.
"""

from __future__ import annotations

from pyxi.companion import addresscheck
from pyxi.companion.addresscheck import Found, readings
from test_address_check import _answer, _cards, _errand, brain  # noqa: F401


def test_the_name_said_before_a_spoken_address_gives_its_other_readings():
    words = "Can you set up a calendar meeting for me with Sam Rivera SRK@example.com today at 8:30?"
    [found] = addresscheck.find(words)
    assert found.address == "SRK@example.com"
    assert readings(words, found) == ["samriverasrk@example.com", "riverasrk@example.com"]
    # No name before it, or only the words of the request: one reading, as before.
    assert readings("email srk@example.com that I'm late", Found("srk@example.com", "srk@example.com")) == []
    assert readings("Send It To srk@example.com", Found("srk@example.com", "srk@example.com")) == []
    # A name earlier in the sentence, not right before the address, is not part of it.
    far = "Tell Sam Rivera I will write to srk@example.com tomorrow"
    assert readings(far, Found("srk@example.com", "srk@example.com")) == []


async def test_the_card_offers_the_joined_reading_and_still_waits(brain):  # noqa: F811
    _answer(brain, "yes")
    said = "set up a meeting with Sam Rivera SRK@example.com today at 8:30"
    brain._heard_text = said
    await _errand(brain, said, task="Create a calendar event today at 8:30 and invite SRK@example.com (Sam Rivera).")
    [card] = _cards(brain)
    [item] = card["addresses"]
    assert card["voice"] is True
    assert item["address"].lower() == "srk@example.com"  # what was heard is what is shown: nothing is assumed
    assert item["suggestion"] == "samriverasrk@example.com"  # the card's "Did you mean ...?" chip: one tap
    assert item["readings"] == [item["address"], "samriverasrk@example.com", "riverasrk@example.com"]
    assert item["heard"] == "Sam Rivera SRK@example.com"  # the words as heard, the name with them


async def test_the_reading_they_pick_is_the_one_the_invite_goes_to(brain):  # noqa: F811
    async def picks_the_long_one(kind, timeout=300, **data):
        brain.rec.events.append({"type": kind, **data})
        return {"addresses": [data["addresses"][0]["suggestion"]]}

    brain.hub.request = picks_the_long_one  # type: ignore[method-assign]
    said = "set up a meeting with Sam Rivera SRK@example.com today at 8:30"
    brain._heard_text = said
    await _errand(brain, said, task="Create a calendar event today at 8:30 and invite SRK@example.com (Sam Rivera).")
    task = brain.errands[0][0] if isinstance(brain.errands[0][0], str) and "invite" in brain.errands[0][0] else str(brain.errands[0])
    assert "samriverasrk@example.com" in task and "invite SRK@example.com" not in task


async def test_typed_or_with_no_name_the_card_is_as_it_was(brain):  # noqa: F811
    _answer(brain, "yes")
    await _errand(brain, "set up a meeting with Sam Rivera SRK@example.com", task="Invite SRK@example.com")  # typed: not heard
    [card] = _cards(brain)
    assert "readings" not in card["addresses"][0] and card["addresses"][0]["suggestion"] is None
