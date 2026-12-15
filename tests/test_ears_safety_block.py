"""A request the listening model's safety filter turns back is asked again without the names
from the screen (voice/stt.py).

Live, 6 December: "HTTP 403: Gemini blocked the request: SAFETY" on a harmless question; the
PC's model then misheard it.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from pyxi.voice import stt

REAL_CLIENT = httpx.AsyncClient


def _cloud(monkeypatch, answers: list[httpx.Response]) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    def answer(req: httpx.Request) -> httpx.Response:
        sent.append(json.loads(req.content))
        return answers.pop(0)

    def client(*a: Any, **k: Any) -> httpx.AsyncClient:
        k.pop("transport", None)
        return REAL_CLIENT(*a, transport=httpx.MockTransport(answer), **k)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    return sent


def _prompt(body: dict[str, Any]) -> str:
    return body["messages"][0]["content"][0]["text"]


BLOCKED = httpx.Response(403, json={"error": {"message": "Gemini blocked the request: SAFETY. The prompt is blocked due to safety"}})
HEARD = httpx.Response(200, json={"choices": [{"message": {"content": "I want the correct stats over here."}}]})


async def test_blocked_with_names_asks_again_without_them(monkeypatch):
    sent = _cloud(monkeypatch, [BLOCKED, HEARD])
    ears = stt.CloudEars("google/gemini-3.1-flash-lite")
    said = await ears.transcribe([0.0] * 16000, "en", ["Some Video Title - YouTube", "Spreadsheet"])
    assert said == "I want the correct stats over here."
    assert len(sent) == 2
    assert "Some Video Title" in _prompt(sent[0]) and "Some Video Title" not in _prompt(sent[1])


async def test_blocked_with_a_200_and_no_text_counts_too(monkeypatch):
    stopped = httpx.Response(200, json={"choices": [{"message": {"content": ""}, "finish_reason": "content_filter", "native_finish_reason": "SAFETY"}]})
    sent = _cloud(monkeypatch, [stopped, HEARD])
    said = await stt.CloudEars("google/gemini-3.1-flash-lite").transcribe([0.0] * 16000, "en", ["A Page"])
    assert said.startswith("I want") and len(sent) == 2


async def test_blocked_twice_leaves_it_to_the_pc(monkeypatch):
    _cloud(monkeypatch, [BLOCKED, BLOCKED])
    with pytest.raises(stt.Blocked):
        await stt.CloudEars("google/gemini-3.1-flash-lite").transcribe([0.0] * 16000, "en", ["A Page"])


async def test_another_failure_is_not_asked_again(monkeypatch):
    sent = _cloud(monkeypatch, [httpx.Response(500, json={"error": {"message": "upstream error"}})])
    with pytest.raises(RuntimeError) as err:
        await stt.CloudEars("google/gemini-3.1-flash-lite").transcribe([0.0] * 16000, "en", ["A Page"])
    assert not isinstance(err.value, stt.Blocked) and len(sent) == 1
