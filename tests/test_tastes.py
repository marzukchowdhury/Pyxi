"""What Pro and Max add, and the taste of each the trial and Starter get (pyxi/tastes.py).

The server here is pretend, and keeps the tastes the way cloud/lib/tastes.ts does: one 3D
build, one routine for three runs, one connection beyond Google for 48 hours. Google's voices
are not a taste: they come with every plan. Nothing in this file reaches the real server, a
model or a voice."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import Recorder
from pyxi import cloud, secretstore, tastes
from pyxi.account import Account
from pyxi.config import VoiceConfig
from pyxi.hub import Hub
from pyxi.scenes.model_examples import HEART
from pyxi.server import create_app
from pyxi.tastes import Tastes
from pyxi.voice.studio import VoiceStudio
from pyxi.voice.tts import Speech
from test_brain_and_server import make_brain
from test_connectors_and_docs import Script

SERVER = "https://pyxi.example"
TOKEN = "pyxi_" + "t" * 40
# The server's own sentences (cloud/lib/tastes.ts LOCKED and ONE_ONLY), word for word.
MODEL_USED = "You've built your two free 3D models. More come with Pro and Max."
RUNS_USED = "Your routine has had its three free runs. Routines come with Pro and Max."
ONE_ROUTINE = "Your plan includes one routine to try. More come with Pro and Max."
ONE_CONNECTION = "Your plan includes one connection beyond Google to try. More come with Pro and Max."
HOURS_UP = "Your 48 hours with this connection are up. Connections beyond Google come with Pro and Max."
# What a server from before Google's voices came with every plan said after 15 lines.
OLD_VOICE_USED = "You've heard your 15 lines in Google's voices. They come with Pro and Max. Pyxi is using the voice on this PC for now."


class TasteServer:
    """The account's routes and ``POST /api/taste``, for one account on one plan."""

    def __init__(self, plan: str = "trial") -> None:
        self.plan = plan  # "trial", "starter", "pro", "max"
        self.sends_features = True  # False: a server from before tastes
        self.models, self.runs = 0, 0
        self.routine: str | None = None
        self.integration: tuple[str, float] | None = None
        self.ids: set[str] = set()
        self.asked: list[dict[str, Any]] = []  # every body sent to /api/taste
        self.paths: list[str] = []
        self.down = False  # no internet
        self.lose_replies = 0  # count the use, then lose the answer on the way back
        self.stopped: tuple[int, str, str] | None = None  # Pyxi itself is stopped
        self.now = time.time()

    # --- cloud/lib/tastes.ts entitlements
    def features(self) -> dict[str, Any]:
        if self.plan in ("pro", "max"):
            return {f: {"access": "yes"} for f in ("cloud_voice", "models_3d", "routines", "integrations")}

        def count(used: int, of: int, unit: str, said: str, bound: bool | None = None) -> dict[str, Any]:
            if used >= of:
                return {"access": "no", "why": "taste_used", "message": said}
            return {"access": "taste", "left": of - used, "of": of, "unit": unit, **({} if bound is None else {"bound": bound})}

        if self.integration is None:
            hours: dict[str, Any] = {"access": "taste", "left": 48, "of": 48, "unit": "hours", "bound": False, "ends_at": None}
        elif self.now >= self.integration[1] + 48 * 3600:
            hours = {"access": "no", "why": "taste_used", "message": HOURS_UP}
        else:
            ends = self.integration[1] + 48 * 3600
            hours = {
                "access": "taste",
                "left": int(-(-(ends - self.now) // 3600)),
                "of": 48,
                "unit": "hours",
                "bound": True,
                "ends_at": datetime.fromtimestamp(ends, UTC).isoformat().replace("+00:00", "Z"),
            }
        return {
            "cloud_voice": {"access": "yes"},  # every plan: never a taste
            "models_3d": count(self.models, 1, "builds", MODEL_USED),
            "routines": count(self.runs, 3, "runs", RUNS_USED, self.routine is not None),
            "integrations": hours,
        }

    def account(self) -> dict[str, Any]:
        trial = self.plan == "trial"
        return {
            "email": "sam@example.com",
            "plan": self.plan,
            "status": "trial" if trial else "active",
            "trial_ends_at": "2026-12-06T12:00:00Z" if trial else None,
            "days_left": 5 if trial else None,
            "renews_at": None,
            "cancels": False,
            "allowance": {"used_usd": 0.1, "limit_usd": 1.5, "resets_at": None},
            **({"features": self.features()} if self.sends_features else {}),
        }

    def _refuse(self, code: str, feature: str, message: str) -> httpx.Response:
        return httpx.Response(402, json={"error": {"code": code, "message": message, "feature": feature}, "features": self.features()})

    def _taste(self, body: dict[str, Any]) -> httpx.Response:
        feature, use, item = body["feature"], body["id"], body.get("item", "")
        assert 8 <= len(use) <= 80 and all(c.isalnum() or c in "-_.:" for c in use), use
        if feature != "models_3d":
            assert 8 <= len(item) <= 80 and all(c.isalnum() or c in "-_.:" for c in item), item

        def done(spent: bool) -> httpx.Response:
            features = self.features()
            access = features[feature]["access"]
            return httpx.Response(200, json={"ok": True, "feature": feature, "access": "taste" if access == "no" else access, "spent": spent, "features": features})

        if self.stopped:
            status, code, message = self.stopped
            return httpx.Response(status, json={"error": {"code": code, "message": message}})
        if self.plan in ("pro", "max"):
            return done(False)
        if feature == "integrations":
            started = self.integration is None
            if started:
                self.integration = (item, self.now)
            if self.now >= self.integration[1] + 48 * 3600:
                return self._refuse("taste_used", feature, HOURS_UP)
            if self.integration[0] != item:
                return self._refuse("taste_other", feature, ONE_CONNECTION)
            return done(started)
        if feature == "routines":
            if self.routine is None:
                self.routine = item
            if self.routine != item:
                return self._refuse("taste_other", feature, ONE_ROUTINE)
            if body.get("claim_only") is True:
                return self._refuse("taste_used", feature, RUNS_USED) if self.runs >= 3 else done(False)
        if (feature, use) in self.ids:
            return done(False)  # the same use again: never counted twice
        if feature == "models_3d":
            if self.models >= 1:
                return self._refuse("taste_used", feature, MODEL_USED)
            self.models += 1
        else:
            if self.runs >= 3:
                return self._refuse("taste_used", feature, RUNS_USED)
            self.runs += 1
        self.ids.add((feature, use))
        return done(True)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("no internet", request=request)
        assert str(request.url).startswith(SERVER)
        assert request.headers.get("authorization") == f"Bearer {TOKEN}"
        path = request.url.path
        self.paths.append(path)
        if path == "/api/me":
            return httpx.Response(200, json={"left_today_usd": 0.4, "account": self.account()})
        if path == "/api/taste":
            body = json.loads(request.content)
            self.asked.append(body)
            answer = self._taste(body)
            if self.lose_replies:
                self.lose_replies -= 1
                raise httpx.ReadTimeout("the answer never arrived", request=request)
            return answer
        return httpx.Response(404)


def sign_in(brain: Any, server: TasteServer) -> None:
    """As after a Google sign-in and the restart: this brain runs on an account's token."""
    brain.settings.data_dir.mkdir(parents=True, exist_ok=True)
    secretstore.write_json(brain.settings.data_dir / cloud.FILE, {"url": SERVER, "token": TOKEN, "account": True})
    brain.account.transport = httpx.MockTransport(server)


async def a_brain(settings: Any, plan: str = "trial", llm: Any = None) -> tuple[Any, Recorder, TasteServer]:
    """A brain signed in to an account on ``plan`` that has heard what its plan may use."""
    brain, rec = make_brain(settings, llm=llm)
    server = TasteServer(plan)
    sign_in(brain, server)
    await brain.account.refresh()
    return brain, rec, server


async def settle(brain: Any) -> None:
    for _ in range(100):
        await asyncio.sleep(0.02)
        if not any(not t.done() for t in brain._bg):
            return


def builder(*models: Any) -> Script:
    """The 3D modeller: one finished model for each time it is asked."""
    return Script(*[[("build_3d_model", m)] for m in models])


BRIEF = {"subject": "human heart", "show": "four chambers, blood in and out"}


# ------------------------------------------------------------------ features, passed through
async def test_the_account_carries_the_servers_features_unchanged(settings):
    brain, rec, server = await a_brain(settings)
    sent = rec.of("account")[-1]["account"]["features"]
    assert sent == server.features() and sent["models_3d"] == {"access": "taste", "left": 1, "of": 1, "unit": "builds"}
    assert brain.account.public()["features"] == server.features()  # what hello.account carries
    # ...and again whenever the account is asked about: here a routine has run meanwhile.
    server.routine, server.runs = "routine:rt_abc123", 2
    await brain.account.refresh()
    assert rec.of("account")[-1]["account"]["features"]["routines"] == {"access": "taste", "left": 1, "of": 3, "unit": "runs", "bound": True}
    # A feature this app has never heard of, and a field it does not know, arrive as sent.
    server.features = lambda: {"models_3d": {"access": "yes", "new_field": 7}, "holograms": {"access": "taste"}}  # type: ignore[method-assign]
    await brain.account.refresh()
    assert rec.of("account")[-1]["account"]["features"] == {"models_3d": {"access": "yes", "new_field": 7}, "holograms": {"access": "taste"}}
    assert "pyxi_" not in json.dumps(rec.events)


async def test_a_server_from_before_tastes_sends_none_and_nothing_is_locked(settings):
    brain, rec = make_brain(settings)
    server = TasteServer()
    server.sends_features = False
    sign_in(brain, server)
    await brain.account.refresh()
    assert rec.of("account")[-1]["account"]["features"] is None
    assert not brain.tastes.counted("models_3d") and brain.tastes.prompt_note() == ""


def test_the_hello_carries_the_features(settings):
    brain, _ = make_brain(settings)
    server = TasteServer()
    sign_in(brain, server)
    asyncio.run(brain.account.refresh())
    app = create_app(settings, demo=True, brain=brain, key="k")
    with TestClient(app) as client, client.websocket_connect("/ws?key=k") as ws:
        raw = ws.receive_text()
    assert json.loads(raw)["account"]["features"] == server.features() and "pyxi_" not in raw


# ------------------------------------------------------------------ the end-to-end path
async def test_a_trial_builds_one_model_and_the_second_is_refused(settings):
    """The whole path: the first build is spent and built; the second is refused with the
    server's sentence, and nothing is built."""
    settings.model_3d = "anthropic/claude-sonnet-5.5"
    chat = Script(
        [("build_3d_model", BRIEF), ("say", {"text": "Four rooms and a lot of pumping."})],
        [("build_3d_model", {"subject": "jet engine", "show": "air in, thrust out"}), ("say", {"text": "A jet engine, coming up."})],
        [("say", {"text": MODEL_USED})],  # what the model is told to say, and says
    )
    brain, rec, server = await a_brain(settings, llm=chat)
    brain._model_llm = builder(HEART)

    await brain.turn("show me in 3D how a heart beats")
    await settle(brain)
    assert [b["feature"] for b in server.asked] == ["models_3d"] and server.models == 1
    [spent] = rec.of("taste")
    assert (spent["feature"], spent["what"]) == ("models_3d", "spent")
    assert spent["item"] == {"id": "", "name": "human heart"} and spent["did"] == "Built human heart in 3D"
    assert spent["features"]["models_3d"] == {"access": "no", "why": "taste_used", "message": MODEL_USED}
    [built] = [e for e in rec.of("object") if e["restart"]]
    assert built["scene"]["title"] == "How your heart beats"
    assert len(brain._model_llm.prompts) == 1  # the modeller was asked once

    await brain.turn("now build me a jet engine in 3D")
    await settle(brain)
    assert len(server.asked) == 2 and server.asked[0]["id"] != server.asked[1]["id"]  # a new use
    refused = rec.of("taste")[-1]
    assert (refused["feature"], refused["what"], refused["code"]) == ("models_3d", "refused", "taste_used")
    assert refused["message"] == MODEL_USED and refused["features"]["models_3d"]["access"] == "no"
    assert len(brain._model_llm.prompts) == 1  # nothing was built: the modeller was never asked
    assert len([e for e in rec.of("object") if e["restart"]]) == 1 and brain._object.title == "How your heart beats"
    # The model was handed the server's sentence to say, and "coming up" was never said.
    assert f'Say exactly this, and nothing else about it: "{MODEL_USED}"' in chat.prompts[-1]
    said = " ".join(e["text"] for e in rec.of("say"))  # (spoken a sentence at a time)
    assert said.endswith(MODEL_USED) and "coming up" not in said
    assert "pyxi_" not in json.dumps(rec.events)


# ------------------------------------------------------------------ who is never asked
@pytest.mark.parametrize("who", ["pro", "max", "tester", "own key", "no features"])
async def test_nobody_is_asked_for_pro_max_testers_and_accounts_with_no_features(settings, who):
    settings.model_3d = "anthropic/claude-sonnet-5.5"
    brain, rec = make_brain(settings, llm=Script([("build_3d_model", BRIEF)], [("build_3d_model", BRIEF)]))
    server = TasteServer("trial" if who == "no features" else who if who in ("pro", "max") else "trial")
    server.sends_features = who != "no features"
    if who == "tester":  # an invite code: a token, and no account behind it
        brain.settings.data_dir.mkdir(parents=True, exist_ok=True)
        secretstore.write_json(brain.settings.data_dir / cloud.FILE, {"url": SERVER, "token": TOKEN})
        brain.account.transport = httpx.MockTransport(server)
        server.account = lambda: None  # type: ignore[method-assign]
        await brain.account.refresh()
    elif who != "own key":
        sign_in(brain, server)
        await brain.account.refresh()
    brain._model_llm = builder(HEART, HEART)
    for _ in range(2):  # twice: more than a taste would allow
        await brain.turn("show me in 3D how a heart beats")
        await settle(brain)
    assert server.asked == [] and "/api/taste" not in server.paths
    assert rec.of("taste") == []
    assert len([e for e in rec.of("object") if e["restart"]]) == 2
    # Routines and connections the same: made, run and used with no question asked.
    assert await brain.routine_claim("rt_abc123", "Check my mail") == ""
    assert await brain._integration_gate(brain.connectors.discord, "discord_read") == ""
    assert server.asked == [] and brain.tastes.prompt_note() == ""


# ------------------------------------------------------------------ once per use
async def test_a_build_that_fell_over_does_not_cost_the_taste(settings, monkeypatch):
    """The same id goes with the build until a model is up: the retry is the same use."""
    from pyxi.companion.brain import Brain

    # The failure is said once the floor has been quiet a while (2.5 s), longer than settle
    # waits: whether the line was heard in time depended on the PC's speed.
    monkeypatch.setattr(Brain, "QUIET_BEFORE_SPEAKING_S", 0.0)
    settings.model_3d = "anthropic/claude-sonnet-5.5"
    chat = Script([("build_3d_model", BRIEF)], [("build_3d_model", BRIEF)])
    brain, rec, server = await a_brain(settings, llm=chat)

    class Broken:
        async def complete(self, **kw):
            raise RuntimeError("the modeller is down")

    brain._model_llm = Broken()
    await brain.turn("show me in 3D how a heart beats")
    await settle(brain)
    assert server.models == 1 and not [e for e in rec.of("object") if e["restart"]]
    assert any("wouldn't come together" in e["text"] for e in rec.of("say"))
    # A new brain, as after the app was closed: the id was kept on this PC.
    again = Tastes(brain.account, brain.hub, settings.data_dir)
    assert again.use_id("models_3d") == server.asked[0]["id"]

    brain._model_llm = builder(HEART)
    await brain.turn("try that heart again in 3D")
    await settle(brain)
    assert [b["id"] for b in server.asked] == [server.asked[0]["id"]] * 2  # asked again, same use
    assert server.models == 1  # counted once
    assert [e["what"] for e in rec.of("taste")] == ["spent"]  # and said once
    assert len([e for e in rec.of("object") if e["restart"]]) == 1  # this time it is up
    # It is up, so the next build is a new use: refused.
    assert await brain.model_taste("a jet engine") == MODEL_USED


async def test_an_answer_lost_on_the_way_back_is_asked_again_and_counted_once(settings):
    brain, _, server = await a_brain(settings)
    server.lose_replies = 1
    assert await brain.model_taste("a heart") == ""
    assert len(server.asked) == 2 and server.asked[0] == server.asked[1]  # the very same use
    assert server.models == 1
    assert brain.account.info["features"]["models_3d"]["access"] == "no"


async def test_a_model_given_whole_is_asked_about_once_and_gallery_scenes_never(settings):
    settings.model_3d = None  # no builder: the chat model sends the whole model
    chat = Script([("build_3d_model", HEART)], [("show_scene", {"name": "jet_engine"})], [("build_3d_model", HEART)], [("say", {"text": MODEL_USED})])
    brain, rec, server = await a_brain(settings, llm=chat)
    await brain.turn("show me a heart in 3D")
    assert len(server.asked) == 1 and server.models == 1 and len(rec.of("object")) == 1
    # A ready-made scene from the gallery is free: asked by the model, or pressed in the panel.
    from pyxi.scenes.object_gallery import OBJECT_GALLERY

    name = "jet_engine" if "jet_engine" in OBJECT_GALLERY else next(iter(OBJECT_GALLERY))
    chat.replies[0] = [("show_scene", {"name": name})]
    await brain.turn("show me the ready-made one in 3D")
    assert len(server.asked) == 1 and len(rec.of("object")) == 2
    app = create_app(settings, demo=True, brain=brain, key="k")
    with TestClient(app) as client, client.websocket_connect("/ws?key=k") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "show_scene", "name": name}))
        while json.loads(ws.receive_text())["type"] != "object":
            pass
    assert len(server.asked) == 1 and [e["what"] for e in rec.of("taste")] == ["spent"]
    # An edit to the model that is up is not a build either.
    brain._object = OBJECT_GALLERY[name]()
    assert await brain._act("edit_3d_model", {"cutaway": True}) is None and len(server.asked) == 1
    # A second model of their own is: refused, and the gallery one stays up.
    await brain.turn("build me another heart in 3D")
    assert len(server.asked) == 2 and rec.of("taste")[-1]["what"] == "refused"
    assert brain._object.title == OBJECT_GALLERY[name]().title


