"""The quiz on screen: a card to press, or to answer out loud, marked by code.

The questions come from Sage's decks (agents/sage.py). One with choices is marked here: a press
on a tile, or "B", "the second one" or the answer in their own words. One without choices is a
flashcard: it turns over and they say themselves whether they had it, or they answer out loud and
the companion model judges that one answer.

What is right is never the model's to make up. Live, 24 December, it marked one reply twice and
explained a miss with choices the question didn't have. So the verdict, the right answer and the
next question are said from the deck, and the turn ends there.

The card is sent whole each time something changes (event ``quiz``), and holds the right answer
only once the question is marked. It saves itself as slides or as a Word sheet (quizfiles.py).
"""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pyxi.agents import sage

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

LETTERS = "ABCDEFGH"
READ_S = 2.6  # after an answer given out loud, how long its marking stays up before the next one
KEPT = 6  # quizzes that can still be opened again from Chat


@dataclass
class Board:
    """One quiz as it stands on screen."""

    quiz: sage.Quiz
    id: str = field(default_factory=lambda: "quiz_" + secrets.token_hex(3))
    at: int = 0  # the question on show: still the last one while its marking is up
    state: str = "ask"  # ask, flipped (a flashcard turned over), marked, done
    picked: int | None = None
    note: str = ""
    saving: str = ""
    files: dict[str, str] = field(default_factory=dict)
    offered: bool = False  # "want another go at the ones you missed?" is waiting for a yes
    turn: int = 0  # counts changes, so a late "next" never skips a question

    def card(self) -> dict[str, Any]:
        q = self.quiz
        out: dict[str, Any] = {
            "id": self.id,
            "title": q.deck.title,
            "note": self.note,
            "n": min(self.at + 1, len(q.order)),
            "total": len(q.order),
            "right": q.right,
            "marks": list(q.marks),
            "missed": len(q.missed),
            "state": self.state,
            "saving": self.saving,
            "files": dict(self.files),
        }
        if self.state != "done":
            c = q.deck.cards[q.order[self.at]]
            out |= {"q": c.q, "choices": list(c.choices)}
            if self.state in ("flipped", "marked"):
                out |= {"a": c.a, "why": c.why, "where": c.where, "picked": self.picked}
                if c.choices:
                    out["answer"] = right_choice(c)
        return out


def right_choice(card: sage.Card) -> int:
    return card.choices.index(card.a) if card.a in card.choices else -1


# ------------------------------------------------------------------------- what they said
_OPENERS = re.compile(
    r"^(?:um+|uh+|er+|hmm+|well|okay|ok|so|oh|pyxi|maybe|probably|definitely|i(?:'d| would)? (?:think|guess|say|believe|pick|choose|go(?: with| for)?)|"
    r"i'll (?:say|go with|pick|take)|i'm (?:going|gonna go) with|my answer is|the answer(?: is|'s)?|(?:final )?answer|"
    r"is it|it is|it's|its|that's|that is|that would be|it would be|it was|they|option|choice|letter|number|the)\b[\s,.:]*",
    re.I,
)
_TAILS = re.compile(r"[\s,]*\b(?:one|option|i think|i guess|i believe|right|please|maybe|probably|final answer|correct)$", re.I)
_LETTER = {"a": 0, "ay": 0, "b": 1, "be": 1, "bee": 1, "c": 2, "see": 2, "sea": 2, "d": 3, "dee": 3, "e": 4, "f": 5}
_PLACE = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4}
_GIVE_UP = re.compile(
    r"^(?:(?:i )?(?:really )?(?:don'?t|do not) (?:know|remember)(?: (?:that|this)(?: one)?| it)?|(?:i have )?no (?:idea|clue)|"
    r"not sure|(?:i(?:'ll)? )?(?:pass|skip)(?: (?:it|this|that)(?: one| question)?)?|(?:i )?give up|"
    r"(?:just )?tell me(?: the answer)?|what(?:'s| is) the answer)$",
    re.I,
)
_NEXT = re.compile(r"^(?:(?:ok(?:ay)?|and|go to|the)[\s,]+)*(?:next(?: (?:one|question|card))?(?: please)?|go on|continue|keep going)$", re.I)
_STOP = re.compile(r"^(?:(?:please|ok(?:ay)?|let'?s|can you)[\s,]+)*(?:stop|end|quit|close|finish|cancel|exit) (?:the |this |my )?quiz(?:zing(?: me)?)?(?: (?:now|please))?$", re.I)
_YES = re.compile(r"^(?:yes|yeah|yep|yup|sure|ok(?:ay)?|please|go on|let'?s(?: do it| go)?|do it|again|go again|yes please)(?:[\s,]+(?:please|let'?s(?: do it| go)?|go again|again|sure))*$", re.I)


