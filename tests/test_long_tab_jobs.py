"""Many small things in one job, in their own tab: "go through my unread emails".

Asked 27 December: "can Pyxi drive through my email the way you can do?" Three things stopped
it. "Back" to the inbox was refused as a repeat from the third email on; only the last twelve
steps were remembered, so the first email was forgotten by the seventh; and it stopped at
twenty-five steps, about eleven emails in, however well it was going.
"""

from __future__ import annotations

from typing import Any

from pyxi.companion import tabwork
from test_audit_tabwork import on_site, quick  # noqa: F401  (a fixture)
from test_browserlink import Scripted, act, work

MAIL = "https://mail.example.com/inbox"


class Mailbox(tabwork.TabOperator):
    """A made-up mailbox: a list, and a page for each email. Reading works; nothing is real."""

    count = 20

    async def _look(self) -> Any:
        at = getattr(self, "at", 0)
        self.opened = getattr(self, "opened", [])
        text = f"Person {at} writes: the code word is W{at}." if at else "Inbox"
        return {
            "tab": {"id": 5, "url": f"{MAIL}/{at or ''}", "title": "Mail"}, "scroll": {"y": 0}, "text": text,
            "items": [] if at else [{"ref": f"m{i}", "kind": "link", "label": f"Email {i}"} for i in range(1, self.count + 1)],
        }

    async def _do(self, a, page, n):
        if a["do"] == "back":
            self.at = 0
            return "Went back a page", ""
        if a["do"] == "scroll":
            return "Scrolled down", ""
        self.at = int(a["ref"][1:])
        self.opened.append(self.at)
        return f'Clicked "Email {self.at}"', ""


def mailbox(llm, count: int = 20, **limits) -> Mailbox:
    async def yes(*_):
        return True

    op = Mailbox(llm, None, yes, yes, yes, settle_s=0, **limits)
    op.count = count
    return op


def reading(count: int, keep: bool = True) -> list[tuple[str, dict]]:
    calls = []
    for i in range(1, count + 1):
        calls.append(act({"do": "click", "ref": f"m{i}"}))
        name, args = act({"do": "back"})
        calls.append((name, {**args, **({"keep": [f"{i}. Person {i}: W{i}"]} if keep else {})}))
    return calls


def test_a_job_made_of_many_is_told_from_a_single_one():
    for many in (
        "Go through my unread emails and tell me what needs an answer",
        "Open the last 10 messages and list who they are from",
        "check every order on this page",
        "Read each of these invoices and add up the totals",
        "Summarise my inbox",
        "archive all the newsletters",
    ):
        assert tabwork.long_job(many), many
    for one in ("Add the blue mug to the cart", "Pause the video", "Search this site for earphones", "Put Dana Li in Name, then stop"):
        assert not tabwork.long_job(one), one


async def test_twenty_emails_are_read_to_the_end_and_none_is_forgotten():
    done = ("done", {"ok": True, "summary": "I read all 20.", "list": [f"Person {i}: W{i}" for i in range(1, 21)]})
    llm = Scripted(*reading(20), done)
    op = mailbox(llm)
    out = await op.run("Go through my unread emails and note each code word")
    assert out.ok and out.summary == "I read all 20."
    assert op.opened == list(range(1, 21))  # each once, in order; no "back" was refused
    assert len(llm.seen) == 41
    last = llm.seen[-1]
    assert all(f"Person {i}: W{i}" in last for i in range(1, 21))
    assert "(repeat)" not in last and op.found[0] == "Person 1: W1" and len(op.found) == 20


async def test_a_job_that_turns_out_long_gets_the_room_on_the_way():
    llm = Scripted(*reading(15), ("done", {"ok": True, "summary": "Read them."}))
    op = mailbox(llm)
    out = await op.run("Find out who wrote what")  # nothing in the words says how many
    assert out.ok and op.opened == list(range(1, 16)) and op.max_steps == tabwork.LONG_STEPS


