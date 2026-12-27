"""The 3D builder: a dedicated modelling call, separate from the conversation.

The chat model decides *what* to show ("an F-35B cut open, the lift fan and swivel nozzle,
air going down") and talks; this builder, which can be a stronger model, does the modelling
with one job and two worked examples in front of it. Quality of the shape no longer depends on
the fast model that keeps the conversation snappy.
"""

from __future__ import annotations

import inspect
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from otto.llm.base import ImagePart, LLMProvider, Message, ToolSpec
from pydantic import ValidationError

from pyxi.partial_json import complete_items, partial_string
from pyxi.scenes.check import apart_on_purpose, describe, floating, seen_parts, tidy
from pyxi.scenes.library import can_paint, few_labels
from pyxi.scenes.model_examples import ELECTRONIC_EXAMPLES, EXAMPLES, LIVING_EXAMPLES
from pyxi.scenes.objects import (
    Beat,
    ObjectEdit,
    ObjectScene,
    Part,
    apply_edit,
    build_tool_schema,
    edit_tool_schema,
)

SYSTEM = """\
You are Pyxi's 3D modeller. You build one model per request with the build_3d_model tool. It \
floats on the user's screen with no background, with sticky-note labels and narrated beats, \
so the object itself has to look right at a glance: someone should recognise it before any \
label appears.

How good models are built:
- Real silhouettes. Anything round in cross-section (fuselage, rocket, missile, bottle, \
piston, nose cone, lens barrel, vase, bullet) is ONE lathe: `profile` is [[along, radius], ...] \
from one end to the other along `axis` (6-12 points, a smooth outline). Any flat outline (wing \
or fin from above, hull side, blade, circuit board, phone body, key, gun frame) is ONE extrude \
with its true outline as `profile` (8-16 points, traced like a technical drawing). Never \
capsules or boxes for bodies or wings. A vessel that is open (mug, cup, bowl, glass, pot, \
bucket, lampshade) is a lathe with `wall` set: the profile is its outside, from the closed end \
to the rim, and it comes out hollow. A body that is neither round nor a flat outline (a car \
body, a shoe, a computer mouse, a hull, a controller's grip, a helmet) is ONE `loft`: \
`sections` [[along, width, height, lift, round], ...] from one end to the other along `axis`, \
5-9 of them, wide and low where the real thing is, tall where it is tall; never a box with \
smaller boxes on it. An outline with soft edges gets `bevel` (0.2-0.5). A handle, pipe, cable \
or bent rod is a `tube` along its real curve. Several of the same thing in a ring (stool \
legs, petals, a plant's leaves, spokes, columns) are modelled once with `around` set to how \
many. A building's walls get surface `windows`.
- Living things (animals, people, organs, plants, anything grown, not made): decide this \
first and set organic=true on every such part. They have no flat faces and no hard edges, so \
never box, rounded_box or cylinder. A mass (torso, head, heart, fruit, a tree's crown) is ONE \
`blob`: 2-10 overlapping `lumps` [x, y, z, rx, ry, rz] that melt into one skin, with a \
`path` + `radii` on the same part for what grows out of it (a neck). Anything long (leg, arm, \
tail, neck, trunk, branch, root, artery, horn, a whole fish or snake) is ONE `limb`: a `path` \
of 3-6 spine points with `radii` at each, thick where the muscle is and thin at the joint or \
tip; `squash` under 1 for a flat body. Thin flat things (fin, ear, leaf, wing, petal, \
feather) are an `extrude` of their true outline, a few hundredths thick, set into the body \
edge-on the way they grow (a tail fin stands upright in line with the body). Lump and limb \
numbers are radii, half the width: check each against the whole (a shoulder is no wider \
than the chest it sits on). Whatever comes in pairs (legs, ears, eyes, \
wings, lungs) is modelled once on the +x side with mirror=true, on a body that faces +z (nose at +z, tail at -z), never one lying along x. Limbs start inside the body \
they grow from. Label a spot on a blob with a `marker`.
- Scale and proportion: the whole thing 8-12 units across, centred near the origin, y up. Think \
of the real dimensions first (an F-16 is 15 m long with a 10 m span; a piston is about as tall \
as it is wide) and keep every part in that ratio; a heart is taller than wide.
- Detail sells it: after the main parts, add the small things that make it read as real, as \
children of the part they sit on: bolts and rivets, rims, lips and flanges, vents and intakes, \
rails, handles, seams, a hex nut, a nozzle ring, wingtip missiles, a pitot tube. Three or four \
of these on the hero part do more than ten more big pieces. Every small piece touches what it \
sits on: a headlight or grille is set into the body's front face, never floating in front of \
it; wheels tuck up into the body, their tops inside the wheel arches.
- Ready-made pieces: wheels, missiles, propellers, jet engines, RAM sticks, graphics cards, \
chips (CPUs, AI chips), PC fans, screens, seats, people, bolts and houses are `kit` parts \
(shape kit, kit=<name>, sized and placed like any part): detailed and real-looking, never \
rebuild them from boxes. A computer is boards, chips and fans from the kit; a vehicle is a body \
extrude or lathe plus kit wheels (a wheel's size is [diameter, diameter, width] with its thin \
side across the vehicle); a fighter is its outline plus kit missiles and a seat. But when one \
of these IS the subject (an AI chip, a graphics card), build it from its own parts with real \
materials and `surface` detail, so its inside can be shown.
- Made things look made, not like toys: real materials in real colours. A chip die is dark \
`silicon`; a circuit board is `pcb` (green, or black "#16181c"); contacts, pins and connector \
fingers are `gold`; solder balls are `solder`; heat pipes and coils are `copper`; lids, heat \
sinks and frames are `brushed_metal` or dark `anodized`; housings are black or dark grey \
`plastic` or `painted` in the product's real colour; `rubber`, `glass`. Pastel and bright \
colours are ONLY for arrows and flows, never for a part of the thing.
- Surface detail is free: set `surface` on a part and the fine detail is drawn on it, so never \
leave a big face blank and never model these from little boxes. pins (pin grid, solder balls, \
gold contacts under a chip or on a connector), traces (any circuit board), cells (a chip die: \
its grid of blocks), fins (heat sink, radiator, cooling fins, condenser), brushed (bare \
aluminium or steel), vents (cooling slots in a housing), grille (speaker, intake, mesh), knurl \
(grips, knobs), panel_lines (the casing of an appliance, vehicle, aircraft or machine: seams \
and access panels). `density` 2 is finer, 0.5 coarser.
- Inside and outside: outer shells get casing=true and the model gets cutaway=true when the \
inside is the point, so the shell becomes a see-through ghost and the workings show. Better \
still for a product: leave the model's cutaway off and set cutaway=true on the second beat, so \
it is first seen whole and real, then opens. But when they asked to see inside it, it is open \
(cutaway=true) from the first beat: labels on parts behind a closed shell point at nothing.
- What sits on a body follows it: a lamp, a grille or a badge is sunk into the surface where it \
is, never a flat plate laid on top, and a car's roof is the top of its cabin (one loft, tall in \
the middle), never a separate slab above the windows. A `wheel` comes with its disc and spokes.
- The thing itself is always there. Explaining how an appliance, vehicle or device works (a \
refrigerator, a washing machine, a car, a phone), build its recognisable outside first, in its \
real proportions (the fridge cabinet with its door, the car body, the phone body), as \
casing=true parts with cutaway=true, and put the working parts inside it where they really \
sit. A compressor, a coil and some pipes hanging in the air are not a refrigerator.
- Taken apart (exploded view, disassembled, in pieces): spread the parts out along ONE axis in \
the order they come off, each clear of the next with even gaps, and keep the casing (cabinet, \
body, housing) as one of the parts, drawn solid (casing=false, cutaway=false) so the thing is \
still recognisable.
- 16-36 parts: enough to be convincing, each one meaningful. Group assemblies with `parent`: \
hang the rest on the biggest piece (a body), never on a hidden one, since hiding a part hides all it holds.
- What was asked about is the biggest thing in view: a cat falling off a building is a big cat \
beside a low edge of wall and a strip of ground, not a whole building with a speck beside it. A place is only hinted at. A \
building with a number of floors has that many rows of windows: `density` is floors / 6.
- What happens has to happen: when the ask is how something moves, falls, lands, turns over, \
opens or is thrown, the thing really does it, with `keyframes` that run through the beats from where it \
starts to where it ends (a falling cat starts upside down, high up, and ends on its feet ON the ground, \
its paws touching it). A small `oscillate` is not a fall or a turn; what walks, runs or swims swings its legs or tail as it goes. One body is one family: everything on it (head, legs, tail) has the body as \
`parent`, so it all goes along; a body whose halves turn differently is a front half and a back half with their own legs, both \
children of a `marker` in the middle that does the falling.
- What repeats is short: a gait, a wingbeat, a swimming tail, a crank, breathing is an \
`oscillate` per moving part, `phase` setting them off in turn (a gallop: hips and shoulders \
swing on rotation, each leg a little after the last), or ONE cycle of 3-5 keys with `loop` \
true. Never write the same cycle out again and again, never more than 6 keys on one part.
- Alive: fans, rotors, turbines, wheels and gears spin; beating or pumping parts oscillate on \
scale; latches, pistons, triggers and slides move with keyframes; whatever travels (air, \
blood, fuel, water, current, data) gets `arrow` parts along its route.
- Labels: the 4-7 parts that matter, 1-3 words each, no notes.
- Be brief in the JSON: leave out every field that is at its default (rotation [0,0,0], \
opacity 1, hidden, casing false, plastic material, axis y, style studio, auto_play). The \
model is drawn while the user waits, so every extra field is time they wait.
- Beats: 3-5, rising `at` times (2-3 s apart), each focusing the parts it is about, with the \
camera that shows them best (side for vehicles, iso for depth, front for faces, close for a \
detail). A flat thing (a chip, a board, a phone lying down) opens on iso, never top or front. \
Narration: one vivid spoken sentence each, a concrete fact or analogy, never a \
description of the picture; the last one lands the "so that's why", adds one related fun \
fact, and offers one specific thing to show next (inside a part, how it's assembled, a diagram).

Complete examples of the quality expected (different subjects; follow the rules, not the \
shapes):
{examples}
"""


