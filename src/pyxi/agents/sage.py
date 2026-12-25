"""Sage, study: lecture slides, PDFs and notes into flashcards and a quiz, and a quiz out loud.

* **Flashcards and a quiz from the file.** The slides (.pptx), PDF, Word file or notes are read
  here (:func:`read_notes`: tables and speaker notes too, scanned pages with OCR), and one
  small model call per part writes question-and-answer cards and multiple-choice questions,
  each pointing back at its slide or page. Nothing is invented: a card has to come from the file.
* **Saved where they can use them.** In ``Documents\\Pyxi\\Study``: the quiz as a slide game or
  a Word sheet and the flashcards as a pack (quizfiles.py), ``<name> flashcards.csv`` (Anki and
  Quizlet import it as front/back), and the deck itself in ``.pyxi/study`` to be quizzed on.
* **A quiz on screen.** :class:`Quiz` keeps which question is asked, the score and the ones they
  missed for another round; companion/quizcard.py shows it, asks out loud and marks it.
* Diagrams on a slide are explained on the picture itself with ``explain_on_screen`` (style
  'on_picture'); that's the companion's job, not this module's.
"""

from __future__ import annotations

import csv
import json
import logging
import random
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pyxi import safety

if TYPE_CHECKING:
    from pyxi.agents.jobs import Job, JobManager
    from pyxi.agents.registry import AgentProfile

log = logging.getLogger(__name__)

READABLE = {".pdf", ".pptx", ".docx", ".txt", ".md", ".markdown", ".rtf", ".html", ".htm", ".csv"}
PART_CHARS = 18000
MAX_PARTS = 4  # a 200-page textbook is a few decks, not one
MAX_CHARS = 80000  # of one file; what is past it isn't read, and the result says so
THIN_WORDS = 40  # fewer than this and no cards: there was nothing to study

SYSTEM = """You make study material from course notes. Reply with JSON only:
{"title": "the topic, a few words",
 "cards": [{"q": "a question", "a": "the answer, one or two short sentences", "where": "slide 4 / page 2 / ''"}],
 "quiz": [{"q": "question", "choices": ["A", "B", "C", "D"], "answer": 0, "why": "one line"}]}
Rules: every card and question comes from the notes, nothing outside them. Cover the important
ideas evenly: definitions, how and why, cause and effect, the steps of processes, formulas
with what each symbol means, the numbers worth remembering. One fact per card. Questions are
specific ("What does the mitral valve stop?"), never "What is on slide 3?". Ask what an exam on
the subject would ask, never about the paper itself: not its author, course, teacher, date,
title, layout or citation style, and not who published a source or where. Fewer good cards
beat the number asked for. Wrong choices are
plausible. Plain text, no markdown, no em dashes."""

# "Make a quiz on World War 2", with no notes: well-known facts are the source.
SYSTEM_TOPIC = SYSTEM.replace("from course notes", "on a topic they name").replace(
    "every card and question comes from the notes, nothing outside them.",
    "use only well-established facts you are certain of; leave out anything doubtful. \"where\" is always ''.",
)


@dataclass
class Card:
    q: str
    a: str
    where: str = ""
    choices: list[str] = field(default_factory=list)  # a question to pick from, in a quiz
    why: str = ""


@dataclass
class Question:
    q: str
    choices: list[str]
    answer: int
    why: str = ""


@dataclass
class Deck:
    title: str
    source: str
    cards: list[Card] = field(default_factory=list)
    quiz: list[Question] = field(default_factory=list)

    @property
    def slug(self) -> str:
        # Unicode letters keep two decks apart (生物学, Économie): they share a file only if
        # their names do.
        return re.sub(r"[\W_]+", "-", Path(self.source).stem.lower()).strip("-")[:60] or "deck"


def clean(text: Any) -> str:
    return re.sub(r"\s*[—–]\s*", ", ", str(text or "")).strip()


