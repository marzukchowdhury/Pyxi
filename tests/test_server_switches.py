"""What the app does for the server's safety switches: it says which version it is on every
model call, says the founder's own sentence when replies are paused, tells a withdrawn version
to update, and sends a hash of the computer (never its id) so a trial is free once."""

from __future__ import annotations

import hashlib
import json
import re

import pytest

from pyxi import __version__, cloud, deviceid
from pyxi import plainwords as pw
from pyxi.agents.jobs import describe_failure
from pyxi.companion.brain import friendly_error


def both(exc: BaseException) -> str:
    assert describe_failure(exc) == friendly_error(exc)
    return describe_failure(exc)


def server_said(status: int, code: str, message: str) -> Exception:
    """The server's refusal as the model client hands it on: Python's own print of the body."""

    class LLMError(Exception):
        pass

    body = {"error": {"code": code, "message": message}}
    return LLMError(f"OpenRouter API error: Error code: {status} - {body!r}")


# ------------------------------------------------------------------ the version on every call
def test_every_model_call_says_which_version_is_asking(monkeypatch, tmp_path):
    assert cloud.headers() == {"X-Pyxi-Version": __version__}
    assert re.fullmatch(r"\d+\.\d+\.\d+(-beta\.\d+)?", __version__)  # an early build is 0.1.25-beta.1
    from pyxi import secretstore

    secretstore.write_json(tmp_path / cloud.FILE, {"url": "https://server.example.com", "token": "pyxi_abc", "account": True})
    for var in ("PYXI_BETA", "OTTO_EXTRA_HEADERS", "OPENROUTER_API_KEY", "PYXI_OPENROUTER_URL", "PYXI_ACCOUNT", "PYXI_OWN_KEY", "PYXI_MODEL"):
        monkeypatch.setenv(var, "")
    assert cloud.apply(tmp_path) is True
    # Teammates (Otto's own client) are told through the environment.
    assert json.loads(__import__("os").environ["OTTO_EXTRA_HEADERS"]) == {"X-Pyxi-Version": __version__}
    # The conversation's own client carries it too.
    from pyxi.stream_llm import StreamingChat

    chat = StreamingChat("anthropic/claude-haiku-5.5")
    assert chat.client.default_headers["X-Pyxi-Version"] == __version__


def test_a_key_of_their_own_sends_no_pyxi_header(monkeypatch):
    monkeypatch.delenv("PYXI_BETA", raising=False)
    from pyxi.stream_llm import StreamingChat

    chat = StreamingChat("anthropic/claude-haiku-5.5")
    assert "X-Pyxi-Version" not in chat.client.default_headers


# ------------------------------------------------------------------ what the person is told
def test_a_pause_is_said_in_the_founders_own_words():
    assert both(server_said(503, "paused", "Pyxi is paused for a short while. We're working on it. Please try again later.")) == (
        "Pyxi is paused for a short while. We're working on it. Please try again later."
    )
    assert both(server_said(503, "paused", "Back at three.")) == "Back at three."
    # Not "the AI service is having trouble", which is what any other 503 means.
    assert both(server_said(503, "paused", "Back at three.")) != pw.MODEL_DOWN


def test_a_withdrawn_version_is_told_to_update_not_that_the_model_is_busy():
    said = both(server_said(426, "update_needed", "This version of Pyxi has a problem. Update Pyxi to carry on."))
    assert said == "This version of Pyxi has a problem. Update Pyxi to carry on."


def test_asking_too_fast_is_said_as_that():
    said = both(server_said(429, "too_fast", "Pyxi is being asked too fast. Give it a minute, then try again."))
    assert said == "Pyxi is being asked too fast. Give it a minute, then try again."


def test_nothing_the_app_says_itself_still_calls_pyxi_a_beta():
    for line in (pw.MODEL_KEY_BETA, pw.BETA_DOWN):
        assert "beta" not in line.lower(), line
        assert "invite code" not in line.lower(), line


# ------------------------------------------------------------------ one computer, one hash
def test_the_computer_is_named_by_a_salted_hash_and_never_by_its_id(monkeypatch):
    monkeypatch.setattr(deviceid, "_machine_id", lambda: "  12345678-ABCD-4321-AAAA-0123456789AB \n")
    got = deviceid.trial_id()
    assert re.fullmatch(r"[0-9a-f]{64}", got)
    assert got == deviceid.trial_id()  # the same every time
    assert "12345678" not in got
    assert got == hashlib.sha256(b"pyxi-trial:12345678-abcd-4321-aaaa-0123456789ab").hexdigest()
    # Not the bare hash of the id, which another program could also compute and match.
    assert got != hashlib.sha256(b"12345678-abcd-4321-aaaa-0123456789ab").hexdigest()


@pytest.mark.parametrize("raw", ["", "   ", "abc"])
def test_a_computer_with_no_readable_id_sends_nothing(monkeypatch, raw):
    monkeypatch.setattr(deviceid, "_machine_id", lambda: raw)
    assert deviceid.trial_id() == ""


def test_this_computer_has_one(monkeypatch):
    """The real lookup, on whatever machine runs the tests: it answers, and never raises."""
    got = deviceid.trial_id()
    assert got == "" or re.fullmatch(r"[0-9a-f]{64}", got)
