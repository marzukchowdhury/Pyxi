"""Keep listening after an answer (a Voice setting) and the per-stage turn timing line."""

from pathlib import Path

from pyxi.companion.brain import Brain
from pyxi.server import VOICE_KEYS
from pyxi.voice.studio import VoicePrefs

ROOT = Path(__file__).resolve().parents[1]


def test_keep_listening_is_an_opt_in_voice_setting() -> None:
    assert VoicePrefs().keep_listening is False
    assert VOICE_KEYS["keep_listening"] == "keep_listening"
    panel = (ROOT / "desktop/src/renderer/src/panel/VoiceStudio.tsx").read_text(encoding="utf-8")
    assert "Keep listening after Pyxi answers" in panel and 'set("keep_listening"' in panel
    overlay = (ROOT / "desktop/src/renderer/src/overlay/Overlay.tsx").read_text(encoding="utf-8")
    assert "FOLLOW_UP_WAIT_MS" in overlay and "listenAgain(" in overlay


def test_the_turn_timing_names_each_stage() -> None:
    brain = Brain.__new__(Brain)
    brain._stages = [("start", 10.0), ("model answered", 12.5), ("first sound", 13.1)]
    assert brain._where_the_time_went() == "model answered 2.5s, first sound 0.6s"
