"""Python ends cleanly after Windows' text reader was used beside comtypes (which closes COM on the way out)."""

import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows' own text reader")

USED_BOTH = "import comtypes\nfrom pyxi.screen import ocr\nprint(ocr.available())\n"


def test_no_crash_on_the_way_out_after_reading_the_screen():
    r = subprocess.run([sys.executable, "-c", USED_BOTH], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if "False" in r.stdout:
        pytest.skip("no text reader on this PC")
    assert r.returncode == 0, f"ended with {r.returncode:#x}"
