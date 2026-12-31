"""A browser job that breaks on our side starts again once from where it was, and what they
say to a running job reaches it (agents/jobs.py, companion/brain.py _tell_job).

Live, 6 December: one odd link crashed a dentist booking at step 5 ("Ask me again"). Skydive's
launch, 14 December: "no, pause it when he's on stage" steered the task in hand.
"""

from __future__ import annotations

import types

from otto.types import AgentEvent

from pyxi.agents import jobs as jobs_mod
from pyxi.agents.jobs import Job
from test_brain_and_server import make_brain


def _result(status: str = "succeeded", category: str | None = None, summary: str = "Found it: $20."):
    return types.SimpleNamespace(
        run_id="run_1",
        summary=summary,
        data=None,
        outputs=[],
        usage=types.SimpleNamespace(cost_usd=0.01),
        steps=4,
        success=status == "succeeded",
        status=types.SimpleNamespace(value=status),
        failure_category=category,
        error="ValidationError" if category else None,
    )


class _Otto:
    """Stands in for Otto: hands back the next scripted outcome (a result, or an error raised)."""

    outcomes: list = []
    calls: list = []

    def __init__(self, settings, llm=None, controls=None):
        self.controls = controls

    async def run(self, task, **kw):
        _Otto.calls.append({"task": task, **kw})
        out = _Otto.outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        if callable(out):
            return await out(self.controls)
        return out


async def _scout(settings, monkeypatch, *outcomes, kind: str = "task", start_url="https://shop.example.com/") -> tuple[Job, list]:
    brain, _ = make_brain(settings)
    monkeypatch.setattr(jobs_mod, "Otto", _Otto)
    monkeypatch.setattr(_Otto, "outcomes", list(outcomes))
    monkeypatch.setattr(_Otto, "calls", [])
    agent = brain.registry.get("scout")
    job = Job(agent_id=agent.id, agent_name=agent.name, role=agent.role, task="Find the price.", kind=kind)
    job.start_url = start_url
    await brain.jobs._run_browser(job, agent)
    return job, _Otto.calls


async def test_a_crash_is_started_again_once_from_where_it_was(settings, monkeypatch):
    job, calls = await _scout(settings, monkeypatch, _result("failed", "crash", "I had to stop: ValidationError"), _result())
    assert job.status == "done" and len(calls) == 2
    assert "A first attempt at this broke on Pyxi's side" in calls[1]["task"]


async def test_the_browser_closing_under_it_is_started_again(settings, monkeypatch):
    closed = RuntimeError("Target page, context or browser has been closed")
    job, calls = await _scout(settings, monkeypatch, closed, _result())
    assert job.status == "done" and len(calls) == 2


async def test_twice_is_the_end(settings, monkeypatch):
    crash = _result("failed", "crash", "I had to stop: ValidationError")
    job, calls = await _scout(settings, monkeypatch, crash, crash)
    assert job.status == "failed" and len(calls) == 2


async def test_a_task_that_failed_on_its_own_is_not_started_again(settings, monkeypatch):
    monkeypatch.setattr("pyxi.agents.from_search.answer_from_search", _no_rescue)
    job, calls = await _scout(settings, monkeypatch, _result("failed", "agent_gave_up", "I couldn't find a price."))
    assert job.status == "failed" and len(calls) == 1


async def test_a_run_they_stopped_is_not_started_again(settings, monkeypatch):
    job, calls = await _scout(settings, monkeypatch, _result("stopped", "crash", "Stopped."))
    assert job.status == "stopped" and len(calls) == 1


async def test_never_again_after_a_click_they_approved(settings, monkeypatch):
    async def approved_then_crash(controls):
        await controls.emit(AgentEvent(type="warning", run_id="run_1", data={"message": "Approved: Send request"}))
        return _result("failed", "crash", "I had to stop: ValidationError")

    job, calls = await _scout(settings, monkeypatch, approved_then_crash, _result(), kind="booking")
    assert len(calls) == 1 and job.status == "failed"


async def _no_rescue(task, llm):
    return None, 0.0


async def test_what_they_say_reaches_the_running_job(settings):
    brain, _ = make_brain(settings)
    job = Job(agent_id="scout", agent_name="Scout", role="browser", task="Find movie seats")
    job.status = "running"
    brain.jobs.jobs[job.id] = job
    sent = []
    brain.jobs._controls[job.id] = types.SimpleNamespace(
        send_message=lambda t: sent.append(("message", t)),
        pause=lambda: sent.append(("pause", "")),
        resume=lambda: sent.append(("resume", "")),
        stop=lambda: sent.append(("stop", "")),
    )
    note = brain._tell_job({"job": "Scout", "message": "Take the 7:10 show instead"})
    assert note.startswith(f"Told {job.id}") and sent == [("message", "Take the 7:10 show instead")]
    assert brain._tell_job({"job": job.id, "action": "pause"}).startswith("Told")
    assert sent[-1] == ("pause", "")
    assert brain._tell_job({"job": "Quill", "message": "x"}).startswith("tell_job: no job")
    assert brain._tell_job({"job": "Scout"}).startswith("tell_job: what should")


async def test_a_job_that_cant_be_steered_says_so_but_can_be_stopped(settings):
    brain, _ = make_brain(settings)
    job = Job(agent_id="ledger", agent_name="Ledger", role="documents", task="Add a total row")
    job.status = "running"
    brain.jobs.jobs[job.id] = job
    assert "can't take changes" in brain._tell_job({"job": "Ledger", "message": "make it bold too"})
    stopped = []
    brain.jobs._tasks[job.id] = types.SimpleNamespace(cancel=lambda: stopped.append(True), done=lambda: False)
    assert brain._tell_job({"job": "Ledger", "action": "stop"}).startswith("Told") and stopped