def _plain(text: str) -> str:
    """Small letters, no marks, number words as figures: "Two hours!" and "2 hours" are one."""
    words = re.findall(r"\d+(?:[.,]\d+)*|[^\W_]+(?:'[^\W_]+)?", text.lower().replace("’", "'").replace("%", " percent "))
    return " ".join(str(sage._NUMBERS[w]) if w in sage._NUMBERS and w != "couple" else w for w in words)


def choice_said(said: str, choices: list[str]) -> int | None:
    """Which choice they mean, or None when it isn't plainly one of them. Strict: anything left
    over ("open the second one") is something else they want."""
    words = " ".join(said.strip().strip(".,!?").split()).strip()
    if not words or not choices or len(words.split()) > 24:
        return None
    named = [_plain(c) for c in choices]
    bare = words
    while (cut := _OPENERS.sub("", bare)) != bare and cut:
        bare = cut
    while (cut := _TAILS.sub("", bare)) != bare and cut:
        bare = cut
    for form in (words, bare):  # the choice itself, word for word
        if _plain(form) in named:
            return named.index(_plain(form))
    low = bare.lower().strip(" .,!?")
    # "B", "B, about double", "the second one", "2"
    lead = re.match(r"^([a-f])\b[\s,.:)]*(.*)$", low)
    if low in _LETTER:
        at: int | None = _LETTER[low]
    elif lead and lead.group(2) and _near(_plain(lead.group(2)), named) == LETTERS.lower().index(lead.group(1)):
        at = LETTERS.lower().index(lead.group(1))
    elif low in _PLACE:
        at = _PLACE[low]
    elif low == "last":
        at = len(choices) - 1
    elif re.fullmatch(r"[1-8]", _plain(low)):
        at = int(_plain(low)) - 1
    else:
        return _near(_plain(bare), named)
    return at if at < len(choices) else None


_SMALL = {"a", "an", "the", "of", "to", "in", "on", "it", "is", "was", "and", "about", "at", "by", "for", "they", "that"}


def _near(said: str, named: list[str]) -> int | None:
    """The one choice these words are: nearly the same letters, or only words of that choice with
    most of it said. Never when two choices are as good."""
    mine = [w for w in said.split() if w not in _SMALL]
    if not mine:
        return None
    marks = []
    for c in named:
        theirs = [w for w in c.split() if w not in _SMALL] or c.split()
        shared = len(set(mine) & set(theirs))
        if set(re.findall(r"\d[\d.,]*", said)) - set(re.findall(r"\d[\d.,]*", c)):
            marks.append(0.0)  # another figure is another answer, however alike the rest is
        elif shared == len(set(mine)):
            marks.append(0.6 + 0.4 * shared / len(set(theirs)))
        elif shared == len(set(theirs)) and shared >= 0.6 * len(set(mine)):
            marks.append(0.9)
        else:
            marks.append(difflib.SequenceMatcher(None, " ".join(mine), " ".join(theirs)).ratio())
    order = sorted(range(len(named)), key=lambda i: -marks[i])
    best = order[0]
    second = marks[order[1]] if len(order) > 1 else 0.0
    return best if marks[best] >= 0.72 and marks[best] - second >= 0.12 else None