def parse(raw: str) -> tuple[str, list[Card], list[Question]]:
    """The deck in the model's reply. A reply cut off part way (a long deck that ran out of
    tokens) still gives every card that arrived whole."""
    from pyxi.partial_json import complete_items, partial_string

    raw = raw or ""
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        title = partial_string(raw, "title")
        data = {
            "title": title[0] if title and title[1] else "",
            "cards": complete_items(raw, "cards"),
            "quiz": complete_items(raw, "quiz"),
        }
    cards = [
        Card(clean(c.get("q")), clean(c.get("a")), clean(c.get("where")))
        for c in data.get("cards") or []
        if isinstance(c, dict) and str(c.get("q") or "").strip() and str(c.get("a") or "").strip()
    ]
    quiz = []
    for q in data.get("quiz") or []:
        if not isinstance(q, dict):
            continue
        choices = [clean(c) for c in q.get("choices") or [] if str(c).strip()]
        try:
            ans = int(q.get("answer"))
        except (TypeError, ValueError):
            continue
        if str(q.get("q") or "").strip() and len(choices) >= 2 and 0 <= ans < len(choices):
            quiz.append(Question(clean(q["q"]), choices, ans, clean(q.get("why"))))
    return clean(data.get("title"))[:80], cards, quiz


def spread(quiz: list[Question], seed: int = 0) -> list[Question]:
    """Models put most right answers in the same place (every one a B). Each question's right
    answer goes to a letter from a shuffled round of A, B, C, D, so they're spread evenly."""
    rng = random.Random(seed)
    out, letters = [], []
    for q in quiz:
        if not letters:
            letters = list(range(4))
            rng.shuffle(letters)
        at = letters.pop() % len(q.choices)
        rest = [c for j, c in enumerate(q.choices) if j != q.answer]
        rest.insert(at, q.choices[q.answer])
        out.append(Question(q.q, rest, at, q.why))
    return out


def parts(text: str, size: int = PART_CHARS, most: int = MAX_PARTS) -> list[str]:
    """Split at slide or page markers (or paragraphs), never mid-sentence."""
    pieces = re.split(r"(?=\n?\[(?:page|slide) \d+\])|(?=\n(?:Slide|Page) \d+\b)|\n\s*\n", text)
    out, cur = [], ""
    for p in pieces:
        if not p or not p.strip():
            continue
        if len(cur) + len(p) > size and cur:
            out.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + p.strip()
    if cur:
        out.append(cur)
    return out[:most]


def merge(cards: list[Card]) -> list[Card]:
    seen, out = set(), []
    for c in cards:
        key = re.sub(r"\W+", " ", c.q.lower()).strip()
        if key and key not in seen:
            seen.add(key)
            out.append(c)
    return out


# ------------------------------------------------------------------------------ files
def unique(folder: Path, name: str) -> Path:
    path, n = folder / name, 2
    while path.exists():
        path = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return path


def as_name(words: str) -> str:
    """Words as part of a file's name."""
    name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", words).split())
    if len(name) > 60:  # live: "The water cycle, for ages ten and eleven (Monday's lesson pl quiz.pptx"
        name = name[:61].rsplit(" ", 1)[0][:60]
    if name.count("(") > name.count(")"):
        name = name[: name.rindex("(")]
    return name.strip(" .,;-")


_ASKS = re.compile(
    r"^\W*(?:please\s+)?(?:can you\s+|could you\s+)?(?:make|create|write|generate|give|build|prepare|do|"
    r"quiz|test)\b.*?\b(?:quiz|flash ?cards?|cards|questions?|test)\b",
    re.I | re.S,
)


def is_request(text: str) -> bool:
    """Not notes but the request for the quiz itself. Live, 24 December: "make a 5 question quiz
    on World War 2" came as its own notes, and there wasn't enough in them to study."""
    return len(text.split()) < THIN_WORDS and bool(_ASKS.match(text))


def topic_of(text: str) -> str:
    """What a request is about: "a 5 question quiz on World War 2 as a Word document" is World War 2."""
    m = re.search(r"\b(?:on|about|for|covering)\s+(?:the topic of\s+)?([^.?!\n]+)", text, re.I)
    said = re.split(r"\s+(?:as an?|in an?|with|saved?|into)\b", m.group(1) if m else "", maxsplit=1, flags=re.I)[0]
    return said.strip(" ,\"'")[:120]


