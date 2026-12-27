"""Worked examples for the 3D builder: what a good model looks like, part by part.

Very different subjects on purpose (a machine, an organ and an animal), so the builder learns
the rules (real outlines, see-through shells, things that move, arrows for what flows, living
forms that are never boxes) rather than copying one shape. The builder is shown two: the
machine and the organ, or for anything alive the organ and the animal.
"""

from __future__ import annotations

_SHELL = {"material": "plastic", "color": "#aab3bf", "casing": True}

JET = {
    "title": "How the F-35B hovers",
    "cutaway": True,
    "parts": [
        {
            "id": "fuselage",
            "shape": "extrude",
            "axis": "z",
            "size": [10, 1.6, 1.3],
            "position": [0, 0, 0],
            **_SHELL,
            "profile": [
                [5, 0],
                [3.6, 0.3],
                [2.2, 0.55],
                [1.2, 0.85],
                [0, 0.8],
                [-3, 0.7],
                [-4.6, 0.5],
                [-4.9, 0.1],
                [-4.7, -0.35],
                [-2, -0.55],
                [2, -0.5],
                [3.6, -0.22],
            ],
        },
        {
            "id": "canopy",
            "shape": "sphere",
            "size": [1.7, 0.6, 0.75],
            "position": [2.3, 0.75, 0],
            "material": "glass",
            "casing": True,
        },
        {
            "id": "wings",
            "shape": "extrude",
            "axis": "y",
            "size": [6, 0.12, 9],
            "position": [-0.6, -0.1, 0],
            **_SHELL,
            "profile": [
                [1.6, 0.65],
                [-2.0, 4.6],
                [-3.1, 4.6],
                [-3.2, 0.65],
                [-3.2, -0.65],
                [-3.1, -4.6],
                [-2.0, -4.6],
                [1.6, -0.65],
            ],
        },
        {
            "id": "fin_l",
            "shape": "extrude",
            "axis": "z",
            "size": [2, 1.6, 0.1],
            "position": [0, 0, 0.55],
            "rotation": [-18, 0, 0],
            **_SHELL,
            "profile": [[-3, 0.6], [-4.3, 2.1], [-4.9, 2.1], [-4.8, 0.6]],
        },
        {
            "id": "fin_r",
            "shape": "extrude",
            "axis": "z",
            "size": [2, 1.6, 0.1],
            "position": [0, 0, -0.55],
            "rotation": [18, 0, 0],
            **_SHELL,
            "profile": [[-3, 0.6], [-4.3, 2.1], [-4.9, 2.1], [-4.8, 0.6]],
        },
        {
            "id": "tailplane",
            "shape": "extrude",
            "axis": "y",
            "size": [2, 0.1, 5.4],
            "position": [0, -0.05, 0],
            **_SHELL,
            "profile": [
                [-3.7, 0.55],
                [-4.8, 2.6],
                [-5.3, 2.6],
                [-5.2, 0.55],
                [-5.2, -0.55],
                [-5.3, -2.6],
                [-4.8, -2.6],
                [-3.7, -0.55],
            ],
        },
        {
            "id": "fan_duct",
            "shape": "cylinder",
            "axis": "y",
            "size": [1.3, 0.7, 1.3],
            "position": [1.0, 0.15, 0],
            "material": "dark_metal",
        },
        {
            "id": "lift_fan",
            "shape": "gear",
            "axis": "y",
            "teeth": 26,
            "size": [1.15, 0.14, 1.15],
            "position": [1.0, 0.2, 0],
            "material": "metal",
            "label": "Lift fan",
        },
        {
            "id": "shaft",
            "shape": "cylinder",
            "axis": "x",
            "size": [2.6, 0.12, 0.12],
            "position": [-0.4, 0.15, 0],
            "material": "metal",
            "label": "Drive shaft",
        },
        {
            "id": "compressor",
            "shape": "gear",
            "axis": "x",
            "teeth": 30,
            "size": [0.16, 0.78, 0.78],
            "position": [-1.6, 0.05, 0],
            "material": "brushed_metal",
            "label": "Compressor",
        },
        {
            "id": "engine",
            "shape": "lathe",
            "axis": "x",
            "size": [2.4, 0.8, 0.8],
            "position": [-2.9, 0.05, 0],
            "profile": [[-1.2, 0.3], [-0.9, 0.4], [0.7, 0.4], [1.0, 0.36], [1.2, 0.26]],
            "material": "dark_metal",
            "label": "Engine",
        },
        {
            "id": "engine_flange",
            "parent": "engine",
            "shape": "ring",
            "axis": "x",
            "size": [0.08, 0.86, 0.86],
            "position": [0.7, 0, 0],
            "material": "brushed_metal",
        },
        {
            "id": "nozzle",
            "shape": "cylinder",
            "axis": "y",
            "taper": 0.7,
            "size": [0.62, 0.9, 0.62],
            "position": [-4.4, -0.55, 0],
            "material": "brushed_metal",
            "label": "Swivel nozzle",
        },
        {
            "id": "air_fan",
            "shape": "arrow",
            "path": [[0, 0, 0], [0, -2.4, 0]],
            "size": [0.4, 2.4, 0.4],
            "position": [1.0, -0.45, 0],
        },
        {
            "id": "air_nozzle",
            "shape": "arrow",
            "path": [[0, 0, 0], [0, -2.0, 0]],
            "size": [0.4, 2.0, 0.4],
            "position": [-4.4, -1.05, 0],
        },
        {
            "id": "roll_l",
            "shape": "cylinder",
            "axis": "y",
            "size": [0.26, 0.3, 0.26],
            "position": [-1.4, -0.2, 3.4],
            "material": "dark_metal",
            "label": "Roll posts",
        },
        {
            "id": "roll_r",
            "shape": "cylinder",
            "axis": "y",
            "size": [0.26, 0.3, 0.26],
            "position": [-1.4, -0.2, -3.4],
            "material": "dark_metal",
        },
    ],
    "motions": [
        {"part": "lift_fan", "kind": "spin", "axis": "y", "speed": 3},
        {"part": "compressor", "kind": "spin", "axis": "x", "speed": 4},
        {"part": "shaft", "kind": "spin", "axis": "x", "speed": 3},
    ],
    "beats": [
        {"title": "The B is the hoverer", "narration": "...", "at": 0, "camera": "iso"},
        {
            "title": "Engine spins the fan",
            "narration": "...",
            "at": 2,
            "camera": "side",
            "focus": ["engine", "shaft", "lift_fan"],
        },
        {
            "title": "Air goes down",
            "narration": "...",
            "at": 4,
            "camera": "iso",
            "focus": ["lift_fan", "nozzle", "air_fan", "air_nozzle"],
        },
    ],
}