async def test_a_photo_model_comes_off_the_same_taste(settings):
    from pyxi.companion import photomodel
    from pyxi.scenes import photo
    from test_photo_companion import mug_picture

    brain, rec, server = await a_brain(settings)
    brain._attached = photo.load_picture(mug_picture())
    started: list[Any] = []

    async def no_build(*a: Any, **k: Any) -> None:
        started.append(a)

    real, photomodel._run = photomodel._run, no_build
    try:
        assert await photomodel.handle(brain, {"source": "attached"}) is None
        await settle(brain)
        assert len(started) == 1 and server.models == 1 and rec.of("taste")[-1]["what"] == "spent"
        brain.tastes.done("models_3d")  # it came up
        photomodel.state(brain).building = ""
        note = await photomodel.handle(brain, {"source": "attached"})
        assert note is not None and note.startswith("model_from_photo: not done") and MODEL_USED in note
        assert len(started) == 1  # nothing was started
        # No picture at all costs nothing and asks nothing.
        brain._attached = None
        photomodel.state(brain).at = 0
        before = len(server.asked)
        assert "no picture" in (await photomodel.handle(brain, {"source": "attached"}) or "")
        assert len(server.asked) == before
    finally:
        photomodel._run = real


# ------------------------------------------------------------------ routines
async def test_a_routine_is_claimed_when_made_and_a_second_is_refused(settings):
    chat = Script(
        [("schedule_routine", {"task": "Check my mail for anything from my professor", "time": "09:00"})],
        [("schedule_routine", {"task": "Tell me the weather", "time": "08:00"}), ("say", {"text": "Saved that one too."})],
        [("say", {"text": ONE_ROUTINE})],
    )
    brain, rec, server = await a_brain(settings, llm=chat)
    await brain.turn("every day at 9 check my mail for anything from my professor")
    [r] = brain.routines.items
    [claim] = server.asked
    assert claim == {"feature": "routines", "id": f"claim:{r.id}", "item": f"routine:{r.id}", "claim_only": True}
    assert "professor" not in json.dumps(server.asked)  # its id, never what it does
    assert server.runs == 0 and rec.of("taste") == []  # choosing it spends no run
    assert rec.of("account")[-1]["account"]["features"]["routines"]["bound"] is True

    await brain.turn("and every day at 8 tell me the weather")
    assert len(brain.routines.items) == 1  # nothing was saved
    refused = rec.of("taste")[-1]
    assert (refused["what"], refused["code"], refused["message"]) == ("refused", "taste_other", ONE_ROUTINE)
    said = " ".join(e["text"] for e in rec.of("say"))
    assert said.endswith(ONE_ROUTINE) and "Saved that one too." not in said
    # An alarm, a reminder and Pyxi's own checks are not routines of theirs: never asked about.
    before = len(server.asked)
    await brain._act("schedule_routine", {"task": "Gym", "time": "06:30", "alarm": True, "days": ["weekdays"]})
    brain.routines.add("Return reminder", on="2026-12-24", time="09:00", kind="remind", message="Last days")
    assert len(server.asked) == before and len(brain.routines.items) == 3


