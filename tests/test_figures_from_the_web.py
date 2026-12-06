"""A sheet of figures from the web gets its figures (companion/pages.py, companion/filework.py).

Live, 6 December: "detailed data on the top 10 AI models". One search, no page read, and a
task naming four leaderboards with no score or price in it: ten rows of "not stated".
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from pyxi.companion import filework, pages

FOUND = (
    "web_search results:\n"
    "- Leaderboard (example.com) https://example.com/board\n"
    "- Other page (example.org) https://example.org/x\n"
)
ROW = "<tr><th><div><a>Model {n}</a><div>Lab</div></div></th><td>9{n}.0</td><td>$1.00 / $2.00</td></tr>"
BOARD = "<html><main><p>The current models ranked by their overall score this month.</p><table>" + "".join(ROW.format(n=n) for n in range(6)) + "</table></main></html>"


async def fake_fetch(url: str) -> tuple[str, str, bool]:
    if "example.com" in url:
        return url, BOARD, True
    return url, "<html><main><p>Nothing in a table here, only some words about models.</p></main></html>", True


async def test_a_ranking_search_comes_back_with_the_table():
    brain = SimpleNamespace(_user_text="detailed data on the top 10 AI models")
    out = await pages.search_and_read(brain, "top 10 AI models leaderboard", FOUND, fetch=fake_fetch)
    assert "read for you now (https://example.com/board)" in out
    assert "Model 3 Lab | 93.0 | $1.00 / $2.00" in out
    assert brain._pages[-1].url == "https://example.com/board"  # the source the figures came from


async def test_any_kind_of_table_ask_reads_the_table(monkeypatch):
    # Not just AI models: any list of things with figures. (Sports stats try Wikipedia's
    # tables first; with none, the results' own tables.)
    from pyxi.companion import wikifacts

    async def no_wiki(query: str) -> str:
        return ""

    monkeypatch.setattr(wikifacts, "figures", no_wiki)
    for ask in (
        "biggest companies by revenue this year",
        "the premier league standings",
        "compare the iPhone and Pixel specs",
        "most populated countries in Africa",
        "top 20 best-selling cars in Canada",
        "stats for the Raptors players",
        "list of the tallest buildings",
    ):
        brain = SimpleNamespace(_user_text=ask)
        out = await pages.search_and_read(brain, ask, FOUND, fetch=fake_fetch)
        assert "Model 3 Lab | 93.0" in out, ask


def test_any_sheet_from_websites_without_figures_goes_back():
    for task in (
        "Make a table of the 10 biggest companies by revenue from these sources: companiesmarketcap.com, fortune.com. Leave unknowns blank.",
        "Fill in the league standings per espn.com with points and goal difference.",
        "Add the specs of three phones according to gsmarena.com.",
    ):
        brain: Any = SimpleNamespace(_calls=[])
        assert filework._no_figures_from_the_web(brain, task), task


async def test_a_plain_search_is_left_alone():
    brain = SimpleNamespace(_user_text="who wrote this song")
    assert await pages.search_and_read(brain, "who wrote this song", FOUND, fetch=fake_fetch) == FOUND


def test_a_task_naming_sites_without_figures_goes_back_once():
    brain: Any = SimpleNamespace(_calls=[])
    task = "Build the top 10 AI models from these sources: benchlm.ai and znix.ai, as of 6 Dec 2026. Leave missing figures blank."
    note = filework._no_figures_from_the_web(brain, task)
    assert note and "read_page" in note and "benchlm.ai" in note
    assert filework._no_figures_from_the_web(brain, task) is None  # once a turn


def test_a_task_with_its_figures_goes_ahead():
    brain: Any = SimpleNamespace(_calls=[])
    rows = "; ".join(f"Model {n}, 9{n}.1, 1.25, 7.50" for n in range(4))
    task = f"From the leaderboard on benchlm.ai: {rows}."
    assert filework._no_figures_from_the_web(brain, task) is None
    assert filework._no_figures_from_the_web(brain, "Make the header bold on this sheet") is None