_MUSCLE = {"organic": True, "material": "skin", "color": "#c8505a"}

HEART = {
    "title": "How your heart beats",
    "parts": [
        {
            "id": "lv",
            "shape": "sphere",
            "size": [2.2, 3.0, 2.0],
            "position": [0.6, -0.9, 0],
            **_MUSCLE,
            "label": "Left ventricle",
        },
        {
            "id": "rv",
            "shape": "sphere",
            "size": [2.0, 2.6, 1.8],
            "position": [-0.8, -0.6, 0.4],
            **_MUSCLE,
            "label": "Right ventricle",
        },
        {
            "id": "la",
            "shape": "sphere",
            "size": [1.4, 1.2, 1.3],
            "position": [0.9, 1.0, -0.2],
            "organic": True,
            "material": "skin",
            "color": "#b8454f",
            "label": "Left atrium",
        },
        {
            "id": "ra",
            "shape": "sphere",
            "size": [1.4, 1.3, 1.3],
            "position": [-1.2, 0.9, 0.2],
            "organic": True,
            "material": "skin",
            "color": "#b8454f",
            "label": "Right atrium",
        },
        {
            "id": "aorta",
            "shape": "limb",
            "organic": True,
            "path": [[0.2, 0.6, 0], [0.3, 2.4, 0], [1.3, 3.0, 0], [2.0, 2.2, 0], [2.1, 0.6, 0]],
            "radii": [0.42, 0.36, 0.32, 0.28, 0.24],
            "material": "skin",
            "color": "#d9666d",
            "label": "Aorta",
        },
        {
            "id": "pulmonary",
            "shape": "limb",
            "organic": True,
            "path": [[-0.4, 0.5, 0.4], [-0.6, 2.2, 0.5], [-1.6, 2.8, 0.3]],
            "radii": [0.36, 0.3, 0.24],
            "material": "skin",
            "color": "#6f86c9",
        },
        {
            "id": "valve",
            "shape": "ring",
            "axis": "y",
            "size": [0.7, 0.08, 0.7],
            "position": [0.25, 0.55, 0],
            "material": "ceramic",
            "color": "#f3e6d8",
            "label": "Valve",
        },
        {
            "id": "blood_in",
            "shape": "arrow",
            "path": [[-2.6, 2.2, 0.3], [-1.4, 1.0, 0.3], [-0.9, -0.6, 0.4]],
            "size": [0.4, 3, 0.4],
            "color": "#5f8cff",
            "material": "emissive",
        },
        {
            "id": "blood_out",
            "shape": "arrow",
            "path": [[0.6, -1.2, 0], [0.3, 1.2, 0], [0.4, 2.6, 0]],
            "size": [0.4, 3, 0.4],
            "color": "#ff5a64",
            "material": "emissive",
        },
    ],
    "motions": [
        {"part": "lv", "kind": "oscillate", "prop": "scale", "amount": -0.08, "period": 0.8},
        {"part": "rv", "kind": "oscillate", "prop": "scale", "amount": -0.08, "period": 0.8},
        {
            "part": "la",
            "kind": "oscillate",
            "prop": "scale",
            "amount": -0.06,
            "period": 0.8,
            "phase": 0.5,
        },
        {
            "part": "ra",
            "kind": "oscillate",
            "prop": "scale",
            "amount": -0.06,
            "period": 0.8,
            "phase": 0.5,
        },
    ],
    "beats": [
        {"title": "Four rooms, one pump", "narration": "...", "at": 0, "camera": "front"},
        {
            "title": "Blue blood comes home",
            "narration": "...",
            "at": 2,
            "camera": "front",
            "focus": ["ra", "rv", "blood_in"],
        },
        {
            "title": "Red blood goes out",
            "narration": "...",
            "at": 4,
            "camera": "iso",
            "focus": ["lv", "aorta", "blood_out"],
        },
    ],
}

