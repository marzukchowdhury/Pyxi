"""The team, 29 December: what Stop does to every kind of job, what is told about it, and what
Ditto sees. Before this, Stop on the pill of most of what Pyxi ran itself did nothing at all,
and Ditto went on writing down every step after "Stop everything" had said it stopped."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from pyxi import alarms
from pyxi.agents import ditto
from pyxi.agents.jobs import Handoff
from pyxi.agents.registry import DEFAULT_ROSTER, AgentRegistry
from pyxi.companion import pricecheck, specialists
from test_answer_card import make_brain, settle

SRC = Path(__file__).parents[1] / "src" / "pyxi"


def cards(rec) -> list[str]:
    return [e["title"] for e in rec.of("job_ready")]


def last(rec, job) -> dict:
    return [e["job"] for e in rec.of("job") if e["job"]["id"] == job.id][-1]


async def working(brain, monkeypatch, runner="_run_writer"):
    async def slow(job, agent):
        await asyncio.sleep(30)

    monkeypatch.setattr(brain.jobs, runner, slow)


# ------------------------------------------------------------------ every pill has a Stop
def test_every_tracked_job_can_be_stopped_or_is_over_at_once():
    """A new ``jobs.track(...)`` shows a pill with a Stop on it: say what that stops."""
    missing = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"jobs\.track\(", text):
            after = text[m.end() : m.end() + 2600]
            if not re.search(r"stops_with\(|jobs\._tasks\[|jobs\.settle\(|job\.ended_at = ", after):
                missing.append(f"{path.name}:{text[: m.start()].count(chr(10)) + 1}")
    assert missing == []


async def test_stop_on_a_tracked_job_ends_the_work(settings):
    brain, rec = make_brain(settings)
    ended = []

    async def work():
        job = await brain.jobs.track("Pyxi", "Drawing a house")
        brain.jobs.stops_with(job)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            ended.append(job)
            await asyncio.shield(brain.jobs.settle(job, ok=False, summary="Something else", cost=0.03))
            raise

    task = asyncio.ensure_future(work())
    await asyncio.sleep(0.02)
    [job] = brain.jobs.jobs.values()
    assert brain.jobs.control(job.id, "stop") is True
    assert job.status == "stopped"  # at once, not when the work gets round to it
    await asyncio.gather(task, return_exceptions=True)
    assert ended == [job]
    assert (job.status, job.summary, job.cost_usd) == ("stopped", "Stopped, as you asked.", 0.03)
    assert last(rec, job)["status"] == "stopped"
    assert brain.jobs.control(job.id, "stop") is False  # it is over
    lines = (settings.data_dir / "jobs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1


async def test_stop_takes_the_mouse_and_keyboard_away(settings, monkeypatch):
    from pyxi.companion import brain as brain_module

    brain, _ = make_brain(settings)
    seen = {}

    class Hands:
        usage, cancelled = None, False

        def __init__(self, *a, **k):
            pass

        async def run(self, task, window, come_back):
            for _ in range(200):
                await asyncio.sleep(0.01)
                if self.cancelled:
                    seen["stopped"] = True
                    return brain_module.Outcome(False, "Stopped, as you asked.", stopped=True)
            return brain_module.Outcome(True, "Done.")

    monkeypatch.setattr(brain_module, "Operator", Hands)
    monkeypatch.setattr(brain, "_hands_always", lambda: True)
    run = asyncio.ensure_future(brain._drive("tidy the desktop", None))
    await asyncio.sleep(0.05)
    [job] = brain.jobs.jobs.values()
    assert brain.jobs.control(job.id, "stop")
    await run
    assert seen == {"stopped": True} and job.status == "stopped"


async def test_a_timer_stopped_from_its_pill_is_gone(settings):
    brain, rec = make_brain(settings)
    await brain._set_timer(alarms.Timer(600, "pasta"), say=False)
    [job] = brain._timers()
    assert brain.jobs.control(job.id, "stop")
    await asyncio.sleep(0)
    assert job.status == "stopped" and brain._timers() == [] and not rec.of("alarm")
    assert await brain._stop_timers("pasta") == ""


async def test_stopping_a_job_takes_its_card_down(settings):
    brain, _ = make_brain(settings)
    answers = []

    async def errand():
        job = await brain.jobs.track("Pyxi", "Send the note")
        brain.jobs.stops_with(job, lambda: None)
        answers.append(await brain.hub.request("confirm", job_id=job.id, action="Send it"))

    task = asyncio.ensure_future(errand())
    other = asyncio.ensure_future(brain.hub.request("confirm", job_id="job_other", action="Another"))
    await asyncio.sleep(0.02)
    job = next(iter(brain.jobs.jobs.values()))
    brain.jobs.control(job.id, "stop")
    await task
    assert answers == [None] and len(brain.hub._pending) == 1 and not other.done()
    brain.hub.cancel_all()
    await other


async def test_a_job_stopped_before_its_first_step_does_not_stay_queued(settings, monkeypatch):
    brain, rec = make_brain(settings)
    await working(brain, monkeypatch)
    job = await brain.jobs.start("quill", "Write a poem about rain")
    assert job.status == "queued" and brain.jobs.control(job.id, "stop")
    await settle(brain)
    assert job.status == "stopped" and last(rec, job)["status"] == "stopped" and cards(rec) == []


async def test_the_price_watch_goes_on_after_one_check_is_stopped(settings, monkeypatch):
    async def forever(brain, hint, url, *, auto=False):
        asyncio.current_task().cancel()
        await asyncio.sleep(1)

    monkeypatch.setattr(pricecheck, "run_check", forever)
    monkeypatch.setattr(pricecheck, "load", lambda d: {"auto": True})
    monkeypatch.setattr(pricecheck, "browser_url", lambda w: "https://shop.example.com/product/AB-1234/dp/B000000000")
    monkeypatch.setattr(pricecheck.shopping, "looks_like_product_url", lambda u: True)
    brain, _ = make_brain(settings)
    await pricecheck.on_window(brain, next(iter(pricecheck.BROWSERS)))  # comes back: the watch lives on
    assert pricecheck._state(brain)["busy"] is False


# ------------------------------------------------------------------ what they are told
async def test_a_job_they_stopped_is_no_news(settings, monkeypatch):
    brain, rec = make_brain(settings)
    await working(brain, monkeypatch)
    job = await brain.jobs.start("quill", "Write a poem about rain")
    await asyncio.sleep(0.02)
    assert brain.jobs.control(job.id, "stop")
    await brain.jobs.wait(job.id)
    await settle(brain)
    assert job.status == "stopped" and cards(rec) == [] and rec.of("say") == []
    assert "they stopped it" in brain.history[-1][1]


async def test_stop_everything_leaves_no_couldnt_finish_cards(settings, monkeypatch):
    brain, rec = make_brain(settings)
    await working(brain, monkeypatch)
    for what in ("rain", "sun"):
        await brain.jobs.start("quill", f"Write a poem about {what}")
    await asyncio.sleep(0.02)
    assert await brain.stop_everything() == "Stopped everything: 2 teammate jobs."
    await brain.jobs.wait_all()
    await settle(brain)
    assert cards(rec) == []
    assert len((settings.data_dir / "jobs.jsonl").read_text(encoding="utf-8").splitlines()) == 2


@pytest.mark.parametrize("ending", ["stopped", "failed"])
async def test_the_first_steps_work_is_given_when_the_second_does_not_come(settings, monkeypatch, ending):
    brain, rec = make_brain(settings)
    draft = settings.data_dir / "essay.md"
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.write_text("# Essay\nHi", encoding="utf-8")
    spent = []
    monkeypatch.setattr(brain.turns, "add_spend", lambda what, cost: spent.append((what, cost)))

    async def wrote(job, agent):
        job.summary, job.status, job.outputs, job.cost_usd = "An essay.", "done", [str(draft)], 0.02

    async def second(job, agent):
        if ending == "failed":
            raise RuntimeError("no")
        await asyncio.sleep(30)

    monkeypatch.setattr(brain.jobs, "_run_writer", wrote)
    monkeypatch.setattr(brain.jobs, "_run_files", second)
    await brain.jobs.start("quill", "Write an essay", then=Handoff(agent="pixel", task="make it a PDF"))
    await asyncio.sleep(0.2)
    if ending == "stopped":
        job = next(j for j in brain.jobs.jobs.values() if j.agent_name == "Pixel")
        assert brain.jobs.control(job.id, "stop")
    await brain.jobs.wait_all()
    await settle(brain)
    assert cards(rec)[-1] == "Your draft is ready"
    assert [s for s in spent if s[0] == "job:quill"] == [("job:quill", 0.02)]  # paid once, counted once
    if ending == "stopped":
        assert cards(rec) == ["Your draft is ready"] and rec.of("say") == []


async def test_telling_a_job_that_cant_listen_says_no(settings, monkeypatch):
    brain, _ = make_brain(settings)
    await working(brain, monkeypatch)
    job = await brain.jobs.start("quill", "Write a poem")
    await asyncio.sleep(0.02)
    assert not brain.jobs.control(job.id, "pause") and not brain.jobs.control(job.id, "message", "shorter")
    assert job.status == "running"
    await brain.stop_everything()


# ------------------------------------------------------------------ Ditto
async def watching(brain, monkeypatch):
    n = {"i": 0}

    def focus():
        n["i"] += 1
        return ditto.Focus(app="notepad.exe", title="Notes", name=f"Field {n['i']}", role="Edit", value=f"typed {n['i']}")

    monkeypatch.setattr(ditto, "read_focus", focus)
    await specialists._watch(brain, {"action": "start", "task": "rename"})
    recorder = brain.ditto_recorder
    recorder.poll_s = 0.01
    for _ in range(200):
        await asyncio.sleep(0.01)
        if len(recorder.rec.steps) >= 3:
            return recorder
    raise AssertionError("it never saw anything")


@pytest.mark.parametrize("how", ["everything", "pill", "cancel"])
async def test_ditto_sees_nothing_once_stopped(settings, monkeypatch, how):
    brain, _ = make_brain(settings)
    recorder = await watching(brain, monkeypatch)
    if how == "everything":
        await brain.stop_everything()
    elif how == "pill":
        assert brain.jobs.control(brain.ditto_job.id, "stop")
    else:
        await specialists._watch(brain, {"action": "cancel"})
    steps = len(recorder.rec.steps)
    await asyncio.sleep(0.15)
    assert len(recorder.rec.steps) == steps and brain.ditto_recorder is None
    assert brain.ditto_job.status == "stopped"
    assert not (recorder.out_dir / recorder.rec.id).exists()  # no pictures of it are kept
    # and it can be asked to watch again
    await (await watching(brain, monkeypatch)).stop()


async def test_ditto_sees_nothing_while_looking_is_paused(settings, monkeypatch):
    brain, _ = make_brain(settings)
    recorder = await watching(brain, monkeypatch)
    brain.screen.paused = True
    await asyncio.sleep(0.05)
    steps = len(recorder.rec.steps)
    await asyncio.sleep(0.15)
    assert len(recorder.rec.steps) == steps
    brain.screen.paused = False
    await asyncio.sleep(0.15)
    assert len(recorder.rec.steps) > steps
    recorder.drop()


async def planned(brain, monkeypatch, tmp_path, route, n, left=0):
    asked, started, drove = [], [], []

    async def request(kind, **k):
        asked.append(k)
        return True

    async def start(agent, task, **k):
        started.append((agent, k.get("files")))
        return SimpleNamespace(id=f"job_{len(started)}", status="done")

    async def wait(job_id):
        return SimpleNamespace(id=job_id, status="done")

    async def drive(task, window):
        drove.append(task)

    monkeypatch.setattr(brain.hub, "request", request)
    monkeypatch.setattr(brain.jobs, "start", start)
    monkeypatch.setattr(brain.jobs, "wait", wait)
    monkeypatch.setattr(brain, "_drive", drive)
    items = [{"item": f"b{i}.xlsx", "to": ""} for i in range(n)]
    plan = ditto.Plan("Add a total", route, items, steps=["Open {item}"], sheet_task="Add a total")
    job = SimpleNamespace(id="job_d", status="done", agent_name="Ditto", data={"plan": vars(plan), "folder": str(tmp_path), "left": left})
    await specialists.after_repeat(brain, job)
    await settle(brain)
    return asked[0], started, drove


async def test_ditto_does_every_sheet_on_the_card(settings, monkeypatch, tmp_path):
    brain, _ = make_brain(settings)
    card, started, _ = await planned(brain, monkeypatch, tmp_path, "sheet", 3)
    assert card["action"] == "Do the other 3 the same way?"
    assert [Path(f[0]).name for _, f in started] == ["b0.xlsx", "b1.xlsx", "b2.xlsx"]


async def test_ditto_says_what_one_go_leaves_out(settings, monkeypatch, tmp_path):
    brain, _ = make_brain(settings)
    card, _, drove = await planned(brain, monkeypatch, tmp_path, "mouse", 14, left=5)
    assert card["action"] == "Do the next 10 the same way?" and "The other 9 are left" in card["reason"]
    assert "b9.xlsx" in drove[0] and "b10.xlsx" not in drove[0]


# ------------------------------------------------------------------ the roster
def test_an_early_users_teammates_learn_what_ours_know(tmp_path):
    db = tmp_path / "pyxi.db"
    mine = AgentRegistry(db).create("Biscuit", "writer", "Writes about dogs.")
    with sqlite3.connect(db) as c:
        old = DEFAULT_ROSTER[4].model_copy(update={"persona": "The first one.", "skills": ["old"], "created_at": 5.0})
        c.execute("UPDATE agents SET profile = ? WHERE id = ?", (old.model_dump_json(), old.id))
        c.execute("UPDATE agents SET profile = ? WHERE id = 'quill'", (json.dumps({"broken": 1}),))
    c.close()
    again = AgentRegistry(db)
    pixel = again.get("pixel")
    assert pixel.persona == DEFAULT_ROSTER[4].persona and pixel.skills == DEFAULT_ROSTER[4].skills
    assert pixel.created_at == 5.0 and again.get("quill").role == "writer"
    assert again.get("biscuit") == mine and len(again.all()) == len(DEFAULT_ROSTER) + 1
