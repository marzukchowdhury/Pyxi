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
    # Solid all the way up: whatever was open showed through a clear top and turned it grey.
    assert "mask-image" not in plate and "backdrop-filter" not in plate
    assert not re.search(r"linear-gradient\([^;]*rgba\(", plate)
