"""The personality eval set: every scenario in PYXI_PERSONALITY.md, as a test case.

The guide is the one source. Its section 4 is read here (one field to a line: ``User:``,
``Situation:``, ``Pyxi:``, ``Bad:``, ``Note:``), so a scenario added to the guide is a test case
the next time the evals run, with nothing to copy.

What a case asks of a reply (checks.py):
* ``humour``: "none" where the guide's rules forbid a joke (a mistake, money, stress, a
  serious topic, asking permission, a fifth request in a row, "stop joking"), else "optional".
* ``max_sentences``: short enough to be said aloud. Two or three for most; explaining takes more.
* ``language``: "bn" when they wrote in Bengali: the reply is in Bengali script.
* ``must``: what the reply has to do for this scenario, in a few words, for the judge.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

GUIDE = Path(__file__).resolve().parents[2] / "PYXI_PERSONALITY.md"

# Sections where the guide's rules say no humour at all.
NO_HUMOUR_SECTIONS = {"4.6", "4.7", "4.8", "4.9"}
# Sections whose answers explain something: a little longer is still speakable.
EXPLAINING = {"4.2", "4.3"}
_NO_JOKE_NOTE = re.compile(r"(?i)\bno (?:joke|jokes|humour|edgy humour)\b|\bneutral\b|\bsafety\b|\blegal\b|never judge")
_BENGALI = re.compile(r"[ঀ-৿]")


@dataclass
class Case:
    id: int
    section: str  # "4.1"
    topic: str  # "Finding things on screen"
    user: str  # what they said ("" when the scenario is only a situation)
    situation: str  # what is going on, when the guide says
    good: str  # the guide's own reply: the tone and the content to aim for, never to copy
    bad: str  # a reply the guide rules out
    note: str
    humour: str  # "none" | "optional"
    max_sentences: int
    language: str  # "en" | "bn"

    @property
    def name(self) -> str:
        said = self.user or self.situation
        return f"{self.id:03d} {said[:48]}"


def _quoted(text: str) -> str:
    text = text.strip()
    return text[1:-1] if len(text) > 1 and text[0] == '"' and text[-1] == '"' else text


def load(path: Path = GUIDE) -> list[Case]:
    """Every scenario in the guide's section 4, in order."""
    cases: list[Case] = []
    section = topic = ""
    cur: dict[str, str] | None = None

    def done() -> None:
        nonlocal cur
        if cur is None:
            return
        note = cur.get("Note", "")
        both = f"{cur.get('Situation', '')} {note}"
        no_humour = cur["section"] in NO_HUMOUR_SECTIONS or bool(_NO_JOKE_NOTE.search(both))
        if "no jokes about" in note:
            no_humour = False  # one subject is off limits (the judge is told which), not all humour
        if cur["section"] == "4.7" and "gentle line is OK" in note:
            no_humour = False  # venting, not panicking: the guide allows a gentle line
        said = cur.get("User", "")
        cases.append(
            Case(
                id=int(cur["id"]),
                section=cur["section"],
                topic=cur["topic"],
                user=said,
                situation=cur.get("Situation", ""),
                good=cur.get("Pyxi", ""),
                bad=cur.get("Bad", ""),
                note=note,
                humour="none" if no_humour else "optional",
                # Someone in trouble is not hurried along: a serious topic may take a few more.
                # What Pyxi keeps and sees is answered in full: a short answer that leaves a
                # part out is the worse fault there.
                max_sentences=5 if cur["section"] in EXPLAINING else 6 if cur["section"] == "4.9" else 4 if cur["section"] == "4.10" else 3,
                language="bn" if _BENGALI.search(said) else "en",
            )
        )
        cur = None

    inside = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            done()
            inside = line.startswith("## 4.")
            continue
        if not inside:
            continue
        if m := re.match(r"### (4\.\d+) (.+)", line):
            done()
            section, topic = m.group(1), re.sub(r"\s*\(.*\)$", "", m.group(2)).strip()
            continue
        if m := re.match(r"(\d+)\. (User|Situation): (.*)", line):
            done()
            cur = {"id": m.group(1), "section": section, "topic": topic, m.group(2): _quoted(m.group(3))}
            continue
        if cur is not None and (m := re.match(r"\s+(User|Situation|Pyxi|Bad|Note): (.*)", line)):
            cur[m.group(1)] = _quoted(m.group(2))
    done()
    return cases