# It does what its title says: hangs upside down, turns head, front, then back, and stands on
# the ground. (Until 25 December this example only wobbled, and so did what was built from it.)
_FUR = {"organic": True, "material": "fabric", "color": "#d98a3d"}
_DARK = {"organic": True, "material": "fabric", "color": "#a85f22"}
_PALE = {"organic": True, "material": "fabric", "color": "#f6e7d2"}
_STRIPE = [[-0.62, 0.0, 0.0], [-0.42, 0.44, 0.0], [0.0, 0.62, 0.0], [0.42, 0.44, 0.0], [0.62, 0.0, 0.0]]
CAT = {
    "title": "How a cat lands on its feet",
    "parts": [
        {"id": "ground", "shape": "rounded_box", "size": [7, 0.25, 9], "position": [0, -0.12, 0], "color": "#5d6570"},
        {"id": "ledge", "shape": "rounded_box", "size": [3.4, 0.5, 2.6], "position": [0, 9.2, -5.2], "color": "#9a8f86", "label": "Third floor"},
        # Nothing to draw: it does the falling, and both halves hang on it.
        {"id": "cat", "shape": "marker", "position": [0, 2.35, 0]},
        {"id": "front", "shape": "blob", "parent": "cat", "position": [0, 0, 0.9],
         "lumps": [[0, 0, 0.55, 0.66, 0.78, 0.8], [0, -0.02, -0.45, 0.62, 0.68, 0.85]],
         "path": [[0, 0.25, 0.9], [0, 0.75, 1.55]], "radii": [0.5, 0.4], **_FUR, "label": "Front half"},
        {"id": "back", "shape": "blob", "parent": "cat", "position": [0, 0, -0.9],
         "lumps": [[0, 0, 0.45, 0.62, 0.68, 0.85], [0, 0.04, -0.6, 0.68, 0.76, 0.8]], **_FUR, "label": "Back half"},
        {"id": "head", "shape": "blob", "parent": "front", "position": [0, 1.0, 1.75],
         "lumps": [[0, 0, 0, 0.72, 0.64, 0.62], [0.34, -0.14, 0.18, 0.34, 0.3, 0.34], [-0.34, -0.14, 0.18, 0.34, 0.3, 0.34]], "blend": 0.4, **_FUR, "label": "Head and inner ear"},
        {"id": "muzzle", "shape": "blob", "parent": "head", "position": [0, -0.2, 0.56], "lumps": [[0.13, 0, 0, 0.19, 0.16, 0.18], [-0.13, 0, 0, 0.19, 0.16, 0.18], [0, -0.13, -0.04, 0.16, 0.12, 0.15]], **_PALE},
        {"id": "nose", "shape": "sphere", "parent": "head", "size": [0.16, 0.11, 0.1], "position": [0, -0.07, 0.75], "organic": True, "color": "#d9707a"},
        {"id": "ear", "shape": "cone", "parent": "head", "size": [0.46, 0.68, 0.2], "position": [0.42, 0.72, -0.05], "rotation": [0, 0, -14], "mirror": True, **_FUR},
        {"id": "ear_in", "shape": "cone", "parent": "head", "size": [0.28, 0.46, 0.12], "position": [0.42, 0.69, 0.04], "rotation": [0, 0, -14], "mirror": True, "organic": True, "color": "#e9a49a"},
        {"id": "eye", "shape": "sphere", "parent": "head", "size": [0.25, 0.27, 0.12], "position": [0.29, 0.1, 0.56], "mirror": True, "organic": True, "material": "ceramic", "color": "#a8d84e"},
        {"id": "pupil", "shape": "sphere", "parent": "head", "size": [0.08, 0.22, 0.06], "position": [0.29, 0.1, 0.61], "mirror": True, "organic": True, "color": "#15171a"},
        {"id": "whisker", "shape": "tube", "parent": "head", "path": [[0.18, -0.2, 0.62], [0.6, -0.14, 0.62], [1.0, -0.2, 0.5]], "radius": 0.014, "mirror": True, "color": "#ffffff"},
        {"id": "front_leg", "shape": "limb", "parent": "front", "position": [0.36, -0.3, 0.6], "path": [[0, 0, 0], [0, -0.75, -0.12], [0, -1.55, 0.04], [0, -1.86, 0.2]], "radii": [0.34, 0.22, 0.16, 0.19], "mirror": True, **_FUR, "label": "Front legs"},
        {"id": "front_paw", "shape": "sphere", "parent": "front_leg", "size": [0.4, 0.28, 0.52], "position": [0, -1.88, 0.24], "mirror": True, **_PALE},
        {"id": "hind_leg", "shape": "limb", "parent": "back", "position": [0.4, -0.1, -0.65], "path": [[0, 0, 0], [0, -0.7, 0.28], [0, -1.25, -0.3], [0, -1.95, -0.05], [0, -2.06, 0.15]], "radii": [0.52, 0.36, 0.18, 0.15, 0.19], "mirror": True, **_FUR},
        {"id": "hind_paw", "shape": "sphere", "parent": "hind_leg", "size": [0.4, 0.28, 0.56], "position": [0, -2.08, 0.17], "mirror": True, **_PALE},
        {"id": "tail", "shape": "limb", "parent": "back", "position": [0, 0.35, -1.25], "path": [[0, 0, 0], [0, 0.25, -0.8], [0, 1.0, -1.45], [0, 1.9, -1.5], [0, 2.4, -1.15]], "radii": [0.22, 0.19, 0.18, 0.17, 0.12], **_FUR, "label": "Tail"},
        {"id": "stripe_1", "shape": "tube", "parent": "front", "position": [0, 0.06, -0.25], "path": _STRIPE, "radius": 0.075, **_DARK},
        {"id": "stripe_2", "shape": "tube", "parent": "back", "position": [0, 0.06, 0.35], "path": _STRIPE, "radius": 0.075, **_DARK},
        {"id": "stripe_3", "shape": "tube", "parent": "back", "position": [0, 0.1, -0.45], "path": [[x * 1.08, y * 1.08, z] for x, y, z in _STRIPE], "radius": 0.075, **_DARK},
    ],
    "motions": [
        {"part": "cat", "kind": "keyframes", "keys": [{"t": 0, "position": [0, 9.4, 0]}, {"t": 3, "position": [0, 7.6, 0]}, {"t": 6, "position": [0, 5.2, 0]}, {"t": 8.4, "position": [0, 2.35, 0]}, {"t": 8.9, "position": [0, 1.95, 0]}, {"t": 9.6, "position": [0, 2.35, 0]}]},
        {"part": "front", "kind": "keyframes", "keys": [{"t": 0, "rotation": [0, 0, 180]}, {"t": 2.6, "rotation": [0, 0, 180]}, {"t": 5, "rotation": [0, 0, 0]}]},
        {"part": "back", "kind": "keyframes", "keys": [{"t": 0, "rotation": [0, 0, 180]}, {"t": 2.6, "rotation": [0, 0, 180]}, {"t": 5, "rotation": [0, 0, 215]}, {"t": 7.4, "rotation": [0, 0, 360]}]},
        {"part": "head", "kind": "keyframes", "keys": [{"t": 1.4, "rotation": [0, 0, 0]}, {"t": 2.8, "rotation": [0, 0, -110]}, {"t": 5, "rotation": [0, 0, 0]}]},
        {"part": "tail", "kind": "oscillate", "prop": "rotation", "axis": "z", "amount": 28, "period": 1.2, "start": 2.5, "end": 8},
    ],
    "beats": [
        {"title": "Upside down", "narration": "...", "at": 0, "camera": "side", "focus": ["front", "back"]},
        {"title": "Head first", "narration": "...", "at": 2, "camera": "iso", "focus": ["head"]},
        {"title": "Front, then back", "narration": "...", "at": 4, "camera": "iso", "focus": ["front", "back", "tail"]},
        {"title": "Paws down", "narration": "...", "at": 7.5, "camera": "side", "focus": ["front_leg", "hind_leg"]},
    ],
}

