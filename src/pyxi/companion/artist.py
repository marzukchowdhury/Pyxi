"""``draw_picture``: anything they ask Pyxi to draw, in Paint, as they watch.

The picture is made by the studio (pyxi/studio) and grows in a new Paint window, stage by stage
(pyxi/studio/canvas.py). It is one short job in the background: they can talk, or stop it with
"stop", Esc or the Stop key, and what is on the canvas by then stays theirs. The last picture's
own parts are kept, so "make the roof red" changes the roof and nothing else, and "the angle is
wrong, I can't see it properly" walks round the same scene. They are kept on this PC for the last
few pictures, so that holds for the one they are looking at, and after Pyxi was restarted.

A person is sketched from a photo of them instead (companion/portrait.py, studio/pencil.py): a
model asked for a face makes one up, and it is nobody's.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from otto.llm.base import ToolSpec

from pyxi import studio
from pyxi.companion import portrait
from pyxi.scenes import photo
from pyxi.stream_llm import StreamingChat
from pyxi.studio import canvas, pencil
from pyxi.studio.page import SIZE
from pyxi.studio.reveal import Performer

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

SPEC = ToolSpec(
    name="draw_picture",
    description=(
        "Draw a real picture for them, in 2D or full 3D with light, shadow and materials, in Paint as they "
        "watch (sketched and painted in front of them from about 5 seconds, finished in 15 to 25): anything at all, from a chess board or "
        "a sports car to a dragon, a portrait, a city or a logo. Always this for 'draw X in Paint' and for "
        "'draw me X', 'paint X', 'make a picture of X' when the picture itself is what they want; never "
        "use_computer for drawing, and nothing to allow first. It opens its own new window, so a drawing "
        "they have open is safe. An explanation drawn on screen ('draw me how a pump works') is sketch_diagram "
        "or draw_diagram, and a 3D model they can turn and take apart is build_3d_model. To alter the picture "
        "you drew last ('make the roof red', 'add a moon', 'now at night'), give `change`. To see a 3D picture you "
        "drew from another angle ('rotate it', 'turn it', 'the angle is wrong', 'I can't see it properly', 'from the "
        "top', 'show me the other side', 'closer'), give `view`: the same scene is drawn again from there in a few "
        "seconds. Never use_computer for that: Paint's own Rotate only tilts the flat picture. "
        "A real person is always sketched from a photo, in pencil, and it looks like them: someone well "
        "known by `person`; anyone else, a pet, or 'sketch this picture' by `photo`. Someone they know with no photo "
        "given: ask for one in one short line and don't call this. Say one short "
        "line, such as 'Watch Paint.', and don't describe a picture you haven't seen."
    ),
    parameters={
        "type": "object",
        "properties": {
            "what": {
                "type": "string",
                "description": "The picture, in their words with everything they said about it (subject, 3D or "
                "flat, style, colours, mood, setting). Don't invent details they didn't give.",
            },
            "name": {"type": "string", "description": "Two or three words to name the file: 'Chess board'."},
            "change": {"type": "string", "description": "What to alter in the last picture. Leave out for a new one."},
            "view": {
                "type": "object",
                "description": "Where to see the 3D picture you drew from now. Look at it first and choose what "
                "shows them what they asked to see. When they only say that the angle is wrong or that they can't "
                "see it properly: height 45, and a turn only if its face is turned away.",
                "properties": {
                    "turn": {
                        "type": "number",
                        "description": "Degrees to walk round it to the right from here: 90 its right side, 180 "
                        "the back, -45 a bit from the left. 0 to stay on this side.",
                    },
                    "height": {
                        "type": "number",
                        "description": "Degrees above level to look from: 0 straight on, 20 low, 45 well above, "
                        "85 from the top.",
                    },
                    "closer": {"type": "number", "description": "1.5 is closer, 0.7 further away. Leave out for the same."},
                },
            },
            "photo": {
                "type": "string",
                "enum": ["attached", "screen", "file"],
                "description": "A pencil sketch of a photo of theirs: the one in the chat box, the one on "
                "their screen, or a picture file (then give `file`).",
            },
            "file": {"type": "string", "description": "The picture file's name or path, as they said it."},
            "person": {
                "type": "string",
                "description": "Only somebody famous enough for their own Wikipedia article, alive or not: "
                "their full name as that article has it, 'Albert Einstein'. Never for someone they know.",
            },
            "where": {
                "type": "string",
                "enum": ["paint", "here"],
                "description": "'here' puts the finished picture in at their cursor in the app in front (a "
                "document, a slide, Photoshop) when they ask for that; otherwise paint.",
            },
        },
        "required": ["what", "name"],
    },
)
TOOLS = {SPEC.name}


def _open(path: Path) -> None:
    """Replaced in tests."""
    from pyxi.companion import paperwork

    paperwork.open_path(path)


KEPT = 12  # pictures whose parts are kept, the newest


def _shelf(brain: Brain) -> Path | None:
    home = getattr(getattr(brain, "settings", None), "data_dir", None)
    return Path(home) / "drawings" if home else None


def keep(brain: Brain, path: Path, pic: studio.Drawing) -> None:
    """A picture's parts, so it can be changed or turned later (kept on this PC)."""
    shelf = _shelf(brain)
    if shelf is None:
        return
    try:
        shelf.mkdir(parents=True, exist_ok=True)
        (shelf / f"{path.stem}.json").write_text(
            json.dumps({"what": pic.what, "parts": pic.parts, "view": pic.view, "file": str(path)}), encoding="utf-8"
        )
        for old in sorted(shelf.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[KEPT:]:
            old.unlink(missing_ok=True)
    except OSError as exc:
        log.info("the picture's parts weren't kept: %s", exc)


def _kept(brain: Brain, stem: str) -> studio.Drawing | None:
    shelf = _shelf(brain)
    if shelf is None or not stem or re.search(r'[\\/:*?"<>|]', stem):
        return None
    try:
        got = json.loads((shelf / f"{stem}.json").read_text(encoding="utf-8"))
        file = Path(got["file"])
        return studio.Drawing(str(got["what"]), dict(got["parts"]), file.read_bytes() if file.exists() else b"", dict(got.get("view") or {}))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def in_front(brain: Brain) -> studio.Drawing | None:
    """The picture of Pyxi's own that they are looking at: Paint's title is its file's name."""
    window = getattr(getattr(brain, "_ctx", None), "window", None)
    m = re.match(r"\*?(.+?)(?:\.png)? [-\u2013] Paint$", str(getattr(window, "title", "") or ""))
    return _kept(brain, m.group(1)) if m else None


def _last(brain: Brain) -> studio.Drawing | None:
    """The picture "it" is: the one in front of them, else the one drawn last."""
    if (seen := in_front(brain)) is not None:
        return seen
    if (last := getattr(brain, "_drawing", None)) is not None:
        return last
    shelf = _shelf(brain)
    try:
        newest = max(shelf.glob("*.json"), key=lambda p: p.stat().st_mtime, default=None) if shelf else None
    except OSError:
        return None
    return _kept(brain, newest.stem) if newest else None


# Asked to see it from elsewhere, and asked to turn the flat picture itself.
_OTHER_SIDE = re.compile(
    r"(?i)\b(?:rotat\w*|turn(?:ed|ing)?|spin|angles?|tilt\w*|view(?:point)?|perspective|camera|"
    r"(?:other|left|right|back|front|top|under)[ -]?side|from (?:the )?(?:top|above|front|back|side|left|right|behind|below)|"
    r"(?:can'?t|cannot|don'?t|so i can) (?:really )?see)\b"
)
_FLAT = re.compile(r"(?i)\bflip\b|\bmirror\w*\b|\bupside down\b|\b(?:90|180|270)\b|\b(?:portrait|landscape) (?:mode|orientation)\b")


def not_by_mouse(brain: Brain, words: str) -> str | None:
    """use_computer sent to turn a 3D picture of Pyxi's own in Paint: sent back once a turn."""
    calls = getattr(brain, "_calls", None)
    if calls is not None and getattr(brain, "_turn_sent_back", None) is calls:
        return None
    if not _OTHER_SIDE.search(words) or _FLAT.search(words):
        return None
    pic = in_front(brain)
    if pic is None or not pic.solid:
        return None
    brain._turn_sent_back = calls
    return (
        "use_computer: not started. That is your own 3D drawing, and they want to see it from another angle. Paint can "
        "only tilt the flat picture, which makes it worse. Call draw_picture with `view` now (the same scene is drawn "
        "again from there). No new line of your own first."
    )


def _where_from(raw: Any) -> dict[str, float] | None:
    if not isinstance(raw, dict):
        return None
    out: dict[str, float] = {}
    for key, low, high in (("turn", -360.0, 360.0), ("height", -20.0, 88.0), ("closer", 0.4, 3.0)):
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
            out[key] = min(high, max(low, float(value)))
    if out.get("closer", 1.0) == 1.0:
        out.pop("closer", None)
    if not out.get("turn") and "height" not in out and "closer" not in out:
        out = {"height": 45.0}  # "the angle is wrong", with nothing said of which: more of it seen
    return out


def _view_words(view: dict[str, float]) -> str:
    said = []
    if turn := view.get("turn"):
        side = "right" if turn > 0 else "left"
        said.append("from behind" if abs(turn) in range(150, 211) else f"from {abs(turn):.0f} degrees further to the {side}")
    if (height := view.get("height")) is not None:
        said.append("straight from above" if height >= 75 else "from well above" if height >= 35 else "from a little above" if height >= 10 else "straight on, at its own level" if height >= -5 else "from below")
    if closer := view.get("closer"):
        said.append("from closer" if closer > 1 else "from further away")
    return ", ".join(said)


def _about_it(last: studio.Drawing, args: dict[str, Any]) -> bool:
    """The view is for the picture that is there, not for a new one ("draw a car from above")."""
    said = {w for w in re.findall(r"[a-z]{3,}", f"{args.get('what') or ''} {args.get('name') or ''}".lower())} - _LITTLE
    return not said or bool(said & set(re.findall(r"[a-z]{3,}", last.what.lower())))


_LITTLE = {"the", "and", "with", "from", "same", "view", "angle", "picture", "drawing", "scene", "seen", "shown", "above", "side", "front", "back", "top", "wooden"}


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    what, change = str(args.get("what") or "").strip()[:1500], str(args.get("change") or "").strip()[:600]
    last = _last(brain)
    view = _where_from(args.get("view"))
    if view is not None and (last is None or not _about_it(last, args)):
        what, view = f"{what}, seen {_view_words(view)}".strip(", "), None
    elif view is not None and not last.solid:
        # A painting has no other side: it is painted again, seen from there.
        change, view = ". ".join(x for x in (change, f"Show it {_view_words(view)}") if x), None
    if view is not None:
        what = last.what
    if change and last is None:
        what, change = f"{what}. {change}".strip(". "), ""
    if not what and last is not None:
        what = last.what
    if not what:
        return "draw_picture: say what to draw."
    running = getattr(brain, "_drawing_task", None)
    if running is not None and not running.done():
        return "draw_picture: you're still drawing the last picture; it takes a few seconds more. Say so."
    into = brain._paste_target() if args.get("where") == "here" else None
    sketch = None
    if not change and view is None:
        sketch = await portrait.source(brain, args)
        if isinstance(sketch, str):
            return sketch
    whole = not (args.get("person") or re.search(r"\b(portrait|face|head)\b", what, re.I))
    task = asyncio.ensure_future(_draw(brain, what, str(args.get("name") or what), change, last, into, sketch, whole, view))
    brain._drawing_task = task
    brain._bg.add(task)  # Stop everything ends it with the rest
    task.add_done_callback(brain._bg.discard)
    task.add_done_callback(_ended)
    return None


def _ended(task: asyncio.Task[Any]) -> None:
    if not task.cancelled() and (exc := task.exception()):
        log.error("draw_picture failed", exc_info=exc)


def stop(brain: Brain) -> None:
    task = getattr(brain, "_drawing_task", None)
    if task is not None and not task.done():
        task.cancel()


_IN_PENCIL = " (A pencil sketch: graphite lines and hatching on off-white paper, no colour at all.)"
_MOMENTS = (10, 11, 11, 9, 7)  # how long each stage of a sketch takes: about nine seconds in all


async def _sketched(picture: photo.Picture, performer: Any, status: Any, portrait_only: bool) -> bytes:
    """A photo drawn in pencil, a stage at a time."""
    await status("Looking at the photo")
    pages = await asyncio.to_thread(pencil.stages, picture.image, SIZE, portrait=portrait_only)

    def png(page: Any) -> bytes:
        buf = io.BytesIO()
        page.save(buf, "PNG", compress_level=1)
        return buf.getvalue()

    done = await asyncio.gather(*(asyncio.to_thread(png, p) for p in pages))
    if performer is not None:
        performer.add(await asyncio.to_thread(canvas.blank, SIZE, pencil.PAPER), plain=True)
        for stage, n in zip(done, _MOMENTS, strict=True):
            performer.add(stage, pencil=n)
    await status("Sketching")
    return done[-1]


def _artist(brain: Brain) -> Any:
    settings = brain.settings
    if settings.local_mode or not settings.model_3d:
        return brain.llm
    return StreamingChat(settings.model_studio or settings.model_3d, reasoning={"effort": settings.effort_3d})


async def _draw(
    brain: Brain, what: str, name: str, change: str, last: studio.Drawing | None, into: int | None,
    sketch: tuple[photo.Picture, str] | None = None, whole: bool = True, view: dict[str, float] | None = None,
) -> None:
    t0 = time.monotonic()
    seen = _view_words(view) if view is not None else ""
    job = await brain.jobs.track(
        "Pyxi", f"Show the picture {seen}" if view is not None and not change else f"Change the picture: {change}" if change else f"Draw {what}"
    )
    brain.jobs.stops_with(job)
    path: Path | None = None
    easel: canvas.Easel | None = None
    opening: asyncio.Future[bool] | None = None
    performer: Performer | None = None
    latest = b""
    spent = 0.0

    async def status(message: str) -> None:
        await brain.hub.emit("job_event", job_id=job.id, agent="Pyxi", event="status", data={"message": message})

    async def finished(png: bytes) -> bool:
        """The picture itself, once they have seen it made."""
        if easel is None or opening is None or performer is None:
            return False
        await performer.finish()
        if not await asyncio.shield(opening):
            return False
        if await asyncio.to_thread(easel.esc):
            raise asyncio.CancelledError
        return await asyncio.to_thread(easel.show, png, last=True)

    async def set_up() -> None:
        """Paint, once the picture is on its way: a drawing that never starts (no connection,
        nothing left on their plan) leaves no empty window and no empty file."""
        nonlocal easel, opening, performer
        if easel is None and into is None and path is not None and canvas.available():
            easel = canvas.Easel(path, SIZE)
            await asyncio.to_thread(path.write_bytes, canvas.blank(SIZE))
            opening = asyncio.ensure_future(asyncio.to_thread(easel.open))
            performer = Performer(easel, opening)
            if (change or view is not None) and last is not None and last.png:
                performer.add(last.png, plain=True)  # the change is painted onto what they had

    async def step(jpeg: bytes, moved: bool) -> None:
        await set_up()
        if performer is not None:
            performer.add(jpeg, plain=moved)

    async def show(png: bytes, part: str) -> None:
        nonlocal latest
        await set_up()
        latest = png
        if part:
            await status(f"Drawing {part}")
        if performer is not None:
            performer.add(png)
        if easel is not None and await asyncio.to_thread(easel.esc):
            raise asyncio.CancelledError

    llm = _artist(brain)
    ask = llm.complete

    class Counted:
        """The same model, with what it cost added up."""

        async def complete(self, *, on_text: Any = None, **k: Any) -> Any:
            nonlocal spent
            if on_text is not None and studio.streams(llm):

                async def begun(text: str) -> None:
                    await set_up()
                    await on_text(text)

                k["on_text"] = begun
            res = await ask(**k)
            spent += float(getattr(getattr(res, "usage", None), "cost_usd", 0.0) or 0.0)
            return res

    ok, summary = False, ""
    try:
        path = await asyncio.to_thread(canvas.new_file, name)
        if sketch is not None:
            await set_up()
            latest = final = await _sketched(sketch[0], performer, status, not whole)
            brain._drawing = None  # made of strokes, not parts: there is nothing to change one by one
        elif view is not None and last is not None and not change:
            pic = await studio.turned(last, view, show, step=step if into is None else None)
            if pic is None:
                raise studio.StudioError("the scene couldn't be turned")
            latest = final = pic.png
            brain._drawing = pic
            keep(brain, path, pic)
        else:
            if view is not None and last is not None:  # "make it red and show me the back"
                last = studio.Drawing(last.what, last.parts, last.png, studio.moved(last.view, view))
            pencilled = _IN_PENCIL if not change and re.search(r"\b(sketch|pencil)", what, re.I) else ""
            pic = await studio.draw(Counted(), what + pencilled, show, change=change, last=last, step=step if into is None else None)
            latest = final = pic.png
            brain._drawing = pic
            keep(brain, path, pic)
        ok = True
        summary = "Changed." if change else f"Here it is {seen}." if view is not None else "There you go."
        if into is not None:
            await asyncio.to_thread(path.write_bytes, final)
            if not await asyncio.to_thread(canvas.paste_into, into, final):
                await asyncio.to_thread(_open, path)
                summary = "I couldn't put it in that window, so I opened the picture instead."
        elif not await finished(final):
            # No Paint, or they closed it or are busy elsewhere: the finished file is what counts.
            await asyncio.to_thread(path.write_bytes, final)
            if easel is None or not await asyncio.to_thread(easel.there):
                await asyncio.to_thread(_open, path)
            else:
                summary = f"Your picture is finished. It's saved as {path.name} in Documents, Pyxi, Drawings."
        await brain.hub.remember("job_ready", job_id=job.id, ok=True, title="Changed your drawing" if change or view is not None else "Drawn for you", files=[str(path)])
    except asyncio.CancelledError:
        summary = "Stopped."
        if latest and path is not None:
            path.write_bytes(latest)
        raise
    except Exception as exc:
        from pyxi.companion.brain import friendly_error

        log.exception("draw_picture failed")
        summary = f"I couldn't finish that picture. {friendly_error(exc)}"
    finally:
        if performer is not None:
            performer.stop()
        if easel is not None:
            await asyncio.shield(asyncio.to_thread(canvas.give_back, easel))
        brain.turns.add_spend("drawing", spent)
        await asyncio.shield(brain.jobs.settle(job, ok=ok, summary=" ".join([summary or "Stopped.", *([sketch[1]] if ok and sketch else [])]).strip(), cost=spent))
        log.info("draw_picture: %s in %.1f s ($%.4f)", "ok" if ok else summary, time.monotonic() - t0, spent)
    did = f"changed the picture you drew: {change}" if change else f"showed the picture you drew {seen}" if view is not None else f"drew this picture in Paint: {what[:200]}"
    after = "For changes to it: draw_picture with `change`; to see it from another angle: draw_picture with `view`."
    if sketch is not None:
        after = f"{sketch[1]} A sketch of a photo can't be changed part by part: draw it again instead.".strip()
    brain.history = [
        *brain.history[-11:],
        (f"(you {did})", f"({summary} File: {path}. {after})"),
    ]
    if not (ok and brain._lock.locked()):  # they saw it appear: not worth talking over them
        brain._spawn(brain._say_when_free(summary, about="Pyxi", ended=time.monotonic(), fresh=8.0 if ok else 0.0))


