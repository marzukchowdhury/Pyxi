"""``pyxi mcp``: the MCP server a coding tool (Claude Code, Cursor) starts, over stdio.

A thin go-between: each tool call becomes one request to the running Pyxi brain's
``/api/mcp/*`` routes, with the key from ``<data dir>/mcp.json`` (pyxi/mcpbridge.py). With
no such file (the bridge is off, or Pyxi isn't running) every call says so, plainly.

No MCP library is needed: the protocol is JSON-RPC 2.0, one message per line.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from pyxi import __version__
from pyxi.mcpbridge import FILE, HEADER

PROTOCOL = "2025-06-18"
KNOWN = ("2025-06-18", "2025-03-26", "2024-11-05")

TOOLS: list[dict[str, Any]] = [
    {
        "name": "pyxi_look",
        "description": (
            "What is on the user's screen now: the window in front, its named controls (buttons, "
            "fields, links, menu items, each with its screen position) and the words read off "
            "it. Password boxes and private apps are never shown."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "pyxi_screenshot",
        "description": "A picture of the user's screen now (private apps are never shown).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "pyxi_point",
        "description": (
            "Mark a control on the user's screen by its name, so the person at the PC can see "
            "where it is. Nothing is clicked."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "The control's name, as pyxi_look gave it."}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pyxi_do",
        "description": (
            "Ask Pyxi, the desktop assistant on this PC, to do something on the screen in plain "
            "words (\"open Notepad and type hello\", \"click Export in the window in front\", "
            "\"what does the error dialog say?\"). Pyxi does it with her own checks: the user "
            "sees the request, and anything that sends, pays or deletes waits for the user's "
            "own OK. Returns what Pyxi said and which of her tools she used."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"request": {"type": "string", "description": "What to do, in plain words."}},
            "required": ["request"],
            "additionalProperties": False,
        },
    },
]


def find_config(data_dir: str | None = None) -> Path | None:
    places = [data_dir, os.environ.get("PYXI_DATA_DIR"), ".pyxi"]
    appdata = os.environ.get("APPDATA")
    if appdata:
        places.append(str(Path(appdata) / "Pyxi" / ".pyxi"))
    for place in places:
        if place and (Path(place) / FILE).is_file():
            return Path(place) / FILE
    return None


class Bridge:
    def __init__(self, data_dir: str | None = None) -> None:
        self.data_dir = data_dir
        self.client = "A coding tool"

    def _call(self, method: str, route: str, body: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        path = find_config(self.data_dir)
        conf: dict[str, Any] = {}
        if path is not None:
            try:
                conf = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                conf = {}
        if not conf.get("key") or not conf.get("url"):
            raise BridgeError(
                "Pyxi's bridge for coding tools is off. Ask the user to tell Pyxi \"let coding tools use Pyxi\"."
            )
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"{conf['url']}/api/mcp/{route}",
            data=data,
            method=method,
            headers={HEADER: conf["key"], "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise BridgeError("Pyxi refused: the bridge was turned off or its key changed.") from exc
            raise BridgeError(f"Pyxi answered with an error ({exc.code}).") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise BridgeError("Pyxi isn't running on this PC right now.") from exc

    def call_tool(self, name: str, args: dict[str, Any]) -> list[dict[str, Any]]:
        if name == "pyxi_look":
            got = self._call("GET", "look")
            return [{"type": "text", "text": json.dumps(got, ensure_ascii=False)}]
        if name == "pyxi_screenshot":
            got = self._call("GET", "screenshot")
            if not got.get("png"):
                return [{"type": "text", "text": f"No picture: {got.get('private') or 'nothing to show'}."}]
            return [{"type": "image", "data": got["png"], "mimeType": "image/png"}]
        if name == "pyxi_point":
            got = self._call("POST", "point", {"name": str(args.get("name", ""))})
            return [{"type": "text", "text": json.dumps(got, ensure_ascii=False)}]
        if name == "pyxi_do":
            got = self._call("POST", "do", {"request": str(args.get("request", "")), "client": self.client}, timeout=300.0)
            return [{"type": "text", "text": json.dumps(got, ensure_ascii=False)}]
        raise BridgeError(f"No tool called {name}.")


class BridgeError(Exception):
    pass


def handle(bridge: Bridge, msg: dict[str, Any]) -> dict[str, Any] | None:
    """One JSON-RPC message in; the reply, or None for a notification."""
    method, mid = msg.get("method"), msg.get("id")
    params = msg.get("params") or {}

    def ok(result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    if mid is None:
        return None  # notifications/initialized, cancelled: nothing to answer
    if method == "initialize":
        info = params.get("clientInfo") or {}
        if info.get("name"):
            bridge.client = " ".join(str(info["name"]).split())[:40]
        asked = params.get("protocolVersion")
        return ok(
            {
                "protocolVersion": asked if asked in KNOWN else PROTOCOL,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "pyxi", "version": __version__},
                "instructions": (
                    "Pyxi is the user's desktop assistant. Use pyxi_look or pyxi_screenshot to see "
                    "their screen, pyxi_point to show them where something is, and pyxi_do to ask "
                    "Pyxi to do something on screen. The user sees every request."
                ),
            }
        )
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = str(params.get("name", ""))
        try:
            content = bridge.call_tool(name, params.get("arguments") or {})
            return ok({"content": content, "isError": False})
        except BridgeError as exc:
            return ok({"content": [{"type": "text", "text": str(exc)}], "isError": True})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method {method}"}}


def serve(data_dir: str | None = None) -> None:
    bridge = Bridge(data_dir)
    out = sys.stdout
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            reply: dict[str, Any] | None = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = handle(bridge, msg) if isinstance(msg, dict) else None
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()
