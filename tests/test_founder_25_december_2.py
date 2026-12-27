"""The third recording of 25 December: the cat that wasn't there, the list that never came, and
a memory question answered with a storage card."""

from __future__ import annotations

import httpx
import pytest
from tests.test_brain_and_server import make_brain
from tests.test_from_search import HITS, Talks, the_web

from pyxi import web
from pyxi.agents import from_search
from pyxi.agents import jobs as jobs_mod
from pyxi.agents.jobs import Job
from pyxi.companion import pc_case, pc_check
from pyxi.scenes.builder import PartialModel
from pyxi.scenes.check import tidy
from pyxi.scenes.objects import ObjectEdit, ObjectScene, apply_edit

CAT = {
    "title": "How a cat lands",
    "parts": [
        {"id": "ground", "shape": "box", "size": [8, 0.3, 5], "position": [0, -5, 0]},
        {"id": "cat", "shape": "cylinder", "size": [0.1, 0.1, 0.1], "hidden": True},
        {"id": "front", "shape": "blob", "parent": "cat", "lumps": [[0, 0, 1, 1, 1, 1]], "organic": True, "label": "Front half"},
        {"id": "back", "shape": "blob", "parent": "cat", "lumps": [[0, 0, -1, 1, 1, 1]], "organic": True},
        {"id": "flash", "shape": "sphere", "opacity": 0},
        {"id": "paw", "shape": "sphere", "position": [3, 0, 0], "hidden": True, "label": "Paw"},
    ],
    "motions": [
        {"part": "cat", "kind": "keyframes", "keys": [{"t": 0, "position": [0, 4, 0]}, {"t": 6, "position": [0, -3, 0]}]},
        {"part": "flash", "kind": "keyframes", "keys": [{"t": 0, "opacity": 0}, {"t": 6, "opacity": 1}]},
    ],
}


# ------------------------------------------------------------------ the cat
def test_a_hidden_holder_no_longer_hides_what_it_holds():
    model, done = tidy(ObjectScene.model_validate(CAT))
    by = {p.id: p for p in model.parts}
    assert by["cat"].shape == "marker" and not by["cat"].hidden and by["cat"].opacity == 1
    assert by["front"].parent == "cat"  # it still moves with it
    assert any(m.part == "cat" for m in model.motions)
    assert not by["paw"].hidden and by["paw"].opacity == 1  # built to be seen
    assert by["flash"].opacity == 0  # something fades it in: left alone
    assert "cat only holds other parts" in " ".join(done)


def test_a_holder_at_no_opacity_is_the_same_thing():
    parts = [{**p, "hidden": False, "opacity": 0} if p["id"] == "cat" else p for p in CAT["parts"]]
    model, _ = tidy(ObjectScene.model_validate({**CAT, "parts": parts}))
    assert next(p for p in model.parts if p.id == "cat").shape == "marker"


def test_it_shows_while_it_is_still_being_built_too():
    import json

    raw = json.dumps({"title": "Cat", "parts": CAT["parts"]})
    so_far = PartialModel("s", "Cat").update(raw, force=True)
    by = {p.id: p for p in so_far.parts}
    assert by["cat"].shape == "marker" and by["flash"].opacity == 0


def test_hiding_a_part_when_they_ask_still_hides_it():
    model, _ = tidy(ObjectScene.model_validate(CAT))
    edited = apply_edit(model, ObjectEdit(hide=["cat"]))
    assert next(p for p in edited.parts if p.id == "cat").hidden


LEG = {"id": "leg", "shape": "limb", "organic": True, "position": [1, 0, 0], "path": [[0, 0, 0], [0, -2, 0]], "radii": [0.4, 0.2], "mirror": True}


def _scene(parts, motions=()):
    return ObjectScene.model_validate({"title": "x", "parts": parts, "motions": list(motions)})


def test_a_body_with_things_on_it_stays_where_it_was_put():
    """Its middle used to be moved to the middle of its box, and its head was not."""
    body = {"id": "body", "shape": "blob", "organic": True, "position": [0, 3, 0], "lumps": [[0, 0, 2, 1, 1, 1], [0, 0, 0, 1, 1, 1]]}
    alone = _scene([body]).parts[0]
    assert alone.position == [0, 3, 1]  # nothing on it: re-centred, as before
    held = _scene([body, {"id": "head", "shape": "sphere", "parent": "body", "position": [0, 1, 3]}])
    assert held.parts[0].position == [0, 3, 0] and held.parts[1].position == [0, 1, 3]
    turned = _scene([body], [{"part": "body", "kind": "keyframes", "keys": [{"t": 0, "rotation": [0, 0, 0]}, {"t": 1, "rotation": [0, 90, 0]}]}])
    assert turned.parts[0].position == [0, 3, 0]


