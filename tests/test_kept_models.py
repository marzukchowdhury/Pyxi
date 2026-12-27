"""A 3D model already made for the same ask is shown again: free, at once, and only for that ask."""

from __future__ import annotations

import asyncio
import json

import httpx
import openai
import pytest

from pyxi.scenes import builder, kept
from pyxi.scenes.builder import BuildResult, build_model
from pyxi.scenes.model_examples import HEART
from pyxi.scenes.objects import ObjectScene
from pyxi.stream_llm import StreamingChat
from test_brain_and_server import make_brain
from test_connectors_and_docs import Script
from test_organic_models import CAR_MODEL, Modeller

SCENE = ObjectScene.model_validate(HEART)


@pytest.fixture
def shelf(tmp_path):
    return kept.Shelf(tmp_path, "builder-a", premade=tmp_path / "none")


@pytest.mark.parametrize(
    "subject, said, found",
    [
        ("jet engine", "Show me a jet engine in 3D", True),
        ("turbofan jet engine", "hey pyxi, can you show me how jet engines work in 3D please", True),
        ("jet engine", "show me the jet engine again", True),
        ("jet engine", "show me that again in 3D", True),
        ("jet engine", "Show me the inside of a jet engine in 3D", False),
        ("jet engine", "Take a jet engine apart in 3D", False),
        ("jet engine", "show me a new jet engine in 3D", False),
        ("jet engine", "show me this jet engine in 3D", False),
        ("jet engine", "show me the latest jet engine in 3D", False),
        ("jet engine", "show me the jet engine again but upside down", False),
        ("jet engine fuel pump", "show me that again in 3D", False),
        ("steam engine", "show me a steam engine in 3D", False),
        ("jet engine", "show me in 3D", False),
        ("jet engine", "yes", False),
    ],
)
def test_only_the_same_ask_finds_it(shelf, subject, said, found):
    shelf.keep(kept.ask("jet engine", "show me a jet engine in 3D"), SCENE)
    got = shelf.find(kept.ask(subject, said))
    assert (got is not None) is found
    if got:
        assert got.title == SCENE.title and got.scene.id != SCENE.id  # a showing of its own


@pytest.mark.parametrize("said", ["show me this chip in 3D", "show me in 3D", "yes please", "my car in 3D", "show me the newest and latest car"])
def test_an_ask_that_leans_on_the_moment_is_never_kept(shelf, said):
    shelf.keep(kept.ask("car chip", said), SCENE)
    assert not shelf.dir.exists()


def test_a_number_a_language_a_builder_and_a_real_model_all_tell_models_apart(shelf, tmp_path):
    v6 = kept.ask("V6 engine", "show me a V6 engine in 3D")
    shelf.keep(v6, SCENE)
    assert shelf.find(v6)
    assert not shelf.find(kept.ask("V8 engine", "show me a V8 engine in 3D"))
    assert not shelf.find(v6, language="French")
    assert not shelf.find(v6, library="engine")
    assert not kept.Shelf(tmp_path, "builder-b", premade=tmp_path / "none").find(v6)


def test_built_afresh_takes_the_old_ones_place(shelf):
    shelf.keep(kept.ask("jet engine", "show me a jet engine in 3D"), SCENE)
    shelf.keep(kept.ask("jet engine", "show me a better jet engine in 3D"), SCENE.model_copy(update={"title": "Better"}))
    assert len(list(shelf.dir.glob("*.json"))) == 1
    assert shelf.find(kept.ask("jet engine", "a jet engine in 3D")).title == "Better"


def test_a_broken_an_old_and_a_late_file_are_passed_over(shelf, monkeypatch):
    want = kept.ask("jet engine", "show me a jet engine in 3D")
    shelf.keep(want, SCENE)
    [path] = shelf.dir.glob("*.json")
    good = json.loads(path.read_text(encoding="utf-8"))
    for bad in ("{", "[]", json.dumps({**good, "version": 0}), json.dumps({**good, "at": 5}), json.dumps({**good, "scene": {"title": "x"}})):
        path.write_text(bad, encoding="utf-8")
        assert shelf.find(want) is None


def test_only_so_many_are_kept(shelf, monkeypatch):
    monkeypatch.setattr(kept, "KEEP_MOST", 3)
    for n in range(6):
        shelf.keep(kept.ask(f"engine v{n}", f"engine v{n}"), SCENE)
    assert len(list(shelf.dir.glob("*.json"))) == 3


def test_every_premade_model_is_whole_and_found_by_its_own_words():
    shelf = kept.Shelf(kept.PREMADE / "nowhere", "any builder")
    for path in kept.PREMADE.glob("*.json"):
        d = json.loads(path.read_text(encoding="utf-8"))
        assert d["version"] == kept.VERSION and len(d["scene"]["beats"]) >= 3, path.name
        for words in d["asks"]:
            assert shelf.find(kept.ask(" ".join(d["subject"]), " ".join(words))), (path.name, words)