def test_the_routines_tab_is_refused_a_second_routine_in_the_servers_words(settings):
    brain, _ = make_brain(settings)
    server = TasteServer()
    sign_in(brain, server)
    asyncio.run(brain.account.refresh())
    app = create_app(settings, demo=True, brain=brain, key="k")

    def until(ws: Any, kind: str) -> dict[str, Any]:
        while True:
            got = json.loads(ws.receive_text())
            if got["type"] == kind:
                return got

    with TestClient(app) as client, client.websocket_connect("/ws?key=k") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "routine_add", "task": "Tell me what's on my calendar", "days": ["weekdays"], "time": "08:30"}))
        assert [r["task"] for r in until(ws, "routines")["routines"]] == ["Tell me what's on my calendar"]
        ws.send_text(json.dumps({"type": "routine_add", "task": "Remind me to stretch", "every_minutes": 60}))
        assert until(ws, "taste")["message"] == ONE_ROUTINE
        assert len(until(ws, "routines")["routines"]) == 1
        assert until(ws, "notice")["message"] == ONE_ROUTINE
    assert [b.get("claim_only") for b in server.asked] == [True, True] and server.runs == 0


async def test_three_runs_are_spent_once_each_and_the_fourth_does_not_run(settings):
    chat = Script(*[[("say", {"text": f"Two new emails from your professor. Run {n}."})] for n in (1, 2, 3)])
    brain, rec, server = await a_brain(settings, llm=chat)
    start = datetime(2026, 12, 1, 8, 0)
    r = brain.routines.add("Check my mail", time="09:00", now=start)
    turns: list[str] = []
    real_turn = brain.turn

    async def turn(text: str, **kw: Any) -> None:
        turns.append(text)
        await real_turn(text, **kw)

    brain.turn = turn  # type: ignore[method-assign]
    for day in (1, 2, 3):
        due = r.next_run
        assert await brain.run_due_routines(start.replace(day=day, hour=9, minute=1)) == 1
        assert server.asked[-1] == {"feature": "routines", "id": f"run:rt:{r.id}:{int(due)}", "item": f"routine:{r.id}"}
        event = rec.of("taste")[-1]
        assert (event["feature"], event["what"]) == ("routines", "spent")
        assert event["item"] == {"id": r.id, "name": "Check my mail"}
        assert event["did"] == "Two new emails from your professor."  # what that run did
        assert event["next_run"] == r.next_run and r.next_run > due
        assert event["features"]["routines"].get("left", 0) == 3 - day
    assert server.runs == 3 and len(turns) == 3 and len(rec.of("taste")) == 3

    # The fourth: the server says no, nothing runs, and they read its sentence once.
    assert await brain.run_due_routines(start.replace(day=4, hour=9, minute=1)) == 0
    assert len(turns) == 3 and r.last_run == start.replace(day=3, hour=9, minute=1).timestamp()
    refused = rec.of("taste")[-1]
    assert (refused["what"], refused["code"], refused["message"]) == ("refused", "taste_used", RUNS_USED)
    assert [e["message"] for e in rec.of("notice")] == [RUNS_USED]
    assert r.next_run > start.replace(day=4, hour=9, minute=1).timestamp()  # it waits for tomorrow
    # The days after: it waits quietly, with nothing asked and nothing said again...
    asked = len(server.asked)
    assert await brain.run_due_routines(start.replace(day=5, hour=9, minute=1)) == 0
    assert len(server.asked) == asked and len(rec.of("notice")) == 1 and len(turns) == 3
    # ...but Run now, which they pressed themselves, is answered every time.
    await brain.run_routine_now(r)
    assert len(server.asked) == asked + 1 and len(rec.of("notice")) == 2 and len(turns) == 3
    # They move to Pro: it runs again by itself, and nobody is asked.
    server.plan = "pro"
    await brain.account.refresh()
    asked = len(server.asked)
    assert await brain.run_due_routines(start.replace(day=6, hour=9, minute=1)) == 1
    assert len(turns) == 4 and len(server.asked) == asked