# Electronics: real materials in real colours, and the fine detail (pins, traces, a die's cells)
# asked for by name with `surface`, never modelled. The only bright things are the flows.
CHIP = {
    "title": "Inside an AI chip",
    "parts": [
        {
            "id": "board",
            "size": [9, 0.3, 9],
            "material": "pcb",
            "surface": "traces",
            "label": "Package board",
        },
        {
            "id": "contacts",
            "size": [8.4, 0.1, 8.4],
            "position": [0, -0.2, 0],
            "material": "pcb",
            "surface": "pins",
            "density": 1.5,
            "label": "Contacts",
        },
        {
            "id": "pads",
            "size": [0.5, 0.04, 7],
            "position": [4.1, 0.17, 0],
            "material": "gold",
            "surface": "pins",
            "density": 2,
            "mirror": True,
        },
        {
            "id": "interposer",
            "size": [7, 0.1, 4.4],
            "position": [0, 0.2, 0],
            "material": "silicon",
            "color": "#3a3f4a",
        },
        {
            "id": "die",
            "size": [3.2, 0.22, 3.2],
            "position": [0, 0.36, 0],
            "material": "silicon",
            "surface": "cells",
            "label": "Compute die",
        },
        {
            "id": "memory",
            "size": [1.3, 0.3, 2.8],
            "position": [2.6, 0.4, 0],
            "material": "silicon",
            "color": "#23262e",
            "surface": "cells",
            "density": 2,
            "mirror": True,
            "label": "Memory stack",
        },
        {
            "id": "caps",
            "size": [5.6, 0.14, 0.3],
            "position": [0, 0.22, 3.2],
            "material": "ceramic",
            "color": "#8a6a4a",
            "surface": "vents",
            "density": 2,
        },
        {
            "id": "lid",
            "shape": "rounded_box",
            "size": [8, 0.6, 6.2],
            "position": [0, 0.5, -0.4],
            "material": "brushed_metal",
            "surface": "brushed",
            "casing": True,
            "label": "Metal lid",
        },
        {
            "id": "data",
            "shape": "arrow",
            "path": [[1.9, 0.75, 0.6], [0.6, 0.75, 0.6]],
            "radius": 0.07,
            "color": "#6fd3ff",
            "material": "emissive",
            "mirror": True,
        },
        {
            "id": "heat",
            "shape": "arrow",
            "path": [[0, 0.6, 0], [0, 2.2, 0]],
            "radius": 0.09,
            "color": "#ff8a4c",
            "material": "emissive",
        },
    ],
    "motions": [
        {"part": "die", "kind": "pulse", "period": 1.2},
        {"part": "data", "kind": "pulse", "period": 0.6},
    ],
    "beats": [
        {"title": "Under a metal lid", "narration": "...", "at": 0, "camera": "iso"},
        {"title": "A city in silicon", "narration": "...", "at": 2.5, "camera": "close", "focus": ["die", "memory"], "cutaway": True},
        {"title": "Thousands of contacts", "narration": "...", "at": 5, "camera": "below", "focus": ["contacts"]},
    ],
}