_LIVING = re.compile(
    r"(?i)\b(?:animal|creature|cat|dog|horse|cow|bird|fish|shark|whale|dolphin|snake|frog|"
    r"insect|bee|ant|spider|butterfly|dinosaur|lion|tiger|bear|elephant|monkey|rabbit|mouse|"
    r"human|person|body|anatomy|organ|heart|brain|lungs?|liver|kidneys?|stomach|intestines?|"
    r"eye|ear|skull|skeleton|bones?|spine|muscles?|arm|leg|hand|foot|tooth|teeth|skin|"
    r"cell|neuron|bacteri\w+|virus|plant|tree|flower|leaf|root|seed|fruit|mushroom|coral)s?\b"
)


def is_living(text: str) -> bool:
    """Is this about something grown and not made? Then the builder is shown living examples."""
    return bool(_LIVING.search(text))


_ELECTRONIC = re.compile(
    r"(?i)\b(?:(?:micro)?chip|cpu|gpu|npu|processor|microprocessor|microcontroller|semiconductor|"
    r"transistor|wafer|silicon|circuit(?: board)?|pcb|motherboard|mainboard|logic board|"
    r"graphics card|video card|ram|dimm|memory (?:stick|module|chip)|ssd|solid.state drive|"
    r"hard (?:drive|disk)|hdd|flash drive|usb|(?:smart|i|cell ?|mobile )?phone|laptop|"
    r"computer|pc|tablet|ipad|games? console|console|controller|router|modem|server|data ?centre|"
    r"data ?center|sensor|camera|oled|lcd|display|monitor|television|tv|speaker|earbud|"
    r"headphone|headset|smart ?watch|drone|electronic|charger|power supply|inverter|"
    r"arduino|raspberry pi|antenna|radio|remote control)s?\b"
)
# A made thing called by a living thing's name.
_NOT_ALIVE = re.compile(r"(?i)\bcell ?phones?\b|\b(?:solar|fuel|battery|memory|load) cells?\b")