async def test_a_run_asked_about_twice_is_one_run(settings):
    """Pyxi closed after the server counted the run and before it was written down here."""
    brain, _, server = await a_brain(settings)
    r = brain.routines.add("Check my mail", time="09:00", now=datetime(2026, 12, 1, 8, 0))
    use = tastes.run_id(r.id, r.next_run)
    first = await brain._routine_use(r, use)
    second = await brain._routine_use(r, use)  # the same due time, asked again
    assert first.spent is True and second.spent is False and server.runs == 1
    assert (await brain._routine_use(r, tastes.run_id(r.id, r.next_run + 86400))).spent is True
    assert server.runs == 2


# ------------------------------------------------------------------ integrations beyond Google
async def test_one_connection_beyond_google_is_gated_and_google_never_is(settings, monkeypatch):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "a-made-up-bot-token")
    brain, rec, server = await a_brain(settings)
    read: list[str] = []

    async def channels() -> list[dict[str, Any]]:
        read.append("channels")
        return [{"id": "1", "name": "general", "server": "Example Club"}]

    monkeypatch.setattr(brain.connectors.discord, "channels", channels)
    names = [t.spec.name for t in brain.connectors.tools()]
    assert "discord_channels" in names
    out = await brain.connectors.find("discord_channels").handler({})
    assert "general" in out and read == ["channels"]
    assert server.asked[-1]["feature"] == "integrations" and server.asked[-1]["item"] == "integration:discord"
    used = rec.of("taste")[-1]
    assert (used["what"], used["item"], used["did"]) == ("spent", {"id": "discord", "name": "Discord"}, "Looked at your Discord channels")
    assert used["features"]["integrations"]["bound"] is True and used["features"]["integrations"]["ends_at"]
    # Inside its 48 hours the same connection is simply used (and not asked about each time).
    await brain.connectors.find("discord_channels").handler({})
    assert len(server.asked) == 1 and len(read) == 2

    # Another connection is not the one the taste is for: nothing is connected or used.
    assert await brain._integration_gate(brain.connectors.linkedin, "linkedin_post") == ONE_CONNECTION
    assert rec.of("taste")[-1]["code"] == "taste_other"
    assert "item" not in rec.of("taste")[-1]  # the app keeps the connection it knows: Discord
    # 48 hours on, the first one is refused too, and nothing is read.
    server.now += 49 * 3600
    brain.tastes._integration_ok.clear()  # (ten minutes have long passed)
    note = await brain.connectors.find("discord_channels").handler({})
    assert note.startswith("discord_channels: not done") and HOURS_UP in note and len(read) == 2
    assert rec.of("taste")[-1]["message"] == HOURS_UP

    # Google's own tools are never wrapped and never asked about.
    asked = len(server.asked)
    monkeypatch.setattr(brain.connectors.google, "connected", lambda: True)
    monkeypatch.setattr(brain.connectors.google, "tools", lambda: brain.connectors.discord.tools()[:1])
    google_tool = brain.connectors.tools()[0]
    assert google_tool.handler == brain.connectors.discord.list_channels  # as it is, no gate
    await google_tool.handler({})
    assert len(server.asked) == asked


