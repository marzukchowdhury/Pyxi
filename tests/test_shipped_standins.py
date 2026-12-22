"""What stays out of the installer for safety, and what never leaves the PC through a library."""

from __future__ import annotations

import datetime as dt
import importlib.util
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def standin():
    spec = importlib.util.spec_from_file_location("orjson_standin", ROOT / "scripts/bundle_runtime/orjson.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_stand_in_exists_and_the_real_package_does_not_ship():
    import build_installer
    import security_check

    for name in build_installer.STAND_INS:
        assert (build_installer.RUNTIME / f"{name}.py").is_file()
        assert name in build_installer.DROP_DISTS and name in security_check.NOT_SHIPPED


def test_the_stand_in_writes_and_reads_like_orjson():
    o = standin()
    when, key = dt.datetime(2026, 12, 22, 9, 30), uuid.UUID(int=7)
    assert o.dumps({"a": [1, "\u00e9"], "w": when, "k": key}) == (
        f'{{"a":[1,"\u00e9"],"w":"2026-12-22T09:30:00","k":"{key}"}}'
    ).encode()
    assert o.loads(b'{"a": 1}') == o.loads(memoryview(b'{"a": 1}')) == {"a": 1}
    assert o.dumps({1: 2}, None, o.OPT_NON_STR_KEYS | o.OPT_SERIALIZE_NUMPY) == b'{"1":2}'
    assert o.dumps({1, 2}, default=sorted) == b"[1,2]"
    with pytest.raises(o.JSONDecodeError):
        o.loads(b"{")
    with pytest.raises(TypeError):
        o.dumps(object())


def run(code: str, **env: str) -> str:
    # os._exit: with uiautomation and winrt loaded, Python's own shutdown can crash.
    done = subprocess.run(
        [sys.executable, "-c", code + "\nsys.stdout.flush(); os._exit(0)"],
        capture_output=True, text=True, cwd=ROOT, env={**os.environ, **env}, timeout=120,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-1500:]
    return done.stdout.strip()


def test_the_libraries_that_import_orjson_load_on_the_stand_in():
    code = """
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("orjson", "scripts/bundle_runtime/orjson.py")
sys.modules["orjson"] = mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
import langgraph_sdk, langgraph.graph, langsmith.client
from langsmith._internal import _orjson
print(_orjson.dumps({"a": 1}).decode())"""
    assert run(code).replace(" ", "") == '{"a":1}'


def test_a_pc_with_langsmith_tracing_on_never_sends_what_was_said():
    code = """
import os, sys
import langsmith.client as c
sent = []
c.Client.create_run = lambda self, *a, **k: sent.append(1)
if "pyxi" in os.environ["WHO"]:
    import pyxi.companion.brain
from langgraph.graph import END, START, StateGraph
g = StateGraph(dict)
g.add_node("a", lambda s: {"said": "hello"})
g.add_edge(START, "a")
g.add_edge("a", END)
g.compile().invoke({"said": "private words"})
print(len(sent))"""
    on = {
        "LANGSMITH_TRACING": "true",
        "LANGSMITH_API_KEY": "made-up",
        "LANGSMITH_ENDPOINT": "http://127.0.0.1:9",
    }
    assert int(run(code, WHO="plain", **on)) > 0  # the test can see it happen
    assert run(code, WHO="pyxi", **on) == "0"