# --------------------------------------------------------------------------- from a photo
# Everyday things built the way a photo of them needs (scenes/photo.py): a body from its
# cross-sections, a hollow vessel, a bent tube, legs that reach what they hold up. Each stands
# upright with its front to +z, and every part touches the next: nothing hangs in the air.
_UPPER = {"material": "fabric", "color": "#23262d"}

SNEAKER = {
    "title": "Black running shoe",
    "parts": [
        {"id": "sole", "shape": "loft", "axis": "z", "material": "rubber", "color": "#f1f0ea", "label": "Sole",
         "sections": [[-5.15, 1.2, 0.8, 0.45, 0.8], [-4.9, 2.5, 0.9, 0.45, 0.5], [-3.4, 3.0, 0.95, 0.47, 0.45], [0, 3.1, 0.8, 0.4, 0.45], [3.4, 3.6, 0.7, 0.35, 0.5], [4.9, 2.5, 0.55, 0.4, 0.6], [5.2, 1.1, 0.4, 0.42, 0.9]]},
        {"id": "outsole", "shape": "loft", "axis": "z", "material": "rubber", "color": "#b98a4e",
         "sections": [[-4.9, 2.4, 0.16, 0.06, 0.4], [-3.4, 2.9, 0.16, 0.06, 0.4], [3.4, 3.5, 0.16, 0.06, 0.4], [4.9, 2.2, 0.16, 0.14, 0.4]]},
        {"id": "upper", "shape": "loft", "axis": "z", **_UPPER, "label": "Upper",
         "sections": [[-5.0, 1.0, 1.2, 1.9, 1], [-4.8, 2.1, 2.5, 1.95, 0.8], [-3.6, 2.8, 3.3, 2.35, 0.7], [-1.5, 3.0, 2.9, 2.15, 0.75], [0.8, 3.1, 2.0, 1.7, 0.8], [3.2, 3.3, 1.3, 1.35, 0.85], [4.7, 2.3, 0.85, 1.05, 0.9], [5.0, 1.0, 0.35, 0.9, 1]]},
        {"id": "toe_cap", "shape": "loft", "axis": "z", "material": "rubber", "color": "#2f333b",
         "sections": [[3.0, 3.36, 1.2, 1.3, 0.85], [4.0, 3.1, 1.1, 1.2, 0.9], [4.75, 2.36, 0.9, 1.06, 0.9], [5.04, 1.05, 0.4, 0.9, 1]]},
        {"id": "collar", "shape": "torus", "axis": "y", "size": [2.7, 0.5, 2.7], "position": [0, 3.85, -2.9], "rotation": [-8, 0, 0], "material": "fabric", "color": "#3a3f49", "label": "Collar"},
        {"id": "lace_1", "shape": "tube", "position": [0, 3.38, -0.6], "path": [[-0.85, -0.15, 0], [0, 0.1, 0.25], [0.85, -0.15, 0]], "radius": 0.09, "material": "fabric", "color": "#c8372d", "label": "Laces"},
        {"id": "lace_2", "shape": "tube", "position": [0, 3.02, 0.2], "path": [[-0.85, -0.15, 0], [0, 0.1, 0.25], [0.85, -0.15, 0]], "radius": 0.09, "material": "fabric", "color": "#c8372d"},
        {"id": "lace_3", "shape": "tube", "position": [0, 2.68, 1.0], "path": [[-0.85, -0.15, 0], [0, 0.1, 0.25], [0.85, -0.15, 0]], "radius": 0.09, "material": "fabric", "color": "#c8372d"},
        {"id": "lace_4", "shape": "tube", "position": [0, 2.38, 1.8], "path": [[-0.85, -0.15, 0], [0, 0.1, 0.25], [0.85, -0.15, 0]], "radius": 0.09, "material": "fabric", "color": "#c8372d"},
        {"id": "stripe", "shape": "extrude", "axis": "x", "size": [0.08, 0.9, 2.8], "position": [1.5, 2.05, -0.5], "mirror": True, "material": "plastic", "color": "#e9e9e6",
         "profile": [[-1.3, -0.3], [0.4, -0.1], [1.5, 0.5], [0.4, 0.22], [-0.9, 0.05]]},
        {"id": "heel_tab", "shape": "rounded_box", "size": [0.7, 1.0, 0.2], "position": [0, 3.3, -4.75], "material": "fabric", "color": "#c8372d"},
    ],
    "beats": [
        {"title": "A running shoe", "narration": "...", "at": 0, "camera": "iso"},
        {"title": "Foam under the heel", "narration": "...", "at": 2.5, "camera": "side", "focus": ["sole", "outsole"]},
        {"title": "Take it apart?", "narration": "...", "at": 5, "camera": "iso"},
    ],
}