def test_connecting_a_second_integration_opens_no_sign_in_page(settings, monkeypatch):
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", "made-up-id")
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", "made-up-secret")
    brain, _ = make_brain(settings)
    server = TasteServer()
    server.integration = ("integration:discord", server.now)  # the taste is Discord's
    sign_in(brain, server)
    asyncio.run(brain.account.refresh())
    opened: list[int] = []
    monkeypatch.setattr(brain.connectors.linkedin, "sign_in", lambda: opened.append(1) or "Sam")
    app = create_app(settings, demo=True, brain=brain, key="k")
    with TestClient(app) as client, client.websocket_connect("/ws?key=k") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "connect", "id": "linkedin"}))
        while True:
            got = json.loads(ws.receive_text())
            if got["type"] == "connectors":
                break
    assert got["message"] == ONE_CONNECTION and opened == []


# ------------------------------------------------------------------ when the server can't be reached
async def test_with_no_internet_a_taste_goes_ahead_but_a_known_lock_never_does(settings):
    brain, rec, server = await a_brain(settings)
    server.down = True
    assert await brain.model_taste("a heart") == ""  # a fault on the line stops nobody mid-taste
    assert rec.of("taste") == []
    # The account is known to be locked: no internet does not open it.
    server.down = False
    server.models = 1
    await brain.account.refresh()
    server.down = True
    assert await brain.model_taste("a jet engine") == MODEL_USED
    refused = rec.of("taste")[-1]
    assert (refused["what"], refused["message"]) == ("refused", MODEL_USED)


