"""Coding tools using Pyxi's eyes and hands over MCP: off until asked, its own key, its own
four routes, and every request a turn of Pyxi's with her own checks."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from pyxi import mcp_stdio, mcpbridge
from pyxi.server import create_app
from test_brain_and_server import KEY, make_brain


@pytest.mark.parametrize(
    ("words", "want"),
    [
        ("let coding tools use Pyxi", True),
        ("Allow Claude Code to use you", True),
        ("turn on the MCP bridge", True),
        ("connect yourself to cursor", True),
        ("turn off the mcp bridge", False),
        ("stop letting coding tools use pyxi", False),
        ("don't let claude code use you", False),
        ("what's MCP?", None),
        ("open cursor", None),
        ("use claude code to fix the bug", None),
    ],
)
def test_it_is_switched_by_its_words_only(words, want):
    assert mcpbridge.asks(words) is want


def test_the_mcp_key_opens_its_own_routes_and_nothing_else(settings):
    brain, _rec = make_brain(settings)
    app = create_app(settings, demo=True, brain=brain, key=KEY)
    with TestClient(app) as client:
        assert client.get("/api/mcp/look").status_code == 401  # off: no key at all
        assert client.get("/api/mcp/look", headers={mcpbridge.HEADER: "guess"}).status_code == 401
        mcpbridge.enable(settings.data_dir, "127.0.0.1", 8766)
        mine = {mcpbridge.HEADER: mcpbridge.current_key(settings.data_dir)}
        got = client.get("/api/mcp/look", headers=mine)
        assert got.status_code == 200 and "controls" in got.json()
        assert client.get("/api/timeline", headers=mine).status_code == 401  # not the launch key
        assert client.get("/api/state", headers=mine).status_code == 401
        evil = {**mine, "origin": "https://evil.example"}
        assert client.get("/api/mcp/look", headers=evil).status_code == 403  # never a web page
        mcpbridge.disable(settings.data_dir)
        assert client.get("/api/mcp/look", headers=mine).status_code == 401  # off again


async def test_a_coding_tools_request_is_a_turn_that_is_never_the_persons_words(settings):
    brain, rec = make_brain(settings)
    seen: list[tuple[str, dict]] = []
    real = brain.turn

    async def turn(text, **kw):
        seen.append((text, kw))
        await real(text, **kw)

    brain.turn = turn  # type: ignore[method-assign]
    got = await mcpbridge.do(brain, "what is on the screen?", "claude-code")
    assert got["ok"]
    text, kw = seen[0]
    assert kw["synthetic"] is True and "not said by the person" in text
    assert kw["shown"].startswith("claude-code:")


async def test_saying_it_turns_it_on_with_the_command_on_the_card(settings):
    brain, rec = make_brain(settings)
    await brain.turn("let coding tools use Pyxi")
    assert mcpbridge.current_key(settings.data_dir)
    card = next(e for e in rec.events if e["type"] == "job_ready" and e["job_id"] == "mcp_bridge")
    assert card["changes"][0].startswith("claude mcp add pyxi -- ")
    await brain.turn("turn off the mcp bridge")
    assert not mcpbridge.current_key(settings.data_dir)


def test_the_stdio_server_speaks_mcp(tmp_path, monkeypatch):
    monkeypatch.delenv("PYXI_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "none"))
    monkeypatch.chdir(tmp_path)
    bridge = mcp_stdio.Bridge(str(tmp_path / "data"))
    hello = mcp_stdio.handle(
        bridge,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "claude-code"}}},
    )
    assert hello["result"]["protocolVersion"] == "2025-06-18" and bridge.client == "claude-code"
    assert mcp_stdio.handle(bridge, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = mcp_stdio.handle(bridge, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert {t["name"] for t in tools["result"]["tools"]} == {"pyxi_look", "pyxi_screenshot", "pyxi_point", "pyxi_do"}
    off = mcp_stdio.handle(bridge, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "pyxi_look"}})
    assert off["result"]["isError"] and "let coding tools use Pyxi" in off["result"]["content"][0]["text"]
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "mcp.json").write_text(json.dumps({"url": "http://127.0.0.1:9", "key": "k"}))
    down = mcp_stdio.handle(bridge, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "pyxi_look"}})
    assert down["result"]["isError"] and "isn't running" in down["result"]["content"][0]["text"]
    unknown = mcp_stdio.handle(bridge, {"jsonrpc": "2.0", "id": 5, "method": "nope"})
    assert unknown["error"]["code"] == -32601
