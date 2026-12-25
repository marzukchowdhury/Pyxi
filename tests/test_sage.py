"""Sage, the study teammate: slides, PDFs and notes into flashcards and a quiz, and a quiz out
loud one question per turn.

The sample files are made here: a real .pptx lecture (python-pptx) and a real PDF (reportlab),
so reading goes through the same code as the user's own files. The model is scripted.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from docx import Document
from pptx import Presentation
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pyxi.agents import sage
from pyxi.companion import specialists
from test_connectors_and_docs import Script
from test_mailwatch import connected, until

SLIDES = [
    ("Lecture 4: The heart", "BIOL 112, Dr. Chen"),
    ("Four chambers", "Two atria receive blood. Two ventricles pump it out."),
    (
        "Valves",
        "The mitral valve stops blood flowing back from the left ventricle into the left atrium.",
    ),
    (
        "Two circuits",
        "Pulmonary circuit: right ventricle to the lungs. Systemic circuit: left ventricle to the body.",
    ),
]

DECK = {
    "title": "The heart",
    "cards": [
        {
            "q": "How many chambers does the heart have?",
            "a": "Four: two atria and two ventricles.",
            "where": "slide 2",
        },
        {
            "q": "What does the mitral valve stop?",
            "a": "Blood flowing back from the left ventricle into the left atrium.",
            "where": "slide 3",
        },
        {
            "q": "Where does the right ventricle pump blood?",
            "a": "To the lungs (the pulmonary circuit).",
            "where": "slide 4",
        },
        {
            "q": "Where does the left ventricle pump blood?",
            "a": "To the body — the systemic circuit.",
            "where": "slide 4",
        },
        {"q": "how many chambers does the heart have", "a": "Four.", "where": ""},  # a repeat
        {"q": "", "a": "no question"},
    ],
    "quiz": [
        {
            "q": "Which chamber pumps blood to the body?",
            "choices": ["Right atrium", "Left ventricle", "Right ventricle", "Left atrium"],
            "answer": 1,
            "why": "Slide 4.",
        },
        {"q": "Broken", "choices": ["only one"], "answer": 0},
        {"q": "Out of range", "choices": ["a", "b"], "answer": 5},
    ],
}


def lecture(path: Path) -> Path:
    prs = Presentation()
    for title, body in SLIDES:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = title
        s.placeholders[1].text = body
    prs.save(str(path))
    return path


def handout(path: Path) -> Path:
    c = canvas.Canvas(str(path), pagesize=letter)
    for i, (title, body) in enumerate(SLIDES):
        c.drawString(72, 720, title)
        c.drawString(72, 700, body[:90])
        if i < len(SLIDES) - 1:
            c.showPage()
    c.save()
    return path


def words_in(path: Path) -> str:
    if path.suffix == ".pptx":
        return "\n".join(s.text_frame.text for page in Presentation(str(path)).slides for s in page.shapes if s.has_text_frame)
    if path.suffix == ".docx":
        return "\n".join(t.text or "" for t in Document(str(path)).element.body.iter() if t.tag.endswith("}t"))
    return path.read_text(encoding="utf-8-sig")


def test_cards_are_checked_and_repeats_dropped():
    title, cards, quiz = sage.parse("Here: " + json.dumps(DECK))
    assert title == "The heart" and len(cards) == 5 and len(quiz) == 1
    assert "—" not in cards[3].a and cards[3].a == "To the body, the systemic circuit."
    assert [c.q for c in sage.merge(cards)] == [c["q"] for c in DECK["cards"][:4]]
    assert sage.parse("nope") == ("", [], [])


def test_long_notes_split_at_slides_and_pages():
    text = "\n".join(f"[page {i}] " + "The heart pumps blood. " * 60 for i in range(1, 40))
    chunks = sage.parts(text, size=6000, most=4)
    assert len(chunks) == 4 and all(c.startswith("[page") for c in chunks)
    assert all(len(c) <= 6000 + 1500 for c in chunks)


async def test_slides_become_flashcards_a_quiz_and_files(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    deck_file = lecture(tmp_path / "Lecture 4 slides.pptx")
    llm = Script(json.dumps(DECK))
    brain, rec, _ = connected(settings, [], llm=llm)
    out = await specialists.handle(
        brain, "make_flashcards", {"files": [str(deck_file)], "count": 8}
    )
    assert out.startswith("Started job_") and "Sage" in out
    [ready] = await until(rec, "job_ready")
    assert ready["ok"] and ready["agent"] == "Sage" and ready["title"] == "Flashcards: The heart"
    assert ready["body"].startswith("4 cards and a 1-question quiz.") and "quiz me" in ready["body"]
    assert "mitral valve stops blood flowing back" in llm.prompts[0]  # it read the real slides
    pack, quiz_file, flash = (Path(f) for f in ready["files"])
    assert (
        (pack.name, quiz_file.name) == ("Lecture 4 slides flashcards.pptx", "Lecture 4 slides quiz.pptx")
        and flash.name == "Lecture 4 slides flashcards.csv"
    )
    rows = list(csv.reader(flash.open(encoding="utf-8-sig")))
    assert rows[1] == [
        "What does the mitral valve stop?",
        "Blood flowing back from the left ventricle into the left atrium. (slide 3)",
    ]
    assert "Left ventricle" in words_in(quiz_file) and "Slide 4." in words_in(quiz_file)
    assert "What does the mitral valve stop?" in words_in(pack)
    assert sage.find_deck(settings.data_dir, "heart").title == "The heart"


async def test_a_pdf_handout_reads_too(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    pdf = handout(tmp_path / "heart handout.pdf")
    llm = Script(json.dumps(DECK))
    brain, rec, _ = connected(settings, [], llm=llm)
    await specialists.handle(brain, "make_flashcards", {"files": [str(pdf)]})
    [ready] = await until(rec, "job_ready")
    assert ready["ok"] and "[page 3]" in llm.prompts[0] and "mitral valve" in llm.prompts[0]


async def test_a_quiz_out_loud_keeps_score_and_repeats_the_misses(settings):
    deck = sage.Deck(
        "The heart",
        "Lecture 4 slides.pptx",
        [sage.Card(**{k: c[k] for k in ("q", "a", "where")}) for c in DECK["cards"][:4]],
    )
    sage.save_deck(settings.data_dir, deck)
    brain, _rec, _ = connected(settings, [])
    first = await specialists.handle(brain, "quiz", {"action": "start", "questions": 3})
    assert "on The heart, 3 questions" in first and "Question 1 of 3:" in first
    assert "comes to you with their reply" in first
    asked = []
    for right in (True, False, True):
        asked.append(brain.study_quiz.current().q)
        out = await specialists.handle(
            brain, "quiz", {"action": "answer", "right": right, "said": "something"}
        )
    assert "2 of 3. Want another go at the one you missed?" in out
    again = await specialists.handle(brain, "quiz", {"action": "again"})
    assert "1 questions" in again and asked[1] in again  # only the one they missed
    stop = await specialists.handle(brain, "quiz", {"action": "stop"})
    assert "stopped at 0 of 1" in stop and brain.study_quiz is None
    none = await specialists.handle(brain, "quiz", {"action": "answer", "right": True})
    assert "no question waiting" in none


async def test_no_deck_and_bad_files_answer_straight_away(settings, tmp_path):
    brain, _rec, _ = connected(settings, [])
    assert "no flashcards yet" in await specialists.handle(brain, "quiz", {"action": "start"})
    assert "can't find" in await specialists.handle(
        brain, "make_flashcards", {"files": [str(tmp_path / "x.pdf")]}
    )
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    assert "can't read song.mp3" in await specialists.handle(
        brain, "make_flashcards", {"files": [str(song)]}
    )
    assert not brain.jobs.jobs


def test_a_reply_cut_off_part_way_keeps_the_whole_cards():
    raw = json.dumps(DECK)[:-200]  # ran out of tokens inside the quiz
    title, cards, quiz = sage.parse(raw)
    assert title == "The heart" and len(cards) == 5 and quiz == []


# ---------------------------------------------------------------- found in the beta QA pass
def test_slides_are_read_with_their_tables_and_speaker_notes(tmp_path):
    from pptx.util import Inches

    path = lecture(tmp_path / "heart.pptx")
    prs = Presentation(str(path))
    slide = prs.slides[1]
    slide.notes_slide.notes_text_frame.text = "Exam tip: the left ventricle wall is thickest."
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(4), Inches(1)).table
    for r, (a, b) in enumerate([("Chamber", "Job"), ("Left atrium", "Receives oxygenated blood")]):
        table.cell(r, 0).text, table.cell(r, 1).text = a, b
    prs.save(str(path))
    text = sage.read_notes(path)
    assert "[slide 2]\nFour chambers" in text
    assert "Left atrium | Receives oxygenated blood" in text
    assert "Exam tip: the left ventricle wall is thickest." in text


def test_right_answers_are_spread_over_the_letters():
    same = [sage.Question(f"Q{i}", ["w", "RIGHT", "x", "y"], 1) for i in range(8)]
    spread = sage.spread(same)
    assert all(q.choices[q.answer] == "RIGHT" for q in spread)
    assert sorted(q.answer for q in spread) == [0, 0, 1, 1, 2, 2, 3, 3]


async def test_no_quiz_or_no_cards_is_said_right(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    cards_only = json.dumps({**DECK, "quiz": []})
    brain, rec, _ = connected(settings, [], llm=Script(cards_only, "Sorry, I can't."))
    await specialists.handle(
        brain, "make_flashcards", {"files": [str(lecture(tmp_path / "a.pptx"))]}
    )
    [ready] = await until(rec, "job_ready")
    assert ready["body"].startswith("4 cards. Say") and "quiz" not in ready["body"].split(".")[0]
    assert [Path(f).suffix for f in ready["files"]] == [".pptx", ".csv"]  # no empty quiz file
    await specialists.handle(
        brain, "make_flashcards", {"files": [str(lecture(tmp_path / "b.pptx"))]}
    )
    ready = (await until(rec, "job_ready", 2))[-1]
    assert not ready["ok"] and "didn't come out right" in ready["body"]


async def test_a_file_with_nothing_to_study_says_so(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    note = tmp_path / "letter.txt"
    note.write_text("Dear Robin, the flour delivery moves to Friday at 9. Thanks, Sam")
    brain, rec, _ = connected(settings, [], llm=Script("There isn't enough here."))
    await specialists.handle(brain, "make_flashcards", {"files": [str(note)]})
    [ready] = await until(rec, "job_ready")
    assert not ready["ok"] and "isn't enough to study in letter.txt" in ready["body"]
    assert "Try again" not in ready["body"]


def test_decks_with_unicode_names_keep_their_own_files():
    a, b = sage.Deck("x", r"C:\notes\生物学.pdf"), sage.Deck("x", r"C:\notes\化学.pdf")
    assert a.slug != b.slug and a.slug != "deck"


async def test_notes_typed_in_the_chat_need_no_file(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    llm = Script(json.dumps(DECK))
    brain, rec, _ = connected(settings, [], llm=llm)
    notes = "Prophase: chromosomes condense. " * 3 + "Anaphase: sister chromatids separate."
    out = await specialists.handle(brain, "make_flashcards", {"text": notes, "title": "Mitosis: the phases"})
    assert out.startswith("Started job_")
    [ready] = await until(rec, "job_ready")
    assert ready["ok"] and "sister chromatids separate" in llm.prompts[0]
    assert Path(ready["files"][0]).name == "Mitosis the phases flashcards.pptx"


async def test_a_quiz_on_a_topic_needs_no_notes(settings, tmp_path, monkeypatch):
    """Live, 24 December: "make a 5 question quiz on World War 2 as a Word document" was sent as
    its own notes, and the answer was that there wasn't enough in them to study."""
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    llm = Script(json.dumps(DECK), json.dumps(DECK))
    brain, rec, _ = connected(settings, [], llm=llm)
    await specialists.handle(brain, "make_flashcards", {"topic": "World War 2", "questions": 5})
    await specialists.handle(
        brain,
        "make_flashcards",
        {"text": "Make a 5-question quiz on World War 2 as a Word document.", "questions": 5},
    )
    kinds = []
    for ready in await until(rec, "job_ready", 2):
        assert ready["ok"] and ready["title"] == "Quiz: The heart"
        [quiz] = [Path(f) for f in ready["files"]]  # they asked for a quiz: no card file as well
        assert quiz.name.startswith("World War 2 quiz")
        kinds.append(quiz.suffix)
        assert "General knowledge, not from your own notes." in words_in(quiz)
    assert sorted(kinds) == [".docx", ".pptx"]  # slides to play, or the Word document they named
    card = rec.of("quiz")[-1]["card"]
    assert card["title"] == "The heart" and len(card["files"]) == 1  # on screen to play, its file a press away
    assert all("Topic: World War 2" in p and "exactly 5 quiz" in p for p in llm.prompts)
    assert sage.is_topic_deck(sage.find_deck(settings.data_dir, "World War"))


