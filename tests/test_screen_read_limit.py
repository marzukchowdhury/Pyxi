"""A screen read that does not come back can't hold a request up (live, 4 December: one call
into a very large window blocked for 92 seconds while Pyxi showed "Got it")."""

from __future__ import annotations

import threading
import time

from pyxi.screen import uia


def test_a_stuck_read_gives_the_window_alone_soon_and_is_not_started_again(monkeypatch):
    release = threading.Event()
    calls = []

    def stuck(*args):
        calls.append(args)
        release.wait(5)
        return uia.RawWindow("Claude", "claude.exe", (0, 0, 10, 10), 7), []

    alone = uia.RawWindow("Claude", "claude.exe", (0, 0, 10, 10), 7, tree="failed")
    monkeypatch.setattr(uia, "available", lambda: True)
    monkeypatch.setattr(uia, "_read_foreground", stuck)
    monkeypatch.setattr(uia, "unread_window", lambda follow_mouse=True, named=None: alone)
    monkeypatch.setattr(uia, "READ_GRACE_S", 0.1)
    monkeypatch.setattr(uia, "_stuck_read", None)
    try:
        started = time.monotonic()
        assert uia.read_foreground(budget_s=0.1) == (alone, [])
        assert time.monotonic() - started < 1.0
        # The next look, while that read is still stuck, does not start another one.
        assert uia.read_foreground(budget_s=0.1) == (alone, []) and len(calls) == 1
    finally:
        release.set()
    # Once it has come back, reading works as before.
    uia._stuck_read.join(2)
    monkeypatch.setattr(uia, "_read_foreground", lambda *a: ("read", ["controls"]))
    assert uia.read_foreground(budget_s=0.1) == ("read", ["controls"])
