"""The 3D explanation panel draws on its own glass, at its full size (live, 15 December: a
'how a gun fires' scene floated over the page in Docs, labels and all, and sat off-centre)."""

import re
from pathlib import Path

RENDERER = Path(__file__).resolve().parents[1] / "desktop/src/renderer/src"


def test_the_3d_views_are_measured_without_the_grow_in_animation() -> None:
    for name in ("scene/SceneView.tsx", "scene/ObjectView.tsx"):
        assert "resize={{ offsetSize: true }}" in (RENDERER / name).read_text(encoding="utf-8"), name


def test_the_drawing_and_its_labels_stay_on_the_plate() -> None:
    css = (RENDERER / "overlay/overlay.css").read_text(encoding="utf-8")
    canvas = re.search(r"\.explain-canvas \{[^}]*\}", css).group(0)
    assert "overflow: hidden" in canvas
    plate = re.search(r"\.plate \{.*?\}", css, re.S).group(0)
    # Only the top edge dissolves: the plate is solid well before the middle, where the
    # camera puts what each step is about.
    stops = re.findall(r"mask-image: linear-gradient\(180deg, transparent 0%, #000 (\d+)%\)", plate)
    assert stops and all(int(s) <= 20 for s in stops)
