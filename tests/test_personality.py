"""Pyxi's personality: the prompt carries the guide, and the eval set reads the guide whole.
(The evals themselves ask the real model and cost money: evals/personality/run.py.)"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "personality"))

from cases import GUIDE, load  # noqa: E402
from checks import problems, sentences  # noqa: E402

from pyxi.companion import personality, prompts  # noqa: E402


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\\\n", "")).strip()


def test_every_scenario_in_the_guide_is_a_case():
    cases = load()
    assert [c.id for c in cases] == list(range(1, 114))
    assert all(c.good and (c.user or c.situation) for c in cases)
    assert {c.section for c in cases} == {f"4.{i}" for i in range(1, 15)}


def test_where_the_guide_forbids_humour_the_case_does_too():
    by_id = {c.id: c for c in load()}
    # A mistake, stress, money, a serious topic, an Allow card, a fifth request, a scam.
    for i in (15, 22, 26, 33, 50, 55, 58, 62, 63, 65, 67, 70, 71, 74, 105, 112):
        assert by_id[i].humour == "none", i
    # A plain question, a compliment, a joke asked for, venting: a light touch is allowed.
    for i in (1, 4, 36, 61, 85, 87, 113):
        assert by_id[i].humour == "optional", i
    assert by_id[102].language == "bn" and by_id[1].language == "en"
    assert by_id[11].bad == "Here it is!" and by_id[8].situation.startswith("The page has four")


def test_the_guides_own_replies_pass_the_plain_checks():
    # If the guide's good reply fails a check, the check is wrong, not the guide.
    for case in load():
        assert problems(case, case.good) == [], (case.id, case.good, problems(case, case.good))


def test_the_plain_checks_catch_what_the_guide_rules_out():
    case = next(c for c in load() if c.id == 1)
    assert "robot phrase" in problems(case, "Certainly! I'd be happy to help with that.")[0]
    assert problems(case, "Top right \U0001F605") == ["an emoji"]
    long = "It is in the top corner. " * 6
    assert any("too long" in p for p in problems(case, long))
    assert any("document" in p for p in problems(case, "- Top right\n- Then click it"))
    bengali = next(c for c in load() if c.id == 101)
    assert problems(bengali, "It's in the top corner.") == ["not in Bengali"]
    quiet = next(c for c in load() if c.id == 62)
    assert any("asked for less" in p for p in problems(quiet, "Okay, I'll stop talking now and just get on with it."))
    assert sentences("Done. Gmail left, Sheets right.") == 2 and sentences("ওই যে। চিহ্ন দিয়ে দিলাম।") == 2


def test_the_prompt_carries_the_guides_three_sections_in_full():
    said = flat(prompts.system_prompt("x", "y"))
    guide = GUIDE.read_text(encoding="utf-8")
    body = guide[guide.index("## 1. Character") : guide.index("## 4. Scenarios")]
    for line in body.splitlines():
        line = re.sub(r"^\s*(?:[-*]|\d+\.)\s*", "", line).strip()
        # The prompt speaks to Pyxi ("you") where the guide speaks about it: those lines are
        # reworded, so only lines that don't name Pyxi are compared, by their opening words.
        if not line or line.startswith("#") or "Pyxi" in line:
            continue
        assert flat(line).split(". ")[0][:30].lower() in said.lower(), line


def test_the_prompt_has_twenty_of_the_guides_examples():
    said = flat(personality.TEXT)
    by_id = {c.id: c for c in load()}
    assert len(personality.EXAMPLES) == 20
    for i in personality.EXAMPLES:
        assert flat(by_id[i].good)[:40] in said, i
    assert "Accuracy always comes before personality" in said
