"""``draw_picture``: anything they ask Pyxi to draw, in Paint, as they watch.

The picture is made by the studio (pyxi/studio) and grows in a new Paint window, stage by stage
(pyxi/studio/canvas.py). It is one short job in the background: they can talk, or stop it with
"stop", Esc or the Stop key, and what is on the canvas by then stays theirs. The last picture's
own parts are kept, so "make the roof red" changes the roof and nothing else.

A person is sketched from a photo of them instead (companion/portrait.py, studio/pencil.py): a
model asked for a face makes one up, and it is nobody's.
"""

from __future__ import annotations

import asyncio
import io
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
        "you drew last ('make the roof red', 'add a moon', 'now at night'), give `change`. "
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


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    what, change = str(args.get("what") or "").strip()[:1500], str(args.get("change") or "").strip()[:600]
    last = getattr(brain, "_drawing", None)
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
    if not change:
        sketch = await portrait.source(brain, args)
        if isinstance(sketch, str):
            return sketch
    whole = not (args.get("person") or re.search(r"\b(portrait|face|head)\b", what, re.I))
    task = asyncio.ensure_future(_draw(brain, what, str(args.get("name") or what), change, last, into, sketch, whole))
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
    return StreamingChat(settings.model_3d, reasoning={"effort": settings.effort_3d})


async def _draw(
    brain: Brain, what: str, name: str, change: str, last: studio.Drawing | None, into: int | None,
    sketch: tuple[photo.Picture, str] | None = None, whole: bool = True,
) -> None:
    t0 = time.monotonic()
    job = await brain.jobs.track("Pyxi", f"Draw {what}" if not change else f"Change the picture: {change}")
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
            if change and last is not None and last.png:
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
        else:
            pencilled = _IN_PENCIL if not change and re.search(r"\b(sketch|pencil)", what, re.I) else ""
            pic = await studio.draw(Counted(), what + pencilled, show, change=change, last=last, step=step if into is None else None)
            latest = final = pic.png
            brain._drawing = pic
        ok = True
        summary = "There you go." if not change else "Changed."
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
        await brain.hub.remember("job_ready", job_id=job.id, ok=True, title="Changed your drawing" if change else "Drawn for you", files=[str(path)])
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
    did = f"changed the picture you drew: {change}" if change else f"drew this picture in Paint: {what[:200]}"
    after = "For changes to it: draw_picture with `change`."
    if sketch is not None:
        after = f"{sketch[1]} A sketch of a photo can't be changed part by part: draw it again instead.".strip()
    brain.history = [
        *brain.history[-11:],
        (f"(you {did})", f"({summary} File: {path}. {after})"),
    ]
    if not (ok and brain._lock.locked()):  # they saw it appear: not worth talking over them
        brain._spawn(brain._say_when_free(summary, about="Pyxi", ended=time.monotonic(), fresh=8.0 if ok else 0.0))


