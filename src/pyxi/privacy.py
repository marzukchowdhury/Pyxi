"""Where Google user data may go.

Pyxi's privacy promise (and Google's Limited Use rules) say data from Gmail, Calendar,
Drive, Docs, Sheets and Slides never reaches an AI service that may train on it. The
models Pyxi asks itself are routed to providers that keep nothing for training (see
``pyxi.llm.NO_TRAINING``). A key of the user's own for a voice service (ElevenLabs, or
Google's Gemini API on its free tier) comes with that service's own terms, which may
allow training. So while Google data is fresh in Pyxi's mind, lines are spoken by the
voice on this PC instead of by those services.

The Google connector marks every read here; anything that sends words to a service
outside Pyxi's no-training routing asks ``google_data_recent`` first.
"""

from __future__ import annotations

import time

# How long words Pyxi says may still carry what it read from Google: the reply to the
# question, the follow-ups and a summary asked for a minute later.
FRESH_FOR_S = 30 * 60

_read_at: float | None = None


def google_data_read() -> None:
    """The Google connector read something from the user's account."""
    global _read_at
    _read_at = time.monotonic()


def google_data_recent() -> bool:
    """Has Pyxi read Google user data recently enough that what it says may carry it?"""
    return _read_at is not None and time.monotonic() - _read_at < FRESH_FOR_S


def forget() -> None:
    """For tests: as if nothing was read."""
    global _read_at
    _read_at = None