def is_electronic(text: str) -> bool:
    """Is this about electronics? Then the builder is shown a machine and a chip, so it reaches
    for silicon, boards, gold contacts and surface detail and not coloured blocks. What the ask
    names first decides it: "a hard drive, the head on its arm" is a hard drive, and "the eye,
    like a camera" is an eye."""
    made = _ELECTRONIC.search(text)
    if not made:
        return False
    alive = _LIVING.search(_NOT_ALIVE.sub(lambda m: " " * len(m.group()), text))
    return alive is None or made.start() <= alive.start()


def examples_for(text: str) -> tuple[dict[str, Any], ...]:
    """The two worked examples the builder is shown for this ask."""
    if is_electronic(text):
        return ELECTRONIC_EXAMPLES
    return LIVING_EXAMPLES if is_living(text) else EXAMPLES


# The rules are the same for every subject and the examples are not: this much of the prompt is
# shared by all three kinds (made, living, electronic), and is cached on its own.
_RULES = len(SYSTEM.split("{examples}")[0].format())
# A detailed model is 3,500 to 5,000 tokens. The one that ran to 10,200 (a horse, 27 December)
# wrote its gallop out stride by stride, 204 keyframes, for twice the price and a minute's wait.
MOST_TOKENS = 9000
TOO_LONG = (
    "Your last attempt was too long and was cut off. Send the whole model again, shorter: at "
    "most 25 parts, no more than 5 keyframes on any part, and `oscillate` or `loop` for "
    "anything that repeats."
)


