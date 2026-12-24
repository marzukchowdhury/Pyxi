"""What a new user met on 24 December, going through a fresh install from the start."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pyxi import tidy
from pyxi.agents.jobs import as_details
from pyxi.companion.actions import app_target
from pyxi.companion.brain import Brain, Looked, Worked, did_note, without_numbers
from pyxi.companion.notes import _sure_quote
from pyxi.companion.operator import looks_up
from pyxi.scenes import GALLERY, asked_for, get_scene, library, parse_scene


@pytest.mark.parametrize(
    ("data", "want"),
    [
        (None, {}),
        ([], {}),
        ({"a": 1}, {"a": 1}),
        (["one title", "another"], {"items": ["one title", "another"]}),  # this crashed Scout
        ([{"title": "A"}], {"items": [{"title": "A"}]}),
        ("plain words", {"items": "plain words"}),
    ],
)
def test_a_teammates_answer_is_kept_whatever_shape_it_came_in(data, want):
    assert as_details(data) == want


@pytest.mark.parametrize(
    ("asked", "fits"),
    [
        ("bicycle gear system (derailleur, chainring, cassette, chain)", False),
        ("motorcycle engine", False),
        ("BMW M4", True),
        ("Tesla Model 3 battery", True),
        ("how a car's brakes work", True),
    ],
)
def test_the_car_is_only_for_cars(asked, fits):
    assert library.fits(library.get("concept_car"), asked) is fits


def test_every_library_model_fits_its_own_name():
    assert [m.id for m in library.models().values() if not library.fits(m, m.title)] == []


def test_a_folder_they_name_can_be_tidied(tmp_path):
    desk = tmp_path / "Desktop"
    (desk / "Bakery plans" / "Invoices").mkdir(parents=True)
    (tmp_path / "Downloads").mkdir()
    roots = [desk, tmp_path / "Downloads"]
    for said in ("Bakery plans", "my Bakery plans folder", "the bakery plans", str(desk / "Bakery plans")):
        assert tidy.find_folder(said, roots) == desk / "Bakery plans", said
    assert tidy.find_folder("Invoices", roots) == desk / "Bakery plans" / "Invoices"
    assert tidy.find_folder("Bakery plans/Invoices", roots) == desk / "Bakery plans" / "Invoices"
    assert tidy.find_folder("nothing like it", roots) is None
    assert tidy.find_folder("", roots) is None


def test_settings_pages_open_by_name_and_nothing_else_slips_in():
    assert app_target("Default apps") == "ms-settings:defaultapps"
    assert app_target("ms-settings:defaultapps") == "ms-settings:defaultapps"
    assert app_target("bluetooth") == "ms-settings:bluetooth"
    assert app_target("ms-settings:x & calc") is None


def box(name: str, role: str = "Edit", password: bool = False):
    return SimpleNamespace(name=name, role=role, password=password)


def test_enter_in_a_search_box_is_not_a_send():
    assert looks_up(box("Enter a file type or link type"), "submit file type")
    assert looks_up(box("Search apps"), "confirm")
    assert not looks_up(box("Search apps"), "delete the results")
    assert not looks_up(box("Message"), "submit")
    assert not looks_up(box("Search", role="Button"), "submit")
    assert not looks_up(None, "submit")


def test_a_scrap_of_a_word_is_not_a_quote():
    assert "quote" not in _sure_quote({"text": "Totals sheet added", "quote": "out"})
    assert _sure_quote({"text": "Press OK", "quote": "OK"})["quote"] == "OK"
    assert _sure_quote({"text": "The total", "quote": "42"})["quote"] == "42"
    assert _sure_quote({"text": "The heading", "quote": "Totals"})["quote"] == "Totals"


def _scene(edge):
    return parse_scene(
        {
            "title": "T",
            "layout": "flow",
            "nodes": [
                {"id": "a", "label": "Phone", "shape": "phone"},
                {"id": "b", "label": "Shop"},
            ],
            "edges": [{"from": "a", "to": "b", "kind": "flow"}, {"from": "a", "to": "b", **edge}],
            "steps": [{"title": "S", "narration": "N", "edges": ["a->b#2", "a->z"]}],
        }
    )


def test_a_message_can_carry_things_and_words():
    spec = _scene({"carries": "lock", "says": "  one   flat white ", "sealed": True})
    edge = spec.edges[1]
    assert (edge.carries, edge.says, edge.sealed) == ("lock", "one flat white", True)
    assert spec.steps[0].edges == ["a->b#2"]  # the second road between the same two


def test_an_unknown_prop_never_costs_the_whole_explainer():
    assert _scene({"carries": "banana"}).edges[1].carries is None


@pytest.mark.parametrize("name", list(GALLERY))
def test_ready_made_scenes_need_no_repairs(name):
    spec = get_scene(name)
    roads = {}
    for e in spec.edges:
        roads[e.key] = roads.get(e.key, 0) + 1
    assert not spec.notes
    for step in spec.steps:
        for key in step.edges or []:
            road, _, nth = key.partition("#")
            back = "->".join(reversed(road.split("->")))
            assert int(nth or 1) <= roads.get(road, roads.get(back, 0)), key


def test_https_sends_the_same_password_twice():
    spec = get_scene("https")
    sent = [e for e in spec.edges if e.key == "you->site"]
    assert [e.sealed for e in sent] == [False, True]
    assert sent[0].says == sent[1].says


async def test_an_undo_that_worked_is_not_kept_as_refused(tmp_path):
    folder = tmp_path / "stuff"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    log_dir = tmp_path / "tidy"
    brain = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path))
    nothing = await Brain._tidy(brain, {"undo": True})
    assert not isinstance(nothing, Worked)
    plan = tidy.make_plan(folder, [{"name": "Notes", "files": ["a.txt"]}])
    tidy.apply(plan, log_dir)
    done = await Brain._tidy(brain, {"undo": True})
    assert isinstance(done, Worked) and not isinstance(done, Looked)
    assert (folder / "a.txt").exists()


def test_a_look_is_neither_done_nor_refused():
    calls = [
        {"tool": "tidy_folder", "arguments": {}, "outcome": "looked"},
        {"tool": "use_computer", "arguments": {}, "outcome": "refused"},
    ]
    assert did_note(calls) == "(refused: use_computer)"
    assert did_note(calls[:1]) == ""


def test_the_allow_card_says_buttons_by_name_only():
    said = without_numbers('click "Four" (element 177), then "Seven" [id 183]. Room (12) stays.')
    assert said == 'click "Four", then "Seven". Room (12) stays.'


async def test_a_new_word_document_is_written_by_quill(settings, monkeypatch):
    """Live: "new docx: Garden Party" was looked for as a file, and another file became a PDF."""
    from conftest import FakeScreen
    from pyxi.companion import filework
    from pyxi.demo import DemoLLM
    from pyxi.hub import Hub

    brain = Brain(settings, Hub(), llm=DemoLLM(), screen=FakeScreen())
    started = []

    async def start(agent, task, **how):
        started.append((agent, task, how))
        return SimpleNamespace(id="job_1", agent_name="Quill")

    monkeypatch.setattr(brain.jobs, "start", start)
    ask = {"files": ["new docx: Garden Party.docx"], "task": "Invite the neighbours, Saturday at 2pm."}
    note = await filework.handle(brain, "edit_document", ask)
    assert note.startswith("Started job_1: Quill") and len(started) == 1
    agent, task, _ = started[0]
    assert agent == "quill" and 'named "Garden Party"' in task


@pytest.mark.parametrize(
    ("said", "scene"),
    [
        ("How does HTTPS work?", "https"),
        ("hey pyxi, can you explain how https works in simple terms please", "https"),
        ("What is HTTPS?", "https"),
        ("explain how HTTPS keeps me safe", "https"),
        ("How do you work?", "pyxi"),
        ("show me how a neural network learns", "neural_net"),
        ("how do git branches work", "git"),
        # more than the scene answers, or about something of theirs: the model's
        ("How does HTTPS work with a self-signed certificate?", None),
        ("why is https not working on my site", None),
        ("How are you?", None),
        ("do you work on weekends", None),
        ("what is git", None),
        ("How does HTTP work?", None),
        ("", None),
    ],
)
def test_a_question_the_gallery_answers_gets_its_scene(said, scene):
    assert asked_for(said) == scene


async def test_the_scene_comes_up_with_no_model(settings):
    from conftest import FakeScreen, Recorder
    from pyxi.demo import DemoLLM
    from pyxi.hub import Hub

    class NoModel(DemoLLM):
        async def complete(self, *a, **k):
            raise AssertionError("the model was asked")

    hub = Hub()
    rec = Recorder(hub)
    brain = Brain(settings, hub, llm=NoModel(), screen=FakeScreen())
    await brain.turn("How does HTTPS work?")
    assert [e["scene"]["title"] for e in rec.of("scene")] == ["How HTTPS keeps you safe"]
