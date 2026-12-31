"""Pyxi's backend: a FastAPI app the desktop shell talks to over one WebSocket."""

from __future__ import annotations

import asyncio
import base64
import gc
import json
import logging
import os
import re
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, get_args

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from pyxi import (
    __version__,
    account,
    booking,
    brainkey,
    cloud,
    files_access,
    knowthem,
    mcpbridge,  # coding tools (Claude Code, Cursor) using Pyxi's eyes and hands
    onboarding,
    plainwords,
)
from pyxi.companion import browsersetup, pricecheck
from pyxi.companion.brain import Brain
from pyxi.config import PyxiSettings
from pyxi.connectors import signin_page
from pyxi.hub import Hub
from pyxi.palace.tracker import PalaceTracker
from pyxi.routines import Days
from pyxi.scenes import TITLES, get_scene
from pyxi.scenes import library as model_library
from pyxi.scenes.object_gallery import OBJECT_GALLERY, OBJECT_TITLES

log = logging.getLogger(__name__)
ROUTINE_DAYS = set(get_args(Days))
_SAFE_NAME = re.compile(r"^[a-f0-9]{12}\.png$")
_LIBRARY_NAME = re.compile(r"^[a-z0-9_]{1,60}\.glb$")

# Who may talk to the brain. It sees the screen, drives the mouse and answers its own "Allow"
# cards, so two checks guard every request:
# - Origin: a web page in the user's browser must never reach it (browsers let any site open a
#   WebSocket to 127.0.0.1). Pyxi's own windows (the built app is file://, the dev servers are on
#   localhost) and local tools that send no Origin at all are let through this one.
# - The launch key (pyxi.brainkey): any program on the PC can connect to 127.0.0.1 and send no
#   Origin, so every request must also carry the key the desktop app made at launch.
APP_ORIGINS = frozenset(
    {
        "file://",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5199",
        "http://127.0.0.1:5199",
    }
)


RESTART = 75  # exit code that asks the desktop app to start the brain again


def origin_allowed(origin: str | None) -> bool:
    extra = {o.strip() for o in os.environ.get("PYXI_ALLOWED_ORIGINS", "").split(",") if o.strip()}
    return origin is None or origin in APP_ORIGINS or origin in extra


# Panel setting keys -> VoicePrefs fields.
VOICE_KEYS = {
    "voice_engine": "engine",
    "voice": "voice",
    "voice_speed": "speed",
    "voice_language": "language",
    "captions": "captions",
    "listen_here": "listen_here",
    "keep_listening": "keep_listening",
}


def key_env(model: str) -> str:
    """Which environment variable holds the key for ``model``."""
    from otto.config import infer_provider

    return {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}.get(
        infer_provider(model), "OPENAI_API_KEY"
    )


def has_key(settings: PyxiSettings) -> bool:
    if settings.local_mode:
        return True
    return bool(os.getenv(key_env(settings.model)))


