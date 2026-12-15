"""When they say "don't talk", Pyxi doesn't; thanks get one word; nothing is said for the sake of it.

The founder's trial of 10 November, 11 PM, in his words: "Stop, stop. Don't talk. You're still
talking too much." "It's done. Just don't talk." "Just stop. Why are you talking? I don't want
you to talk." The last was answered "Hmm, I'm not sure what to say to that."
"""

from __future__ import annotations

import pytest
from otto.types import ToolCall

from pyxi.companion import brain as brain_mod
from pyxi.companion.brain import Brain, only_polite
from test_answer_card import Scripted, make_brain, settle


@pytest.fixture(autouse=True)
def no_wait_for_silence(monkeypatch):
    monkeypatch.setattr(Brain, "QUIET_BEFORE_SPEAKING_S", 0.0)


def say(text: str) -> list[ToolCall]:
    return [ToolCall(id="s", name="say", arguments={"text": text})]


def spoken(rec) -> list[str]:
    """What was said aloud (a line with sound), as opposed to shown."""
    return [s["text"] for s in rec.of("say") if s.get("audio")]


def shown(rec) -> list[str]:
    return [s["text"] for s in rec.of("say")]


@pytest.mark.parametrize(
    "words",
    [
        "Stop, stop. Don't talk. You're still talking too much.",
        "It's done. Just don't talk.",
        "Just stop. Why are you talking? I don't want you to talk.",
        "Be quiet please.",
    ],
)
async def test_dont_talk_is_answered_with_silence_and_no_model_call(settings, words):
    llm = Scripted(say("Hmm, I'm not sure what to say to that."))
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn(words)
    await settle(brain)
    assert llm.prompts == []  # nothing is asked of the model
    assert shown(rec) == []  # and not a word comes back, spoken or shown
    assert brain._quiet()
    assert [r["title"] for r in rec.of("job_ready")] == ["Okay, not a word"]  # a notice, to be seen


async def test_while_quiet_her_words_are_shown_not_spoken_and_the_model_is_told(settings):
    llm = Scripted(say("Four."))
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("Don't talk.")
    await brain.turn("What's two plus two?")
    await settle(brain)
    assert shown(rec) == ["Four."] and spoken(rec) == []
    assert "They told you not to talk" in llm.prompts[-1]
    # A background line (a teammate finishing) is not spoken either.
    await brain._say_when_free("Ledger's done.")
    assert shown(rec) == ["Four."]


async def test_you_can_talk_again_gives_her_voice_back(settings):
    llm = Scripted(say("Four."))
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("Stop talking.")
    await brain.turn("Okay, you can talk again.")
    assert not brain._quiet() and shown(rec) == ["Okay."]
    await brain.turn("What's two plus two?")
    assert "They told you not to talk" not in llm.prompts[-1]


async def test_not_every_talk_is_a_request_for_quiet(settings):
    for words in ("Talk me through it.", "Stop the music.", "Can you talk to Sam about it?"):
        assert not brain_mod._ASKS_QUIET.search(words), words


async def test_thanks_get_one_word_and_no_model_call(settings):
    """Live: "Thanks." got "Anytime. The earbud cutaway is still up if you want to poke around
    it. Good luck with the hunt." """
    llm = Scripted(say("Anytime. The earbud cutaway is still up. Good luck with the hunt."))
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("Okay. Thank you. Thank you for your help.")
    assert llm.prompts == []
    [line] = shown(rec)
    assert line in ("Anytime.", "You're welcome.", "Any time.")


async def test_okay_got_it_is_met_with_nothing_unless_it_answers_her_question(settings):
    llm = Scripted(say("Glad it works. If the shade is off, tell me and I'll adjust it."))
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("Yeah, perfect.")
    assert llm.prompts == [] and shown(rec) == []
    # After a question of hers, "okay" is a yes: the model takes it.
    brain.history = [("draft a reply", "Want me to send it now?")]
    await brain.turn("Okay.")
    assert len(llm.prompts) == 1


def test_what_is_only_polite():
    assert only_polite("Thanks.") == "thanks"
    assert only_polite("Okay. Thank you. Thank you for your help.") == "thanks"
    assert only_polite("Okay, got it.") == "heard" and only_polite("Yeah, perfect.") == "heard"
    for asks in (
        "Beautiful. Good job. Can you insert a chart?",
        "Okay, create a pivot table now",
        "Thanks, open YouTube",
        "Is it done?",
    ):
        assert only_polite(asks) is None, asks


