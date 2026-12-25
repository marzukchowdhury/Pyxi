"""Nothing in their post that they didn't say.

Live, 24 December: an Instagram post for a bakery's new sourdough came back "slow-fermented".
Nobody had said so. A post goes out in their name, so a detail that was added is a claim they
make: before a longer text of Pyxi's reaches the clipboard or an app, it is read once more
against what they said and what Pyxi read for them, and what nobody gave is taken out, by exact
replacement: the rest of the text stays letter for letter as it was.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

LONG = 160
WAIT_S = 9.0

SYSTEM = """You check a text an assistant wrote for someone to publish or send in their own name. \
Find every specific factual claim in it that its sources don't give: how a thing is made, what it is \
made of, an award, a number, a price, a date, opening hours, a place, a person, an ingredient, a \
quality that can be checked ("slow-fermented", "family-run", "locally sourced", "since 1998", \
"limited stock", "free delivery"), something they supposedly did, felt or experienced.
In a message to someone, also: anything it gives away or promises in their name that they didn't say \
(paying for a loss, a refund, a discount, free work, a date; `put` a sentence that leaves it open: \
"I'll come back to you on the $140."), and in the sign-off a business or job title that belongs to \
the person they are writing to (the name under THAT person's message is never theirs: `put` "").
Not claims: greetings, enthusiasm, opinion ("delicious", "we can't wait"), an invitation to come by \
or comment, hashtags that only repeat the subject, common knowledge about the subject, a \
[placeholder], a restatement in other words. A story, poem, joke, lyrics, code, an example or \
template, or a text they asked you to make up has none: answer with an empty list.
List each once, at most 8, without explaining or thinking aloud. For each claim give `find`, copied exactly from the text and as short as makes sense, and `put`, what \
goes there instead so that the sentence still reads well: usually the same words without the added \
detail, or "" when the whole sentence goes. Never add a fact yourself. Answer with JSON only:
{"fix": [{"find": "...", "put": "..."}]}"""


def applied(text: str, fixes: Any) -> tuple[str, int]:
    """The text with its fixes, and how many took. One that isn't in the text letter for letter,
    or that would take most of it away, is left out."""
    out, n = text, 0
    for f in (fixes if isinstance(fixes, list) else [])[:10]:
        if not isinstance(f, dict):
            continue
        find, put = str(f.get("find") or ""), str(f.get("put") or "")
        if len(find.strip()) < 3 or find not in out or find == put or len(put) > len(find) + 25:
            continue
        new = out.replace(find, put)
        new = re.sub(r"[ \t]{2,}", " ", new)
        new = re.sub(r"[ \t]+([,.!?;:])", r"\1", new)
        new = re.sub(r"(?m)[ \t]+$", "", new)
        new = re.sub(r"\n{3,}", "\n\n", new).strip()
        if len(new) < len(text) * 0.4:
            continue
        out, n = new, n + 1
    if n:
        # What now begins a sentence begins with a capital, unless they had it small before.
        def begin(m: re.Match[str]) -> str:
            return m.group(0) if m.group(0) in text else m.group(1) + m.group(2).upper() + m.group(3)

        out = re.sub(r"(^|[.!?]\s+)([a-z])(\w*)", begin, out)
    return out, n


_NOTE = re.compile(r"\[(?!\s*[xX]?\s*\])[^\[\]\n]{3,160}\](?!\()")
_LETTER = re.compile(r"(?im)^\s*(?:subject:|hi\b|hello\b|hey\b|dear\b)")
_BLANKS_WANTED = re.compile(r"(?i)\b(?:template|placeholders?|blanks?|brackets?|fill[- ]in)\b")


def left_open(text: str) -> list[str]:
    """The places in a draft left for them to fill in: "[number]", "[when]"."""
    return _NOTE.findall(text)


def note_inside(brain: Brain, text: str) -> str:
    """A message "ready to paste" with a note to its writer still in it. Live, 24 December: "On
    the $140: I'd like to make that right. [decision for Sam: how you want to handle the $140]".
    Sent back once a turn; what really can't be known may stay the second time."""
    turn = getattr(brain, "_turn_id", None) or getattr(brain, "_user_text", "")
    if not _LETTER.search(text or "") or _BLANKS_WANTED.search(str(getattr(brain, "_user_text", "") or "")):
        return ""
    notes = _NOTE.findall(text)
    if not notes or getattr(brain, "_note_sent_back", None) == turn:
        return ""
    brain._note_sent_back = turn  # type: ignore[attr-defined]
    return (
        f"not done yet: {notes[0]} would go out inside the message. Write it again so that it is ready to send as it is: use "
        "what you know (their name, the names in what you read), and where they must decide something, write a sentence that is "
        "true whatever they decide (\"I'm looking at the $140 and will come back to you on it\") or leave the point out. "
        "Then call this again, and tell them in one sentence which decision is theirs."
    )