@dataclass
class BuildResult:
    model: ObjectScene | None
    cost_usd: float = 0.0
    seconds: float = 0.0
    attempts: int = 0
    errors: list[str] = field(default_factory=list)
    # What the look before showing found and did, in words (scenes/check.py).
    checks: list[str] = field(default_factory=list)


def builder_tool() -> ToolSpec:
    return ToolSpec(
        "build_3d_model",
        "Build the 3D model: parts, motions and narrated beats.",
        build_tool_schema(),
    )


MOVE_SYSTEM = (
    "You built a 3D model and some small parts ended up hanging in the air, apart from the "
    "rest. For each one listed, decide: if it belongs on the model (a headlight, a wheel, a "
    "bolt, an ear, a leaf), give it a new `position` so it touches or sits slightly into what "
    "it belongs to; if it is meant to be apart (a moon, a bird in the sky, a drop falling), "
    "leave it out. Positions use the same space as the model; a child's position is relative "
    "to its parent. Call move_parts once."
)


def move_tool() -> ToolSpec:
    return ToolSpec(
        "move_parts",
        "Put parts that hang in the air back on the model.",
        {
            "type": "object",
            "properties": {
                "moves": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "position": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
                        },
                        "required": ["id", "position"],
                    },
                }
            },
            "required": ["moves"],
        },
    )


async def look_over(
    llm: LLMProvider, model: ObjectScene, result: BuildResult, brief: str = ""
) -> ObjectScene:
    """The look before showing: mend what has one right answer, and ask the builder once about
    small parts left hanging in the air. Never makes a model worse: a move is kept only if
    fewer parts float after it. A model that was asked for taken apart is never put back
    together: its parts being apart is the point (``brief`` is what was asked for)."""
    model, done = tidy(model)
    result.checks += done
    if why := apart_on_purpose(model, brief):
        result.checks.append(f"{why}: parts left where they are")
        return model
    floaters = floating(model)
    if not floaters:
        return model
    loose = {pid for f in floaters for pid in f.ids}
    result.checks.append(f"hanging apart: {', '.join(sorted(loose))}")
    try:
        response = await llm.complete(
            system=MOVE_SYSTEM,
            messages=[Message.user(f"Model: {model.title}\n\nHanging apart:\n{describe(model, floaters)}")],
            tools=[move_tool()],
            max_tokens=1200,
        )
    except Exception as exc:  # the model as built is still good to show
        result.checks.append(f"could not ask about them: {type(exc).__name__}")
        return model
    result.cost_usd += response.usage.cost_usd
    call = next((c for c in response.tool_calls if c.name == "move_parts"), None)
    moves = (call.arguments or {}).get("moves") if call else None
    if not isinstance(moves, list):
        return model
    patches = [
        {"id": m["id"], "position": m["position"]}
        for m in moves
        if isinstance(m, dict) and m.get("id") in loose and isinstance(m.get("position"), list)
    ]
    if not patches:
        result.checks.append("left as they are: meant to be apart")
        return model
    try:
        moved = apply_edit(model, ObjectEdit.model_validate({"update": patches}))
    except ValidationError:
        return model
    after = {pid for f in floating(moved) for pid in f.ids}
    if len(after) >= len(loose):
        result.checks.append("the move did not help: kept as built")
        return model
    result.checks.append(f"put back on the model: {', '.join(sorted(loose - after))}")
    return moved


