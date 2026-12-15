"""An essay written for the document in front, and a new event's own link (live, 5 December).

"Write a 250 word essay below it" with a Google Doc open: Quill wrote it and Ledger, handed
only words, asked "Which file?". Asked again, Ledger was handed the essay's .md as the file to
change ("Ledger works on Excel, Word and PowerPoint files, not .md"). And the card's Open link
for the lunch it had just added said "Could not find the requested event": it opened in the
browser's first Google account, not the one the event was made in."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from docx import Document

from pyxi.agents.jobs import Handoff, Job, JobManager
from pyxi.agents.ledger import LedgerError, run_ledger
from pyxi.companion import filework
from pyxi.companion.actions import in_account


def test_a_new_doc_with_a_name_is_made_by_pyxi_not_opened_blank():
    """Live, 5 December: "make a new Google Doc called Meeting Notes" opened docs.new, and
    Google would not let Pyxi rename the Untitled doc it hadn't made."""
    note = filework.blank_for_work("https://docs.new", "make a new Google Doc called Meeting Notes")
    assert note and 'google ["new doc: Meeting Notes"]' in note
    note = filework.blank_for_work("https://sheets.new", "open a blank sheet named 'Budget 2027'")
    assert note and "new sheet: Budget 2027" in note
    # Their own "open a new doc" still opens one.
    assert filework.blank_for_work("https://docs.new", "open a new Google Doc on a new tab") is None


def test_a_new_events_link_opens_in_the_connected_account():
    link = "https://www.google.com/calendar/event?eid=abc123"
    assert in_account(link, "sam@example.com") == f"{link}&authuser=sam%40example.com"
    assert in_account("https://www.google.com/search?q=x", "sam@example.com") == "https://www.google.com/search?q=x"


async def test_the_essay_is_what_goes_in_not_a_file_to_change(tmp_path):
    doc = tmp_path / "Report.docx"
    Document().save(str(doc))
    essay = tmp_path / "job_1-quill.md"
    essay.write_text("Artificial intelligence is everywhere now.", encoding="utf-8")
    seen = []

    async def ask(system, prompt):
        seen.append(prompt)
        return '{"edits": []}', 0.0

    try:
        await run_ledger("put the essay below the heading", files=[str(doc), str(essay)], ask=ask)
    except LedgerError:
        pass  # no edits came back; what matters is what Ledger was shown
    assert seen and "Artificial intelligence is everywhere now." in seen[0]
    assert "# File 1" not in seen[0]  # one document to change, the Word file

    with pytest.raises(LedgerError, match="Which file"):  # an essay alone is no document
        await run_ledger("put it in", files=[str(essay)], ask=ask)


def test_quills_draft_goes_to_ledger_whole(tmp_path):
    draft = tmp_path / "job_1-quill.md"
    draft.write_text("x" * 6000, encoding="utf-8")
    quill = SimpleNamespace(role="writer")
    ledger = SimpleNamespace(role="documents")
    manager = SimpleNamespace(registry=SimpleNamespace(get=lambda name: ledger if name == "ledger" else quill))
    job = Job(agent_id="quill", agent_name="Quill", role="writer", task="essay", outputs=[str(draft)])
    job.then = Handoff(agent="ledger", task="put it below the heading")
    assert JobManager._handed_on(manager, job) == ([str(draft)], {})


async def test_the_doc_in_front_is_named_for_ledger_when_quill_starts(monkeypatch):
    link = "https://docs.google.com/document/d/abc123/edit"
    ledger = SimpleNamespace(role="documents")
    quill = SimpleNamespace(role="writer")
    brain = SimpleNamespace(
        registry=SimpleNamespace(get=lambda name: {"ledger": ledger, "quill": quill}.get(name.lower())),
        _ctx=SimpleNamespace(window=SimpleNamespace(title="Untitled document - Google Docs — Mozilla Firefox")),
    )
    asked = []

    async def found(_brain, ref):
        asked.append(ref)
        return link

    monkeypatch.setattr(filework, "_open_google_file", found)
    then = await filework.google_for_next(brain, Handoff(agent="ledger", task="put it below the heading"))
    assert then.params == {"google": [link]} and asked == ["this doc"]
    # Another teammate second, or no Google file in front: nothing is added.
    assert (await filework.google_for_next(brain, Handoff(agent="quill", task="x"))).params == {}
    brain._ctx.window.title = "Inbox - Mozilla Firefox"
    assert (await filework.google_for_next(brain, Handoff(agent="ledger", task="x"))).params == {}


async def test_a_doc_an_errand_makes_has_a_link_for_its_card(tmp_path) -> None:
    """The card's Open button and the Doc coming up on screen both need the link read out of
    what docs_create said (errands.LINK)."""
    from pyxi.companion.errands import LINK
    from pyxi.connectors.google import GoogleConnector

    g = GoogleConnector(tmp_path / "c", tmp_path / "d")

    async def api(method, url, **kw):
        return {"documentId": "abc123"}

    g._api = api
    said = await g.docs_create({"title": "Notes"})
    assert LINK.findall(said) == [("link", "https://docs.google.com/document/d/abc123/edit")]
