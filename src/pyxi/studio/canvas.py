"""The picture on their screen while it is drawn: a new Paint window, opened on the picture's
own file, with each stage pasted over the last and the finished one saved.

Always a new window on a new file: a drawing they have open is never touched. Paint gets the
keyboard only for the moment of a paste, and only to paste and save. What was on their clipboard
goes back afterwards, and the stages are marked so that clipboard history keeps none of them.
"""

from __future__ import annotations

import ctypes
import io
import logging
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from pyxi import hands, windows
from pyxi.studio.handout import Handout

log = logging.getLogger(__name__)

PAINT = "MSPaintApp"
OPEN_S = 12.0
# Pasted faster than this, Paint takes every stage and draws only some of them: measured on
# 24 December, a stage each 0.18 s was all seen, and as fast as it would take them, half.
_EACH_S = 0.18
_CF_TEXT, _CF_DIB, _CF_DIBV5, _CF_HDROP = 13, 8, 17, 15
_KEEP_MOST = 64_000_000  # a clipboard bigger than this is not carried


def folder() -> Path:
    from pyxi.agents.pixel_common import pyxi_folder

    return pyxi_folder() / "Drawings"


def new_file(name: str) -> Path:
    """Documents\\Pyxi\\Drawings\\Chess board.png, never over one that is there."""
    words = re.sub(r"[^\w \-']", "", name, flags=re.UNICODE).strip()[:60].strip() or "Drawing"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", words):
        words += " drawing"
    words = words[0].upper() + words[1:]
    home = folder()
    home.mkdir(parents=True, exist_ok=True)
    path, n = home / f"{words}.png", 2
    while path.exists():
        path, n = home / f"{words} {n}.png", n + 1
    return path


def blank(size: tuple[int, int], colour: Any = "white") -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def same_picture(path: Path, picture: Any) -> bool:
    """Is this file that picture? (Small and side by side: a save changes no colours you could see.)"""
    from PIL import Image, ImageChops, ImageStat

    try:
        with Image.open(path) as saved:
            there = saved.convert("RGB").resize((160, 90))
        want = Image.open(io.BytesIO(picture)) if isinstance(picture, bytes) else picture
        diff = ImageChops.difference(there, want.convert("RGB").resize((160, 90)))
    except (OSError, ValueError):  # half written: look again in a moment
        return False
    return max(ImageStat.Stat(diff).mean) < 1.5


def as_dib(picture: Any) -> bytes:
    """What Windows calls a picture on the clipboard: a BMP without its file header. From a PNG or
    an open picture."""
    from PIL import Image

    out = io.BytesIO()
    im = Image.open(io.BytesIO(picture)) if isinstance(picture, bytes) else picture
    im.convert("RGB").save(out, "BMP")
    return out.getvalue()[14:]


# ------------------------------------------------------------------------- the clipboard
def _formats(user: Any) -> list[int]:
    """What on the clipboard can be carried: text, pictures, files, formatted text."""
    named = {user.RegisterClipboardFormatW(n) for n in ("HTML Format", "Rich Text Format", "PNG", "Preferred DropEffect")}
    found, f = [], 0
    while f := user.EnumClipboardFormats(f):
        if f in {_CF_TEXT, _CF_DIB, _CF_DIBV5, _CF_HDROP} or f in named:
            found.append(f)
    return found


def clip_all() -> list[tuple[int, bytes]] | None:
    """Everything on their clipboard that can be put back. None when it couldn't be read, or is
    something that can't be carried."""
    from pyxi.companion.browsersetup import _clipboard

    try:
        user, kernel = _clipboard()
    except OSError:
        return None
    try:
        kernel.GlobalSize.argtypes, kernel.GlobalSize.restype = [ctypes.c_void_p], ctypes.c_size_t
        kept, total = [], 0
        for f in _formats(user):
            handle = user.GetClipboardData(f)
            size = kernel.GlobalSize(handle) if handle else 0
            total += size
            if not size:
                continue
            if total > _KEEP_MOST:
                return None
            at = kernel.GlobalLock(handle)
            if at:
                kept.append((f, ctypes.string_at(at, size)))
                kernel.GlobalUnlock(handle)
        return kept if kept or user.CountClipboardFormats() == 0 else None
    finally:
        user.CloseClipboard()