OnParts = Callable[[ObjectScene], Awaitable[None]]
_CUTAWAY = re.compile(r'"cutaway"\s*:\s*true')
PARTIAL_EVERY_S = 0.3  # at most ~3 partial models a second: each one is the whole model so far


class PartialModel:
    """Builds the model so far from the builder's streaming JSON: every part that has fully
    arrived, standing still and silent (motions and beats come last), so the model can be on
    screen assembling itself a few seconds in instead of appearing all at once a minute later.
    A part whose parent hasn't arrived yet waits for it, so nothing lands in the wrong place."""

    def __init__(self, scene_id: str, fallback_title: str) -> None:
        self.scene_id = scene_id
        self.fallback_title = fallback_title
        self.shown = 0
        self.last = 0.0

    def update(self, raw: str, *, force: bool = False) -> ObjectScene | None:
        items = complete_items(raw, "parts")
        if len(items) <= self.shown:
            return None
        now = time.monotonic()
        if not force and now - self.last < PARTIAL_EVERY_S and self.shown:
            return None
        parts: list[Part] = []
        ids: set[str] = set()
        for raw_part in items:
            try:
                part = Part.model_validate(raw_part)
            except ValidationError:
                continue
            if part.parent and part.parent not in ids:
                continue
            parts.append(part)
            ids.add(part.id)
        if not parts or len(parts) <= self.shown:
            return None
        parts, _ = seen_parts(parts, [], holders_only=True)
        title = partial_string(raw, "title")
        try:
            scene = ObjectScene(
                id=self.scene_id,
                title=(title[0] if title and title[1] else "") or self.fallback_title,
                parts=parts,
                cutaway=bool(_CUTAWAY.search(raw.split('"parts"', 1)[0])),
                beats=[Beat(title="Building", narration="", camera="iso")],
                # Paused: a story with nothing to tell counts as finished, and a finished model
                # tidies itself away; the narrated model that replaces it plays.
                auto_play=False,
            )
        except ValidationError:
            return None
        self.shown, self.last = len(parts), now
        return scene