async def _shown(rec, n):
    for _ in range(300):
        if len(rec.of("object")) >= n:
            return rec.of("object")
        await asyncio.sleep(0.02)
    raise AssertionError(f"{len(rec.of('object'))} of {n} shown")


async def test_the_second_ask_builds_nothing_and_costs_nothing(settings, monkeypatch):
    import pyxi.companion.brain as brain_mod

    settings.model_3d = "anthropic/claude-sonnet-5.6"

    def turn(subject, show):
        return [("build_3d_model", {"subject": subject, "show": show}), ("say", {"text": "Watch this."})]

    chat = Script(turn("human heart", "four chambers"), turn("heart, human", "how the blood moves"))
    brain, rec = make_brain(settings, llm=chat)
    built = []

    async def build(llm, brief, context="", on_parts=None):
        built.append(brief)
        return BuildResult(model=SCENE.model_copy(), cost_usd=0.05)

    async def no_taste(title):
        assert not built, "a model made before uses up nobody's free build"
        return ""

    monkeypatch.setattr(brain_mod, "build_model", build)
    monkeypatch.setattr(brain, "model_taste", no_taste)
    await brain.turn("Show me a human heart in 3D")
    first = len(await _shown(rec, 1))
    spent = brain.turns.spent_today()
    await brain.turn("can you show me a human heart in 3D please")
    still, told = (await _shown(rec, first + 2))[first:]
    assert not still["restart"] and still["scene"]["auto_play"] is False  # up at once, silent
    assert told["restart"] and told["scene"]["id"] == still["scene"]["id"]
    assert told["scene"]["title"] == SCENE.title and told["scene"]["auto_play"] is True
    assert len(built) == 1 and brain.turns.spent_today() - spent < 0.05
    brain._shelf.forget_all()  # what "Wipe everything" does
    brain._user_text = "Show me a human heart in 3D"
    assert brain._kept_model({"subject": "human heart"}) is None


async def test_a_model_that_ran_too_long_is_asked_for_shorter():
    llm = Modeller(("build_3d_model", {"__unparseable__": True}), ("build_3d_model", CAR_MODEL))
    result = await build_model(llm, "a car", check=False)
    assert result.model is not None and result.errors == ["cut off"]
    assert "too long" in llm.prompts[1] and "keyframes" in llm.prompts[1]


def test_the_shared_rules_are_the_same_for_every_kind_of_subject():
    a, b = (builder.SYSTEM.format(examples=e) for e in ("one", "two"))
    assert a[: builder._RULES] == b[: builder._RULES] and a[builder._RULES :].startswith("one")


class _Refuses:
    """A server that doesn't have the new model on its list yet."""

    def __init__(self, words: str) -> None:
        self.asked, self.words = [], words
        self.chat = self
        self.completions = self

    async def create(self, **req):
        self.asked.append(req)
        if req["model"].endswith("5.6"):
            r = httpx.Response(400, request=httpx.Request("POST", "http://x"))
            raise openai.BadRequestError(self.words, response=r, body=None)

        async def none():
            for _ in ():
                yield

        return none()


async def test_a_server_without_the_new_model_gets_the_one_before():
    llm = StreamingChat("a/sonnet-5.6", fallback="a/sonnet-5.5")
    llm.client = _Refuses("Model a/sonnet-5.6 isn't part of the beta.")
    await llm.complete(system="rules|examples", messages=[], shared=6)
    await llm.complete(system="rules|examples", messages=[], shared=6)
    assert [r["model"] for r in llm.client.asked] == ["a/sonnet-5.6", "a/sonnet-5.5", "a/sonnet-5.5"]
    parts = llm.client.asked[0]["messages"][0]["content"]
    assert [p["text"] for p in parts] == ["rules|", "examples"] and all(p["cache_control"] for p in parts)


async def test_any_other_refusal_is_not_hidden():
    llm = StreamingChat("a/sonnet-5.6", fallback="a/sonnet-5.5")
    llm.client = _Refuses("prompt is too long")
    with pytest.raises(openai.BadRequestError):
        await llm.complete(system="x", messages=[])


MANE = [[0.2, 0.8], [1.5, 1.4], [2.8, 2.3], [1.7, 2.3], [0.4, 1.2]]


@pytest.mark.parametrize(
    "part, faces",
    [
        ({"size": [1, 1, 0.1]}, "z"),  # thin in z: it stands up
        ({"size": [0.1, 1, 1]}, "x"),
        ({"size": [2.6, 0.1, 1.5]}, "y"),  # a wing, lying flat, as the default has it
        ({"size": [2.6, 5, 1.5]}, "y"),  # a tall prism
        ({"size": [1, 1, 0.1], "axis": "y"}, "y"),  # written out: as written
        ({}, "y"),
    ],
)
def test_an_outline_faces_the_way_its_size_says_when_the_axis_is_left_out(part, faces):
    scene = ObjectScene.model_validate({"title": "t", "parts": [{"id": "mane", "shape": "extrude", "profile": MANE, **part}]})
    assert scene.parts[0].axis == faces
    again = ObjectScene.model_validate(scene.model_dump(mode="json"))
    assert again.parts[0].axis == faces