def clip_put(items: list[tuple[int, bytes]], *, passing: bool = False) -> bool:
    """``passing``: ours for a moment only; clipboard history and other watchers leave it out."""
    from pyxi.companion.browsersetup import _clipboard

    try:
        user, kernel = _clipboard()
    except OSError:
        return False
    try:
        user.EmptyClipboard()
        if passing:
            items = [
                *items,
                (user.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing"), b"\0\0\0\0"),
                (user.RegisterClipboardFormatW("CanIncludeInClipboardHistory"), struct.pack("<I", 0)),
                (user.RegisterClipboardFormatW("CanUploadToCloudClipboard"), struct.pack("<I", 0)),
            ]
        ok = True
        for f, data in items:
            handle = kernel.GlobalAlloc(0x0002, len(data))
            at = kernel.GlobalLock(handle) if handle else None
            if not at:
                ok = False
                continue
            ctypes.memmove(at, data, len(data))
            kernel.GlobalUnlock(handle)
            if not user.SetClipboardData(f, handle):
                kernel.GlobalFree(handle)
                ok = False
        return ok
    finally:
        user.CloseClipboard()


def _keys_free(wait_s: float) -> bool:
    """No Ctrl, Alt, Shift or Win held by them (the talk key is two of those): with one down, a
    paste would be some other shortcut."""
    down = ctypes.windll.user32.GetAsyncKeyState  # type: ignore[attr-defined]
    end = time.monotonic() + wait_s
    while any(down(k) & 0x8000 for k in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        if time.monotonic() >= end:
            return False
        time.sleep(0.05)
    return True


def _count() -> int:
    """Windows' own count of clipboard changes: theirs is known from ours by it."""
    return int(ctypes.windll.user32.GetClipboardSequenceNumber())  # type: ignore[attr-defined]


# ------------------------------------------------------------------------- the window
def _class(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetClassNameW(hwnd, name, 64)  # type: ignore[attr-defined]
    return name.value


def _paints() -> dict[int, str]:
    return {h: t for h, t, _ in windows.open_windows(minimized=True) if _class(h) == PAINT}


def available() -> bool:
    return sys.platform == "win32" and hands.available() and bool(shutil.which("mspaint.exe"))


class Easel:
    """One picture in one Paint window. Every method blocks: call it in a thread."""

    def __init__(self, path: Path, size: tuple[int, int]) -> None:
        self.path, self.size = path, size
        self.hwnd = 0
        self.stopped = False  # they pressed Esc
        self._hands: Any = None
        self._theirs: list[tuple[int, bytes]] | None = None
        self._given = False  # our picture has been on the clipboard
        self._handout: Handout | None = None
        self._next = 0.0  # when Paint will have drawn the last stage
        self._seen = self._over = False
        self._lock = threading.Lock()  # a stage still going on while they stop it

    def open(self) -> bool:
        """Paint, open on the file. False when no window came."""
        before = set(_paints())
        exe = shutil.which("mspaint.exe")
        if not exe:
            return False
        subprocess.Popen([exe, str(self.path)], close_fds=True)
        end = time.monotonic() + OPEN_S
        while time.monotonic() < end:
            for h, title in _paints().items():
                if h not in before and self.path.stem.lower() in title.lower():
                    self.hwnd = h
                    self._hands = hands.Hands()
                    windows.focus(h)
                    self._fit()
                    return True
            time.sleep(0.1)
        return False

    def _fit(self) -> None:
        """The whole picture in view, whatever the size of the screen."""
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                window = auto.ControlFromHandle(self.hwnd)
                window.GroupControl(AutomationId="image", searchDepth=12).Exists(4, 0.1)
                zoom = window.ComboBoxControl(AutomationId="ZoomValuesComboBox", searchDepth=12)
                if zoom.Exists(2, 0.1):
                    button = zoom.GetPreviousSiblingControl()  # "Fit to window", in any language
                    if button is not None and button.ControlTypeName == "ButtonControl":
                        button.GetInvokePattern().Invoke()
        except Exception as exc:  # it can still be drawn on; they may have to scroll
            log.info("paint: couldn't fit the picture to the window (%s)", type(exc).__name__)

    def there(self) -> bool:
        return bool(self.hwnd) and self.hwnd in _paints()

    def esc(self) -> bool:
        if self._hands is not None and self._hands._esc():
            self.stopped = True
        return self.stopped

    def show(self, picture: Any, *, last: bool = False) -> bool:
        """Put this stage (a PNG, or an open picture) on the canvas. A stage is skipped while they
        are in another window; the first and the last are worth coming to the front for."""
        with self._lock:
            return not self._over and self._show(picture, last)

    def _show(self, picture: Any, last: bool) -> bool:
        if self.esc() or not self.there():
            return False
        if not _keys_free(8.0 if last else 0.0):
            return False
        front = windows.foreground()
        if front != self.hwnd:
            if not last and self._seen and not hands.is_own(front):
                return False
            if not windows.focus(self.hwnd) or windows.foreground() != self.hwnd:
                return False
            time.sleep(0.15)
        if self._handout is None:
            self._handout = Handout()
        if not self._given or not self._handout.ours():
            self._theirs = clip_all()  # theirs, or what they copied since the last stage
        try:
            if not self._paste(as_dib(picture)):
                return False
            return self._keep(picture) if last else True
        except (hands.Interrupted, hands.OwnWindow) as exc:
            self.stopped = isinstance(exc, hands.Interrupted)
            return False

    def _paste(self, dib: bytes) -> bool:
        """This picture pasted, and known to be in Paint's hands before anything else is put up."""
        assert self._handout is not None
        for _ in range(2):
            if windows.foreground() != self.hwnd or not self._handout.offer(dib):
                return False
            self._given = True
            time.sleep(max(0.0, self._next - time.monotonic()))
            self._next = time.monotonic() + _EACH_S
            self._hands.press("ctrl+v", mouse_is_theirs=True)
            if self._handout.taken(1.5):
                self._seen = True
                return True
            if not self._clear_box():
                return False  # not asked for, and nothing in the way: Paint is busy, or closing
        return False

    def _clear_box(self) -> bool:
        """Press OK on a message Paint has put over the picture. True when there was one."""
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                button = auto.ControlFromHandle(self.hwnd).ButtonControl(AutomationId="CloseButton", ClassName="Button", searchDepth=8)
                if not button.Exists(0, 0):
                    return False
                log.info("paint: a message was over the picture (%r)", button.GetParentControl().Name)
                button.GetInvokePattern().Invoke()
        except Exception as exc:
            log.info("paint: couldn't look for a message (%s)", type(exc).__name__)
            return False
        time.sleep(0.3)
        return True

    def _keep(self, picture: Any) -> bool:
        """Save it, and see that the file really is this picture: never "done" over half of one."""
        for go in range(3):
            if go:
                self._clear_box()
                if not self._paste(as_dib(picture)):
                    return False
            time.sleep(0.45)
            self._hands.press("ctrl+s", mouse_is_theirs=True)
            end = time.monotonic() + 2.5
            while time.monotonic() < end:
                time.sleep(0.15)
                if same_picture(self.path, picture):
                    self._hands.press("esc", mouse_is_theirs=True)  # lets go of the pasted picture: no dashed frame
                    return True
            log.info("paint: the saved file isn't the finished picture yet (try %d)", go + 1)
        return False

    def done(self) -> None:
        """Their clipboard back, unless they have copied something since."""
        with self._lock:
            self._over = True
            if self._handout is not None:
                if self._given and self._handout.ours():
                    clip_put(self._theirs or [])
                self._handout.close()
            self._given, self._theirs, self._handout = False, None, None


def give_back(easel: Easel) -> None:
    """``done``, never raising: it is called on the way out of a stopped drawing too."""
    try:
        easel.done()
    except Exception as exc:
        log.info("paint: couldn't put the clipboard back (%s)", type(exc).__name__)


def paste_into(hwnd: int, png: bytes) -> bool:
    """The finished picture at their cursor in another app's window, once."""
    if not hwnd or not windows.focus(hwnd) or windows.foreground() != hwnd:
        return False
    time.sleep(0.2)
    if not _keys_free(8.0):
        return False
    theirs = clip_all()
    if not clip_put([(_CF_DIB, as_dib(png))], passing=True):
        return False
    ours = _count()
    try:
        hands.Hands().press("ctrl+v")
        time.sleep(1.0)
    except (hands.Interrupted, hands.OwnWindow):
        return False
    finally:
        if _count() == ours:
            clip_put(theirs or [])
    return True
