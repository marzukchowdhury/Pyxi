"""A file is found whatever kind the model took it for, and a look that finds nothing is told.

Live, 25 December: "summarize the minutes in my Docs folder" was looked for as a Word file. The
file was minutes.txt, so nothing was found, and three times of four the turn ended on "Looking for
the minutes in your Docs folder." """

from __future__ import annotations

import asyncio

import pytest
from otto.types import ToolCall

from pyxi import files_access
from pyxi.companion import filework
from pyxi.companion.brain import drop_repeats
from test_answer_card import Scripted, make_brain, say


@pytest.fixture
def docs(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(files_access, "search_index", lambda *a, **k: None)
    folder = tmp_path / "Docs"
    (folder / "Work").mkdir(parents=True)
    for name in ("minutes.txt", "budget.xlsx", "Work/plan.md"):
        (folder / name).write_text("Budget approved. Launch moved to 14 January.", encoding="utf-8")
    files_access.save(settings.data_dir, files_access.FileAccess(True, [str(folder)], True))
    return folder


def find(docs, query: str, kind: str = "", said: str = "") -> list[str]:
    hits = files_access.search(query, files_access.FileAccess(True, [str(docs)], True), kind, said=said)
    return [h.path.replace("\\", "/").rsplit("/", 1)[-1] for h in hits]


@pytest.mark.parametrize(("query", "kind", "name"), [
    ("minutes", "word", "minutes.txt"), ("minutes", "pdf", "minutes.txt"), ("budget", "word", "budget.xlsx"),
    ("plan", "powerpoint", "plan.md"), ("minutes", "", "minutes.txt"), ("minutes", "text", "minutes.txt"),
])  # fmt: skip
def test_a_wrong_guess_at_the_kind_hides_no_file(docs, query, kind, name):
    assert find(docs, query, kind) == [name]


def test_the_right_kind_still_comes_alone(docs):
    (docs / "minutes.docx").write_bytes(b"x")
    assert find(docs, "minutes", "word") == ["minutes.docx"]


def test_another_kind_needs_every_word_in_its_name(docs):
    """A half fit of another kind is no find: it would be summed up as if it were theirs."""
    assert find(docs, "minutes march", "word") == []
    assert find(docs, "minutes", "word", said="the minutes in my Work folder") == ["minutes.txt"]


async def test_the_model_hears_that_it_is_another_kind(settings, docs):
    brain, _ = make_brain(settings)
    told = await filework.handle(brain, "search_files", {"query": "minutes", "kind": "word"})
    assert "minutes.txt" in told and "None of them is of the kind" in told
    assert "of the kind" not in await filework.handle(brain, "search_files", {"query": "minutes", "kind": "text"})


async def test_what_is_in_the_folder_they_named_is_told_when_nothing_fits(settings, docs):
    brain, _ = make_brain(settings)
    brain._user_text = "summarize the notes in my Docs folder"
    told = await filework.handle(brain, "search_files", {"query": "meeting notes"})
    assert told.startswith("search_files: nothing matching") and "- minutes.txt" in told and "plan.md" not in told
    brain._user_text = "open the notes in my Work folder"
    told = await filework.handle(brain, "search_files", {"query": "meeting notes"})
    assert "- plan.md" in told and "minutes.txt" not in told
    brain._user_text = "find my meeting notes"
    told = await filework.handle(brain, "search_files", {"query": "meeting notes"})
    assert "minutes.txt" not in told, "no folder named: theirs isn't read out"


def look(query: str, i: str = "f") -> ToolCall:
    return ToolCall(id=i, name="search_files", arguments={"query": query})


async def test_a_look_that_finds_nothing_is_told(settings, docs):
    model = Scripted([look("lease"), say("Looking for the lease in your Docs folder.")], [look("rental contract", "g")], [], [say("There's no lease in Docs. What is the file called?", "t")])
    brain, rec = make_brain(settings, model)
    await brain.turn("summarize the lease in my Docs folder")
    await asyncio.sleep(0.2)
    said = " ".join(e["text"] for e in rec.of("say"))
    assert "There's no lease in Docs" in said and "haven't told them" in model.prompts[-1]


async def test_once_it_is_told_the_turn_is_over(settings, docs):
    model = Scripted([look("lease"), say("Looking for the lease.")], [say("There's no lease in Docs.", "t")], [say("Again.", "u")])
    brain, _ = make_brain(settings, model)
    await brain.turn("summarize the lease in my Docs folder")
    await asyncio.sleep(0.2)
    assert len(model.prompts) == 2 and "haven't told them" not in " ".join(model.prompts)


@pytest.mark.parametrize("line", ["There's no lease in Docs.", "The lease isn't in your Docs folder.", "I found nothing for the lease in your Docs folder."])
def test_a_no_is_no_repeat_of_the_line_that_went_looking(line):
    earlier = ["Looking for the lease in your Docs folder."]
    assert drop_repeats(line, earlier) == line
    assert drop_repeats(line, [*earlier, line]) == "", "said once is enough"
    assert drop_repeats("I'm looking for the lease in your Docs folder.", earlier) == ""
