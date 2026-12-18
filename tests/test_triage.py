"""Sorting what comes in: now, later (quiet hours), or not at all."""

from __future__ import annotations

from datetime import datetime
from datetime import time as dtime

import pytest

from pyxi.companion import triage
from pyxi.companion.triage import Triage


@pytest.mark.parametrize(
    ("words", "kind", "start", "end"),
    [
        ("quiet hours from 10pm to 8am", "hours", dtime(22), dtime(8)),
        ("Set my quiet hours 22:00 to 07:30 please", "hours", dtime(22), dtime(7, 30)),
        ("quiet hours 10 to 8am", "hours", dtime(22), dtime(8)),
        ("don't talk to me between 11pm and 7am", "hours", dtime(23), dtime(7)),
        ("be quiet every night from 9pm to 6am", "hours", dtime(21), dtime(6)),
        ("quiet hours 1pm to 2pm", "hours", dtime(13), dtime(14)),
        ("turn off quiet hours", "hours_off", None, None),
        ("no quiet hours", "hours_off", None, None),
        ("what are my quiet hours?", "hours_ask", None, None),
    ],
)
def test_quiet_hours_are_heard(words, kind, start, end):
    ask = triage.parse(words)
    assert ask is not None and ask.kind == kind
    assert (ask.start, ask.end) == (start, end)


@pytest.mark.parametrize(
    ("words", "kind", "rule"),
    [
        ("tell me right away when the invoice is paid", "urgent", "the invoice is paid"),
        ("Always tell me about mail from Dana", "urgent", "mail from Dana"),
        ("let me know immediately if the build fails", "urgent", "the build fails"),
        ("don't tell me about newsletters", "mute", "newsletters"),
        ("stop telling me about price drops", "mute", "price drops"),
        ("you can tell me about newsletters again", "unmute", "newsletters"),
    ],
)
def test_rules_are_heard(words, kind, rule):
    ask = triage.parse(words)
    assert ask is not None and (ask.kind, ask.words) == (kind, rule)


@pytest.mark.parametrize(
    "words",
    [
        "tell me when it's done",
        "tell me about Paris",
        "be quiet",
        "what's the weather",
        "don't click anything",
        "how quiet is the new fridge",
    ],
)
def test_other_words_are_not_rules(words):
    assert triage.parse(words) is None


def test_lines_are_sorted(tmp_path):
    tri = Triage(tmp_path / "triage.json", start=dtime(22), end=dtime(8))
    tri.urgent.append("the invoice is paid")
    tri.mute.append("newsletters")
    night, day = datetime(2026, 12, 18, 23, 30), datetime(2026, 12, 18, 14, 0)
    assert tri.decide("Ledger: invoice 42 was paid.", night) == "now"
    assert tri.decide("Three new newsletters came in.", day) == "silent"
    assert tri.decide("Scout found the flights.", night) == "later"
    assert tri.decide("Scout found the flights.", day) == "now"
    assert tri.quiet_now(datetime(2026, 12, 18, 7, 59)) and not tri.quiet_now(datetime(2026, 12, 18, 8, 0))


def test_held_lines_are_told_once_when_quiet_hours_end(tmp_path):
    tri = Triage(tmp_path / "triage.json", start=dtime(22), end=dtime(8))
    night, morning = datetime(2026, 12, 18, 23), datetime(2026, 12, 19, 8, 1)
    assert tri.due(night) == ""
    tri.hold("Scout found the flights.")
    tri.hold("Ledger made the chart.")
    assert tri.due(night) == ""
    assert tri.due(morning) == "While it was quiet, 2 things came in. They're on the cards."
    assert tri.due(morning) == "" and not tri.held


def test_it_is_kept_across_restarts(tmp_path):
    tri = Triage.load(tmp_path)
    tri.apply(triage.parse("quiet hours from 10pm to 8am"))
    tri.apply(triage.parse("don't tell me about newsletters"))
    again = Triage.load(tmp_path)
    assert (again.start, again.end, again.mute) == (dtime(22), dtime(8), ["newsletters"])
    assert "10pm to 8am" in again.apply(triage.parse("what are my quiet hours"))
    again.apply(triage.parse("you can tell me about newsletters again"))
    assert Triage.load(tmp_path).mute == []


async def test_a_muted_line_is_not_said_and_a_quiet_hours_line_waits(settings, monkeypatch):
    from test_brain_and_server import make_brain

    brain, _rec = make_brain(settings)
    said: list[str] = []

    async def say_line(line, **_kw):
        said.append(line)

    monkeypatch.setattr(brain, "say_line", say_line)
    brain.triage.mute.append("newsletters")
    await brain._say_when_free("Two newsletters came in.")
    assert said == []
    brain.triage.start, brain.triage.end = dtime(0), dtime(23, 59)
    await brain._say_when_free("Scout found the flights.")
    assert said == [] and brain.triage.held == ["Scout found the flights."]
    brain.triage.start = brain.triage.end = None
    await brain._say_when_free("Ledger made the chart.")
    assert said == ["Ledger made the chart."]


async def test_saying_it_sets_quiet_hours_with_no_model(settings):
    from test_brain_and_server import make_brain

    brain, _rec = make_brain(settings)
    await brain.turn("quiet hours from 10pm to 8am")
    assert brain._calls[0]["tool"] == "triage"
    assert (brain.triage.start, brain.triage.end) == (dtime(22), dtime(8))
    assert not brain._to_model("turn off quiet hours")