async def test_typed_notes_are_not_called_a_file(settings, tmp_path, monkeypatch):
    """Live, 24 December: every card ended in "(Photosynthesis.txt)", a file they never made."""
    monkeypatch.setattr(sage, "out_dir", lambda: tmp_path / "Study")
    deck = {**DECK, "cards": [{**c, "where": "Photosynthesis.txt"} for c in DECK["cards"]]}
    brain, rec, _ = connected(settings, [], llm=Script(json.dumps(deck)))
    notes = "Light reactions split water in the thylakoids. The Calvin cycle fixes carbon dioxide."
    await specialists.handle(brain, "make_flashcards", {"text": notes, "title": "Photosynthesis"})
    [ready] = await until(rec, "job_ready")
    for file in ready["files"]:
        assert "Photosynthesis.txt" not in words_in(Path(file))


def test_a_request_is_told_from_notes():
    assert sage.is_request("Make a 5-question quiz on World War 2 as a Word document.")
    assert sage.is_request("please make me 10 flashcards about the French Revolution")
    assert not sage.is_request("Mitosis: chromosomes condense, then sister chromatids separate.")
    assert not sage.is_request("Make sure the control group gets a placebo. " * 8 + "Quiz on Friday.")
    assert sage.topic_of("Make a 5-question quiz on World War 2 as a Word document.") == "World War 2"