def create_app(
    settings: PyxiSettings | None = None,
    *,
    demo: bool | None = None,
    brain: Brain | None = None,
    key: str | None = None,
) -> FastAPI:
    settings = settings or PyxiSettings()
    key = key or brainkey.resolve(settings.data_dir)
    hub = brain.hub if brain is not None else Hub()
    demo = (not has_key(settings)) if demo is None else demo
    demo_site = None
    if brain is None:
        llm = otto_llm = None
        if demo:
            from otto.demo_site import DemoSite
            from otto.demo_site.scripted_demo import demo_provider

            from pyxi.demo import DemoLLM

            demo_site = DemoSite().start()
            llm, otto_llm = DemoLLM(demo_site.url + "/apply"), demo_provider()
        brain = Brain(settings, hub, llm=llm, otto_llm=otto_llm)
    ambient: asyncio.Task[None] | None = None
    # The first-run tour (pyxi/onboarding.py). Its "say hello" step answers their first words
    # itself, so the brain hands them over instead of asking the model.
    # It asks for an invite code first only when this PC needs one: not joined, no key of its own.
    tour = onboarding.Tour(
        settings.data_dir,
        brain.memory,
        needs_code=lambda: not cloud.in_beta() and not cloud.had_own_key(),
    )

    async def _tour_hello(text: str, typed: bool = False) -> bool:
        return await onboarding.heard(tour, hub, text, typed=typed)

    def _tour_question(text: str) -> str | None:
        """Their question in the tour's "point me at something" step, with the note that
        keeps its answer short. None: any other moment (and a scripted brain reads no notes)."""
        return None if demo else tour.first_question(text)

    async def _tour_heard(text: str) -> bool:
        return await onboarding.spoken(tour, brain, hub, text, notes=not demo)

    brain.heard_hook = _tour_heard
    # While the tour plays: no plans or warning card on top of it, and the page a sign-in ends
    # on in the browser points back to it.
    brain.account.touring = lambda: tour.active
    signin_page.on_tour = lambda: tour.active
    # Signing in or out changes where every model call goes: the app starts the brain again.
    brain.account.restart = lambda: asyncio.get_running_loop().call_later(0.8, os._exit, RESTART)
    # Google asks a desktop client for its secret with the sign-in code: the one Pyxi ships.
    brain.account.secret_for = lambda client_id: account.desktop_client_secret(
        brain.connectors.google, client_id
    )

    async def _routine_clock() -> None:
        while True:
            await asyncio.sleep(10)  # an alarm rings within ten seconds of its time
            try:
                await brain.run_due_routines()
                await brain.tell_held()
            except Exception:
                log.exception("routine failed")

    async def _prepare_ears() -> None:
        """Have the speech model (and the libraries it needs) on the PC, so the first push-to-talk
        doesn't wait for a download. It isn't loaded until the talk key goes down."""
        try:
            studio = brain.studio
            if studio and studio.wants_bengali():
                await studio.bengali.fetch()  # the Bengali voice, downloaded once (108 MB)
            await asyncio.to_thread(brain.stt.prepare, studio.prefs.language if studio else "en")
        except Exception as exc:  # never block startup on the microphone model
            log.warning("speech model check failed: %s", exc)

    async def _let_go_when_idle() -> None:
        """Speech, voice and OCR models leave memory after a few idle minutes."""
        while True:
            await asyncio.sleep(30)
            try:
                brain.release_idle(settings.voice.unload_after_s)
            except Exception:
                log.exception("releasing idle models failed")

    async def _beta_join(code: str) -> None:
        """An invite code from Settings: get a token, then restart the brain so every model call
        goes through the beta server (the app restarts it when it exits with RESTART)."""
        result = await cloud.join(settings.data_dir, code)
        if result != "ok":
            await hub.emit("beta", ok=False, message=result)
            return
        await hub.emit("beta", ok=True, message="You're in. Pyxi is restarting with the beta…")
        asyncio.get_running_loop().call_later(0.8, os._exit, RESTART)

    async def _beta_leave() -> None:
        """Back to the key on this PC: forget the beta token and restart the brain."""
        cloud.leave(settings.data_dir)
        await hub.emit("beta", ok=True, message="Switching to your own key. Pyxi is restarting…")
        asyncio.get_running_loop().call_later(0.8, os._exit, RESTART)

    async def _fetch_voice() -> None:
        """A fresh install has no voice model yet (about 350 MB): fetch it in the background on
        first run, so nobody has to run `pyxi setup-voice`. Until it's there, the OS voice talks."""
        models = settings.models_dir
        if (models / "kokoro-v1.0.onnx").exists() and (models / "voices-v1.0.bin").exists():
            return
        if os.environ.get("PYXI_AUTO_VOICE", "1") == "0":
            return
        await _voice_pack(started_by_them=False)

    voice_pack: dict[str, Any] = {"busy": False}

    async def _voice_pack(*, repair: bool = False, started_by_them: bool = True) -> None:
        """Download Pyxi's own voice (about 350 MB), or fetch it afresh (``repair``), saying
        how far along it is. The Voice tab's button starts it; so does a first start. One at
        a time: a second press while it runs changes nothing."""
        from pyxi.voice import tts as voice_tts

        if voice_pack["busy"]:
            return
        voice_pack["busy"] = True
        models = settings.models_dir
        now = {"percent": 0}

        async def tell(state: str, percent: int = 0, message: str = "") -> None:
            await hub.emit("voice_pack", state=state, percent=percent, message=message)

        def progress(done: int, total: int) -> None:
            now["percent"] = min(99, int(done * 100 / total))

        async def say_how_far() -> None:
            # In order, and a few times a second at most: never a late "downloading" that
            # lands after "ready" and leaves the button stuck.
            sent = -1
            while True:
                if now["percent"] != sent:
                    sent = now["percent"]
                    await tell("downloading", sent)
                await asyncio.sleep(0.2)

        telling = asyncio.create_task(say_how_far())
        try:
            log.info("downloading the voice model to %s", models)
            studio = brain.studio
            if repair and studio is not None:
                # Windows won't replace a file that is open: let the loaded voice go first.
                studio.kokoro._engine = None
                gc.collect()
            try:
                await voice_tts.download_kokoro(models, force=repair, progress=progress)
            finally:
                telling.cancel()
                await asyncio.gather(telling, return_exceptions=True)
            # The model is only half of it: the libraries that speak it are their own download
            # in the installed app. With that one missing, "ready" was said and the Windows
            # voice went on talking (a fresh install, 24 December).
            await asyncio.to_thread(voice_tts.load_speech_libraries)
            log.info("voice model ready")
            # A line spoken while it was still downloading switched Pyxi to the Windows voice
            # "for good" (tts.FallbackTTS.failed): with the voice here, that is undone, or
            # "the voice is ready" was not true until the next start.
            voice = getattr(brain, "tts", None)
            if getattr(voice, "failed", None) is not None:
                voice.failed = None
            await tell("ready", 100, "Pyxi's voice is ready.")
            await hub.emit("notice", message="Pyxi's voice is ready.")
            if studio is not None:
                await hub.emit(
                    "voice_catalog", catalog=await studio.catalog(), voice=studio.public()
                )
        except Exception as exc:  # offline, the disk is full, or the download host is down
            log.warning("voice model download failed: %s", type(exc).__name__)
            await tell("failed", 0, plainwords.voice_pack_failure(exc))
            if not started_by_them:
                # Nobody is looking at the Voice tab: a card, with the way to try again.
                await brain._notify(
                    "voice-pack",
                    ok=False,
                    title="Pyxi's voice isn't downloaded yet",
                    body=plainwords.VOICE_PACK_LATER,
                )
        finally:
            voice_pack["busy"] = False

    async def _voice_key(msg: dict[str, Any]) -> None:
        """A cloud voice's key from the Voice tab: kept in the protected store, or removed.
        What comes back says how it went and never carries the key."""
        studio = brain.studio
        engine = str(msg.get("engine") or "")
        if studio is None:
            return
        if msg.get("forget"):
            ok, message = True, studio.forget_key(engine)
        else:
            ok, message = await studio.save_key(engine, str(msg.get("key") or ""))
        await hub.emit("voice_key", engine=engine, ok=ok, message=message)
        await hub.emit("voice_catalog", catalog=await studio.catalog(), voice=studio.public())

    async def _on_window(app: str) -> None:
        await brain.emit_pins(app)
        await pricecheck.on_window(brain, app)  # tags go with their page; auto price checks

    def _prepare_eyes() -> None:
        """Load the parts a look at the screen is made of (Windows' UI Automation and its text
        reader), without looking at anything: no window is read and nothing is captured."""
        if sys.platform != "win32":
            return
        try:
            import comtypes.client

            # Windows' UI Automation, as uiautomation loads it on its first use (the slow part).
            comtypes.client.GetModule("UIAutomationCore.dll")

            from pyxi.screen import ocr

            if settings.screen.ocr:
                ocr.available()
        except Exception as exc:  # never in the way of starting
            log.debug("couldn't prepare screen reading: %s", exc)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        nonlocal ambient
        brain.spatial.prune()
        brain.turns.prune(settings.screen.turn_retention_days)
        tracker = PalaceTracker(
            settings.screen,
            brain.screen,
            brain.spatial,
            brain.activity,
            is_busy=lambda: brain.state != "idle",
            on_window=_on_window,
        )
        ambient = asyncio.create_task(tracker.run())
        routines = asyncio.create_task(_routine_clock())
        # Fetch the speech model now if it's missing, so the first push-to-talk is quick.
        # The OS-voice setup used by tests skips it.
        warm = asyncio.create_task(_prepare_ears()) if settings.voice.tts != "client" else None
        idle = asyncio.create_task(_let_go_when_idle())
        voice = asyncio.create_task(_fetch_voice()) if settings.voice.tts == "kokoro" else None
        # Load what a look at the screen needs now, so the first question doesn't wait for it.
        eyes = asyncio.create_task(asyncio.to_thread(_prepare_eyes)) if not demo else None
        yield
        if eyes:
            eyes.cancel()
        if warm:
            warm.cancel()
        if voice:
            voice.cancel()
        ambient.cancel()
        routines.cancel()
        idle.cancel()
        try:  # the brain is closing: no capture outlives it
            await brain.listening.ears.close()
        except Exception:
            log.exception("closing the listening failed")
        await brain.jobs.close_left_open()
        hub.cancel_all()
        if demo_site:
            demo_site.stop()

    app = FastAPI(title="Pyxi", version=__version__, lifespan=lifespan)
    app.state.brain, app.state.hub = brain, hub

    def keyed(headers: Any, query: Any) -> bool:
        return brainkey.matches(key, headers.get(brainkey.HEADER) or query.get(brainkey.QUERY))

    @app.middleware("http")
    async def own_windows_only(request: Request, call_next: Any) -> Any:
        origin = request.headers.get("origin")
        if not origin_allowed(origin):
            return JSONResponse({"detail": "not one of Pyxi's windows"}, status_code=403)
        authorized = keyed(request.headers, request.query_params)
        if request.url.path.startswith(mcpbridge.PREFIX) and not authorized:
            # A coding tool's MCP server (pyxi/mcp_stdio.py): its own key, which opens
            # these routes only, and only while the bridge is on.
            authorized = brainkey.matches(
                mcpbridge.current_key(settings.data_dir), request.headers.get(mcpbridge.HEADER)
            )
        request.state.authorized = authorized
        if request.method == "OPTIONS" and origin:
            response: Any = JSONResponse({})
            response.headers["Access-Control-Allow-Headers"] = brainkey.HEADER
        elif not authorized and request.url.path != "/api/health":
            return JSONResponse({"detail": "missing or wrong launch key"}, status_code=401)
        else:
            response = await call_next(request)
        if origin:  # Pyxi's own pages read these replies (the Memory tab's timeline)
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
        return response

    def hello() -> dict[str, Any]:
        return {
            **brain.public_state(),
            # The beta: joined (models go through the beta server), or could join. Anyone can join,
            # including people with a key of their own (own_key), whose key then sits unused.
            "beta": {
                "joined": cloud.in_beta(),
                "can_join": not cloud.in_beta(),
                "own_key": cloud.had_own_key(),
            },
            # The Pyxi account (pyxi/account.py): signed in or not, the plan, the allowance.
            "account": brain.account.public(),
            "recent": hub.recent(),  # cards and files to open again (recent.py)
            "onboarding": tour.public(),  # is the first-run tour due at this start?
            "version": __version__,
            "demo": demo,
            "gallery": {**TITLES, **OBJECT_TITLES},
        }

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, Any]:
        # Open to any local caller, so a starting app can tell "a brain is on this port" from
        # "it's my brain" (authorized: it sent this brain's key).
        return {"ok": True, "version": __version__, "authorized": request.state.authorized}

    @app.post("/api/quit")
    async def quit_brain() -> dict[str, Any]:
        """A newer app asks an older brain to make way (see ensureBrain in the desktop app)."""
        asyncio.get_running_loop().call_later(0.2, os._exit, 0)
        return {"ok": True}

    @app.post("/api/stop")
    async def stop_everything() -> dict[str, Any]:
        """The desktop app's "Stop everything" hotkey and tray item (needs the launch key)."""
        return {"ok": True, "message": await brain.stop_everything()}

    @app.post("/api/listen/{what}")
    async def listen(what: str) -> dict[str, Any]:
        """The tray menu's "Take meeting notes" and "Live captions": each press turns it on,
        or off when it is on (needs the launch key, like every request)."""
        if what not in ("meeting", "captions"):
            raise HTTPException(404)
        await brain.listening.on_message({"type": "listen", "what": what, "action": "toggle"})
        return {"ok": True, **brain.listening.public()}

    @app.get("/api/mcp/look")
    async def mcp_look() -> dict[str, Any]:
        return await mcpbridge.look(brain)

    @app.get("/api/mcp/screenshot")
    async def mcp_screenshot() -> dict[str, Any]:
        return await mcpbridge.screenshot(brain)

    @app.post("/api/mcp/point")
    async def mcp_point(body: dict[str, Any]) -> dict[str, Any]:
        return await mcpbridge.point(brain, str(body.get("name", "")))

    @app.post("/api/mcp/do")
    async def mcp_do(body: dict[str, Any]) -> dict[str, Any]:
        return await mcpbridge.do(brain, str(body.get("request", "")), str(body.get("client", "")))

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        return hello()

    @app.get("/api/turns")
    async def turns(limit: int = 30) -> list[dict[str, Any]]:
        return brain.turns.recent(limit)

    @app.get("/api/beta")
    async def beta() -> dict[str, Any]:
        return {"joined": cloud.in_beta(), "allowance": await cloud.allowance(settings.data_dir)}

    @app.get("/api/timeline")
    async def timeline(limit: int = 40) -> list[dict[str, Any]]:
        return brain.spatial.timeline(limit)

    @app.get("/api/activity")
    async def activity(minutes: float = 120) -> list[dict[str, Any]]:
        return [
            {**e.__dict__, "headline": e.headline()} for e in brain.activity.recent(minutes, 200)
        ]

    @app.get("/api/scene/{name}")
    async def scene(name: str) -> dict[str, Any]:
        try:
            return get_scene(name).model_dump(by_alias=True, mode="json")
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/library/{name}")
    async def library_model(name: str) -> FileResponse:
        """A real 3D model from the library (downloaded into the data folder when first used)."""
        # Asked for by model id ("concept_car.glb"); the file on disk may carry a version.
        model = model_library.get(name[:-4]) if _LIBRARY_NAME.match(name) else None
        path = settings.library_dir / (model.file if model else name)
        if not _LIBRARY_NAME.match(name) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="model/gltf-binary")

    @app.get("/crops/{name}")
    async def crop(name: str) -> FileResponse:
        path = settings.crops_dir / name
        if not _SAFE_NAME.match(name) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path)

    @app.get("/file")
    async def file(path: str) -> FileResponse:
        target = Path(path).resolve()
        # Pictures Pyxi saved (walkthrough steps) only: never its tokens, keys or databases.
        if (
            not target.is_relative_to(settings.data_dir.resolve())
            or target.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")
            or not target.is_file()
        ):
            raise HTTPException(404)
        return FileResponse(target)

    def _can_sign_in() -> set[str]:
        """The accounts with a sign-in page that are on offer on this PC (LinkedIn only where
        its developer set-up is present: nobody is sent to a page that cannot work)."""
        return {c.id for c in brain.connectors.shown()} & {"google", "linkedin"}

    async def _connect(service: str) -> None:
        """Run the service's browser sign-in (it opens on this PC) and report back."""
        connector = getattr(brain.connectors, service)
        # A connection beyond Google comes off the plan's taste first (pyxi/tastes.py): one
        # connection, for 48 hours. Refused, no sign-in page opens. Google is never asked about.
        if service != "google" and (line := await brain._integration_gate(connector, "connect")):
            await hub.emit("connectors", connectors=brain.connectors.statuses(), message=line)
            await hub.emit("notice", message=line)
            return
        try:
            who = await asyncio.to_thread(connector.sign_in)
            # Google's name says Gmail only when the mailbox was granted (shown_name).
            shown = getattr(connector, "shown_name", None)
            message = f"Connected {shown() if callable(shown) else connector.name} as {who}."
        except Exception as exc:
            # Why, and what to press: never the sign-in library's own error (a cancelled
            # Google sign-in read "(access_denied) ..." and LinkedIn's printed its whole reply).
            log.warning("connecting %s failed: %s", connector.name, type(exc).__name__)
            message = plainwords.connect_failure(connector.name.split(" (")[0], exc)
        await hub.emit("connectors", connectors=brain.connectors.statuses(), message=message)
        # Also by the notch: the sign-in may have been started from a card, with Settings shut.
        again = " Ask me again now." if message.startswith("Connected") else ""
        await hub.emit("notice", message=message + again)

    async def _preview(msg: dict[str, Any]) -> None:
        """Speak a sample line in a voice without changing the setting (the voice picker), or
        the sentence the app gives as ``text``."""
        studio = brain.studio
        if studio is None:
            return
        engine, voice = str(msg.get("engine", "kokoro")), str(msg.get("voice", ""))
        text = msg.get("text") if isinstance(msg.get("text"), str) else None
        speech = await studio.preview(engine, voice, msg.get("speed"), text)
        await hub.emit(
            "voice_preview",
            engine=engine,
            voice=voice,
            text=speech.text,
            audio=base64.b64encode(speech.wav).decode() if speech.wav else None,
            error=studio.last_error,
        )

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        if not origin_allowed(socket.headers.get("origin")):
            log.warning("refused a connection from %s", socket.headers.get("origin"))
            await socket.close(code=1008)
            return
        if not keyed(socket.headers, socket.query_params):
            log.warning("refused a connection without the launch key")
            await socket.close(code=1008)
            return
        await socket.accept()
        cid = hub.connect(socket.send_text)
        await socket.send_text(json.dumps({"type": "hello", **hello()}, default=str))
        if brain.listening.active():  # a window that opens while Pyxi listens shows the sign
            await socket.send_text(
                json.dumps({"type": "listening", **brain.listening.public()}, default=str)
            )
        try:
            while True:
                msg = json.loads(await socket.receive_text())
                await handle(msg)
        except WebSocketDisconnect:
            pass
        finally:
            hub.disconnect(cid)

    # Pyxi in your browser (pyxi/browserlink.py): the extension's own socket. The launch key
    # isn't asked for here, since an extension can't know it. Instead the connection must come
    # from this PC, from a browser extension, and from one that was paired with a code.
    @app.websocket("/ws/browser")
    async def ws_browser(socket: WebSocket) -> None:
        await brain.browser.serve(socket)

    @app.post("/api/browser/pair")
    async def browser_pair() -> dict[str, Any]:
        """A pairing code for the extension, for local tools (needs the launch key). The
        desktop app asks over its socket instead ("browser_pair")."""
        return brain.browser.new_code()

    async def _e2e_card() -> None:
        """End-to-end tests only (demo mode with PYXI_E2E=1): a harmless Allow card, so a test can
        answer it in the real overlay. The answer is broadcast back."""
        value = await hub.request(
            "confirm", timeout=120, job_id="", agent="Pyxi", action="E2E check", reason="Test card."
        )
        await hub.emit("e2e_answer", value=value)

    async def handle(msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "e2e_card" and demo and os.environ.get("PYXI_E2E") == "1":
            brain._spawn(_e2e_card())
        elif kind == "onboarding":
            try:
                await onboarding.handle(tour, brain, hub, msg)
            except Exception:  # the tour never gets in the way of the app: end it, try next start
                log.exception("the first-run tour failed")
                tour.finish("failed")
                await hub.emit("onboarding", event="ended", how="failed")
        elif kind == "text" and msg.get("text", "").strip() and await _tour_hello(msg["text"], typed=True):
            pass  # typed instead of spoken, in the tour's "say hello" step
        elif kind == "text" and msg.get("text", "").strip():
            # A picture dropped or pasted into the chat box comes with the words.
            from pyxi.companion import photomodel

            picture, problem = await photomodel.from_chat(msg.get("picture"))
            words = msg["text"].strip()
            # Typed instead of spoken, in the tour's "point me at something" step.
            if (asked := _tour_question(words)) is not None:
                brain._spawn(
                    onboarding.first_turn(
                        brain, asked, words, picture=picture, picture_problem=problem
                    )
                )
            else:
                brain._spawn(
                    brain.turn(words, picture=picture, picture_problem=problem)
                )
        elif kind == "own_tab" and msg.get("job_id"):
            # "Do it in my browser" on the card of a job a site turned Scout away from.
            brain._spawn(brain.in_own_tab(str(msg["job_id"])))
        elif kind == "retry" and msg.get("job_id"):
            # Try again on a failure card: the brain runs what that card stands for, once.
            brain._spawn(brain.retry(str(msg["job_id"])))
        elif kind == "ptt_start":
            brain.begin_listening(hands_free=bool(msg.get("hands_free")))
        elif kind == "look_ahead":
            brain.look_ahead()
        elif kind == "profile_get":
            await hub.emit("profile", profile=booking.load(settings.data_dir))
        elif kind == "profile_save" and isinstance(msg.get("profile"), dict):
            saved = booking.save(settings.data_dir, msg["profile"])
            await hub.emit("profile", profile=saved, saved=True)
        elif kind == "shopping_get":
            await hub.emit("shopping", **pricecheck.load(settings.data_dir))
        elif kind == "shopping_save":
            await hub.emit("shopping", **pricecheck.save(settings.data_dir, msg))
        elif kind in ("memories_get", "memory_forget", "memories_wipe"):
            if kind == "memory_forget":
                brain.forget_memory(
                    str(msg.get("store") or "pyxi"),
                    str(msg.get("scope") or ""),
                    str(msg.get("key") or ""),
                )
            elif kind == "memories_wipe":

                async def _wipe() -> None:
                    await hub.emit("notice", message=await brain.wipe_everything())
                    await hub.emit("memories", memories=brain.memories_public())

                brain._spawn(_wipe())
            await hub.emit("memories", memories=brain.memories_public())
        elif kind == "get_to_know":  # the button in the Memory tab

            async def _know() -> None:
                if line := await knowthem.get_to_know(brain):
                    await hub.emit("notice", message=line)

            brain._spawn(_know())
        elif kind in ("audit_get", "audit_undo"):
            if kind == "audit_undo" and msg.get("id"):
                done = await asyncio.to_thread(brain.audit.undo, str(msg["id"]))
                await hub.emit("notice", message=done)
            await hub.emit("audit", entries=brain.audit.recent(200))
        elif kind in ("grants_get", "grant_revoke"):
            from pyxi import grants

            if kind == "grant_revoke":
                grants.revoke(settings.data_dir, str(msg.get("kind") or ""))
            await hub.emit("grants", grants=grants.public(settings.data_dir))
        elif kind in ("private_apps_get", "private_apps_save"):
            from pyxi.screen import private_apps

            apps = (
                private_apps.save(settings.data_dir, msg.get("apps"))
                if kind == "private_apps_save"
                else private_apps.load(settings.data_dir)
            )
            if hasattr(brain.screen, "set_private_apps"):
                brain.screen.set_private_apps(apps)
            await hub.emit("private_apps", apps=apps, built_in=private_apps.BUILT_IN)
        elif kind == "browser_setup":  # Settings, "Set it up for me" / "Add to Firefox"
            browsersetup.start(brain, str(msg.get("browser") or ""))  # their own press
        elif kind in ("browser_get", "browser_pair", "browser_forget", "browser_site_revoke"):
            # Settings, "Connect your browser": a pairing code, unpair, the sites Pyxi may act on.
            link, extra = brain.browser, {}
            if kind == "browser_get":
                brain._spawn(browsersetup.look_up_addon(brain))  # is there an add-on to link to?
            if kind == "browser_pair":
                extra = link.new_code()
            elif kind == "browser_forget":
                link.forget(str(msg.get("id") or ""))
            elif kind == "browser_site_revoke":
                link.revoke_site(str(msg.get("host") or ""))
            await hub.emit("browser", **link.public(), **browsersetup.public(brain), **extra)
        elif kind == "file_access_get":
            await hub.emit("file_access", **files_access.load(settings.data_dir).public())
        elif kind == "file_access_save":
            access = files_access.load(settings.data_dir)
            access.enabled = bool(msg.get("enabled"))
            access.asked = True  # they've decided in Settings: no consent card needed
            if isinstance(msg.get("folders"), list):
                access.folders = [str(f) for f in msg["folders"]]
            saved = files_access.save(settings.data_dir, access)
            await hub.emit("file_access", **saved.public())
        elif kind in ("libreoffice_get", "libreoffice_set"):
            from pyxi.agents import libreoffice

            converter = brain.jobs.converter()
            if kind == "libreoffice_set":
                allowed = bool(msg.get("allowed"))
                libreoffice.save_choice(settings.data_dir, libreoffice.Choice(True, allowed))
                if allowed:
                    converter.start()  # downloads in the background; progress comes as events
            choice = libreoffice.load_choice(settings.data_dir)
            await hub.emit("libreoffice", **converter.status.public(), **vars(choice))
        elif kind == "beta_join" and str(msg.get("code") or "").strip():
            brain._spawn(_beta_join(str(msg["code"])))
        elif kind == "beta_leave" and cloud.in_beta():
            brain._spawn(_beta_leave())
        elif kind == "account":  # sign in or out, plans, "how much is left?" (pyxi/account.py)
            brain._spawn(brain.account.on_message(msg))
        elif kind == "audio" and msg.get("data"):
            brain._spawn(
                brain.hear(base64.b64decode(msg["data"]), hands_free=bool(msg.get("hands_free")))
            )
        elif kind == "hands_free":  # the session's Stop, or two minutes with nothing for Pyxi
            brain._spawn(brain.hands_free(bool(msg.get("on"))))
        elif kind == "dictating" or (kind == "dictate" and not msg.get("data")):
            # The dictation keys went down, or came up with nothing to type.
            brain.dictating(kind == "dictating" and bool(msg.get("on")), here=bool(msg.get("here")))
        elif kind == "dictate" and msg.get("data"):
            # Their Settings switches. "polish": one quick model call on a long dictation.
            # "here": written down on this PC (the quickest), not by the cloud listener.
            brain._spawn(
                brain.dictate(
                    base64.b64decode(msg["data"]),
                    polish=bool(msg.get("polish")),
                    here=bool(msg.get("here")),
                )
            )
        elif kind == "dictate_cancel":  # Esc, or Cancel on the sign, while it was written down
            brain.cancel_dictation()
        elif kind == "ptt_cancel":
            brain._prefetch = None
            brain._release_hands()  # they let go without a word: the mouse work carries on
            await brain.set_state("idle")
            brain._spawn(brain.nothing_more())  # and so does a request cut off for it
        elif kind == "interrupt":
            brain.interrupt()
        elif kind == "object_closed":
            brain.object_closed(by_them=bool(msg.get("by_them", True)))
        elif kind == "show_again" and msg.get("id"):  # a card or file from Chat's "Recent"
            await hub.show_again(str(msg["id"]))
        elif kind == "quiz":  # a press on the quiz card
            from pyxi.companion import quizcard

            brain._spawn(quizcard.on_message(brain, msg))
        elif kind == "stop_everything":
            await brain.stop_everything()
        elif kind == "listen":
            # The sign's Stop, the caption bar's own buttons, the tray menu: their own press.
            brain._spawn(brain.listening.on_message(msg))
        elif kind == "answer":
            from pyxi import hands

            if hands.recently_acted():
                # Pyxi's own hands were moving: this "click" may be its own. Pyxi never
                # approves its own cards, so the card stays until the user answers it.
                log.warning("ignored a card answer during Pyxi's own mouse or keyboard input")
                await hub.emit(
                    "error",
                    message="Pyxi was using the mouse just then, so that didn't count. "
                    "Answer the card yourself.",
                )
                return
            hub.resolve(msg.get("request_id", ""), msg.get("value"))
        elif kind == "job_control":
            job = brain.jobs.jobs.get(msg.get("job_id", ""))
            if not brain.jobs.control(msg.get("job_id", ""), msg.get("action", ""), msg.get("text", "")) and job is not None:
                # Never a button that does nothing: the pill is put right, or they are told.
                if job.status in ("queued", "running"):
                    what = "be stopped now" if msg.get("action") == "stop" else "take changes while it works"
                    await hub.emit("notice", message=f"{job.agent_name} can't {what}. It finishes on its own in a moment.")
                else:
                    await hub.emit("job", job=job.model_dump(mode="json"))
        elif kind == "show_scene":
            name = msg.get("name", "pyxi")
            if name in OBJECT_GALLERY:
                await brain.show_object(OBJECT_GALLERY[name](), restart=True)
            else:
                await brain.show_scene(get_scene(name))
        elif kind == "routines":
            await hub.emit("routines", routines=brain.routines.public())
        elif kind == "routine_delete" and msg.get("id"):
            brain.routines.remove(str(msg["id"]))
            await hub.emit("routines", routines=brain.routines.public())
        elif kind == "routine_add" and str(msg.get("task") or "").strip():
            # The Routines tab's own form: what, which days, what time (or every N minutes).
            days = [d for d in msg.get("days") or [] if d in ROUTINE_DAYS] or ["every day"]
            every = msg.get("every_minutes")
            # One more routine of theirs: the plan is asked first (pyxi/tastes.py). Refused,
            # nothing is saved and they read the server's sentence.
            from pyxi.routines import new_id

            rid = new_id()
            if line := await brain.routine_claim(rid, str(msg["task"])):
                await hub.emit("routines", routines=brain.routines.public())
                await hub.emit("notice", message=line)
                return
            brain.routines.add(
                str(msg["task"]),
                id=rid,
                days=days,
                time=None if every else str(msg.get("time") or "09:00"),
                every_minutes=int(every) if every else None,
            )
            await hub.emit("routines", routines=brain.routines.public())
        elif kind == "routine_toggle" and msg.get("id"):
            for r in brain.routines.items:
                if r.id == msg["id"]:
                    r.enabled = bool(msg.get("enabled"))
                    if r.enabled:
                        r.next_run = r.compute_next(datetime.now())
                    brain.routines.save()
            await hub.emit("routines", routines=brain.routines.public())
        elif kind == "routine_run" and msg.get("id"):
            r = next((r for r in brain.routines.items if r.id == msg["id"]), None)
            if r is not None and r.kind == "turn":
                brain._spawn(brain.run_routine_now(r))  # a run like any other: asked, then run
        elif kind == "connectors":
            await hub.emit("connectors", connectors=brain.connectors.statuses())
        elif kind == "connect" and msg.get("id") in _can_sign_in():
            brain._spawn(_connect(str(msg["id"])))
        elif kind == "disconnect" and msg.get("id") in _can_sign_in():
            getattr(brain.connectors, str(msg["id"])).disconnect()
            await hub.emit("connectors", connectors=brain.connectors.statuses())
        elif kind == "guide_clicked":
            how = str(msg.get("how") or "clicked")
            brain._spawn(
                brain.guide_clicked(
                    how if how in ("clicked", "done", "elsewhere", "within") else "clicked"
                )
            )
        elif kind == "guide_cancel":
            brain._guide = None
        elif kind == "voice_catalog" and brain.studio:
            await hub.emit(
                "voice_catalog", catalog=await brain.studio.catalog(), voice=brain.studio.public()
            )
        elif kind == "voice_preview" and brain.studio:
            brain._spawn(_preview(msg))
        elif kind == "voice_pack":  # the Voice tab's Download (or Download again) button
            brain._spawn(_voice_pack(repair=bool(msg.get("repair"))))
        elif kind == "voice_key" and brain.studio:
            brain._spawn(_voice_key(msg))
        elif kind == "palace_seek" and msg.get("snapshot_id"):
            brain._spawn(brain.time_travel("", snapshot_id=int(msg["snapshot_id"])))
        elif kind == "time_travel":
            brain._spawn(brain.time_travel(msg.get("query", ""), msg.get("when", "")))
        elif kind == "walkthrough":
            brain._spawn(brain.start_walkthrough(msg.get("job_id")))
        elif kind == "clear":
            await hub.emit("clear")
        elif kind == "notice" and msg.get("message"):
            await hub.emit("error", message=str(msg["message"])[:400])
        elif kind == "agent_create":
            brain.registry.create(
                msg["name"],
                msg.get("role", "browser"),
                msg.get("persona", ""),
                **({"voice": msg["voice"]} if msg.get("voice") else {}),
            )
            await hub.emit("agents", agents=[a.model_dump() for a in brain.registry.all()])
        elif kind == "agent_delete":
            brain.registry.delete(msg.get("id", ""))
            await hub.emit("agents", agents=[a.model_dump() for a in brain.registry.all()])
        elif kind == "set":
            key, value = msg.get("key"), msg.get("value")
            if key == "privacy_paused":
                brain.screen.paused = bool(value)
            elif key == "ambient_memory":
                settings.screen.ambient_memory = bool(value)
            elif key == "jobs_headed":
                brain.jobs.headed = bool(value)
            elif key == "keep_screenshots":
                settings.screen.keep_screenshots = bool(value)
                brain.spatial.thumbs_dir = settings.palace_dir if value else None
            elif key == "overlay_in_capture":
                brain.overlay_in_capture = bool(value)
            elif key in VOICE_KEYS and brain.studio:
                brain.studio.update(**{VOICE_KEYS[key]: value})
            elif key == "forget_screen":
                brain.spatial.forget_all()
                brain.activity.forget_all()
            await hub.emit("settings", **brain.public_state())

    return app