# ------------------------------------------------------------------------- on screen
def board(brain: Brain, id: str = "") -> Board | None:
    boards: dict[str, Board] = getattr(brain, "quiz_boards", None) or {}
    if id:
        return boards.get(id)
    quiz = getattr(brain, "study_quiz", None)
    return next((b for b in boards.values() if quiz is not None and b.quiz is quiz), None)


async def show(brain: Brain, quiz: sage.Quiz, note: str = "", files: dict[str, str] | None = None) -> Board:
    """Put this quiz up, at its first question. It is the one a spoken reply answers."""
    if (old := board(brain)) is not None:
        await brain.hub.emit("quiz_gone", id=old.id)
    b = Board(quiz, note=note, files=dict(files or {}))
    boards = dict(getattr(brain, "quiz_boards", None) or {})
    boards[b.id] = b
    brain.quiz_boards = dict(list(boards.items())[-KEPT:])
    brain.study_quiz = quiz
    await send(brain, b)
    return b


async def send(brain: Brain, b: Board) -> None:
    b.turn += 1
    await brain.hub.emit("quiz", card=b.card())


async def mark(brain: Brain, b: Board, right: bool, picked: int | None = None) -> None:
    b.at, b.picked, b.state = b.quiz.at, picked, "marked"
    b.quiz.mark(right)
    await send(brain, b)


async def move_on(brain: Brain, b: Board) -> None:
    b.at, b.picked, b.state = b.quiz.at, None, "done" if b.quiz.done else "ask"
    await send(brain, b)


async def _later(brain: Brain, b: Board, seconds: float) -> None:
    turn = b.turn
    await asyncio.sleep(seconds)
    if b.turn == turn and b.state == "marked":
        await move_on(brain, b)


async def catch_up(brain: Brain, b: Board) -> None:
    """The next question, when the last one's marking is still up."""
    if b.state == "marked":
        await move_on(brain, b)


async def close(brain: Brain, b: Board | None) -> None:
    if b is not None:
        await brain.hub.emit("quiz_gone", id=b.id)
    brain.study_quiz = None


# ------------------------------------------------------------------------- words
def question(quiz: sage.Quiz) -> str:
    """The question as it is said. The choices are on the card; read out, four of them are a
    quarter of a minute."""
    return quiz.current().q


def verdict(card: sage.Card, right: bool) -> str:
    if right:
        return "That's right."
    answer = card.a.rstrip(".") + "."
    why = f" {card.why.rstrip('.')}." if card.choices and card.why and len(card.why) < 140 else ""
    if card.choices:
        at = right_choice(card)
        return f"Not quite. It's {LETTERS[at] + ', ' if at >= 0 else ''}{answer}{why}"
    return f"Not quite. {answer}"


def score_line(b: Board) -> str:
    q = b.quiz
    n, total = q.right, len(q.order)
    if not q.missed:
        return f"That's all {total} right. Well done." if total > 1 else "That's the quiz. Well done."
    share = n / total
    lead = "Good work" if share >= 0.7 else "That's the quiz" if share >= 0.4 else "A good one to practise"
    left = "the one you missed" if len(q.missed) == 1 else f"the {len(q.missed)} you missed"
    return f"{lead}: {n} of {total}. Want another go at {left}?"


async def say_marked(brain: Brain, b: Board, card: sage.Card, right: bool) -> str:
    """The verdict and what comes next, out loud and from the deck."""
    if b.quiz.done:
        line = f"{verdict(card, right)} {score_line(b)}"
        b.offered = bool(b.quiz.missed)
    else:
        line = f"{verdict(card, right)} Next: {question(b.quiz)}"
    brain._speak(line, result=True)
    brain._spawn(_later(brain, b, READ_S if right else READ_S * 1.8))
    return line


