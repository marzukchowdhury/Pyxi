"""The quiz on screen (companion/quizcard.py) and as files (agents/quizfiles.py)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from docx import Document
from pptx import Presentation

from pyxi.agents import quizfiles, sage
from pyxi.companion import quizcard, specialists
from pyxi.companion.brain import Brain
from test_mailwatch import connected

HOURS = ["5.9 hours", "6.7 hours", "7.6 hours", "9 hours"]
TEXT = ["Blue light from the screen", "Loud ringtones waking people", "Lack of exercise", "Heavier school bags"]
QUIZ = [
    sage.Question("How long did they sleep with the phone in the room?", HOURS, 1, "Table 1 has 6.7."),
    sage.Question("What is one main reason phones hurt sleep?", TEXT, 0, "It holds back melatonin."),
    sage.Question("Which year was the survey?", ["2016", "2018", "2020", "2024"], 3, ""),
]
CARDS = [sage.Card("What is melatonin?", "The hormone that makes you sleepy.", "page 2"), sage.Card("Who was asked?", "One school class.")]


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(Brain, "QUIET_BEFORE_SPEAKING_S", 0.0)
    monkeypatch.setattr(quizcard, "READ_S", 0.0)


def deck(cards=CARDS, quiz=QUIZ) -> sage.Deck:
    return sage.Deck("Sleep & phones", "sleep essay.docx", list(cards), list(quiz))


def heard_lines(brain) -> list[str]:
    said: list[str] = []
    brain._speak = lambda text, **_: said.append(text)
    return said


# ---------------------------------------------------------------- hearing a choice
@pytest.mark.parametrize(
    ("said", "want"),
    [
        ("B", 1), ("b.", 1), ("Bee", 1), ("see", 2), ("option C", 2), ("I think it's D", 3), ("the second one", 1),
        ("number two", 1), ("the last one", 3), ("6.7 hours", 1), ("Is it 6.7?", 1), ("six", None), ("Nine hours, I think", 3),
        ("I'd say B, 6.7 hours", 1), ("8 hours", None), ("open the second one", None), ("how many are left?", None),
        ("what's the weather like", None), ("", None),
    ],
)  # fmt: skip
def test_what_they_said_is_one_of_the_choices_or_none(said, want):
    assert quizcard.choice_said(said, HOURS) == want


@pytest.mark.parametrize(
    ("said", "want"),
    [("the blue light", 0), ("Blue light from screens", 0), ("ringtones waking people up", 1), ("exercise", 2), ("not enough exercise", None),
     ("heavy school bags", 3), ("open Chrome", None), ("play some music", None), ("light bags", None)],
)  # fmt: skip
def test_an_answer_in_their_own_words(said, want):
    assert quizcard.choice_said(said, TEXT) == want


# ---------------------------------------------------------------- playing it
async def test_the_answer_is_not_on_the_card_until_it_is_marked(settings):
    brain, rec, _ = connected(settings, [])
    b = await quizcard.show(brain, sage.Quiz.start(sage.playable(deck()), 3, seed=1))
    first = rec.of("quiz")[-1]["card"]
    assert first["state"] == "ask" and len(first["choices"]) == 4
    assert not {"a", "answer", "why"} & set(first)
    right = quizcard.right_choice(b.quiz.current())
    await quizcard.on_message(brain, {"id": b.id, "action": "pick", "choice": (right + 1) % 4})
    shown = rec.of("quiz")[-1]["card"]
    assert shown["state"] == "marked" and shown["answer"] == right and shown["marks"] == [False]
    assert shown["q"] == first["q"]  # its marking stays up until they press Next
    await quizcard.on_message(brain, {"id": b.id, "action": "pick", "choice": right})  # a second press
    assert b.quiz.at == 1 and b.quiz.right == 0
    await quizcard.on_message(brain, {"id": b.id, "action": "next"})
    assert rec.of("quiz")[-1]["card"]["n"] == 2 and rec.of("say") == []  # presses are silent


async def test_answers_out_loud_are_marked_from_the_deck_with_no_model(settings):
    brain, rec, _ = connected(settings, [])
    said = heard_lines(brain)
    b = await quizcard.show(brain, sage.Quiz.start(sage.playable(deck()), 3, seed=1))
    card = b.quiz.current()
    letter = quizcard.LETTERS[quizcard.right_choice(card)]
    assert (await quizcard.heard(brain, f"I think it's {letter}"))["right"] is True
    assert said[-1].startswith("That's right. Next: ") and said[-1].endswith(b.quiz.current().q)
    second = b.quiz.current()
    assert (await quizcard.heard(brain, "I don't know"))["right"] is False
    assert second.a in said[-1] and said[-1].startswith("Not quite. It's ")
    assert await quizcard.heard(brain, "open my email") is None  # the quiz waits
    assert b.quiz.at == 2
    third = b.quiz.current()
    await quizcard.heard(brain, third.a)
    assert "2 of 3. Want another go at the one you missed?" in said[-1]
    assert (await quizcard.heard(brain, "yes please"))["action"] == "again"
    assert brain.study_quiz.current().q == second.q and len(brain.study_quiz.order) == 1
    assert (await quizcard.heard(brain, "stop the quiz"))["action"] == "stop"
    assert brain.study_quiz is None and rec.of("quiz_gone") and await quizcard.heard(brain, "B") is None


async def test_a_card_without_choices_turns_over(settings):
    brain, rec, _ = connected(settings, [])
    b = await quizcard.show(brain, sage.Quiz.start(deck(quiz=[]), 2, seed=1))
    assert await quizcard.heard(brain, "the sleep hormone") is None  # the model judges those
    await quizcard.on_message(brain, {"id": b.id, "action": "knew", "right": True})
    assert b.quiz.at == 0  # not before it is turned over
    await quizcard.on_message(brain, {"id": b.id, "action": "flip"})
    assert rec.of("quiz")[-1]["card"]["a"] == b.quiz.current().a
    await quizcard.on_message(brain, {"id": b.id, "action": "knew", "right": True})
    assert b.quiz.right == 1 and rec.of("quiz")[-1]["card"]["state"] == "ask"


async def test_quiz_me_puts_the_card_up_and_ends_the_turn(settings):
    sage.save_deck(settings.data_dir, deck())
    brain, rec, _ = connected(settings, [])
    said = heard_lines(brain)
    out = await specialists.handle(brain, "quiz", {"action": "start", "deck": "sleep"})
    card = rec.of("quiz")[-1]["card"]
    assert card["total"] == 3 and all(brain.study_quiz.deck.cards[i].choices for i in brain.study_quiz.order)
    assert out.startswith("quiz: on Sleep & phones, 3 questions.") and brain._end_turn
    assert said == [f"Here's your quiz on Sleep & phones. {card['q']}"]
    # The model hears which choice they mean; whether it is right is the deck's to say.
    wrong = (quizcard.right_choice(brain.study_quiz.current()) + 1) % 4
    await specialists.handle(brain, "quiz", {"action": "answer", "right": True, "choice": "ABCD"[wrong], "said": "that one"})
    assert brain.study_quiz.right == 0 and said[-1].startswith("Not quite")


async def test_quiz_me_uses_the_cards_there_are_whatever_the_tool(settings):
    """Live, 24 December: "quiz me on photosynthesis" made its flashcards a second time."""
    sage.save_deck(settings.data_dir, deck())
    brain, rec, _ = connected(settings, [])
    heard_lines(brain)
    brain._user_text = "quiz me on my sleep flashcards"
    out = await specialists.handle(brain, "make_flashcards", {"topic": "Sleep", "count": 10, "questions": 10})
    assert out.startswith("quiz: on Sleep & phones") and rec.of("quiz") and not brain.jobs.jobs


async def test_the_topic_counts_wherever_it_is_put(settings):
    """Live, 24 December: "test me on the heart" was a quiz on the newest deck there was."""
    sage.save_deck(settings.data_dir, sage.Deck("The heart", "heart.topic", CARDS[:1]))
    sage.save_deck(settings.data_dir, deck())
    brain, _rec, _ = connected(settings, [])
    heard_lines(brain)
    for args in ({"topic": "the heart"}, {"deck": "the heart"}, {}):
        brain._user_text = "test me on the heart"
        out = await specialists.handle(brain, "quiz", {"action": "start", **args})
        assert out.startswith("quiz: on The heart"), args


def test_one_shared_word_is_not_the_same_topic(settings):
    sage.save_deck(settings.data_dir, sage.Deck("World War 1", "World War 1.topic", CARDS))
    find = lambda said: sage.find_deck(settings.data_dir, said, strict=True)  # noqa: E731
    assert find("World War 1") and find("the world war")
    assert find("World War 2") is None and find("World Cup winners and records") is None


async def test_closed_and_opened_again_it_goes_on(settings):
    brain, _rec, _ = connected(settings, [])
    b = await quizcard.show(brain, sage.Quiz.start(sage.playable(deck()), 3, seed=1))
    await quizcard.on_message(brain, {"id": b.id, "action": "close"})
    assert brain.study_quiz is None and await quizcard.heard(brain, "B") is None
    [kept] = [i for i in brain.hub.recent() if i["kind"] == "quiz"]
    assert kept["note"] == "Quiz, 3 questions" and await brain.hub.show_again(kept["id"])
    await quizcard.on_message(brain, {"id": b.id, "action": "pick", "choice": 0})
    assert brain.study_quiz is b.quiz and b.quiz.at == 1


async def test_the_card_saves_as_slides_and_as_word(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    brain, rec, _ = connected(settings, [])
    b = await quizcard.show(brain, sage.Quiz.start(sage.playable(deck()), 3))
    for form in ("slides", "word", "slides"):
        await quizcard.on_message(brain, {"id": b.id, "action": "save", "form": form})
    files = rec.of("quiz")[-1]["card"]["files"]
    assert {Path(f).name for f in files.values()} == {"sleep essay quiz.pptx", "sleep essay quiz.docx"}
    assert len(list((tmp_path / "Study").iterdir())) == 2 and b.saving == ""  # the third press made no copy


# ---------------------------------------------------------------- as files
def words_of(slide) -> str:
    return "\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)


def test_a_press_on_a_choice_goes_to_the_slide_that_says_if_it_is_right(tmp_path):
    prs = Presentation(str(quizfiles.quiz_slides(deck(), tmp_path / "q.pptx", "From sleep essay.docx.")))
    slides = list(prs.slides)
    for q in QUIZ:
        page = next(s for s in slides if q.q in words_of(s) and all(c in words_of(s) for c in q.choices))
        for i, choice in enumerate(q.choices):
            goes = {s.click_action.target_slide.slide_id for s in page.shapes if s.has_text_frame and choice in s.text_frame.text and s.click_action.target_slide is not None}
            assert len(goes) == 1, choice
            text = words_of(prs.slides.get(goes.pop()))
            assert ("Not quite" in text) == (i != q.answer)
            if i == q.answer:
                assert choice in text
    hidden = [s for s in slides if s._element.get("show") == "0"]
    assert hidden and all("Not quite" in words_of(s) for s in hidden)
    assert [s.slide_id for s in slides[-len(hidden):]] == [s.slide_id for s in hidden]


def doc_words(path: Path) -> str:
    return re.sub(r"\s+", " ", " ".join(t.text or "" for t in Document(str(path)).element.body.iter() if t.tag.endswith("}t")))


def test_the_word_sheet_has_every_question_and_its_answers_on_their_own_page(tmp_path):
    text = doc_words(quizfiles.quiz_sheet(deck(), tmp_path / "q.docx", ""))
    for q in QUIZ:
        assert q.q in text and all(c in text for c in q.choices)
    asked, _, answers = text.rpartition("Answers")
    assert "Table 1 has 6.7." in answers and "Table 1 has 6.7." not in asked
    cards = doc_words(quizfiles.card_sheet(deck(), tmp_path / "c.docx", ""))
    assert all(c.q in cards and c.a in cards for c in CARDS)


def test_a_file_named_only_in_the_task_is_found(tmp_path):
    notes = tmp_path / "my sleep essay.docx"
    notes.write_bytes(b"x")
    assert sage.files_in(f"Quiz them on {notes} please") == [notes]
    assert sage.files_in("Quiz them on the heart") == []
