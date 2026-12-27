"""A look at a built model before it is shown.

The builder writes a model in one go and nobody looks at it: a headlight left hanging in front
of the car, the same wheel written twice in one place (which flickers), a labelled valve sealed
inside a solid block where no one can see it. This looks, from the numbers alone (each part's
box in the model's space), and does two things:

* ``tidy`` mends what has one right answer: a doubled part goes, and a solid part that hides a
  labelled one becomes a see-through shell.
* ``floating`` lists small parts that hang apart from everything else. Those have no one right
  answer (a moon is meant to be apart from its planet), so the builder is asked once.
* ``apart_on_purpose`` says when that question must not be asked at all: the model was asked
  for taken apart, or is laid out as an exploded view.

It is deliberately only about boxes. An outline match was tried elsewhere and scored a model
with its face missing at 0.88, so nothing here pretends to judge the look.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pyxi.scenes.objects import Motion, ObjectScene, Part, shape_points

# Never judged: light, flows and tags are not matter, and a floor is under everything.
_EFFECTS = {"arrow", "marker", "plane"}
# Solid enough to hide what is inside them.
_SOLID = {"box", "rounded_box", "sphere", "cylinder", "capsule", "lathe", "extrude", "blob", "cone", "wedge"}
_ROUND = {"sphere", "capsule", "lathe", "blob", "cone", "cylinder"}
# Standing beside the model for scale, on purpose.
_BESIDE = {"person", "house"}


@dataclass
class Box:
    part: Part
    lo: list[float]
    hi: list[float]
    judged: bool  # False: an effect, hidden, moving away, or under a turned parent

    @property
    def volume(self) -> float:
        return max(1e-9, (self.hi[0] - self.lo[0]) * (self.hi[1] - self.lo[1]) * (self.hi[2] - self.lo[2]))


def _gap(a: Box, b: Box) -> float:
    """How far apart two boxes are (0 when they touch or overlap)."""
    return sum(max(0.0, a.lo[i] - b.hi[i], b.lo[i] - a.hi[i]) ** 2 for i in range(3)) ** 0.5


def boxes(scene: ObjectScene) -> dict[str, Box]:
    """Each part's box in the model's space. Positions add up through parents; a turned part
    takes a box as wide as its longest side, so a wrong guess errs towards "touching"."""
    by_id = {p.id: p for p in scene.parts}
    travels = {m.part for m in scene.motions if m.kind == "keyframes" and any(k.position for k in m.keys)}
    travels |= {m.part for m in scene.motions if m.kind == "oscillate" and m.prop == "position"}
    out: dict[str, Box] = {}
    for p in scene.parts:
        at = list(p.position)
        judged = p.shape not in _EFFECTS and not p.hidden and p.opacity > 0.05 and p.material != "emissive"
        judged = judged and p.kit not in _BESIDE and p.id not in travels
        cur, hops = p, 0
        while cur.parent and cur.parent in by_id and hops < 32:
            cur, hops = by_id[cur.parent], hops + 1
            at = [at[i] + cur.position[i] for i in range(3)]
            # Under a turned or travelling parent the sums above are not where it is.
            if any(cur.rotation) or cur.id in travels or any(m.part == cur.id and m.kind == "spin" for m in scene.motions):
                judged = False
        pts = shape_points(p) if p.shape in ("tube", "arrow", "limb", "blob") else []
        if pts and not any(p.rotation):
            lo = [at[i] + min(c[i] - r[i] for c, r in pts) for i in range(3)]
            hi = [at[i] + max(c[i] + r[i] for c, r in pts) for i in range(3)]
        else:
            half = [max(p.size) / 2] * 3 if any(p.rotation) else [s / 2 for s in p.size]
            lo, hi = [at[i] - half[i] for i in range(3)], [at[i] + half[i] for i in range(3)]
        out[p.id] = Box(p, lo, hi, judged)
    return out


def _extent(found: dict[str, Box]) -> float:
    judged = [b for b in found.values() if b.judged] or list(found.values())
    return max(max(b.hi[i] for b in judged) - min(b.lo[i] for b in judged) for i in range(3))


@dataclass
class Floater:
    ids: list[str]  # the parts that hang together, apart from the rest
    near: str  # the nearest part of the main model
    gap: float


def _clusters(judged: list[Box], extent: float) -> list[list[Box]]:
    """The parts in groups that touch each other (within a little of the model's size)."""
    touch = 0.04 * extent
    group = {b.part.id: b.part.id for b in judged}

    def root(i: str) -> str:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for n, a in enumerate(judged):
        for b in judged[n + 1 :]:
            if _gap(a, b) <= touch:
                group[root(a.part.id)] = root(b.part.id)
    groups: dict[str, list[Box]] = {}
    for b in judged:
        groups.setdefault(root(b.part.id), []).append(b)
    return list(groups.values())


# "take it apart", "taken apart into its parts", "an exploded view", "disassembled", "in pieces".
_APART = re.compile(
    r"(?i)\b(?:t(?:ake|akes|aken|aking|ook)\b.{0,30}?\bapart|pull(?:ed|ing|s)?\b.{0,30}?\bapart|"
    r"com(?:e|es|ing)\b.{0,12}?\bapart|explod\w*|disassembl\w*|dismantl\w*|tear ?downs?|"
    r"torn down|in(?:to)? (?:its |their |separate |all its )?(?:pieces|components)|"
    r"into (?:its |their |separate )parts|piece by piece|part by part)\b"
)


def asked_apart(text: str) -> bool:
    """Do these words ask for the thing taken apart?"""
    return bool(_APART.search(text or ""))


def spread_out(scene: ObjectScene) -> bool:
    """Is the model laid out like an exploded view: four or more groups of parts, one after
    another along one axis with clear air between each and the next? One headlight hanging
    off a car is a mistake; a row of parts in a line is how the model was meant to be."""
    found = boxes(scene)
    judged = [b for b in found.values() if b.judged]
    groups = _clusters(judged, _extent(found)) if len(judged) >= 4 else []
    if len(groups) < 4:
        return False
    for i in range(3):
        spans = sorted((min(b.lo[i] for b in g), max(b.hi[i] for b in g)) for g in groups)
        if all(nxt[0] > cur[1] for cur, nxt in zip(spans, spans[1:])):
            return True
    return False


def apart_on_purpose(scene: ObjectScene, brief: str = "") -> str | None:
    """Why this model's parts are meant to be apart (in words, for the log), or None. Then
    nothing is "hanging in the air" and nothing may be moved back (live: a refrigerator asked
    for taken apart had its condenser and valve put back on the model)."""
    if asked_apart(brief) or asked_apart(f"{scene.title} {scene.subtitle or ''}"):
        return "asked for taken apart"
    if spread_out(scene):
        return "laid out as an exploded view"
    return None


def floating(scene: ObjectScene) -> list[Floater]:
    """Small groups of parts that touch each other and nothing else."""
    found = boxes(scene)
    judged = [b for b in found.values() if b.judged]
    if len(judged) < 3:
        return []
    extent = _extent(found)
    groups = _clusters(judged, extent)
    main = max(groups, key=lambda g: sum(b.volume for b in g))
    main_volume = sum(b.volume for b in main)
    out: list[Floater] = []
    for g in groups:
        if g is main or sum(b.volume for b in g) > 0.15 * main_volume:
            continue  # two big things apart are two things (a planet and its moon), not a mistake
        gap, near = min(((_gap(a, b), b.part.id) for a in g for b in main), key=lambda x: x[0])
        if gap > 0.1 * extent:
            out.append(Floater([b.part.id for b in g], near, gap))
    return out


def seen_parts(parts: list[Part], motions: list[Motion], *, holders_only: bool = False) -> tuple[list[Part], list[str]]:
    """The parts with nothing left out of sight that was built to be seen.

    A part's children are only as visible as it is. A builder that gathers a cat's body, legs
    and tail under one part to move them together, and marks that holder hidden (it is only a
    holder), hides the cat. Live, 25 December: "how does a cat land on its feet" showed a
    building, a pavement and an arrow for forty seconds while the voice explained the cat. A
    holder is a ``marker`` instead: nothing to draw, everything it holds in sight. And a part
    on its own that is hidden, or at no opacity with nothing to fade it in, is shown: nobody
    models a thing for it not to be seen (hiding one is a change asked for later).
    ``holders_only``: a model still arriving, whose motions (what fades in) aren't known yet."""
    holds = {p.parent for p in parts if p.parent}
    fades = {m.part for m in motions if any(k.opacity for k in m.keys)}
    out: list[Part] = []
    said: list[str] = []
    for p in parts:
        gone = p.hidden or (p.opacity <= 0.02 and p.id not in fades)
        if not gone or p.shape == "marker":
            out.append(p)
        elif p.id in holds and not p.label:
            out.append(p.model_copy(update={"shape": "marker", "hidden": False, "opacity": 1.0}))
            said.append(f"{p.id} only holds other parts and was hidden, which hid them all: they show now")
        elif holders_only:
            out.append(p)
        else:
            out.append(p.model_copy(update={"hidden": False, "opacity": 0.0 if p.id in fades else 1.0}))
            said.append(f"{p.id} was built and hidden: it shows now")
    return out, said


def stray_twins(scene: ObjectScene) -> tuple[ObjectScene, list[str]]:
    """A mirrored part whose twin came out in the air. Twins are made left to right (across x),
    for a body that faces +z. A horse built sideways, along x, got its second ear and eye behind
    its tail (25 December). Its left and right are across z: the twin goes there when that puts
    it on the body, and goes altogether when nothing does."""
    found = boxes(scene)
    by_id = {p.id: p for p in scene.parts}
    near = 0.04 * _extent(found)
    pairs = {i for q in found if q.endswith("_twin") for i in (q, q.removesuffix("_twin"))}

    def turned(p: Part) -> bool:
        while p.parent and p.parent in by_id:
            p = by_id[p.parent]
            if any(p.rotation):
                return True
        return False

    def gap(box: Box, but: set[str]) -> float:
        return min((_gap(box, b) for i, b in found.items() if i not in but and b.part.shape not in _EFFECTS), default=0.0)

    swap: dict[str, Part | None] = {}
    for p in scene.parts:
        first = by_id.get(p.id.removesuffix("_twin")) if p.id.endswith("_twin") else None
        if first is None or p.shape in _EFFECTS or p.parent != first.parent or turned(p):
            continue
        # Judged against what is there once only: an ear and an eye astray hang together, and an
        # engine is on its own wing, on both sides.
        size = max(found[p.id].hi[i] - found[p.id].lo[i] for i in range(3))
        if gap(found[p.id], pairs) <= max(near, size) or gap(found[first.id], pairs) > near:
            continue
        back = lambda v: [v[0], v[1], -v[2], *v[3:]]  # noqa: E731
        other = first.model_copy(
            update={
                "id": p.id, "label": None, "note": None, "position": back(first.position),
                "rotation": [-first.rotation[0], -first.rotation[1], first.rotation[2]],
                "path": [back(v) for v in first.path] if first.path else None,
                "lumps": [back(v) for v in first.lumps] if first.lumps else None,
            }
        )
        there = boxes(scene.model_copy(update={"parts": [other if q.id == p.id else q for q in scene.parts]}))[p.id]
        fits = abs(first.position[2]) > 1e-6 and gap(there, pairs) <= near
        swap[p.id] = other if fits else None
    if not swap:
        return scene, []
    gone = {i for i, q in swap.items() if q is None}
    parts = [swap.get(p.id, p) for p in scene.parts if p.id not in gone and p.parent not in gone]
    kept = {p.id for p in parts}
    done = [f"{i} was in the air: {'left out' if i in gone else 'put on the other side of the body'}" for i in swap]
    motions = [m for m in scene.motions if m.part in kept]
    beats = [b.model_copy(update={"focus": [f for f in b.focus if f in kept]}) for b in scene.beats]
    return scene.model_copy(update={"parts": parts, "motions": motions, "beats": beats, "notes": [*scene.notes, *done]}), done


def tidy(scene: ObjectScene, *, open_up: bool = True) -> tuple[ObjectScene, list[str]]:
    """Mend what has one right answer. Returns the model (the same one if nothing was wrong)
    and what was done, in words. ``open_up`` False: a solid part that hides a labelled one is
    left solid (a model built from a photo is the outside of the thing, and a button set into
    a controller's top is not "sealed inside" it)."""
    parts, done = seen_parts(scene.parts, scene.motions)
    if done:
        # A step that points at a holder points at what it holds: there is nothing else to look at.
        held = {p.id: [c.id for c in parts if c.parent == p.id] for p in parts if p.shape == "marker" and not p.label}
        beats = [b.model_copy(update={"focus": list(dict.fromkeys(i for f in b.focus for i in held.get(f) or [f]))}) for b in scene.beats]
        scene = scene.model_copy(update={"parts": parts, "beats": beats, "notes": [*scene.notes, *done]})
    scene, stray = stray_twins(scene)
    done += stray
    found = boxes(scene)
    extent = _extent(found)
    moving = {m.part for m in scene.motions}
    parents = {p.parent for p in scene.parts if p.parent}

    # The same piece twice in one place: the two surfaces fight and flicker.
    drop: set[str] = set()
    judged = [b for b in found.values() if b.judged]
    for n, a in enumerate(judged):
        for b in judged[n + 1 :]:
            if a.part.id in drop or b.part.id in drop or a.part.shape != b.part.shape:
                continue
            same = all(abs(a.lo[i] - b.lo[i]) < 0.01 * extent and abs(a.hi[i] - b.hi[i]) < 0.01 * extent for i in range(3))
            if same and not b.part.label and b.part.id not in moving and b.part.id not in parents:
                drop.add(b.part.id)
                done.append(f"{b.part.id} was {a.part.id} again in the same place: removed")

    # A labelled part sealed inside a solid one is a tag pointing at nothing you can see.
    shells: set[str] = set()
    for inner in judged if open_up else []:
        if not inner.part.label or inner.part.id in drop:
            continue
        for outer in judged:
            o = outer.part
            if o.id == inner.part.id or o.id in drop or o.casing or o.shape not in _SOLID:
                continue
            if o.opacity < 0.9 or o.material == "glass" or outer.volume < 3 * inner.volume:
                continue
            if o.shape == "lathe" and o.wall:
                continue  # a hollow vessel, open at the top: what is in it shows (soil in a pot)
            # A round shape does not fill its box: only its middle surely hides things.
            inset = 0.15 if o.shape in _ROUND else 0.0
            lo = [outer.lo[i] + inset * (outer.hi[i] - outer.lo[i]) for i in range(3)]
            hi = [outer.hi[i] - inset * (outer.hi[i] - outer.lo[i]) for i in range(3)]
            if all(lo[i] <= inner.lo[i] and inner.hi[i] <= hi[i] for i in range(3)):
                shells.add(o.id)
                done.append(f"{inner.part.id} was sealed inside {o.id}: {o.id} is now a see-through shell")
    if not drop and not shells:
        return scene, done
    data = scene.model_dump()
    data["parts"] = [{**p, "casing": True} if p["id"] in shells else p for p in data["parts"] if p["id"] not in drop]
    data["motions"] = [m for m in data["motions"] if m["part"] not in drop]
    if shells:
        data["cutaway"] = True
    data["notes"] = [*scene.notes, *done]
    return ObjectScene.model_validate(data), done


def describe(scene: ObjectScene, floaters: list[Floater]) -> str:
    """The floaters, in words the builder can act on: where each is and what it is nearest."""
    found = boxes(scene)
    fmt = lambda v: "[" + ", ".join(f"{x:.2f}" for x in v) + "]"  # noqa: E731
    lines = []
    for f in floaters:
        for pid in f.ids:
            b, p = found[pid], found[pid].part
            n = found[f.near]
            under = f", a child of {p.parent} (its position is relative to that)" if p.parent else ""
            lines.append(
                f"- {pid} ({p.shape}{under}): position {fmt(p.position)}, fills {fmt(b.lo)} to {fmt(b.hi)}. "
                f"Nearest is {f.near}, filling {fmt(n.lo)} to {fmt(n.hi)}: {f.gap:.2f} away."
            )
    return "\n".join(lines)
