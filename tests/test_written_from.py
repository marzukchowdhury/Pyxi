"""A report written from a spreadsheet: made at all, and held to the spreadsheet's figures."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from pyxi.agents import written_from as wf

BOOK = ["C:/x/Bakery sales autumn.xlsx"]


@pytest.fixture
def book(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Region", "Product", "Units", "Price"])
    rows = [("North", "Rye loaf", 40, 8), ("South", "Rye loaf", 20, 8), ("North", "Birthday cake", 10, 40), ("South", "Birthday cake", 8, 40),
            ("North", "Cinnamon bun", 30, 4), ("South", "Cinnamon bun", 10, 4), ("West", "Rye loaf", 5, 8), ("West", "Cinnamon bun", 5, 4)]  # fmt: skip
    for r in rows:
        ws.append(r)
    path = tmp_path / "Bakery sales.xlsx"
    wb.save(path)
    return path  # rye 520, cake 720, buns 180: 1,420 in all


@pytest.mark.parametrize(
    ("said", "kind"),
    [
        ("Write a one page report for my manager from my Bakery sales autumn spreadsheet.", "report"),
        ("draft a letter to my landlord based on rent.csv", "letter"),
        ("Turn my expenses sheet into a one page summary", "report"),
        ("make me a memo about these figures", "memo"),
        ("I need a report for my boss from this spreadsheet", "report"),
        ("Write the report for my manager from this sheet", "report"),
        ("Add a total row", ""),
        ("make a report tab in my spreadsheet", ""),
        ("make a pivot of sales", ""),
        ("make the report bold for my boss", ""),
        ("make my spreadsheet look professional", ""),
        ("write the totals in my sheet", ""),
        ("make a summary tab in this workbook", ""),
        ("sort the report by date", ""),
    ],
)
def test_what_is_written_from_the_file_and_what_changes_it(said, kind):
    assert wf.a_piece_from(BOOK, said, "Change the sheet") == kind


def test_a_document_of_theirs_alone_is_still_theirs():
    assert wf.a_piece_from(["C:/x/Notes.docx"], "write a report from my notes", "x") == ""


def test_the_figures_are_the_files(book):
    src, shown = wf.read([book])
    assert "Birthday cake 50.7%" in shown and "Build the slides" not in shown
    good = "Sales came to $1,420. Birthday cake made $720, 50.7% of it, and $200 more than rye loaf. About 13% came from buns."
    assert wf.not_borne_out(good, src) == []
    assert wf.not_borne_out("Sales grew 18% to $1,900 in 3 regions.", src) == ["18%", "$1,900"]
    assert wf.not_borne_out("Aim for $1,900.", src, "a target of 1900") == []


def test_money_and_file_names_are_whole():
    from pyxi.agents.sage import as_name

    assert wf.cents("$13,321.9, then $1.5 million, $2.50, $4.5k and 39.0%.") == "$13,321.90, then $1.5 million, $2.50, $4.5k and 39.0%."
    assert as_name("The water cycle, for ages ten and eleven (Monday's lesson plan, Room 12)") == "The water cycle, for ages ten and eleven"
    assert as_name("Cells: a revision?") == "Cells a revision" and as_name("x" * 90) == "x" * 60


def test_only_the_lines_with_a_wrong_figure_go():
    text = "# Sales up 18%\n\nCake led. Sales grew 18%.\n\n- Buns fell 18%\n- Rye held\n\n| A | 18% |\n| B | 7 |\n"
    assert wf.without_figures(text, ["18%"]) == "# Sales up\n\nCake led.\n\n- Rye held\n\n| B | 7 |\n"


async def test_the_whole_job(settings, book, monkeypatch):
    from conftest import FakeScreen
    from pyxi.companion import filework
    from pyxi.companion.brain import Brain
    from pyxi.demo import DemoLLM
    from pyxi.hub import Hub

    asked = []

    class Writer(DemoLLM):
        async def complete(self, *, system="", messages=(), **how):
            asked.append(messages[0].text if hasattr(messages[0], "text") else str(messages[0]))
            wrong = "\n\nSales grew 18% on last year." if len(asked) == 1 else ""
            words = f"# Bakery sales\n\nSales came to $1,420, and birthday cake led with $720.{wrong}\n\n## Next\n\n- Build on birthday cake\n"
            return SimpleNamespace(text=words, usage=SimpleNamespace(cost_usd=0.001))

    brain = Brain(settings, Hub(), llm=DemoLLM(), screen=FakeScreen())
    brain._user_text = "Write a one page report for my manager from my bakery sales spreadsheet."
    monkeypatch.setattr(brain.jobs, "llm_factory", lambda agent: Writer())
    note = await filework.handle(brain, "edit_document", {"files": [str(book)], "task": "Write a one page report from the sheet."})
    assert note and "Quill" in note and "Bakery sales report.docx" in note, note
    job = brain.jobs.active()[0] if brain.jobs.active() else brain.jobs.recent()[0]
    for _ in range(200):
        if job.status not in ("queued", "running"):
            break
        import asyncio

        await asyncio.sleep(0.05)
    assert job.status == "done", job.summary
    assert len(asked) == 2 and "18%" in asked[1]
    assert "18%" not in job.summary and "$720" in job.summary
    assert "Amount by product" in asked[0]


async def test_the_file_named_only_in_the_task_goes_with_it(settings, book, monkeypatch):
    """Live: the writer was told "based on C:\\\\...\\\\sales.xlsx", got no file, and left ten blanks."""
    from conftest import FakeScreen
    from pyxi.companion import filework
    from pyxi.companion.brain import Brain
    from pyxi.demo import DemoLLM
    from pyxi.hub import Hub

    brain = Brain(settings, Hub(), llm=DemoLLM(), screen=FakeScreen())
    brain._user_text = "Write a one page report for my manager from my bakery sales spreadsheet."
    started = []

    async def start(agent, task, **how):
        started.append((agent, how))
        return SimpleNamespace(id="job_1", agent_name=agent.title())

    monkeypatch.setattr(brain.jobs, "start", start)
    ask = {"files": ["new docx: Autumn report"], "task": f"Write a one page report based on the spreadsheet {book}. Prices are in $."}
    assert "from Bakery sales.xlsx" in await filework.handle(brain, "edit_document", ask)
    assert started[0][0] == "quill" and started[0][1]["files"] == [str(book)] and started[0][1]["params"] == {"new_piece": True}


async def test_written_and_then_checked_by_the_writer_is_one_job(settings, monkeypatch):
    from conftest import FakeScreen
    from pyxi.agents.jobs import Handoff
    from pyxi.companion.brain import Brain
    from pyxi.demo import DemoLLM
    from pyxi.hub import Hub

    brain = Brain(settings, Hub(), llm=DemoLLM(), screen=FakeScreen())

    async def run(*_):
        return None

    monkeypatch.setattr(brain.jobs, "_run", run)
    one = await brain.jobs.start("quill", "Write a report.", then=Handoff(agent="Quill", task="Check it reads clearly."))
    assert one.then is None and "Check it reads clearly." in one.task
    two = await brain.jobs.start("quill", "Write a report.", then=Handoff(agent="Quill", task="Translate it into French."))
    three = await brain.jobs.start("quill", "Write a report.", then=Handoff(agent="Pixel", task="Make it a PDF."))
    assert two.then is not None and three.then is not None


def test_a_report_that_says_it_read_nothing_is_not_a_report():
    from pyxi.agents.jobs import refusal

    said = "# Autumn report\n\n*For the manager.*\n\nI can't open the spreadsheet from here, so I don't have its figures. Total: [amount]\n" + "- [x]\n" * 400
    assert refusal(said).startswith("I can't open the spreadsheet from here")
    letter = "Dear Sam,\n\nI can't open the file you sent. Could you send it again?\n"
    assert refusal(letter, "Tell Sam I can't open his file") == ""
    assert refusal("Dear Sam,\n\nI can't open the file you sent, so I can't approve it yet.") == ""
    assert refusal("# Report\n\nSales came to $1,420.") == ""


async def test_a_labelled_drawing_or_the_same_photo_again_is_not_put_on_a_slide(monkeypatch):
    import io

    from PIL import Image

    from pyxi.agents import deck_photos, pictures

    def jpeg(shade):
        out = io.BytesIO()
        Image.linear_gradient("L").rotate(shade).convert("RGB").save(out, "JPEG")
        return out.getvalue()

    raw = {"drawing": jpeg(0), "river": jpeg(90), "river again": jpeg(90), "sea": jpeg(180)}
    look = deck_photos.look
    monkeypatch.setattr(deck_photos, "look", lambda b: (19 if b == raw["drawing"] else 1, look(b)[1]))

    async def find(what, **_):
        names = ["drawing", "river"] if what == "cover" else ["drawing", "river again", "sea"]
        return [SimpleNamespace(url=f"{what}/{n}", title=n, about="", mime="image/jpeg", credit=n) for n in names]

    async def fetch(pic):
        return raw[pic.title]

    async def ask(*_):
        return None

    monkeypatch.setattr(pictures, "find", find)
    monkeypatch.setattr(pictures, "fetch", fetch)
    a, b = {}, {}
    await deck_photos.fill([deck_photos.Spot("cover", "", a), deck_photos.Spot("end", "", b)], ask)
    got = {p["_credit"] for p in (a, b) if p}  # whichever came first has the river, the other never has it too
    assert "drawing" not in got and len({"river", "river again"} & got) == 1