# ------------------------------------------------------------------------- their reply
async def heard(brain: Brain, text: str) -> dict[str, Any] | None:
    """A reply to the quiz that needs no model: a choice, "next", "I don't know", "stop the
    quiz", or a yes to another go. What was done, for the turn's record; None when it was
    something else, which is then an ordinary request while the quiz waits."""
    b = board(brain)
    if b is None:
        return None
    words = " ".join(text.strip().strip(".,!?").split())
    offered, b.offered = b.offered, False
    if _STOP.match(words):
        line = f"Quiz closed, at {b.quiz.right} of {b.quiz.at}." if b.quiz.at else "Quiz closed."
        await close(brain, b)
        brain._speak(line, result=True)
        return {"action": "stop"}
    if b.quiz.done:
        if offered and _YES.match(words):
            again = await show(brain, again_on_missed(b), b.note, b.files)
            brain._speak(f"Here we go. {question(again.quiz)}", result=True)
            return {"action": "again"}
        return None
    card = b.quiz.current()
    if _NEXT.match(words):
        if b.state == "marked":
            await move_on(brain, b)
        brain._speak(question(b.quiz), result=True)
        return {"action": "next"}
    gave_up = bool(_GIVE_UP.match(words))
    pick = None if gave_up else choice_said(text, card.choices)
    if not gave_up and pick is None:
        return None
    await catch_up(brain, b)
    right = pick is not None and pick == right_choice(card)
    await mark(brain, b, right, pick)
    await say_marked(brain, b, card, right)
    return {"action": "answer", "said": words[:80], "right": right}


def again_on_missed(b: Board) -> sage.Quiz:
    missed = list(b.quiz.missed)
    return sage.Quiz.start(b.quiz.deck, len(missed), only=missed)


# ------------------------------------------------------------------------- their press
async def on_message(brain: Brain, msg: dict[str, Any]) -> None:
    """A press on the card. Silent: it is all there to read."""
    b = board(brain, str(msg.get("id") or ""))
    if b is None:
        return
    action = msg.get("action")
    if action == "close":
        if getattr(brain, "study_quiz", None) is b.quiz:
            brain.study_quiz = None
        return
    if action == "save":
        await save(brain, b, "word" if msg.get("form") == "word" else "slides")
        return
    brain.study_quiz = b.quiz  # opened again from Chat, it is the quiz going on
    b.offered = False
    if action == "again":
        await show(brain, again_on_missed(b) if b.quiz.missed else sage.Quiz.start(b.quiz.deck, len(b.quiz.order), only=list(b.quiz.order)), b.note, b.files)
        return
    if action == "next":
        await catch_up(brain, b)
        return
    if b.quiz.done or b.state == "marked":
        return  # a second press on a tile that is marked already
    card = b.quiz.current()
    if action == "pick" and card.choices:
        try:
            pick = int(msg.get("choice"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return
        if 0 <= pick < len(card.choices):
            await mark(brain, b, pick == right_choice(card), pick)
    elif action == "flip" and not card.choices and b.state == "ask":
        b.at, b.state = b.quiz.at, "flipped"
        await send(brain, b)
    elif action == "knew" and b.state == "flipped":
        await mark(brain, b, msg.get("right") is True)
        await move_on(brain, b)  # they have read the answer: straight on


async def save(brain: Brain, b: Board, form: str) -> None:
    """The quiz as a file: a game in slides, or a sheet to print in Word."""
    if b.saving or (form in b.files and Path(b.files[form]).is_file()):
        return
    b.saving = form
    await send(brain, b)
    deck = b.quiz.deck
    try:
        folder = sage.out_dir()
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        path = await asyncio.to_thread(sage.write_quiz if deck.quiz else sage.write_cards, deck, folder, form)
        b.files[form] = str(path)
        await brain.hub.remember("job_ready", job_id=f"{b.id}_{form}", ok=True, title="Your quiz", files=[str(path)])
    except Exception:
        log.exception("couldn't save the quiz as %s", form)
        await brain._notify("quiz", ok=False, title="The quiz wasn't saved", body="Something went wrong writing the file. Try the other kind, or try again in a moment.")
    finally:
        b.saving = ""
        await send(brain, b)
