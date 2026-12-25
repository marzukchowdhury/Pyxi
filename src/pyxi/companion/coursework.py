"""``format_assignment``: a paper laid out the way its course wants it (agents/papers.py).

The style is the one they name, else the one they used last time, else a clean handout. Who they
are comes from their words, the paper itself, or what was used last time; the rest is marked.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from otto.llm.base import ToolSpec

from pyxi.agents.papers import DETAILS, STYLES, style_in

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)
FILE = "coursework.json"
KEPT = ("style", "student", "school")  # what stays the same from one paper to the next

SPEC = ToolSpec(
    name="format_assignment",
    description=(
        "Lay an essay, assignment, report or lab write-up out properly: 'fix the format of my assignment', 'put this in "
        "APA', 'make it MLA', 'organise it and make it look nice'. Quill saves a copy beside it: title page or name "
        "block, real headings, spacing, page numbers, hanging sources, tidy tables, questions set apart from answers. "
        "Every word stays. Spelling and grammar as well ('fix the problems and the format'): fix_writing true, one call, one "
        "file, never a second job for it. Not for their CV, a letter, a sheet or slides."
    ),
    parameters={
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "Its path or name. Leave out for the document open in front."},
            "style": {
                "type": "string",
                "enum": sorted(STYLES),
                "description": "Only when they name one or the paper does. Left out: the one they used last, else clean.",
            },
            "organise": {"type": "boolean", "description": "They want it put into sections with headings."},
            "fix_writing": {
                "type": "boolean",
                "description": "Correct the spelling and grammar too, and write in any part they ask for (an answer, a conclusion).",
            },
            "student": {"type": "string", "description": "Their full name, only if they gave it."},
            "school": {"type": "string"},
            "course": {"type": "string"},
            "instructor": {"type": "string"},
            "due": {"type": "string", "description": "As the paper should show it, '16 January 2027'."},
        },
        "required": [],
    },
)


def last_time(data_dir: Path) -> dict[str, str]:
    try:
        got = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(got[k]) for k in KEPT if got.get(k)} if isinstance(got, dict) else {}


def keep(data_dir: Path, **what: str) -> None:
    now = {**last_time(data_dir), **{k: v for k, v in what.items() if k in KEPT and v}}
    try:
        (Path(data_dir) / FILE).write_text(json.dumps(now, indent=2), encoding="utf-8")
    except OSError:
        log.info("coursework: the style could not be kept")


async def _file(brain: Brain, given: str) -> Path | None:
    """The paper they mean: a path, a file Pyxi made or worked beside, a name, or the one in front."""
    from pyxi.companion import opendoc

    given = given.strip().strip('"')
    if given:
        path = Path(given).expanduser()
        if path.is_file():
            return path
        want = path.name.casefold()
        near = [p for made in opendoc.made_by_pyxi(brain) for p in (made, *made.parent.glob("*.docx")) if p.is_file()]
        for p in near:
            if want in (p.name.casefold(), p.stem.casefold()):
                return p
        for folder in opendoc.usual_folders():
            for p in (folder / path.name, folder / f"{path.name}.docx"):
                if p.is_file():
                    return p
        found = await asyncio.to_thread(opendoc.search_by_name, path.name)
        return next((p for p in found or [] if p.is_file()), None)
    return await opendoc.find(brain, (".docx", ".txt", ".md", ".pdf"))


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    path = await _file(brain, str(args.get("file") or ""))
    if path is None:
        return (
            "format_assignment: not started, that file wasn't found. Find its exact path with search_files and call "
            "this again, or ask them which file."
        )
    if path.suffix.lower() not in (".docx", ".txt", ".md", ".pdf"):
        return f"format_assignment: {path.name} isn't a Word, text or PDF file. Tell them to save it as .docx first."
    data_dir = brain.settings.data_dir
    before = last_time(data_dir)
    words = getattr(brain, "_user_text", "") or ""
    style = style_in(words) or str(args.get("style") or "").lower()
    if style not in STYLES:
        style = before.get("style") or "clean"
    details = {k: " ".join(str(args.get(k) or "").split())[:120] for k in DETAILS}
    keep(data_dir, style=style if style_in(words) else "", student=details["student"], school=details["school"])
    details = {**{k: before[k] for k in ("student", "school") if k in before}, **{k: v for k, v in details.items() if v}}
    job = await brain.jobs.start(
        "quill",
        f"{'Fix and lay' if args.get('fix_writing') else 'Lay'} out {path.name} in {STYLES[style]}",
        files=[str(path)],
        params={"paper": {"style": style, "details": details, "organise": bool(args.get("organise")), "fix": bool(args.get("fix_writing")), "asked": words[:400]}},
    )
    return (
        f"Started {job.id}: {job.agent_name} is laying out a copy of {path.name} in {STYLES[style]}; it takes a few seconds "
        "and a card shows it. Say one short line that names the style, nothing about what is missing."
    )