_PAINT = {"material": "painted", "color": "#b3202a"}

HATCHBACK = {
    "title": "Red hatchback",
    "parts": [
        {"id": "body", "shape": "loft", "axis": "z", **_PAINT, "surface": "panel_lines", "label": "Body",
         "sections": [[-4.5, 3.1, 1.0, 1.4, 0.5], [-3.9, 3.5, 1.45, 1.25, 0.45], [-1.5, 3.6, 1.5, 1.2, 0.4], [1.5, 3.6, 1.5, 1.2, 0.4], [3.5, 3.5, 1.3, 1.15, 0.45], [4.5, 3.0, 0.8, 1.0, 0.55]]},
        {"id": "cabin", "shape": "loft", "axis": "z", "material": "plastic", "color": "#10151b", "label": "Windows",
         "sections": [[-4.1, 2.9, 0.3, 2.0, 0.5], [-3.2, 3.1, 1.1, 2.45, 0.45], [0.2, 3.1, 1.15, 2.5, 0.45], [1.9, 2.9, 0.2, 2.0, 0.5]]},
        {"id": "wheel_fl", "shape": "kit", "kit": "wheel", "axis": "x", "size": [0.6, 1.5, 1.5], "position": [1.62, 0.75, 2.8], "label": "Wheel"},
        {"id": "wheel_fr", "shape": "kit", "kit": "wheel", "axis": "x", "size": [0.6, 1.5, 1.5], "position": [-1.62, 0.75, 2.8]},
        {"id": "wheel_rl", "shape": "kit", "kit": "wheel", "axis": "x", "size": [0.6, 1.5, 1.5], "position": [1.62, 0.75, -2.7]},
        {"id": "wheel_rr", "shape": "kit", "kit": "wheel", "axis": "x", "size": [0.6, 1.5, 1.5], "position": [-1.62, 0.75, -2.7]},
        {"id": "headlight", "shape": "sphere", "size": [0.8, 0.4, 0.5], "position": [1.1, 1.3, 4.3], "mirror": True, "material": "glass", "color": "#f4f6f8", "label": "Headlight"},
        {"id": "grille", "shape": "rounded_box", "size": [1.5, 0.3, 0.12], "position": [0, 1.0, 4.46], "material": "rubber", "color": "#15171a", "surface": "grille"},
        {"id": "bumper", "shape": "rounded_box", "size": [3.0, 0.4, 0.3], "position": [0, 0.72, 4.3], "material": "plastic", "color": "#22252a"},
        {"id": "tail_light", "shape": "rounded_box", "size": [0.7, 0.4, 0.12], "position": [1.2, 1.55, -4.42], "mirror": True, "material": "emissive", "color": "#d21a1a"},
        {"id": "mirror", "shape": "rounded_box", "size": [0.4, 0.26, 0.2], "position": [1.85, 2.05, 1.5], "mirror": True, **_PAINT},
        {"id": "handle", "shape": "rounded_box", "size": [0.06, 0.1, 0.5], "position": [1.8, 1.7, -0.2], "mirror": True, "material": "metal"},
    ],
    "motions": [
        {"part": "wheel_fl", "kind": "spin", "axis": "x", "speed": 0.4},
        {"part": "wheel_fr", "kind": "spin", "axis": "x", "speed": 0.4},
        {"part": "wheel_rl", "kind": "spin", "axis": "x", "speed": 0.4},
        {"part": "wheel_rr", "kind": "spin", "axis": "x", "speed": 0.4},
    ],
    "beats": [
        {"title": "A small hatchback", "narration": "...", "at": 0, "camera": "iso"},
        {"title": "Short nose, tall cabin", "narration": "...", "at": 2.5, "camera": "side", "focus": ["body", "cabin"]},
        {"title": "Look inside?", "narration": "...", "at": 5, "camera": "iso"},
    ],
}

