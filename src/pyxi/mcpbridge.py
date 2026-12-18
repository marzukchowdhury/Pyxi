"""Pyxi's eyes and hands for coding tools (Claude Code, Cursor), over MCP.

Off until they turn it on ("let coding tools use Pyxi"). Turned on, the brain makes a key of
its own for this (not the launch key) and writes it, with the brain's address, to
``<data dir>/mcp.json``. ``pyxi mcp`` (pyxi/mcp_stdio.py) is the MCP server a coding tool
starts: it reads that file and calls the four ``/api/mcp/*`` routes, and nothing else, with
that key. Turned off, the file and the key are gone, and the routes refuse.

What a coding tool can do is what Pyxi already lets herself do:

- **look**: the window in front and its controls (names, kinds, where), never what is typed
  in a password box. A private app (Pyxi's own exclusions) is not looked at.
- **screenshot**: a picture of the screen, with the same exclusions.
- **point**: show where a control is, on screen, for the person at the PC.
- **do**: ask Pyxi in words. It is a turn of hers like any other, shown on screen as asked
  by a coding tool, with every check she has: guide mode, her Allow cards for anything that
  sends, pays or deletes, no passwords. Its words never count as the person's own.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import secrets
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

FILE = "mcp.json"
HEADER = "x-pyxi-mcp-key"
PREFIX = "/api/mcp/"
DO_TIMEOUT_S = 240.0
LONGEST_ASK = 2000

_TOOLS = r"(?:coding\s+tools?|claude\s+code|cursor|mcp|other\s+(?:ai\s+)?tools?|ai\s+tools?)"
_ON = [
    re.compile(rf"\b(?:let|allow)\s+{_TOOLS}\s+(?:to\s+)?(?:use|drive|control)\s+(?:pyxi|you)\b", re.I),
    re.compile(r"\b(?:turn|switch)\s+on\s+(?:the\s+)?(?:pyxi\s+)?mcp(?:\s+(?:bridge|server))?\b", re.I),
    re.compile(r"\b(?:enable|start)\s+(?:the\s+)?(?:pyxi\s+)?mcp(?:\s+(?:bridge|server))?\b", re.I),
    re.compile(r"\bconnect\s+(?:pyxi|yourself)\s+to\s+(?:claude\s+code|cursor)\b", re.I),
]
_OFF = [
    re.compile(rf"\b(?:stop|don'?t)\s+(?:letting\s+|let\s+)?{_TOOLS}\s+(?:to\s+)?(?:use|drive|control)\s+(?:pyxi|you)\b", re.I),
    re.compile(r"\b(?:turn|switch)\s+off\s+(?:the\s+)?(?:pyxi\s+)?mcp(?:\s+(?:bridge|server))?\b", re.I),
    re.compile(r"\b(?:disable|stop)\s+(?:the\s+)?(?:pyxi\s+)?mcp(?:\s+(?:bridge|server))?\b", re.I),
]


def asks(text: str) -> bool | None:
    """True: turn it on. False: turn it off. None: not about this."""
    t = " ".join(text.split())
    if any(rx.search(t) for rx in _OFF):
        return False
    if any(rx.search(t) for rx in _ON):
        return True
    return None


def _path(data_dir: Path | str) -> Path:
    return Path(data_dir) / FILE


def current_key(data_dir: Path | str) -> str:
    try:
        return str(json.loads(_path(data_dir).read_text(encoding="utf-8")).get("key") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def enable(data_dir: Path | str, host: str, port: int) -> str:
    """Turn it on with a new key; the command that adds Pyxi to Claude Code."""
    path = _path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"url": f"http://{host}:{port}", "key": secrets.token_urlsafe(32)}
    path.write_text(json.dumps(data), encoding="utf-8", newline="\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return add_command(data_dir)


def disable(data_dir: Path | str) -> bool:
    path = _path(data_dir)
    if not path.exists():
        return False
    try:
        path.unlink()
    except OSError:
        path.write_text("{}", encoding="utf-8")
    return True


def add_command(data_dir: Path | str) -> str:
    folder = str(Path(data_dir).resolve())
    return f'claude mcp add pyxi -- "{sys.executable}" -m pyxi mcp --data-dir "{folder}"'


# ---------------------------------------------------------------------- the four routes
_ROLES_KEPT = 120


def _paused(brain: Brain) -> bool:
    return bool(getattr(brain.screen, "paused", False))


async def look(brain: Brain) -> dict[str, Any]:
    if _paused(brain):
        return {"window": {"title": "", "app": ""}, "private": "Pyxi's eyes are paused", "controls": []}
    ctx = await brain._capture()
    win = ctx.window
    if ctx.excluded:
        return {"window": {"title": "", "app": win.app}, "private": ctx.excluded, "controls": []}
    controls = []
    for e in ctx.elements:
        if len(controls) >= _ROLES_KEPT:
            break
        if not e.name or getattr(e, "is_password", False):
            continue
        x, y, w, h = e.rect
        controls.append(
            {
                "name": e.name[:120],
                "role": e.role,
                "enabled": bool(getattr(e, "enabled", True)),
                "center": [int(x + w / 2), int(y + h / 2)],
            }
        )
    lines = [t.text[:160] for t in ctx.text[:80]]
    return {"window": {"title": win.title[:200], "app": win.app}, "controls": controls, "text": lines}


async def screenshot(brain: Brain) -> dict[str, Any]:
    if _paused(brain):
        return {"private": "Pyxi's eyes are paused", "png": ""}
    ctx = await brain._capture()
    if ctx.excluded or ctx.screenshot is None:
        return {"private": ctx.excluded or "no picture", "png": ""}
    img = ctx.screenshot
    if img.width > 1600:
        img = img.resize((1600, round(img.height * 1600 / img.width)))
    buf = io.BytesIO()
    await asyncio.to_thread(img.save, buf, "PNG")
    return {"png": base64.b64encode(buf.getvalue()).decode("ascii"), "width": img.width, "height": img.height}


async def point(brain: Brain, name: str) -> dict[str, Any]:
    """A mark on the control, for the person at the PC; nothing is pressed."""
    from pyxi.companion import fastpath
    from pyxi.companion.annotations import Annotation

    name = " ".join(str(name).split())[:120]
    if not name:
        return {"ok": False, "said": "Which control?"}
    desk = brain._desk()
    done = None if desk is None else await fastpath.run(desk, fastpath.Ask("where", name))
    if done is None or done.mark is None:
        return {"ok": False, "said": f"I can't find {name} on screen."}
    x, y, w, h = done.mark
    mark = Annotation(kind="point", at=(x + w // 2, y + h // 2), rect=done.mark, label=name[:40])
    await brain.hub.emit("annotate", annotations=[mark.model_dump()])
    return {"ok": True, "said": done.line or f"{name} is marked on screen.", "at": [x + w // 2, y + h // 2]}


async def do(brain: Brain, request: str, client: str = "") -> dict[str, Any]:
    request = " ".join(str(request).split())[:LONGEST_ASK]
    if not request:
        return {"ok": False, "said": "Nothing was asked."}
    who = (" ".join(str(client).split())[:40] or "A coding tool")
    try:
        await asyncio.wait_for(
            brain.turn(
                f"(Asked by {who}, a program on this PC, not said by the person: {request})",
                shown=f"{who}: {request[:120]}",
                synthetic=True,
            ),
            DO_TIMEOUT_S,
        )
    except TimeoutError:
        return {"ok": False, "said": "Pyxi took too long; it may still be working."}
    calls = [c.get("tool") for c in brain._calls if c.get("tool")]
    return {"ok": True, "said": " ".join(" ".join(brain._said).split())[:2000], "did": calls[:30]}
