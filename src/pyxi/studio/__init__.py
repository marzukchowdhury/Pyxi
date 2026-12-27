"""Pictures Pyxi draws: anything they ask for, in 2D or real 3D, in Paint, as they watch.

Live, 24 December: "draw a little house with a sun, a tree and clouds in Paint" took the mouse
for 166 seconds, sixteen looks and $0.26, and left five black outlines. A mouse dragged from
corner to corner once per look can't draw. So:

* a model writes the picture as a short program in named parts (``//// board``, ``//// pieces``),
  with a kit that has light, shadow, wood, glass, lathes and brushes in it (kit.js);
* each part runs in a private page on this PC as soon as it is written (page.py), and the picture
  so far goes onto the canvas (canvas.py): they see it sketched and painted (reveal.py), a few
  seconds after asking;
* the program is kept, so "make the roof red" rewrites one part and draws it again, and "turn
  it so I can see the top" walks round the same scene (``turned``), with no model at all.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pyxi.studio.page import SIZE, StudioError, StudioPage

log = logging.getLogger(__name__)

MOST_CODE = 40_000
_MARK = re.compile(r"(?m)^[ \t]*////[ \t]*(.+?)[ \t]*$")

SYSTEM = f"""You are a superb illustrator and 3D artist who draws by writing JavaScript. You get one \
request and answer with one picture, {SIZE[0]} x {SIZE[1]}, that makes people say wow: a clear subject, \
large and well placed, good light, rich but harmonious colour, real depth, and the small details \
that make it believable. Draw exactly what was asked, complete: every piece, leg, window and petal \
that belongs there, in the right number and place.

Answer with code only: no prose, no markdown fence. Split it into 4 to 8 parts, each beginning with a \
line like
//// the board
(a few plain words, shown to the person). Each part runs as soon as you finish it and the picture so \
far is shown, so start with the setting and the largest shapes, then the subject, then details. Parts \
share their top-level names; never declare the same name twice. Keep it tight: loops, small functions \
and `copy`, no comments, usually 90 to 180 lines in all. It is a still picture: no animation, no \
events, no network, no images or fonts from files.

Choose 3D for objects, products, rooms, buildings, vehicles, games, planets and whenever they say 3D. \
Choose 2D painting for landscapes, characters, animals, portraits, cartoons, logos, flowers, posters, \
and always for a cross-section or the inside of something with its parts named (cut open and seen straight on, large).

3D kit (y is up, units are yours, angles in radians):
stage({{mood, size, camera:[x,y,z], look:[x,y,z], fov, floor, bg, sun:[x,y,z], power, exposure}}) first, \
always. mood: day, studio, warm, sunset, night, white. size: about how wide the subject is. floor: a \
colour, a material or false. Put the camera a little above, turned to a three-quarter view, and well above (35 to 45 degrees) when what matters \
lies on top (a board, a set table, a room, a city, a keyboard), so all of it shows; the \
distance is adjusted for you so the subject fills the frame (fit:false for a view from inside a room or across a landscape). \
Backgrounds are light or mid-toned unless it is night or they ask for dark.
mat(colour or texture, {{rough, metal, clear, glass, opacity, glow, flat, double}}) gives a material. \
Shapes take (…sizes, material, [x,y,z], {{rot, scale}}) and return the mesh: box(w,h,d) and cyl(r,h) \
and cone(r,h) stand ON the point given; ball(r) and ring(r, thickness) are centred on it (a ring faces \
the camera; rot [Math.PI/2,0,0] lays it flat). box takes round, cyl takes r2 (top radius) and sides.
lathe([[radius,height],…]) turns a profile, bottom to top, for vases, pawns, bottles, lamps, wheels; \
tube([[x,y,z],…], r) for wires, stems, handles, limbs; extrude([[x,y],…], depth) gives an outline in the \
x,y plane thickness, half to each side of z ({{smooth:true}} rounds it, {{bevel}} softens edges): fins, leaves, a knight's head, letters.
group(() => {{…}}, [x,y,z], {{rot, scale}}) builds one thing from parts; copy(thing, [x,y,z], {{rot, scale}}) \
repeats it (a thing made without a position is only a pattern for its copies). A rotation turns a \
thing about the point it stands on. lamp(colour, power, [x,y,z]) is a glowing light (power 100 lights a room warmly, 30 a corner).
Ready made, use them whenever they fit: car([x,y,z], {{kind:'sports'|'sedan'|'suv', paint, rim, wing, rot, scale}}) \
is a whole car 4.5 long with wheels and lights, nose to +x; tree(height, [x,y,z], {{kind:'round'|'pine'|'palm', leaf}}); \
chessboard([x,y,z], {{pieces, light, dark, frame, white, black, rot}}) is a 9.5 wide framed board, its top 0.45 up, squares 1 x 1, \
with all 32 pieces set up, or the position in `pieces` (a FEN placement; false for none); chessman('king'|'queen'|'rook'|'bishop'|'knight'|'pawn', material, [x,y,z], {{rot}}) for 1 x 1 squares, a \
knight looks to +x.
wood(colour), marble(colour, vein), texture(w, h, (x,w,h) => {{…canvas 2D…}}, {{repeat}}) make textures \
({{repeat:n}} on the first two as a last argument). shade(colour, ±amount), rnd(a, b) (seeded).
THREE itself is there; put(geometry or object, material, pos, opts) adds anything of your own.
A curved body (car, boat, plane, shoe, guitar, animal) is never a stack of boxes: draw its side view \
as one `extrude` outline of 12 or more points with smooth and a generous bevel, a second, narrower one for the \
glass or cabin sunk into it, and add wheels, lights, windows, trim and seams ON its surface, half sunk in so nothing hovers. \
Real proportions: a sports car is about 4.5 long, 1.9 wide, 1.2 high, its wheels 0.68 across, set into dark arches. wheel(radius, width, [x,y,z], {{spokes, rim, tyre, thin}}) is a whole road wheel standing on the point, \
its face to z. Use lamp only for something that is a light in the picture.
Contact matters: things rest exactly on what holds them, nothing sinks into the floor or floats. Vary materials (rough beside glossy). A \
white thing needs a darker background, and the other way round.

