"""The 3D explanation layer's data model: scene spec, exploded views, gallery."""

from pyxi.scenes.explode import build_exploded_scene
from pyxi.scenes.gallery import GALLERY, TITLES, asked_for, get_scene
from pyxi.scenes.spec import SceneEdge, SceneNode, SceneSpec, SceneStep, parse_scene, tool_schema

__all__ = [
    "GALLERY",
    "TITLES",
    "SceneEdge",
    "SceneNode",
    "SceneSpec",
    "SceneStep",
    "asked_for",
    "build_exploded_scene",
    "get_scene",
    "parse_scene",
    "tool_schema",
]