def named(source: str) -> str:
    """What the material came from, for the quiz's first line: their file, or "" for words typed
    in the chat (Pyxi's own copy of them isn't a file they know; live, 24 December: every card
    ended in "(Photosynthesis.txt)", which they had never made)."""
    if source.endswith(".topic"):
        return "General knowledge, not from your own notes."
    return "" if Path(source).parent.name == "typed" else f"From {Path(source).name}."


def keep_typed(text: str, title: str, data_dir: Path) -> Path:
    """Notes typed or pasted in the chat, as the file the cards are made from (in Pyxi's own
    folder). Live, 24 December: four lines on mitosis got "Sage works from a file. Want me to
    save it first?" instead of flashcards."""
    folder = Path(data_dir) / "study" / "typed"
    folder.mkdir(parents=True, exist_ok=True)
    path = unique(folder, f"{as_name(title or ' '.join(text.split()[:5])) or 'Notes'}.txt")
    path.write_text(text, encoding="utf-8")
    return path


def out_dir() -> Path:
    return Path.home() / "Documents" / "Pyxi" / "Study"


def write_csv(deck: Deck, folder: Path) -> Path:
    path = unique(folder, f"{Path(deck.source).stem} flashcards.csv")
    with path.open("w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel reads accents
        w = csv.writer(f)
        for c in deck.cards:
            w.writerow([c.q, c.a + (f" ({c.where})" if c.where else "")])
    return path


def write_quiz(deck: Deck, folder: Path, form: str = "slides") -> Path:
    """The quiz as a game in slides, or as a sheet to print in Word (quizfiles.py)."""
    from pyxi.agents import quizfiles

    word = form == "word"
    path = unique(folder, f"{Path(deck.source).stem} quiz.{'docx' if word else 'pptx'}")
    return (quizfiles.quiz_sheet if word else quizfiles.quiz_slides)(deck, path, named(deck.source))


def write_cards(deck: Deck, folder: Path, form: str = "slides") -> Path:
    """The flashcards as a pack to press through in slides, or to cut out and fold in Word."""
    from pyxi.agents import quizfiles

    word = form == "word"
    path = unique(folder, f"{Path(deck.source).stem} flashcards.{'docx' if word else 'pptx'}")
    return (quizfiles.card_sheet if word else quizfiles.card_slides)(deck, path, named(deck.source))


def playable(deck: Deck) -> Deck:
    """The deck as a quiz is played: its questions with choices first, then the cards no
    question asks about already. (A deck saved before there were choices is just its cards.)"""
    asks = [Card(q.q, q.choices[q.answer], "", list(q.choices), q.why) for q in deck.quiz]
    seen = {re.sub(r"\W+", " ", c.q.lower()).strip() for c in asks}
    rest = [c for c in deck.cards if re.sub(r"\W+", " ", c.q.lower()).strip() not in seen]
    return Deck(deck.title, deck.source, [*asks, *rest], deck.quiz)


def save_deck(data_dir: Path, deck: Deck) -> Path:
    folder = data_dir / "study"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{deck.slug}.json"
    path.write_text(json.dumps(asdict(deck), indent=1, ensure_ascii=False), encoding="utf-8")
    return path


def load_decks(data_dir: Path) -> list[Deck]:
    """Saved decks, newest first."""
    out = []
    files = sorted(
        (data_dir / "study").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for p in files:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append(
                Deck(
                    d["title"],
                    d["source"],
                    [Card(**c) for c in d.get("cards") or []],
                    [Question(**q) for q in d.get("quiz") or []],
                )
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


NOT_A_NAME = {"quiz", "the", "deck", "flashcards", "cards", "about", "with"}
# Words that point at a deck without naming its topic ("the chapter 3 slides", "my last one").
VAGUE = {
    "slides", "notes", "lecture", "chapter", "week", "unit", "module", "part", "section", "exam",
    "test", "class", "course", "last", "latest", "new", "newest", "that", "this", "those", "one",
    "ones", "from", "made", "just", "again", "same", "file", "pdf", "handout",
}  # fmt: skip


def find_deck(data_dir: Path, said: str = "", strict: bool = False) -> Deck | None:
    """The deck they mean: one whose title or file has a word they said, else the newest.
    ``strict``: a topic they named that no deck has gives None, not the newest deck (audit:
    "quiz me on the heart" with only a French Revolution deck saved quizzed them on the
    French Revolution). Words in any script count: 生物学 is a topic too.

    A word they said needn't be the deck's own word (review: with a deck called "Cell
    Structure and Function", "quiz me on cells" found nothing and a deck was made up from
    general knowledge instead). So it also counts in another form (:func:`about`), and when
    it is what the deck's cards are about."""
    decks = load_decks(data_dir)
    words = [
        w
        for w in re.findall(r"[^\W_]+", said.lower())
        if (len(w) >= 3 or not w.isascii()) and w not in NOT_A_NAME
    ]
    # Their own notes before a deck Pyxi once made up on the same topic.
    by_theirs = sorted(decks, key=lambda d: is_topic_deck(d))

    numbers = set(re.findall(r"\d+", said))

    def having(group: list[str]) -> Deck | None:
        """The one whose name has the most of their words, and at least half of them: "World"
        alone doesn't make the First World War a deck on the World Cup."""
        best, most = None, 0
        for d in by_theirs:
            hay = f"{d.title} {Path(d.source).stem}".lower()
            names = re.findall(r"[^\W_]+", hay)
            theirs = set(re.findall(r"\d+", hay))
            if numbers and theirs and not numbers & theirs:
                continue  # World War 1 is not World War 2, nor week 3 week 4
            n = sum(1 for w in group if w in hay or singular(w) in hay or about(w, names))
            if n > most and 2 * n >= len(group):
                best, most = d, n
        return best

    def asking(group: list[str]) -> Deck | None:
        """The deck whose cards say the most about it: "the heart" is in the cards of The
        Cardiovascular System and in neither its title nor its file's name."""
        want = {singular(w) for w in group if len(w) >= 4 or not w.isascii()}
        best, most = None, 0
        for d in by_theirs:
            has = [want & {singular(t) for t in re.findall(r"[^\W_]+", f"{c.q} {c.a}".lower())} for c in d.cards]
            n = sum(1 for h in has if h)
            if n > most and 2 * len(set().union(*has)) >= len(want):
                best, most = d, n
        return best

    topic = [w for w in words if w not in VAGUE]
    if topic and ((deck := having(topic) or asking(topic)) or strict):
        return deck
    return having([w for w in words if w in VAGUE]) or (decks[0] if decks else None)


_A_FILE = re.compile(r"[A-Za-z]:[\\/][^\"'<>|?*\n]+?\.(?:pdf|pptx|docx|txt|md|markdown|rtf|html?|csv)\b", re.I)


def files_in(text: str) -> list[Path]:
    """The files a task names in its own words ("flashcards from C:\\Notes\\bio.pdf")."""
    return [p for p in map(Path, _A_FILE.findall(text)) if p.is_file()]


def is_topic_deck(deck: Deck) -> bool:
    """Made from general knowledge for "quiz me on X" (companion/specialists.py), not from
    their notes."""
    return deck.source.endswith(".topic")


def made_up(data_dir: Path, deck: Deck) -> bool:
    """Is this a deck from general knowledge while they have decks of their own notes? Then
    the quiz says so: they may think these cards came from their slides."""
    return is_topic_deck(deck) and any(not is_topic_deck(d) for d in load_decks(data_dir))


def singular(word: str) -> str:
    """cells -> cell, classes -> class, theories -> theory (English, and only roughly)."""
    if not word.isascii() or len(word) <= 3 or word.endswith("ss"):
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    return word[:-1] if word.endswith("s") else word


def about(word: str, names: list[str]) -> bool:
    """Does a word they said mean one of the words in a deck's title or file name? The same
    word in another form (cells and Cell, cardio and Cardiovascular, biological and Biology:
    the same first four letters or more, and most of the shorter word), or the subject a
    course code stands for (biology and BIO101)."""
    w = singular(word)
    for name in names:
        n = singular(name)
        same = 0
        while same < min(len(w), len(n)) and w[same] == n[same]:
            same += 1
        # Most of the shorter word (not history and Histology), and a word, not "week3".
        if same >= 4 and same >= 0.75 * min(len(w), len(n)) and not re.search(r"\d", n):
            return True
        code = re.fullmatch(r"([a-z]{2,5})\d{2,}", name)  # BIO101, CS50; not "week3"
        if code and len(w) > len(code.group(1)) and w.startswith(code.group(1)):
            return True
    return False


_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "hundred": 100, "dozen": 12, "couple": 2,
}  # fmt: skip


def as_count(value: Any, default: int) -> int:
    """How many, however it was said: 12, "12", "twenty", "about 15 cards", "twenty five".
    ``default`` when it says nothing ("a few": int() used to raise on "twenty")."""
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, int | float):
        return int(value) if value > 0 else default
    text = str(value).lower()
    if m := re.search(r"\d+", text):
        return int(m.group(0)) or default
    found = [_NUMBERS[w] for w in re.findall(r"[a-z]+", text) if w in _NUMBERS]
    if not found:
        return default
    # "twenty five" is 25; "a dozen" is 12
    total = found[0] + (found[1] if len(found) > 1 and found[0] >= 20 > found[1] > 0 else 0)
    return total or default


# ------------------------------------------------------------------------------ the spoken quiz
@dataclass
class Quiz:
    deck: Deck
    order: list[int]
    at: int = 0
    right: int = 0
    missed: list[int] = field(default_factory=list)
    marks: list[bool] = field(default_factory=list)  # how each one asked so far went, in order

    @classmethod
    def start(
        cls, deck: Deck, n: int = 10, only: list[int] | None = None, seed: int | None = None
    ) -> Quiz:
        idx = list(only if only is not None else range(len(deck.cards)))
        random.Random(seed).shuffle(idx)
        idx.sort(key=lambda i: not deck.cards[i].choices)  # the ones to pick from come first
        return cls(deck, idx[: max(1, min(n, len(idx)))])

    @property
    def done(self) -> bool:
        return self.at >= len(self.order)

    def current(self) -> Card:
        return self.deck.cards[self.order[self.at]]

    def ask(self) -> str:
        c = self.current()
        return (
            f"Question {self.at + 1} of {len(self.order)}: {c.q}\n"
            "(Its answer comes to you with their reply.)"
        )

    def waiting(self) -> str:
        """For the turn in which they reply: what was asked, and what counts as right. (Given
        with the question instead, the answer was sometimes said before they had tried.)"""
        if self.done:
            return ""
        c = self.current()
        return (
            f"QUIZ RUNNING on {self.deck.title}, question {self.at + 1} of {len(self.order)}: {c.q} "
            + ("The choices on screen: " + "; ".join(f"{'ABCDEFGH'[i]}, {x}" for i, x in enumerate(c.choices)) + ". " if c.choices else "")
            + f"The card's answer: {c.a}" + (f" (from {c.where})" if c.where else "") + " If their "
            "words are a try at it, or 'I don't know', call quiz with action answer, once. Judge "
            "them against that answer. If they ask for a hint, give one without the answer. "
            "Anything else they ask is done as usual, and the quiz waits."
        )

    def mark(self, right: bool) -> None:
        if self.done:
            return
        self.marks.append(right)
        if right:
            self.right += 1
        else:
            self.missed.append(self.order[self.at])
        self.at += 1

    def score(self) -> str:
        return f"{self.right} of {len(self.order)}"


# ------------------------------------------------------------------------------ reading
def _plain(markup: str) -> str:
    import html

    return html.unescape(re.sub(r"<[^>]+>", "", markup.replace("<br/>", "\n"))).strip()


def read_notes(path: Path, max_chars: int = 80000) -> str:
    """What to study from: slides with their tables and speaker notes, Word files with their
    tables, PDFs page by page (scanned pages read with OCR), anything else as text."""
    ext = path.suffix.lower()
    if ext in (".pptx", ".docx"):
        from pyxi.agents import pixel_render

        slides = ext == ".pptx"
        blocks = pixel_render.pptx_blocks(path) if slides else pixel_render.docx_blocks(path)[0]
        lines, n = (["[slide 1]"] if slides else []), 1
        for b in blocks:
            if b.kind == "br" and slides:
                n += 1
                lines.append(f"[slide {n}]")
            elif b.kind in ("h", "p", "pre"):
                lines.append(_plain(b.text))
            elif b.kind == "li":
                lines.append("- " + _plain(b.text))
            elif b.kind == "table":
                lines += [" | ".join(_plain(c) for c in row) for row in b.rows]
        text = "\n".join(line for line in lines if line.strip())
    elif ext == ".pdf":
        from pyxi.agents import pixel_pdf

        texts, _ = pixel_pdf.page_texts(path, ocr=True)
        text = f"PDF, {len(texts)} pages.\n" + "\n".join(
            f"[page {i}] {t}" for i, t in enumerate(texts, 1)
        )
    elif ext == ".markdown":  # the same as .md, which files_access reads (it has no .markdown)
        text = path.read_text(encoding="utf-8", errors="replace")
    else:
        from pyxi import files_access

        text = files_access.read_text(path, max_chars)
    return text[:max_chars]


def read_up_to(text: str) -> str:
    """Where a part of the notes ends, in their words: "page 31", "slide 12", or ""."""
    marks = re.findall(r"\[(page|slide) (\d+)\]", text)
    return f"{marks[-1][0]} {marks[-1][1]}" if marks else ""


# ------------------------------------------------------------------------------ the job
async def run(manager: JobManager, job: Job, agent: AgentProfile) -> None:
    import asyncio

    from otto.llm.base import Message

    topic = str(job.params.get("topic") or "").strip()  # no notes: what is well known about it
    paths = [Path(f) for f in job.files if Path(f).is_file()] or files_in(job.task)
    if not paths and not topic and not job.files:  # handed over in words alone
        topic = topic_of(job.task)
    paths = paths or ([Path(f"{(as_name(topic) or 'topic')[:1].upper()}{(as_name(topic) or 'topic')[1:]}.topic")] if topic else [])
    if not paths:
        raise RuntimeError("I couldn't find those notes.")
    asked = as_count(job.params.get("questions"), 0)  # quiz questions, when they said how many
    want = as_count(job.params.get("count"), 20)
    quiz_only = bool(job.params.get("quiz_only"))
    if quiz_only:
        want = min(asked, 10)  # a few cards all the same: "quiz me" works afterwards
    focus = str(job.params.get("focus") or "").strip()
    form = "word" if job.params.get("form") == "word" else "slides"
    llm = manager.llm_factory(agent)
    folder = Path(job.params.get("folder") or out_dir())
    folder.mkdir(parents=True, exist_ok=True)
    outputs: list[str] = []
    thin: list[str] = []  # files with too little in them to make cards from
    decks: list[Deck] = []
    unread = 0  # files with notes in them that the model's reply had no cards for
    short: list[str] = []  # files too long to read whole, and how far the cards go
    for path in paths:
        about_it = is_topic_deck(Deck("", str(path)))
        called = topic if about_it else path.stem if not named(str(path)) else path.name
        if about_it:
            text = f"(No notes were given: use well-established facts only, on this topic.)\nTopic: {topic}"
        else:
            await manager._status(job, f"Reading {called}")
            text = await asyncio.to_thread(read_notes, path, MAX_CHARS + 1)
        every = parts(text[:MAX_CHARS], most=len(text) + 1)
        chunks = every[:MAX_PARTS]
        if not chunks or len(text.strip()) < 40:
            continue
        # Only so much of a long file is read. They are told: a 200-chapter textbook got
        # cards on its first 61 chapters and a notice that just said "4 cards" (audit).
        cut = len(text) > MAX_CHARS or len(every) > len(chunks)
        upto = read_up_to(chunks[-1])
        per = max(4, round(want / len(chunks)))
        title, cards, quiz = "", [], []
        for i, chunk in enumerate(chunks):
            await manager._status(
                job,
                f"{'Writing a quiz' if quiz_only else 'Making cards'} {'on' if called != path.name else 'from'} {called}"
                + (f", part {i + 1} of {len(chunks)}" if len(chunks) > 1 else ""),
            )
            some = -(-asked // len(chunks)) if asked else min(10, max(3, per // 2))
            ask = f"About {per} cards and {'exactly ' if asked else ''}{some} quiz questions."
            if focus:
                ask += f" Focus on: {focus}."
            resp = await llm.complete(
                system=(SYSTEM_TOPIC if about_it else SYSTEM) + safety.READ_ONLY_RULE,
                messages=[
                    Message.user(f"{ask}\n\n{safety.fence('notes from ' + path.name, chunk)}")
                ],
                max_tokens=4000,
            )
            job.cost_usd += resp.usage.cost_usd
            t, c, q = parse(resp.text)
            if not c:
                log.warning("sage: no cards in the reply for %s: %r", path.name, resp.text[:300])
            for card in c:  # the page or slide, not the file's own name over and over
                if card.where.strip("() ").lower() in (path.name.lower(), path.stem.lower(), "topic", "notes"):
                    card.where = ""
            title, cards, quiz = title or t, cards + c, quiz + q
        quiz = spread(quiz[: asked or 15], seed=len(path.name))
        deck = Deck(title or path.stem, str(path), merge(cards)[: max(want, 4) + 10], quiz)
        if not deck.cards:
            unread += 1
            if not about_it and len(text.split()) < THIN_WORDS:
                thin.append(path.name)
            continue
        if quiz_only and deck.quiz:  # they asked for a quiz: that is what they get
            outputs.append(str(await asyncio.to_thread(write_quiz, deck, folder, form)))
        else:
            outputs.append(str(await asyncio.to_thread(write_cards, deck, folder, form)))
            if deck.quiz:  # no empty quiz file when the reply had no questions
                outputs.append(str(await asyncio.to_thread(write_quiz, deck, folder, form)))
            outputs.append(str(write_csv(deck, folder)))
        save_deck(manager.settings.data_dir, deck)
        decks.append(deck)
        if cut:
            short.append(path.name + (f" (up to {upto})" if upto else ""))
    if not decks and unread:
        job.status = "failed"
        job.summary = (
            # Live, 24 December: a three-line letter "didn't come out right", try again.
            f"There isn't enough to study in {' or '.join(thin[:2])} to make cards from without making "
            "things up. Give me notes, slides or a chapter."
            if len(thin) == unread
            else "The flashcards didn't come out right. Try again in a moment."
        )
        job.data = {"title": "No flashcards this time", "body": job.summary}
        return
    if not decks:
        job.status, job.summary = "failed", "I couldn't find anything to study in those files."
        job.data = {"title": "Nothing to make cards from", "body": job.summary}
        return
    job.outputs = outputs
    n_cards = sum(len(d.cards) for d in decks)
    n_quiz = sum(len(d.quiz) for d in decks)
    title = decks[0].title if len(decks) == 1 else f"{len(decks)} decks"
    quiz = f" and a {n_quiz}-question quiz" if n_quiz else ""
    only = quiz_only and n_quiz > 0
    how = ", with the answers on a page of their own" if form == "word" else ": press a choice to see if it's right"
    made = f"a {n_quiz}-question quiz" if only else f"{n_cards} flashcards{quiz}"
    partly = (
        f"Only the first part of {', '.join(short)} was read: it is long, so the cards "
        "cover the beginning. "
        if short
        else ""
    )
    job.summary = (
        f"Made {made} on {title}, saved in {folder}. "
        + partly
        + " ".join(f"Q: {c.q} A: {c.a}" for c in decks[0].cards[:5])
    )
    job.data = {
        "title": f"{'Quiz' if only else 'Flashcards'}: {title}"[:70],
        "body": f'{f"{n_quiz} questions{how}" if only else f"{n_cards} cards{quiz}"}. {partly}{"It is on your screen to play now." if job.params.get("play") else "Say " + chr(34) + "quiz me" + chr(34) + " and I will ask you out loud."}',
        "notes": [partly.strip()] if partly else [],
        "changes": [c.q for c in decks[0].cards[:5]],
        "card": {
            "title": title,
            "sections": [{"heading": c.q, "lines": [c.a]} for c in decks[0].cards[:8]],
        },
        "actions": ["open", "folder"],
        "outputs": outputs,
        "decks": [d.slug for d in decks],
    }
    job.status = "done"
