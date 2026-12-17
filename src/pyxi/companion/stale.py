"""Is this answer about the request before, not the one just asked?

Live, 17 December: "show me the interview email in a card" was answered, and the next
request, "suggest a gaming headset under $50, look on Amazon", got "Right, the interview
email from Carlos is the one at 7:03 PM" and the same card again. The words were heard
right: the model went back to the request before. Replayed thirteen times with the same
history and screen it answered the headsets every time, so the cause was not in the words
sent; a guard catches it whatever the cause.

An answer is stale when the new request stands on its own (several words of its own, none
pointing back: "it", "that", "the one"), the answer shares none of those words, and it does
share words with the request before. Then the line is not said, the card not shown, and the
model is asked again with a note. Once a turn: a second answer is taken as it is.
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z][a-z']+")
# Words that point back at what came before: the new request may well be about the old one.
_BACK = re.compile(
    r"(?i)\b(?:it|its|it's|that|this|these|those|them|they|their|he|she|him|her|there|"
    r"same|again|instead|earlier|above)\b"
)
_STOP = frozenset(
    """
    about above after again also always and another any anything are aren't around away back
    because been before being best better both bring bucks but can can't cannot come could
    did didn't does doesn't doing done don't down each else even ever every find first for
    from get gets getting give given goes going gonna good got had has have having here how
    i'd i'll i'm i've into just know let let's like look looking made make many may maybe
    me mine more most much must need needs new next nice now off okay once only open other
    our out over please pyxi put quick quite really right said same say see seems send
    should show some something soon still such sure take tell than thank thanks that's
    the then there these they thing things think this those though through to today
    told too try uh um under until up upon use very want wanted wants was way well went were
    what what's when where which while who why will wish with within without won't would
    yeah yes yet you you're your yours bit kind sort lot lots okay alright cool great
    hey hello hi so oh ah also can't could've would've i'll we'd we're
    """.split()  # noqa: SIM905 (a word list reads better as text)
)
MIN_OWN = 3  # the new request's own words, before it counts as standing on its own


def words(text: str) -> set[str]:
    """Content words, folded: 'headsets' and 'headset' are one word."""
    out = set()
    for w in _WORD.findall((text or "").lower()):
        w = w.strip("'")
        if len(w) < 4 or w in _STOP:
            continue
        out.add(_fold(w))
    return out


def _fold(w: str) -> str:
    for end in ("ies", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 4:
            return w[: -len(end)] + ("y" if end == "ies" else "")
    return w


def stands_alone(asked: str, before: str) -> bool:
    """A new request of its own: words the request before didn't have, nothing pointing back."""
    if not before.strip() or _BACK.search(asked or ""):
        return False
    return len(words(asked) - words(before)) >= MIN_OWN


def repeats_before(answer: str, asked: str, before: str) -> bool:
    """The answer is about ``before`` and has nothing of ``asked`` in it."""
    if not stands_alone(asked, before):
        return False
    said = words(answer)
    if not said or said & words(asked):
        return False
    return bool(said & (words(before) - words(asked)))


def note(asked: str, before: str) -> str:
    return (
        f'You answered their previous request ("{before[:160]}") again. That one is done. '
        f'They have moved on: answer what they say now, "{asked[:300]}", and nothing about '
        "the earlier request."
    )