async def build_model(
    llm: LLMProvider,
    brief: str,
    context: str = "",
    on_parts: OnParts | None = None,
    *,
    images: list[bytes] | None = None,
    examples: tuple[dict[str, Any], ...] | None = None,
    check: bool = True,
) -> BuildResult:
    """Build a model from a brief; one repair attempt if the first try doesn't validate.

    ``on_parts``: called with the model so far as its parts stream in (only for a streaming
    model). The finished model keeps the same id, so the view carries straight on from it.

    A model built from a photo (scenes/photo.py) passes the photo in ``images`` (JPEGs the
    builder looks at while it models), names its own worked ``examples`` (a long brief full
    of measurements must not be searched for the word "leg" to choose them), and does its
    own look before showing (``check`` False)."""
    # The ask decides; what happens to be on screen only when the ask says nothing either way.
    if examples is None:
        examples = examples_for(brief)
        if examples is EXAMPLES:
            examples = examples_for(f"{brief} {context[:300]}")
    system = SYSTEM.format(
        examples="\n".join(json.dumps(e, separators=(",", ":")) for e in examples)
    )
    ask = f"Build this:\n{brief}"
    if context:
        ask += f"\n\nWhat the user is looking at (use it so the model is about their exact thing):\n{context[:1500]}"
    result = BuildResult(model=None)
    started = time.monotonic()
    pictures = [ImagePart(data, "image/jpeg") for data in images or []]
    messages = [Message.user(ask, *pictures)]
    scene_id = ObjectScene(title="x", parts=[Part(id="x")]).id
    params = inspect.signature(llm.complete).parameters
    streams = on_parts is not None and "on_partial" in params
    shares = {"shared": _RULES} if "shared" in params else {}
    for _ in range(2):
        result.attempts += 1
        extra: dict[str, Any] = dict(shares)
        if streams:
            partial = PartialModel(scene_id, brief.split(".")[0][:60] or "Model")

            async def as_it_streams(i: int, name: str, raw: str, partial=partial) -> None:
                if name == "build_3d_model" and (scene := partial.update(raw)) is not None:
                    await on_parts(scene)  # type: ignore[misc]

            extra["on_partial"] = as_it_streams
        response = await llm.complete(
            system=system,
            messages=messages,
            tools=[builder_tool()],
            # A photo is built with more thought first, and the thinking counts.
            max_tokens=12000 if pictures else MOST_TOKENS,
            **extra,
        )
        result.cost_usd += response.usage.cost_usd
        call = next((c for c in response.tool_calls if c.name == "build_3d_model"), None)
        if call is not None and "__unparseable__" in call.arguments:
            result.errors.append("cut off")
            messages = [Message.user(f"{ask}\n\n{TOO_LONG}", *pictures)]
            continue
        if call is None:
            result.errors.append("no tool call")
            messages = [Message.user(ask + "\n\nCall build_3d_model now.", *pictures)]
            continue
        try:
            result.model = ObjectScene.model_validate({**dict(call.arguments), "id": scene_id})
            break
        except ValidationError as exc:
            errors = exc.errors()[:8]
            result.errors.append(str(errors)[:400])
            messages = [
                Message.user(
                    f"{ask}\n\nYour last attempt was rejected: {errors}. Fix those and call "
                    "build_3d_model again with the complete model.",
                    *pictures,
                )
            ]
    if result.model is not None and check:
        result.model = await look_over(llm, result.model, result, brief)
    result.seconds = time.monotonic() - started
    return result


EXPLAIN_SYSTEM = (
    "You are Pyxi's 3D explainer. A real, detailed 3D model of the subject is already on the "
    "user's screen (listed below with every part's id, centre and size, in stage units, y up). "
    "You make the explanation on it with ONE explain_on_model call, the same format as an edit:\n"
    "- update: give the 4-7 parts that matter a label (1-3 words each); never rename ids. Where the "
    "model is one piece, add `marker` parts (invisible; just a label) on the spots that "
    "matter, positioned on the real part's surface.\n"
    "- add_motions: move real parts the way the real thing moves (a canopy lifts and flies off, "
    "a rotor spins, a stage separates and falls away, a door opens). Keyframe positions are "
    "absolute: start from the part's centre as listed. Spins and oscillations for anything "
    "that turns.\n"
    "- The model may be a stand-in for something more specific (a generic sports car for a BMW "
    "M3): tag and focus only what it really has, its listed parts or markers on its real "
    "surface. Never tag a feature it lacks (a kidney grille, a spoiler, red calipers) and never "
    "build one from shapes; talk about the real one in the narration instead, and say once, "
    "lightly, that this is a stand-in shape.\n"
    "- add_parts: only effects the story needs, never pieces of the object itself: thin arrows "
    "for anything that flows (air, exhaust, blood, current, light, data), at most a third of the "
    "model's length; a flame or plume (emissive cone); a parachute, person or stand away from "
    "the model. Few.\n"
    "- title: what the user asked about, 2-5 words ('BMW M3 CS'), not the model's own name.\n"
    "- cutaway true (with casing) only when the inside is the point and the shell is a part.\n"
    "- beats: 3-5, each with a 2-4 word title ('First stage drops'), rising `at` times 2-3 s "
    "apart, each focusing the parts it is about, camera "
    "side/front/iso/close/top to show them best. Narration: one vivid spoken sentence each, a "
    "concrete fact or analogy, never a description of the picture; the last lands the 'so "
    "that's why', adds one related fun fact, and offers one specific thing to show next.\n"
    "Be brief: leave out fields at their defaults."
)