async def test_when_pyxi_itself_is_stopped_its_own_card_goes_up_and_nothing_is_spent(settings):
    brain, rec, server = await a_brain(settings)
    ended = "Your 7-day trial has ended. Choose a plan to keep going."
    server.stopped = (402, "trial_ended", ended)
    assert await brain.model_taste("a heart") == ended
    assert server.models == 0 and rec.of("taste") == []
    [card] = rec.of("job_ready")
    assert card["body"] == ended and card["actions"] == ["choose_plan"]


async def test_a_brain_that_has_not_heard_about_its_account_asks_first(settings):
    brain, _ = make_brain(settings)
    server = TasteServer()
    server.models = 1  # used on another PC
    sign_in(brain, server)
    assert brain.account.info is None
    assert await brain.model_taste("a heart") == MODEL_USED
    assert server.paths[0] == "/api/me"


# ------------------------------------------------------------------ the model's one line
async def test_the_model_is_told_in_one_line_only_on_a_plan_with_tastes(settings):
    brain, _, server = await a_brain(settings)
    note = brain.tastes.prompt_note()
    assert note.startswith("\n- ") and note.count("\n") == 1 and "Pro and Max" in note and "refused" in note
    assert "trial of Pro" not in note
    server.plan = "max"
    await brain.account.refresh()
    assert brain.tastes.prompt_note() == ""


