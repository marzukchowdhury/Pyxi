"""A Doc they made in their browser can't be renamed with the Google access Pyxi has. Live,
2 December: "rename the document" ended "Ledger couldn't finish that", and the line saying
what to click instead was thrown away. Now that line is what they see."""

from __future__ import annotations

from pyxi.agents.ledger import _didnt_work
from pyxi.companion.answers import spoken_line
from pyxi.connectors.google import GOOGLE_NOT_OURS


async def test_a_refused_rename_says_why_and_what_to_click(monkeypatch):
    from pyxi.connectors import google

    g = google.GoogleConnector.__new__(google.GoogleConnector)

    async def refused(*a, **kw):
        raise RuntimeError("Google said 403: The user does not have sufficient permissions for this file.")

    monkeypatch.setattr(g, "_api", refused)
    try:
        await g.drive_rename("doc-id", "Review files")
    except RuntimeError as exc:
        line = _didnt_work("rename", exc)
    assert GOOGLE_NOT_OURS in line and "clicking its title" in line and "worded another way" not in line
    # And it reaches the chat: the job's summary starts "I couldn't make that change.", which
    # used to leave nothing but "Ledger couldn't finish that."
    said = spoken_line("Ledger", ok=False, title="Ledger couldn't finish", summary=f"I couldn't make that change. {line}", on_card=False)
    assert said.startswith("Ledger couldn't finish that. The rename didn't work.")
    assert GOOGLE_NOT_OURS in said and "clicking its title" in said


def test_a_failure_with_nothing_more_to_say_stays_one_line():
    said = spoken_line("Ledger", ok=False, title="Ledger couldn't finish", summary="I couldn't make that change.", on_card=True)
    assert said == "Ledger couldn't finish that. The card says why."
