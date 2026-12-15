"""Less everyday tools come along only when the request is about them (companion/toolgroups.py).

Every round used to carry all ~94,000 characters of tool descriptions; the everyday set is
now smaller and the same each time, so it stays cached, and more_tools brings a group that
wasn't guessed into the next round.
"""

from __future__ import annotations

import json

from pyxi.companion import toolgroups
from pyxi.companion.tools import COMPANION_TOOLS
from test_brain_and_server import make_brain


def _names(tools) -> set[str]:
    return {t.name for t in tools}


def _size(tools) -> int:
    return sum(len(json.dumps({"n": t.name, "d": t.description, "p": t.parameters})) for t in tools)


def test_an_everyday_request_leaves_the_groups_out_and_offers_more_tools():
    kept = toolgroups.keep(list(COMPANION_TOOLS), toolgroups.wanted("what's this button do?"))
    names = _names(kept)
    assert "more_tools" in names and "say" in names and "delegate" in names and "tell_job" in names
    assert not names & toolgroups.GATED
    assert _size(kept) < _size(COMPANION_TOOLS) - 15_000


def test_the_words_bring_their_group():
    cases = {
        "split the dinner bill four ways": "split_bill",
        "find me cheap flights to Lisbon in March": "find_fares",
        "turn on captions for this lecture": "captions",
        "run npm install in my project": "run_command",
        "quiz me on chapter 3": "quiz",
        "every morning at 8 read me the news": "schedule_routine",
        "watch me do this once, then do it yourself": "watch_me",
        "put these two windows side by side": "arrange_windows",
    }
    for words, tool in cases.items():
        kept = toolgroups.keep(list(COMPANION_TOOLS), toolgroups.wanted(words))
        assert tool in _names(kept), words


def test_the_window_in_front_and_the_last_request_count_too():
    assert "code" in toolgroups.wanted("why is this red?", window="main.py - Visual Studio Code Code.exe")
    assert "money" in toolgroups.wanted("and the other half?", earlier="split the taxi fare with Sam")


def test_nothing_left_out_means_no_more_tools():
    every = set(toolgroups.GROUPS)
    kept = toolgroups.keep(list(COMPANION_TOOLS), every)
    assert "more_tools" not in _names(kept) and _names(kept) >= toolgroups.GATED


async def test_more_tools_brings_the_group_into_the_next_round(settings):
    brain, _ = make_brain(settings)
    brain._user_text = "can you help me with something"
    assert "split_bill" not in _names(brain._companion_tools())
    note = await brain._act("more_tools", {"group": "money"})
    assert note.startswith("more_tools: the money tools are here")
    assert "split_bill" in _names(brain._companion_tools())
    assert (await brain._act("more_tools", {"group": "nonsense"})).startswith("more_tools: there is no group")