@pytest.mark.parametrize("mirror", [True, False])
@pytest.mark.parametrize("first", ["leg", "paw"])
def test_what_is_on_a_mirrored_leg_is_on_both(mirror, first):
    paw = {"id": "paw", "shape": "sphere", "parent": "leg", "position": [0.1, -2, 0.2], "mirror": mirror}
    model = _scene([LEG, paw] if first == "leg" else [paw, LEG])
    by = {p.id: p for p in model.parts}
    assert set(by) == {"leg", "leg_twin", "paw", "paw_twin"}
    assert by["paw"].parent == "leg" and by["paw_twin"].parent == "leg_twin"
    assert by["paw_twin"].position == [-0.1, -2, 0.2]
    again = ObjectScene.model_validate(model.model_dump())  # an edit validates it again
    assert {p.id: p.parent for p in again.parts} == {p.id: p.parent for p in model.parts}


def test_the_other_leg_moves_too_and_the_mirrored_way():
    keys = [{"t": 0, "position": [1, 0, 0], "rotation": [10, 20, 30]}]
    model = _scene([LEG], [{"part": "leg", "kind": "keyframes", "keys": keys}])
    twin = next(m for m in model.motions if m.part == "leg_twin").keys[0]
    assert twin.position == [-1, 0, 0] and twin.rotation == [10, -20, -30]
    own = _scene([LEG], [{"part": "leg", "kind": "keyframes", "keys": keys}, {"part": "leg_twin", "kind": "oscillate", "amount": 1}])
    assert [m.kind for m in own.motions if m.part == "leg_twin"] == ["oscillate"]  # one it was given is kept


def test_the_second_ear_of_a_horse_built_sideways_is_on_its_head():
    parts = [
        {"id": "body", "shape": "box", "size": [8, 2, 2]},
        {"id": "head", "shape": "box", "size": [2, 1.5, 1.5], "position": [4.5, 1.5, 0]},
        {"id": "ear", "shape": "cone", "size": [0.3, 0.6, 0.3], "position": [4.5, 2.4, 0.4], "mirror": True},
        {"id": "mole", "shape": "sphere", "size": [0.3, 0.3, 0.3], "position": [5.0, 2.3, 0], "mirror": True},
    ]
    made = _scene(parts, [{"part": "mole_twin", "kind": "pulse"}])
    assert next(p for p in made.parts if p.id == "ear_twin").position == [-4.5, 2.4, 0.4]  # behind it, in the air
    model, done = tidy(made)
    by = {p.id: p for p in model.parts}
    assert by["ear_twin"].position == [4.5, 2.4, -0.4]
    assert "mole_twin" not in by and not [m for m in model.motions if m.part == "mole_twin"]
    assert len(done) == 2
    facing = _scene([{"id": "head", "shape": "box", "size": [2, 2, 2]}, {**parts[2], "position": [0.6, 1.2, 0]}, parts[0] | {"position": [0, 0, -5]}])
    assert tidy(facing)[1] == []  # built the right way round: nothing to mend
    plane = _scene([
        {"id": "hull", "shape": "box", "size": [1, 1, 10]},
        {"id": "wing", "shape": "box", "size": [6, 0.2, 2], "position": [3.5, 0, 0], "mirror": True},
        {"id": "engine", "shape": "box", "size": [0.6, 0.6, 1], "position": [5, -0.4, 0.5], "mirror": True},
    ])
    assert tidy(plane)[1] == []  # each engine is on its own wing


# ------------------------------------------------------------------ searching
class _Web:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def get(self, url, params=None, **_):
        name = "bing" if "bing" in url else "ddg"
        self.asked.append((name, params["q"]))
        status, page = self.answers[name]
        return httpx.Response(status, text=page)


BING = '<li class="b_algo"><h2><a href="https://pipes.example">Plumber in Vancouver, reviews</a></h2><p>Vancouver plumber</p></li>'


@pytest.fixture(autouse=True)
def fresh_search():
    for kept in (web._kept, web._resting, web._shut):
        kept.clear()
    yield
    for kept in (web._kept, web._resting, web._shut):
        kept.clear()


async def test_an_engine_that_turns_us_away_is_left_alone_and_the_words_suit_the_other(monkeypatch):
    there = _Web({"ddg": (202, ""), "bing": (200, BING)})
    monkeypatch.setattr(web, "shared", lambda *_, **__: there)
    assert [h.url for h in await web.search("best plumber Vancouver reviews")] == ["https://pipes.example"]
    assert there.asked == [("ddg", "best plumber Vancouver reviews"), ("bing", "plumber Vancouver reviews")]
    there.asked.clear()
    await web.search("Best plumber  Vancouver reviews")  # the same again: kept
    assert there.asked == []
    await web.search("top 10 plumber Vancouver prices")
    assert there.asked == [("bing", "plumber Vancouver prices")]


@pytest.mark.parametrize("q", ["best buy", "new york", "The Beatles", "2026 election"])
def test_a_short_name_is_searched_as_it_is(q):
    assert web._LEADING.sub("", q) == q