def test_the_trial_is_no_longer_said_to_be_of_pro():
    from pyxi import account

    info = {"status": "trial", "days_left": 6, "plan": "trial"}
    for pick in (None, {"plan": "starter"}, {"plan": "pro"}, {"plan": "max"}):
        line = account.welcome(info, pick)
        assert line.startswith("Your 7-day trial has started. No card needed.") and "of Pro" not in line
    assert account.welcome(info, {"plan": "pro"}).endswith("Pro, the plan you picked, is ready for when it ends.")


# ------------------------------------------------------------------ the voice
def a_wav(seconds: float = 1.5) -> bytes:
    import io
    import wave

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * int(24000 * seconds))
    return out.getvalue()


class VoiceServer:
    """Pyxi's voice route. As it is now it speaks every line. ``lines``: an older server,
    which speaks that many and then refuses with 402 voice_taste_used."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, lines: int | None = None, features: dict[str, Any] | None = None) -> None:
        self.asked: list[dict[str, Any]] = []
        self.lines, self.features = lines, features or {}
        self.fault = False  # True: the speech model is down
        self.down = False  # True: no internet
        server = self

        class Client:
            def __init__(self, *a: Any, **k: Any) -> None:
                pass

            async def __aenter__(self) -> Any:
                return self

            async def __aexit__(self, *a: Any) -> bool:
                return False

            async def post(self, url: str, headers: Any = None, json: Any = None) -> httpx.Response:
                server.asked.append(json)
                if server.down:
                    raise httpx.ConnectError("no route to the server")
                if server.fault:
                    return httpx.Response(502, json={"error": {"code": "voice_failed", "message": "The cloud voice didn't answer."}})
                if server.lines is None or len(server.asked) <= server.lines:
                    return httpx.Response(200, content=a_wav(), headers={"Content-Type": "audio/wav"})
                return httpx.Response(402, json={"error": {"code": "voice_taste_used", "message": OLD_VOICE_USED, "feature": "cloud_voice"}, "features": server.features})

        monkeypatch.setattr(httpx, "AsyncClient", Client)


@pytest.fixture
def voice(tmp_path, monkeypatch):
    """A studio on a PC signed in to Pyxi on the trial, where nobody has picked a voice,
    wired to an account as the brain wires it, with a pretend voice on the PC."""
    monkeypatch.setenv("PYXI_BETA", "1")
    monkeypatch.setenv("PYXI_OPENROUTER_URL", "https://api.example.com/api/v1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "pyxi_test_token")
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    secretstore.write_json(tmp_path / cloud.FILE, {"url": SERVER, "token": TOKEN, "account": True})
    hub = Hub()
    rec = Recorder(hub)
    acct = Account(tmp_path, hub)
    plan = TasteServer()
    acct.info = {**plan.account(), "mail_access": False}
    taste = Tastes(acct, hub, tmp_path)
    studio = VoiceStudio(VoiceConfig(), tmp_path / "models", tmp_path / "voice.json")
    studio.voice_access = taste.voice_access
    studio.on_voice_refused = taste.voice_refused
    here: list[dict[str, Any]] = []

    async def kokoro(text: str, *, voice: str, speed: float, lang: str) -> Speech:
        here.append({"text": text, "voice": voice})
        return Speech(text=text, wav=b"RIFF-on-this-pc", duration_s=1.0)

    monkeypatch.setattr(studio.kokoro, "synthesize_with", kokoro)
    server = VoiceServer(monkeypatch)

    class V:
        pass

    v = V()
    v.studio, v.rec, v.account, v.here, v.server, v.taste, v.plan = studio, rec, acct, here, server, taste, plan
    return v


async def test_the_trial_hears_every_line_in_googles_voice_with_no_count_and_no_offer(voice):
    assert voice.account.public()["features"]["cloud_voice"] == {"access": "yes"}
    for n in range(40):  # far past the fifteen there used to be
        line = await voice.studio.synthesize(f"Line {n + 1}.")
        assert line.wav[:4] == b"RIFF" and line.wav != b"RIFF-on-this-pc"
    assert len(voice.server.asked) == 40 and voice.here == []
    assert {asked["voice"] for asked in voice.server.asked} == {"Sulafat"}  # nobody picked: Google's warm one
    assert voice.rec.of("taste") == [] and voice.studio.last_error is None
    assert voice.taste.prompt_note() and "voice" not in voice.taste.prompt_note()  # nothing for the model to refuse


async def test_an_older_server_that_refuses_a_line_is_met_quietly(voice, monkeypatch):
    used = {**voice.plan.features(), "cloud_voice": {"access": "no", "why": "taste_used", "message": OLD_VOICE_USED}}
    voice.server.lines, voice.server.features = 1, used
    first = await voice.studio.synthesize("The older server speaks this one.")
    assert first.wav[:4] == b"RIFF" and voice.here == []
    line = await voice.studio.synthesize("And refuses this one.")
    assert line.wav == b"RIFF-on-this-pc" and line.text == "And refuses this one."  # spoken all the same
    assert voice.here == [{"text": "And refuses this one.", "voice": "af_heart"}]
    assert voice.studio.last_error is None and voice.studio.public()["error"] is None  # no banner
    assert voice.rec.of("taste") == []  # and no offer: there is nothing to sell here
    assert voice.account.public()["features"]["cloud_voice"] == {"access": "yes"}  # the account is as it was
    # That server is left alone for a while: the PC's voice speaks with nothing sent.
    await voice.studio.synthesize("A third.")
    await voice.studio.synthesize("A fourth.")
    assert len(voice.server.asked) == 2 and len(voice.here) == 3 and voice.rec.of("taste") == []
    # Later (the server has been brought up to date) Google's voice is asked again.
    voice.studio._rest_until = 0.0
    voice.server.lines = None
    back = await voice.studio.synthesize("Back in a Google voice.")
    assert back.wav[:4] == b"RIFF" and len(voice.server.asked) == 3 and len(voice.here) == 3


async def test_a_real_fault_of_the_cloud_voice_still_says_why(voice):
    voice.server.fault = True
    await voice.studio.synthesize("Here it is.")
    assert "didn't answer" in voice.studio.last_error and voice.rec.of("taste") == []
    assert voice.here == [{"text": "Here it is.", "voice": "af_heart"}]
    # The rest of that reply is in the same voice; the next one asks the server again.
    voice.server.fault = False
    await voice.studio.synthesize("Still the same reply.")
    assert len(voice.server.asked) == 1 and len(voice.here) == 2
    voice.studio._rest_until = 0.0
    assert (await voice.studio.synthesize("And again.")).wav[:4] == b"RIFF"
    assert len(voice.server.asked) == 2 and len(voice.here) == 2


async def test_a_sentence_is_previewed_in_the_voice_asked_for(voice):
    said = "Two new emails from your professor, and one from the library."
    speech = await voice.studio.preview("kokoro", "af_heart", None, said)
    assert speech.wav == b"RIFF-on-this-pc" and speech.text == said
    assert voice.here == [{"text": said, "voice": "af_heart"}] and voice.server.asked == []
    # A long text is cut to a bound; an empty one is the voice's own sample line, as before.
    long = await voice.studio.preview("kokoro", "af_heart", None, "word " * 400)
    assert len(long.text) <= 300
    sample = await voice.studio.preview("kokoro", "af_heart")
    assert sample.text and sample.text != said
    # In a Google voice it is spoken by the server like any line: nothing is held back.
    google = await voice.studio.preview("gemini", "Achird", None, said)
    assert google.wav[:4] == b"RIFF" and google.wav != b"RIFF-on-this-pc"
    assert voice.server.asked[-1]["voice"] == "Achird" and voice.server.asked[-1]["input"] == said
    assert voice.rec.of("taste") == [] and voice.studio.last_error is None
    assert voice.studio.prefs.chosen is False  # hearing a voice is not picking it


def test_the_app_asks_for_a_sentence_and_hears_it_back(settings, monkeypatch):
    brain, _ = make_brain(settings)
    heard: list[Any] = []

    class Studio:
        last_error = None
        engine_name = "studio"

        def public(self) -> dict[str, Any]:
            return {}

        async def preview(self, engine: str, voice: str, speed: Any = None, text: Any = None) -> Speech:
            heard.append((engine, voice, text))
            return Speech(text=text or "sample", wav=b"RIFF", duration_s=1.0)

    monkeypatch.setattr(type(brain), "studio", property(lambda self: Studio()))
    app = create_app(settings, demo=True, brain=brain, key="k")
    with TestClient(app) as client, client.websocket_connect("/ws?key=k") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "voice_preview", "engine": "kokoro", "voice": "af_heart", "text": "Say this one."}))
        while True:
            got = json.loads(ws.receive_text())
            if got["type"] == "voice_preview":
                break
    assert heard == [("kokoro", "af_heart", "Say this one.")]
    assert got["text"] == "Say this one." and got["audio"] and got["error"] is None


def test_the_ids_are_in_the_shape_the_server_takes():
    assert tastes.item_id("integration", "discord") == "integration:discord"
    assert tastes.run_id("rt_abc123", 1764579600.4) == "run:rt:rt_abc123:1764579600"
    odd = tastes.item_id("routine", "Check my mail / every day!")
    assert all(c.isalnum() or c in "-_.:" for c in odd) and 8 <= len(odd) <= 80