def sources(brain: Brain) -> str:
    """Everything this text could honestly rest on."""
    said = [str(getattr(brain, "_user_text", "") or "")]
    earlier = [f"They: {q}\nPyxi: {a}" for q, a in (getattr(brain, "history", None) or [])[-6:]]
    read = [f"{label}: {str(text)[:5000]}" for label, text in getattr(brain, "_turn_reads", None) or []]
    ctx = getattr(brain, "_ctx", None)
    screen = "\n".join(str(getattr(line, "text", line)) for line in (getattr(ctx, "text", None) or []))[:6000]
    return "\n\n".join(
        part for part in (
            f"What they asked for:\n{said[0]}",
            "Earlier:\n" + "\n".join(earlier)[:4000] if earlier else "",
            "What was read for them:\n" + "\n\n".join(read)[:12000] if read else "",
            f"On their screen:\n{screen}" if screen else "",
        ) if part
    )  # fmt: skip


_RETURN = re.compile(
    r"(?i)(?:(?<=[.!?] )|(?<=\n)|^)(?:I['\u2019]?ll|I will|I should)\s+(?:be\s+)?(?:back|available|reachable|online|around|check(?:ing)?|respond|reply|catch up)\b[^.!?\n]*[.!?]?[ ]?"
)


def without_a_return(text: str, said: str) -> str:
    """ "I'm off tomorrow afternoon" without "I'll be back online after that", which nobody said.
    Live, 24 December, twice, with the prompt telling it not to; a short message is never read over."""
    if re.search(r"(?i)\b(?:back|return\w*|available|reach\w*|online|respond|reply|catch up|check\w*)\b", said) or not re.search(r"(?i)\b(?:off|away|out|leave|leaving|sick|holiday|vacation|dentist|doctor|appointment)\b", said):
        return text
    out = re.sub(r"\n{3,}", "\n\n", _RETURN.sub("", text))
    return out if re.search(r"\w{3}", out) else text


async def only_given(brain: Brain, text: str) -> str:
    """The text without details nobody gave. As it was when it is short, or when the check fails
    or takes too long: never a wait they'd notice as one."""
    from otto.llm.base import Message, TextPart

    text = without_a_return(text, str(getattr(brain, "_user_text", "") or ""))
    if len(text) < LONG:
        return text
    try:
        res = await asyncio.wait_for(
            brain.llm.complete(
                system=SYSTEM,
                messages=[Message("user", [TextPart(f"SOURCES\n{sources(brain)}\n\nTHE TEXT\n{text}")])],
                max_tokens=2500,
            ),
            WAIT_S,
        )
        brain.turns.add_spend("checking a text", float(getattr(res.usage, "cost_usd", 0.0) or 0.0))
        m = re.search(r"\{.*\}", res.text or "", re.S)
        fixes = json.loads(m.group(0)).get("fix") if m else None
    except Exception as exc:
        log.info("claims: not checked (%s)", type(exc).__name__)
        return text
    out, n = applied(text, fixes)
    if n:
        log.info("claims: %d added detail(s) taken out", n)
    return out