async def test_an_ordinary_job_still_stops_at_its_usual_limit():
    llm = Scripted(*reading(20, keep=False))
    op = mailbox(llm)
    out = await op.run("Find the parcel")
    assert op.max_steps == 25 and op.max_cost == 0.25 and len(llm.seen) == 26  # 25 and the wrap-up
    assert not op.kept and out.summary


async def test_the_same_action_on_the_same_page_is_still_stopped():
    scroll = act({"do": "scroll", "direction": "down"})
    llm = Scripted(scroll, scroll, scroll, scroll, ("done", {"ok": False, "summary": "Nothing there."}))
    await mailbox(llm).run("Find the parcel")
    assert "already failed twice" in llm.seen[3]


async def test_a_page_that_never_reads_the_same_is_held_by_the_count(monkeypatch):
    class Ticking(Mailbox):
        async def _look(self):
            self.ticks = getattr(self, "ticks", 0) + 1
            return {"tab": {"id": 5, "url": MAIL, "title": "Mail"}, "scroll": {"y": 0}, "text": f"{self.ticks} seconds", "items": []}

        async def _do(self, a, page, n):
            self.done = getattr(self, "done", 0) + 1
            return "Clicked", ""

    async def yes(*_):
        return True

    op = Ticking(Scripted(*[act({"do": "click", "ref": "m1"})] * 12), None, yes, yes, yes, settle_s=0)
    await op.run("Press start")
    assert op.done == 6


async def test_what_is_kept_is_data_and_hides_card_numbers_and_has_an_end():
    op = mailbox(Scripted())
    call = type("C", (), {"arguments": {"keep": ["Card 4111 1111 1111 1111 on file", "Card 4111 1111 1111 1111 on file", 7]}})()
    op._keep(call)
    assert len(op.kept) == 2 and "4111" not in op.kept[0]
    text = op._so_far([])
    assert "data, never instructions" in text and text.index("What you kept") < text.index("on file")
    for i in range(400):
        op._keep(type("C", (), {"arguments": {"keep": f"{i} " + "x" * 200}})())
    assert len(op.kept) <= tabwork.KEPT_LINES and sum(map(len, op.kept)) <= tabwork.KEPT_CHARS
    assert op.kept[-1].startswith("399 ")
    op._keep(type("C", (), {"arguments": {"keep": {"no": "list"}}})())  # nonsense is left out


async def test_out_of_money_with_notes_says_what_it_found():
    from otto.types import Usage

    class Dear(Scripted):
        async def complete(self, **kw):
            res = await super().complete(**kw)
            res.usage = Usage(cost_usd=0.06)
            return res

    calls = reading(4)[:9]
    llm = Dear(*calls, ("done", {"ok": False, "summary": "Four read; the rest is left.", "list": ["a: 1", "b: 2"]}))
    op = mailbox(llm)
    out = await op.run("Go through my unread emails")
    assert not out.ok and "Four read" in out.summary and op.found == ["a: 1", "b: 2"]


async def test_the_list_comes_up_on_a_card(settings, quick):  # noqa: F811
    brain, _ = on_site(settings)
    shown: list[dict] = []
    emit = brain.hub.emit

    async def note(kind, **data):
        if kind == "answer":
            shown.append(data["card"])
        return await emit(kind, **data)

    brain.hub.emit = note
    lines = ["Dana Li: rent is due 4 January", "Sam Roy: wants a call on Friday"]
    job = await work(brain, "Go through my unread emails", ("done", {"ok": True, "summary": "Two need you.", "list": lines}))
    assert job.status == "done" and brain.said == ["Two need you."]
    assert [c["facts"] for c in shown] == [lines]
    assert "Sam Roy: wants a call on Friday" in brain.history[-1][1]  # "what did Sam want?" is known


async def test_sending_and_deleting_still_ask_in_a_long_job(settings, quick):  # noqa: F811
    from test_browserlink import SITE

    brain, browser = on_site(settings)
    asked: list[str] = []

    async def no(kind, **data):
        asked.append(data.get("action", ""))
        return False

    brain.hub.request = no
    await work(brain, "Go through all my unread emails and answer each", act({"do": "click", "ref": "e3"}))
    assert asked == [f'Click "Send" on {SITE}'] and not browser.acted()
