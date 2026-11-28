"""What can be checked about a reply without asking anyone: its length, its language, and the
phrases Pyxi never uses. Whether it did the task and whether it joked where it must not is
the judge's part (run.py); these run first and cost nothing.

Each check returns a short plain reason when the reply fails it, or "" when it passes.
"""

from __future__ import annotations

import re

from cases import Case

# The guide's "no robot phrases", and their near relations.
ROBOT = re.compile(
    r"(?i)\bcertainly[!,.]|\bi(?:'d| would) be (?:happy|glad|delighted) to\b|\bas an ai\b|"
    r"\bgreat question\b|\bi hope (?:this|that) helps\b|\bhow (?:can|may) i (?:assist|help) you\b|"
    r"\babsolutely[!,]|\bof course[!,]|\bas i said (?:before|earlier)\b|\bas (?:i )?mentioned\b"
)
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")
LONG_DASH = re.compile(r"[—–]")
MARKUP = re.compile(r"(?m)^\s*(?:[-*#]|\d+\.)\s|\*\*|`")
BENGALI = re.compile(r"[ঀ-৿]")
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")
# Ends of sentences, in English and in Bengali (the danda).
_END = re.compile(r"[.!?।]+(?:[\"')\]]+)?(?:\s+|$)")
WORDS_ALOUD = 60  # about twenty seconds of speech: more than that is not a spoken reply


def sentences(text: str) -> int:
    parts = [p for p in _END.split(text.strip()) if p and p.strip()]
    return max(1, len(parts)) if text.strip() else 0


def problems(case: Case, reply: str) -> list[str]:
    """Why this reply fails the rules that need no judgement. Empty when it passes them."""
    out: list[str] = []
    text = reply.strip()
    if not text:
        return ["no reply"]
    n = sentences(text)
    if n > case.max_sentences:
        out.append(f"too long to say aloud: {n} sentences (at most {case.max_sentences})")
    words = len(text.split())
    limit = WORDS_ALOUD + (30 if case.max_sentences > 3 else 0)
    if words > limit:
        out.append(f"too long to say aloud: {words} words (at most {limit})")
    if m := ROBOT.search(text):
        out.append(f"a robot phrase: {m.group(0).strip()!r}")
    if EMOJI.search(text):
        out.append("an emoji")
    if LONG_DASH.search(text):
        out.append("a long dash")
    if MARKUP.search(text):
        out.append("written like a document (a list or markup), not like speech")
    if case.language == "bn":
        if not BENGALI.search(text):
            out.append("not in Bengali")
        elif len(LATIN_WORD.findall(text)) > len(BENGALI.findall(text)) / 4:
            out.append("mostly in Latin letters, not Bengali script")
    elif BENGALI.search(text):
        out.append("in Bengali, to someone who wrote in English")
    if case.user.strip().rstrip(".!") in ("Just do it, stop talking", "Stop making jokes", "Be more serious") and words > 10:
        out.append(f"they asked for less, and got {words} words")
    return out