2D kit: c is the {SIZE[0]} x {SIZE[1]} canvas 2D context (0,0 at the top left; paint back to front). \
sky(colours…) fills it with a vertical gradient; glow(x, y, r, colour, alpha) a soft light; \
curve([[x,y],…], {{fill, stroke, width, open}}) a smooth shape through points; grad(x0,y0,x1,y1, colours…) \
a gradient to fill with. Work in layers with light and shade: a gradient base, darker shapes for \
shadow, lighter ones for light, a rim of light, then fine detail; shadowBlur for softness (set it back \
to 0). Overlap shapes, vary their sizes, let distant things be paler. Things that are solid have crisp edges and \
light, middle and dark tones: a tree is a trunk with branches and 20 to 60 overlapping leaf clumps in three \
greens, never a blur (glow is only for light). Animals and people need right anatomy: joints, both eyes \
placed, limbs that join the body: one coherent view of the whole \
animal (all in profile, or sitting and facing us), its body one flowing `curve` of 20 or more points, legs at full length. c also draws over a 3D picture.

A picture that teaches or that they want labelled (the heart, a cell, an engine): name its parts with \
labels([["Aorta", [x, y]], ["Left ventricle", [x, y]]]), once, as the very last part, with [x, y, z] for a 3D scene. \
Never write names or their lines yourself: it sets them in a column down each side. Give a point well inside the part, where that part is \
really seen and nothing painted later lies over it. Keep the outer fifth of the picture on each side clear \
for the names. Paint every named part so all of it that matters shows, in its true place and joined to what it joins (the \
aorta arches over the top, in front of the pulmonary artery's branches where they cross), and only name what you painted; for something tiny \
or scattered, give the exact place of one you painted yourself. Use the colours a textbook does (vessels with oxygen-rich blood red, \
the pulmonary veins and aorta among them; oxygen-poor blue)."""

CHANGE = """This is a picture you wrote, with its parts. They want a change to it: {ask}
Answer with only the parts that change, each whole, under its same //// name (a new part gets a new \
name and goes last; a part to remove is its name with nothing under it). Everything else stays as it is."""

LOOK = """This is the picture your code drew. Look at it as a strict art director who asked for: {ask}
First check that everything the request needs can really be seen (squares on a board, four legs, all the \
wheels). Then find what a person would notice first as wrong: a part floating, sunk, cut off, missing or in the wrong \
place; the wrong number of something; a name whose line ends on something else than the part it names, or a named part hidden behind another; a shape that doesn't read as what it is; a subject too small, too \
dark, or lost against its background; an empty or clumsy composition.
If there is nothing like that, answer only: GOOD
Else rewrite the parts that fix it (at most the 3 that matter most), each whole, under its same //// name \
(a new part gets a new name and goes last). Code only. Don't redo what already works."""

FIX = """These parts of your picture failed and are missing from it:
{errors}
Write only those parts again, each whole, under its same //// name, with the mistake fixed."""


@dataclass
class Drawing:
    what: str
    parts: dict[str, str] = field(default_factory=dict)  # name -> code, in order
    png: bytes = b""
    view: dict[str, float] = field(default_factory=dict)  # where it is seen from, when they moved it

    @property
    def solid(self) -> bool:
        """A 3D scene, which has other sides; a painting has none."""
        return any(re.search(r"\bstage\s*\(", body) for body in self.parts.values())

    def code(self) -> str:
        return "\n".join(f"//// {name}\n{body}" for name, body in self.parts.items())


def split(text: str, *, whole: bool) -> list[tuple[str, str]]:
    """The finished parts in what has arrived so far: every part whose next one has begun, and
    the last one too when the answer is whole."""
    text = re.sub(r"(?m)^\s*```\w*\s*$", "", text)
    marks = list(_MARK.finditer(text))
    out = []
    for i, m in enumerate(marks):
        last = i + 1 == len(marks)
        if last and not whole:
            break
        out.append((m.group(1)[:60], text[m.end() : len(text) if last else marks[i + 1].start()].strip()))
    if whole and not marks and text.strip() and not re.match(r"(?i)\W*good\b", text):
        out.append(("the picture", text.strip()))
    return out


def moved(before: dict[str, float], by: dict[str, float]) -> dict[str, float]:
    """One view after another: turns add up, a height replaces the one before."""
    out = {"turn": (before.get("turn", 0.0) + by.get("turn", 0.0)) % 360, "closer": before.get("closer", 1.0) * by.get("closer", 1.0)}
    out["closer"] = min(3.0, max(0.4, out["closer"]))
    if (height := by.get("height", before.get("height"))) is not None:
        out["height"] = height
    return out


async def turned(last: Drawing, by: dict[str, float], show: Shown, *, step: Step | None = None) -> Drawing | None:
    """A 3D picture drawn before, seen from somewhere else. Its own parts, drawn as they were, and
    the camera walked round them: nothing in it changes. None when it has no other side.

    Live, 25 December: "can you rotate it properly so I can see it properly, the angle is not
    correct", about a chess table in 3D. Paint's Rotate tilted the flat picture by ten degrees and
    then back, and it was called level."""
    if not last.solid:
        return None
    t0 = time.monotonic()
    page = await StudioPage().open()
    try:
        for name, body in last.parts.items():
            if why := await page.part(body):
                log.info("studio: the part %r failed: %s", name, why)
        if last.view and await page.turn(last.view) is None:
            return None
        there = moved(last.view, by)
        # From where it is seen now, not from where it was first drawn: they watch it turn.
        walk = await page.turn({**by, "closer": there["closer"]})
        if walk is None:
            return None
        for jpeg in walk if step else []:
            await step(jpeg, True)
        pic = Drawing(last.what, dict(last.parts), await page.frame(), there)
        await show(pic.png, "")
        log.info("studio: %r turned in %.1f s: %s", last.what[:60], time.monotonic() - t0, there)
        return pic
    finally:
        await page.close()


Shown = Callable[[bytes, str], Awaitable[None]]
Step = Callable[[bytes, bool], Awaitable[None]]


async def draw(llm: Any, what: str, show: Shown, *, change: str = "", last: Drawing | None = None, look: bool = True, step: Step | None = None) -> Drawing:
    """Write and draw a picture. ``show(png, part)`` is given the picture after each part.
    ``change`` and ``last``: alter a picture drawn before. ``step(jpeg, moved)`` is given the
    moments inside a part, for watching; ``moved`` when only the view changed."""
    from otto.llm.base import ImagePart, Message, TextPart

    def mine(text: str) -> Any:
        return Message("assistant", [TextPart(text)])

    t0 = time.monotonic()
    asked = f"{what}. Then: {change}" if change else ""
    opening = asyncio.create_task(StudioPage().open())
    pic = Drawing(what, dict(last.parts) if last and change else {}, view=dict(last.view) if last and change else {})
    queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()
    failed: dict[str, str] = {}
    sent = 0

    async def arrived(text: str) -> None:
        nonlocal sent
        ready = split(text, whole=False)
        for part in ready[sent:]:
            queue.put_nowait(part)
        sent = len(ready)

    async def write(messages: list[Any]) -> str:
        nonlocal sent
        sent = 0
        res = await llm.complete(system=SYSTEM, messages=messages, max_tokens=14_000, **({"on_text": arrived} if streams(llm) else {}))
        text = res.text[:MOST_CODE]
        for part in split(text, whole=True)[sent:]:
            queue.put_nowait(part)
        queue.put_nowait(None)
        return text

    async def run(page: StudioPage, name: str, body: str) -> None:
        if why := await page.part(body):
            log.info("studio: the part %r failed: %s", name, why)
            failed[name] = why
        else:
            failed.pop(name, None)

    async def paint(page: StudioPage) -> None:
        """Parts as they come, each shown when nothing newer is waiting, or all of them with
        their steps when it is watched."""
        while (part := await queue.get()) is not None:
            name, body = part
            pic.parts[name] = body
            if change:
                continue  # an altered picture is drawn again whole, below
            await run(page, name, body)
            if step:
                try:
                    for moved, jpeg in await page.steps():
                        await step(jpeg, moved)
                except StudioError as exc:
                    log.info("studio: no steps for %r: %s", name, exc)
            if step or queue.qsize() < 2:
                await show(await page.frame(), name)

    messages = [Message.user(f"Draw: {what}")]
    if change and last:
        messages += [mine(last.code()), Message.user(CHANGE.format(ask=change))]
    page: StudioPage | None = None
    writing = asyncio.create_task(write(messages))
    try:
        page = await opening
        painting = asyncio.create_task(paint(page))
        text = await writing
        await painting
        pic.parts = {k: v for k, v in pic.parts.items() if v}
        if not pic.parts:
            raise StudioError("nothing was written")

        async def stand() -> None:
            if pic.view:  # they turned it before: a change to it doesn't turn it back
                await page.turn(pic.view)

        if change:
            for name, body in pic.parts.items():
                await run(page, name, body)
            await stand()

        async def again(messages: list[Any]) -> bool:
            """Some parts written anew, then the whole picture drawn from a clean page."""
            nonlocal change
            change = change or "again"  # collected, not run one by one
            before = dict(pic.parts)
            fixing = asyncio.create_task(paint(page))
            await write(messages)
            await fixing
            pic.parts = {k: v for k, v in pic.parts.items() if v}
            if pic.parts == before:
                return False
            await page.fresh()
            failed.clear()
            for name, body in pic.parts.items():
                await run(page, name, body)
            await stand()
            return True

        if failed:
            errors = "\n".join(f"- {name}: {why}" for name, why in failed.items())
            await again([*messages, mine(text), Message.user(FIX.format(errors=errors))])
            log.info("studio: parts written again, %d still failing", len(failed))
            if len(failed) == len(pic.parts):
                raise StudioError("; ".join(failed.values()))
        pic.png = await page.frame()
        await show(pic.png, "")
        if look:
            # The picture is on the canvas already; a look at it finds the chimney that floats.
            kept, bad = Drawing(what, dict(pic.parts), pic.png, dict(pic.view)), len(failed)
            try:
                request = Message(
                    "user",
                    [TextPart(LOOK.format(ask=asked or what)), ImagePart(await asyncio.to_thread(small, pic.png), "image/jpeg")],
                )
                if await again([Message.user(f"Draw: {what}"), mine(pic.code()), request]) and len(failed) <= bad:
                    pic.png = await page.frame()
                    await show(pic.png, "")
                else:
                    pic = kept
            except Exception as exc:  # what they have is a picture; it stays
                log.info("studio: the second look came to nothing: %s", exc)
                pic = kept
        log.info("studio: %r in %.1f s, %d parts", what[:60], time.monotonic() - t0, len(pic.parts))
        return pic
    finally:
        writing.cancel()
        opening.cancel()
        if page is None and opening.done() and not opening.cancelled() and opening.exception() is None:
            page = opening.result()
        if page is not None:
            await page.close()


def small(png: bytes) -> bytes:
    """The picture at a size a model needs to judge it."""
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").resize((1024, 576)).save(out, "JPEG", quality=85)
    return out.getvalue()


def streams(llm: Any) -> bool:
    import inspect

    try:
        return "on_text" in inspect.signature(llm.complete).parameters
    except (TypeError, ValueError):
        return False
