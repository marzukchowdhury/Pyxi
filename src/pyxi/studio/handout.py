"""One picture at a time on the clipboard, and the moment the other app has taken it.

A paste is only asked for by Ctrl+V: the app reads the clipboard in its own time. Live, 24
December, a chess board painted stage by stage in Paint: the next stage was put up while Paint
was still reading the last, Paint said "The information on the Clipboard can't be inserted", and
the picture stood half done behind that box. So a stage is offered, not put (Windows calls it
delayed rendering): the app has to ask this window for the picture itself, and that is how it is
known to have it. While it reads, the clipboard is held open by it and nobody can change it.
"""

from __future__ import annotations

import ctypes
import logging
import struct
import threading
import time
from ctypes import wintypes
from typing import Any

log = logging.getLogger(__name__)

_CF_DIB = 8
_WM_DESTROY, _WM_RENDERFORMAT, _WM_RENDERALL, _WM_OFFER, _WM_QUIT = 0x0002, 0x0305, 0x0306, 0x8001, 0x8002
_MESSAGE_ONLY = -3
_names = iter(range(1, 1_000_000))


class Handout:
    """A window nobody sees that owns the clipboard while a picture is handed over."""

    def __init__(self) -> None:
        self.hwnd = 0
        self._picture = b""
        self._offered = False
        self._taken = threading.Event()
        self._up = threading.Event()
        self._thread = threading.Thread(target=self._run, name="pyxi-handout", daemon=True)
        self._thread.start()
        self._up.wait(3)

    # ---- what the easel calls
    def offer(self, dib: bytes) -> bool:
        """Put this picture up, in place of the last one."""
        if not self.hwnd:
            return False
        self._picture = dib
        self._taken.clear()
        self._offered = False
        self._user.SendMessageW(self.hwnd, _WM_OFFER, 0, 0)
        return self._offered

    def taken(self, wait_s: float) -> bool:
        """The app they are pasting into has asked for it and has it."""
        if not self._taken.wait(wait_s):
            return False
        end = time.monotonic() + 1.0  # it still has the clipboard open while it copies
        while self._user.GetOpenClipboardWindow() and time.monotonic() < end:
            time.sleep(0.005)
        return True

    def ours(self) -> bool:
        """Nobody has copied anything since."""
        return bool(self.hwnd) and self._user.GetClipboardOwner() == self.hwnd

    def close(self) -> None:
        if self.hwnd:
            self._user.PostMessageW(self.hwnd, _WM_QUIT, 0, 0)
            self._thread.join(2)
        self.hwnd = 0
        self._picture = b""

    # ---- the window's own thread
    def _run(self) -> None:
        try:
            self._make()
        except Exception as exc:
            log.info("handout: no window (%s: %s)", type(exc).__name__, exc)
        finally:
            self._up.set()
        if self.hwnd:
            msg = wintypes.MSG()
            while self._user.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                self._user.DispatchMessageW(ctypes.byref(msg))

    def _make(self) -> None:
        # Private handles: argument types set on the shared ones break other users of them.
        user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        hand, word, long = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ssize_t
        proc = ctypes.WINFUNCTYPE(long, hand, ctypes.c_uint, word, long)  # type: ignore[attr-defined]
        for fn, args, res in (
            (user.DefWindowProcW, [hand, ctypes.c_uint, word, long], long),
            (user.SendMessageW, [hand, ctypes.c_uint, word, long], long),
            (user.PostMessageW, [hand, ctypes.c_uint, word, long], ctypes.c_int),
            (user.CreateWindowExW, [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, *[ctypes.c_int] * 4, hand, hand, hand, hand], hand),
            (user.DestroyWindow, [hand], ctypes.c_int),
            (user.OpenClipboard, [hand], ctypes.c_int),
            (user.SetClipboardData, [ctypes.c_uint, hand], hand),
            (user.GetClipboardOwner, [], hand),
            (user.GetOpenClipboardWindow, [], hand),
            (kernel.GetModuleHandleW, [ctypes.c_wchar_p], hand),
            (kernel.GlobalAlloc, [ctypes.c_uint, word], hand),
            (kernel.GlobalLock, [hand], hand),
            (kernel.GlobalUnlock, [hand], ctypes.c_int),
            (kernel.GlobalFree, [hand], hand),
        ):
            fn.argtypes, fn.restype = args, res

        class WndClass(ctypes.Structure):
            _fields_ = [
                ("style", ctypes.c_uint), ("proc", proc), ("cls", ctypes.c_int), ("wnd", ctypes.c_int), ("inst", hand),
                ("icon", hand), ("cursor", hand), ("brush", hand), ("menu", ctypes.c_wchar_p), ("name", ctypes.c_wchar_p),
            ]  # fmt: skip

        self._user, self._kernel = user, kernel
        self._proc = proc(self._message)  # kept: Windows calls it for as long as the window lives
        name = f"PyxiHandout{next(_names)}"
        cls = WndClass(0, self._proc, 0, 0, kernel.GetModuleHandleW(None), None, None, None, None, name)
        if not user.RegisterClassW(ctypes.byref(cls)):
            raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
        self.hwnd = user.CreateWindowExW(0, name, None, 0, 0, 0, 0, 0, _MESSAGE_ONLY, None, cls.inst, None) or 0

    def _message(self, hwnd: Any, msg: int, w: int, param: int) -> int:
        try:
            if msg == _WM_OFFER:
                self._offered = self._put_up()
                return 0
            if msg == _WM_RENDERFORMAT:
                if w == _CF_DIB and self._give(_CF_DIB, self._picture):
                    self._taken.set()
                return 0
            if msg == _WM_RENDERALL:
                return 0  # going away with the picture still ours: it was only passing through
            if msg == _WM_QUIT:
                self._user.DestroyWindow(hwnd)
                return 0
            if msg == _WM_DESTROY:
                self._user.PostQuitMessage(0)
                return 0
        except Exception as exc:  # never out of a window procedure
            log.info("handout: %s (%s)", type(exc).__name__, exc)
            return 0
        return int(self._user.DefWindowProcW(hwnd, msg, w, param))

    def _give(self, kind: int, data: bytes) -> bool:
        handle = self._kernel.GlobalAlloc(0x0002, len(data))
        at = self._kernel.GlobalLock(handle) if handle else None
        if not at:
            return False
        ctypes.memmove(at, data, len(data))
        self._kernel.GlobalUnlock(handle)
        if not self._user.SetClipboardData(kind, handle):
            self._kernel.GlobalFree(handle)
            return False
        return True

    def _put_up(self) -> bool:
        for _ in range(40):  # another program may have it open for a moment
            if self._user.OpenClipboard(self.hwnd):
                break
            time.sleep(0.02)
        else:
            return False
        try:
            self._user.EmptyClipboard()
            self._user.SetClipboardData(_CF_DIB, None)  # there when it is asked for
            for name, data in (
                ("ExcludeClipboardContentFromMonitorProcessing", b"\0\0\0\0"),
                ("CanIncludeInClipboardHistory", struct.pack("<I", 0)),
                ("CanUploadToCloudClipboard", struct.pack("<I", 0)),
            ):
                self._give(self._user.RegisterClipboardFormatW(name), data)
        finally:
            self._user.CloseClipboard()
        return True
