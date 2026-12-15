"""A search for statistics reads Wikipedia's figure tables whole (companion/wikifacts.py)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from pyxi.companion import pages, wikifacts

TABLE = """=== Club statistics ===
{{updated|4 December 2026}}
{| class="wikitable" style="font-size:100%; text-align:center"
! colspan="14" style="background: lightblue;" |Example Player
|-
!rowspan=2|Club !! rowspan="2" | Season !! colspan="2"| League !! colspan="2"| Total
|-
!Apps!!Goals!!Apps!!Goals
|-
|colspan=18 |———————————————————————————————————
|-
|rowspan=3|[[Example FC|Example]]
|-
| [[2004–05 Example FC season|2004–05]] || 7 || 1 || 9 || 1<ref>A source</ref>
|-
| [[2005–06 Example FC season|2005–06]] || 17 || 6 || 25 || 8
|-
!colspan=2|Career total !! 24 !! 7 !! 34 !! 9
|}
"""


def test_a_stats_table_keeps_every_row_with_its_cells() -> None:
    text = wikifacts._plain(TABLE)
    lines = text.splitlines()
    assert "2004–05 | 7 | 1 | 9 | 1" in lines
    assert "2005–06 | 17 | 6 | 25 | 8" in lines
    assert any(line.startswith("Career total | 24 | 7 | 34 | 9") for line in lines)
    assert "wikitable" not in text and "<ref" not in text and "———" not in text


def test_the_search_words_that_ask_for_figures_are_not_searched_for() -> None:
    q = wikifacts._STAT_WORDS.sub(" ", "Messi Ronaldo career stats goals assists appearances club international total")
    assert q.split() == ["Messi", "Ronaldo"]
    assert wikifacts.ASKS_FIGURES.search("write Messi and Ronaldo's stats all over their career")
    assert not wikifacts.ASKS_FIGURES.search("what does a MacBook Air cost")
    assert not wikifacts.ASKS_FIGURES.search("find me a good standing desk")


def test_a_stats_search_comes_back_with_the_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    async def figures(query: str, **_: object) -> str:
        return "## Example (Wikipedia, https://en.wikipedia.org/wiki/Example)\nCareer total | 24 | 7"

    monkeypatch.setattr(wikifacts, "figures", figures)
    brain = SimpleNamespace(_user_text="put their career stats in the sheet")
    out = asyncio.run(pages.search_and_read(brain, "Example career stats", "- a result (x) https://example.com/a"))
    assert "Career total | 24 | 7" in out and "not found" in out
    # A price is still read from the shop's page, not Wikipedia.
    brain = SimpleNamespace(_user_text="how much is it")

    async def fetch(url: str, **_: object) -> str:
        return "read_page: no"

    out = asyncio.run(pages.search_and_read(brain, "Example price", "- a result (x) https://example.com/a", fetch=fetch))
    assert "Wikipedia" not in out