async def test_nothing_to_say_is_silence_not_a_filler_line(settings):
    """A reply with no words used to be filled with "Hmm, I'm not sure what to say to that." A
    statement gets silence; a question gets one plain line."""
    llm = Scripted([])  # the model says and does nothing
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("That one looks nicer than the other.")
    assert shown(rec) == []
    await brain.turn("What do you think of this one?")
    assert shown(rec) == ["Sorry, I didn't get that.", "Say it another way?"] or shown(rec) == [
        "Sorry, I didn't get that. Say it another way?"
    ]


async def test_you_dont_have_to_stay_quiet_gives_her_voice_back_and_does_what_was_asked(settings):
    """Live, 12 November: "Bro, start talking. You don't have to stay quiet. Just find me this
    thing now." was heard as "stay quiet": she muted herself again and looked for nothing."""
    llm = Scripted(say("Looking for it now."))
    brain, rec = make_brain(settings, llm=llm)
    await brain.turn("Stop, don't talk. You're talking too much.")
    assert brain._quiet()
    await brain.turn("Bro, start talking. You don't have to stay quiet. Just find me this thing now.")
    await settle(brain)
    assert not brain._quiet()
    assert len(llm.prompts) == 1 and "They told you not to talk" not in llm.prompts[-1]  # the model got the request
    assert shown(rec) == ["Looking for it now."]  # not "Okay." and nothing more
    assert [r["title"] for r in rec.of("job_ready")] == ["Okay, not a word"]  # only the first time


@pytest.mark.parametrize(
    "words",
    [
        "You don't have to stay quiet.",
        "Why are you so quiet?",
        "No need to be silent, say something.",
        "Start talking.",
        "I can't hear you, speak up.",
        "Why aren't you answering?",
    ],
)
async def test_ways_of_asking_for_her_voice(settings, words):
    assert not brain_mod.asks_quiet(words) and brain_mod.asks_voice(words), words
    brain, rec = make_brain(settings, llm=Scripted(say("unused")))
    await brain.turn("Be quiet please.")
    await brain.turn(words)
    assert not brain._quiet() and shown(rec) == ["Okay."]


def test_quiet_and_voice_in_one_breath_is_quiet():
    words = "Don't talk until I say you can talk again."
    assert brain_mod.asks_quiet(words) and not brain_mod.asks_voice(words)
    assert brain_mod.asks_quiet("Stay quiet.") and brain_mod.asks_quiet("Keep quiet, please.")
    assert not brain_mod.more_than_voice("Okay, you can talk again.")
    assert not brain_mod.more_than_voice("Bro, start talking please.")
    assert brain_mod.more_than_voice("You can talk again. What's on my screen?")


async def test_an_edit_done_minutes_ago_is_not_said_out_of_nowhere(settings):
    """Live, 3 December: sheet and doc edits were done in two seconds each while the founder
    kept asking for more, and five minutes later Pyxi said "Your new total column is ready on
    the sales sheet": "Why are you talking? I'm not asking you anything." """
    import time

    brain, rec = make_brain(settings, llm=Scripted(say("Okay.")))
    old = time.monotonic() - brain_mod.EDIT_NEWS_S - 5
    await brain._say_when_free("Your total column is ready.", about="Ledger", ended=old, fresh=brain_mod.EDIT_NEWS_S)
    assert shown(rec) == []
    # Fresh, it is said.
    await brain._say_when_free("Your chart is in.", about="Ledger", ended=time.monotonic(), fresh=brain_mod.EDIT_NEWS_S)
    assert shown(rec) == ["Your chart is in."]


def test_only_an_edit_where_they_look_goes_stale():
    from types import SimpleNamespace

    edit = SimpleNamespace(data={}, summary="Made the line bold. Edited in Google (File > Version history has the old one): https://docs.google.com/document/d/x/edit")
    found = SimpleNamespace(data={}, summary="The Razer BlackShark V2 X is the one to buy.")
    assert brain_mod.fresh_for(edit, ok=True) == brain_mod.EDIT_NEWS_S
    assert brain_mod.fresh_for(edit, ok=False) == 0.0  # what went wrong is always worth saying
    assert brain_mod.fresh_for(found, ok=True) == 0.0