# ------------------------------------------------------------------ the list
class _NoBrowser:
    ran: list = []

    def __init__(self, *_, **__):
        pass

    async def run(self, task, **kw):
        _NoBrowser.ran.append(task)
        raise RuntimeError("a browser was opened")


async def _job(settings, monkeypatch, llm, task="Find the best wedding decorators in Maplewood with prices", **over):
    brain, _ = make_brain(settings)
    monkeypatch.setattr(jobs_mod, "Otto", _NoBrowser)
    monkeypatch.setattr(_NoBrowser, "ran", [])
    brain.jobs.llm_factory = lambda _agent: llm
    agent = brain.registry.get("scout")
    job = Job(agent_id=agent.id, agent_name=agent.name, role=agent.role, task=task)
    for k, v in over.items():
        setattr(job, k, v)
    try:
        await brain.jobs._run_browser(job, agent)
    except RuntimeError:
        pass
    return job


PLAN = '{"searchable": true, "queries": ["wedding decorators Maplewood"]}'


async def test_a_list_to_find_is_searched_and_read_before_any_browser(settings, monkeypatch):
    searched = the_web(monkeypatch, HITS, {"https://lotus.example/decor": "Lotus Decor, from $400."})
    llm = Talks(PLAN, '{"queries": ["Lotus Decor Maplewood prices"]}', "1. Lotus Decor: from $400.")
    job = await _job(settings, monkeypatch, llm)
    assert job.status == "done" and job.summary == "1. Lotus Decor: from $400." and _NoBrowser.ran == []
    assert searched == ["wedding decorators Maplewood", "Lotus Decor Maplewood prices"]
    assert "not published" in llm.asked[2]


async def test_what_the_search_cannot_answer_goes_to_the_browser_with_what_was_found(settings, monkeypatch):
    the_web(monkeypatch, HITS, {})
    job = await _job(settings, monkeypatch, Talks(PLAN, "{}", "NOTHING"))
    assert job.status != "done"
    assert "https://lotus.example/decor" in _NoBrowser.ran[0] and "instead of searching again" in _NoBrowser.ran[0]


@pytest.mark.parametrize("over", [{"start_url": "https://a.example/"}, {"kind": "booking"}, {"kind": "checkin"}, {"task": "Read the prices on lotus-decor.com"}, {"params": {"form": 1}}])
async def test_a_job_about_a_page_goes_straight_to_the_browser(settings, monkeypatch, over):
    async def never(*_a, **_k):
        raise AssertionError("searched first")

    monkeypatch.setattr(from_search, "look_first", never)
    await _job(settings, monkeypatch, Talks(), **over)
    assert len(_NoBrowser.ran) >= 1


# ------------------------------------------------------------------ the memory
RAM = "Can you see why my RAM shows 41.9 GB cache? Will I lose any files from my PC if I remove it?"


async def test_a_memory_question_gets_a_memory_card_with_the_cache_in_it(settings, monkeypatch):
    brain, _ = make_brain(settings)
    seen = []

    async def look(areas):
        seen.append(areas)
        return [pc_check.judge_memory(20 * pc_check.GB, 64 * pc_check.GB, [("Firefox", 4 * pc_check.GB)], 41.9 * pc_check.GB)], 0

    monkeypatch.setattr(pc_check, "look", look)
    pc_case.saw(brain, ["storage"], [pc_check.Row("Recycle Bin", "6.3 GB", "look", "")], 0)
    brain._user_text, brain._turn_id = RAM, "t2"
    told = await pc_check.handle(brain, "check_pc", {"areas": ["storage", "slow"]})
    assert seen == [["memory", "slow"]]
    assert "41.9 GB is cache" in told and "Never offer to clear it" in told


def test_memory_after_a_drive_question_is_a_trouble_of_its_own():
    case = pc_case.Case(0.0, areas=["storage"])
    assert pc_case._another(case, ["memory"], RAM)
    assert not pc_case._another(pc_case.Case(0.0, areas=["slow"]), ["memory"], "what uses it")


async def test_a_search_that_was_refused_is_told_apart_from_one_that_found_nothing(settings, monkeypatch):
    from test_jobs_recover_and_steer import _result, _scout

    async def no_rescue(task, llm):
        await web.search("wedding planners Vancouver")
        return None, 0.0

    monkeypatch.setattr("pyxi.agents.from_search.answer_from_search", no_rescue)
    gave_up = _result("failed", "agent_gave_up", "I couldn't find a list.")

    async def first_look(*_):
        return False, 0.0

    monkeypatch.setattr("pyxi.agents.jobs.JobManager._found_out", first_look)
    for status, refused in ((200, False), (202, True)):
        web._resting.clear()
        there = _Web({"ddg": (status, ""), "bing": (200, "")})
        monkeypatch.setattr(web, "shared", lambda *a, _w=there, **k: _w)
        job, _ = await _scout(settings, monkeypatch, gave_up, start_url=None)
        assert job.status == "failed" and "I couldn't find a list." in job.summary
        assert ("turning this PC away" in job.summary) is refused
