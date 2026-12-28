"""Nothing Pyxi sends to a model may be used to train one.

The privacy policy (and Google's verification of Pyxi's Gmail and Drive access) rests on this:
every request that reaches OpenRouter asks only for providers that don't store or train on what
they are sent. OpenRouter's own default allows them, so each way out says so itself. Pyxi's
server adds the same rule (cloud/lib/util.ts, noTraining).
"""

from __future__ import annotations

import numpy as np
import pytest
from otto.llm.base import Message, TextPart

from pyxi.llm import NO_TRAINING, otto_settings
from pyxi.stream_llm import StreamingChat
from pyxi.voice.stt import CloudEars

DENY = {"data_collection": "deny", "zdr": True}


def test_the_rule_is_deny():
    assert NO_TRAINING == DENY


def test_teammates_through_otto_ask_for_it_in_the_cloud(settings):
    assert otto_settings(settings).no_training is True


def test_a_model_on_this_pc_needs_no_such_rule(settings):
    settings.local_mode = True
    assert otto_settings(settings).no_training is False


async def test_the_conversation_asks_for_it():
    llm = StreamingChat("anthropic/claude-haiku-5.5")
    sent: dict = {}

    async def create(**req):
        sent.update(req)
        raise RuntimeError("stop: only the request matters")

    llm.client.chat.completions.create = create
    with pytest.raises(RuntimeError, match="stop"):
        await llm.complete(system="s", messages=[Message("user", [TextPart("hi")])])
    assert sent["extra_body"]["provider"] == DENY


async def test_listening_asks_for_it(monkeypatch):
    import httpx

    sent: dict = {}

    class Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            sent.update(json)
            return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    ears = CloudEars("google/gemini-3.8-flash")
    await ears._ask(np.zeros(16000, dtype=np.float32), "AAAA", "en", None)
    assert sent["provider"] == DENY


@pytest.fixture
def fresh():
    from pyxi import privacy

    privacy.forget()
    yield privacy
    privacy.forget()


def _studio(tmp_path, engine):
    from pyxi.config import VoiceConfig
    from pyxi.voice.studio import VoiceStudio

    s = VoiceStudio(VoiceConfig(), tmp_path / "models", tmp_path / "voice.json")
    s.keys.get = lambda name: "k" if name == engine else None
    s.prefs.engine, s.prefs.voice, s.prefs.chosen = engine, "v", True
    asked: list[str] = []

    async def speak(engine, voice, text, **kw):
        asked.append(engine)
        return None, engine == "kokoro"

    s._speak = speak
    return s, asked


@pytest.mark.parametrize("engine", ["elevenlabs", "gemini"])
async def test_a_voice_on_their_own_key_never_hears_google_data(tmp_path, fresh, engine):
    s, asked = _studio(tmp_path, engine)
    await s.synthesize("Your train is at nine.")
    fresh.google_data_read()
    await s.synthesize("Your train is at nine.")
    assert asked == [engine, "kokoro"]


def test_google_data_counts_as_fresh_for_a_while(fresh, monkeypatch):
    import time

    assert not fresh.google_data_recent()
    fresh.google_data_read()
    assert fresh.google_data_recent()
    later = time.monotonic() + fresh.FRESH_FOR_S + 1
    monkeypatch.setattr(time, "monotonic", lambda: later)
    assert not fresh.google_data_recent()


async def test_every_google_call_marks_the_read(fresh, monkeypatch):
    import httpx

    from pyxi.connectors.google import GoogleConnector

    g = GoogleConnector.__new__(GoogleConnector)

    async def token():
        return "t"

    class Client:
        async def request(self, method, url, **kw):
            return httpx.Response(200, json={"ok": 1}, request=httpx.Request(method, url))

    g._token = token
    g._client = lambda: Client()
    await g._api("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages")
    assert fresh.google_data_recent()