_EFFECTS = {"arrow", "marker", "kit"}


def _effects_only(model: ObjectScene, added: list[Part]) -> list[Part]:
    """What an explanation may add to a real model: arrows, tags, glowing flames and plumes, kit
    pieces, and props standing clear of it. A plain block on the model (a "spoiler" on a car that
    has none, a box for a brake caliper) only makes a real model look fake, so it goes; and
    nothing added may dwarf the model (a giant airflow beam across the screen)."""
    lo = [min(p.position[i] - p.size[i] / 2 for p in model.parts) for i in range(3)]
    hi = [max(p.position[i] + p.size[i] / 2 for p in model.parts) for i in range(3)]
    extent = max(h - l for l, h in zip(lo, hi))
    near = [0.08 * (h - l) for l, h in zip(lo, hi)]
    real = {p.id: p for p in model.parts}
    keep: list[Part] = []
    for p in added:
        if p.parent and p.parent not in real and p.parent not in {k.id for k in keep}:
            continue  # its parent was dropped
        # Positions under a parent are relative to it.
        base = real[p.parent].position if p.parent in real else [0.0, 0.0, 0.0]
        at = [base[i] + p.position[i] for i in range(3)]
        on_model = all(lo[i] - near[i] <= at[i] <= hi[i] + near[i] for i in range(3))
        added_child = p.parent is not None and p.parent not in real
        if on_model and not added_child and p.shape not in _EFFECTS and p.material != "emissive":
            continue
        biggest = max(p.size)
        if biggest > extent / 3:
            p.size = [v * extent / 3 / biggest for v in p.size]
        keep.append(p)
    return keep


def explain_tool() -> ToolSpec:
    return ToolSpec(
        "explain_on_model",
        "Explain on the real model: labels, motions, the few extra parts the story needs, beats.",
        edit_tool_schema(),
    )


async def explain_library_model(
    llm: LLMProvider, model: ObjectScene, summary: str, brief: str, context: str = ""
) -> BuildResult:
    """Write the explanation for a real library model (an edit on it, so the real parts stay)."""
    ask = f"{summary}\n\nExplain this on it:\n{brief}"
    if context:
        ask += f"\n\nWhat the user is looking at:\n{context[:1200]}"
    result = BuildResult(model=None)
    started = time.monotonic()
    messages = [Message.user(ask)]
    for _ in range(2):
        result.attempts += 1
        response = await llm.complete(
            system=EXPLAIN_SYSTEM, messages=messages, tools=[explain_tool()], max_tokens=6000
        )
        result.cost_usd += response.usage.cost_usd
        call = next((c for c in response.tool_calls if c.name == "explain_on_model"), None)
        if call is None:
            result.errors.append("no tool call")
            messages = [Message.user(ask + "\n\nCall explain_on_model now.")]
            continue
        try:
            edit = ObjectEdit.model_validate(dict(call.arguments))
            # The real model's parts are never removed or reshaped by the explanation.
            edit.remove = []
            real = {p.id: p.asset for p in model.parts if p.shape == "asset"}
            for patch in edit.update:
                if patch.id in real:
                    patch.size = patch.material = None
                    if not can_paint(real[patch.id]):
                        patch.color = None
            edit.add_parts = _effects_only(model, edit.add_parts)
            result.model = few_labels(apply_edit(model, edit))
            break
        except ValidationError as exc:
            errors = exc.errors()[:8]
            result.errors.append(str(errors)[:400])
            messages = [
                Message.user(
                    f"{ask}\n\nYour last attempt was rejected: {errors}. Fix those and call "
                    "explain_on_model again."
                )
            ]
    result.seconds = time.monotonic() - started
    return result