_OAK = {"material": "wood", "color": "#9a6a3c"}

CHAIR = {
    "title": "Oak dining chair",
    "parts": [
        {"id": "seat", "shape": "rounded_box", "size": [4.4, 0.5, 4.2], "position": [0, 4.4, 0], "material": "fabric", "color": "#c9c2b2", "label": "Seat"},
        {"id": "seat_frame", "shape": "box", "size": [4.2, 0.5, 4.0], "position": [0, 4.0, 0], **_OAK},
        {"id": "front_leg", "shape": "box", "size": [0.38, 4.0, 0.38], "position": [1.9, 2.0, 1.8], "mirror": True, **_OAK, "label": "Leg"},
        {"id": "back_post", "shape": "box", "size": [0.38, 9.4, 0.38], "position": [1.9, 4.7, -1.85], "mirror": True, **_OAK, "label": "Back post"},
        {"id": "top_rail", "shape": "rounded_box", "size": [4.2, 0.8, 0.3], "position": [0, 9.0, -1.85], **_OAK, "label": "Top rail"},
        {"id": "low_rail", "shape": "box", "size": [3.5, 0.3, 0.22], "position": [0, 5.6, -1.85], **_OAK},
        {"id": "slat_mid", "shape": "box", "size": [0.6, 3.1, 0.14], "position": [0, 7.15, -1.85], **_OAK, "label": "Slat"},
        {"id": "slat_side", "shape": "box", "size": [0.5, 3.1, 0.14], "position": [1.0, 7.15, -1.85], "mirror": True, **_OAK},
        {"id": "side_stretcher", "shape": "box", "size": [0.22, 0.22, 3.4], "position": [1.9, 1.5, -0.02], "mirror": True, **_OAK},
        {"id": "front_stretcher", "shape": "box", "size": [3.5, 0.22, 0.22], "position": [0, 2.2, 1.8], **_OAK},
    ],
    "beats": [
        {"title": "A dining chair", "narration": "...", "at": 0, "camera": "iso"},
        {"title": "Legs tied together", "narration": "...", "at": 2.5, "camera": "side", "focus": ["side_stretcher", "front_stretcher"]},
        {"title": "Take it apart?", "narration": "...", "at": 5, "camera": "iso"},
    ],
}

EXAMPLES = (JET, HEART)
# For a made thing in a photo: a shoe, a car and a chair.
PHOTO_EXAMPLES = (SNEAKER, HATCHBACK, CHAIR)
# For anything alive: the organ and the animal.
LIVING_EXAMPLES = (HEART, CAT)
# For electronics: the machine and the chip.
ELECTRONIC_EXAMPLES = (JET, CHIP)
