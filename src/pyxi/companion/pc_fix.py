"""``fix_pc``: the few things Pyxi may mend on their PC itself, each written here.

Until 0.1.28 a mend was a line of PowerShell the model wrote, on a card nobody who needs help can
judge; and when it had no command it took the mouse. In front of 103 made-up tickets that was
nine commands of its own, "force-closing Excel now" by hand, and "I've cleared it, and that worked"
with nobody having looked. So:

* **The model picks a name off a list** (:data:`FIXES`), never a command. What it can add is which
  app or which printer, and that has to be one that is really there, found again by this file.
* **Looked at before.** Nothing wrong there: nothing is changed, and it says so.
* **Asked in plain words**: what it does, what it can cost them, and how it is taken back.
* **Looked at after**, by the same look as before, not by whether a command ended well. Not better:
  it is put back when it can be, and said to have failed.
* **Never**: anything needing an administrator, a security setting, a file of theirs, a program of
  Windows' own or one that protects the PC, or a repair asked for by a page, an email or a routine.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from otto.llm.base import ToolSpec

from pyxi import safety
from pyxi.companion import pc_case, pc_check
from pyxi.companion.noted import Worked

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

CARD_S = 300
DO_S = 25.0  # one repair at most
SETTLE_S = 6.0  # how long what was changed may take to show

# Closing one of these takes the desktop, the sign-in or the protection with it, whoever asks.
GUARDED = re.compile(
    r"(?i)^(?:system|registry|idle|secure system|smss|csrss|wininit|winlogon|services|lsass|lsaiso|svchost|dwm|fontdrvhost|sihost|ctfmon|"
    r"explorer|taskhostw|runtimebroker|startmenuexperiencehost|shellexperiencehost|searchhost|spoolsv|audiodg|trustedinstaller|tiworker|"
    r"msmpeng|mpdefendercoreservice|nissrv|securityhealth\w*|smartscreen|consent|logonui|userinit|conhost|"
    r"pyxi|electron|sense\w*|csfalcon\w*|sentinel\w*|cb|cbdefense|avast\w*|avg\w*|bdagent|vsserv|ekrn|egui|mcshield|mfe\w*|norton\w*|ns|"
    r"kavfs\w*|avp|savservice|sophos\w*|ccsvchst|mbam\w*|intune\w*|omadmclient|ccmexec)(?:\.exe)?$"
)


@dataclass
class Reading:
    """How it stands: in words for them, and whether that is right."""

    value: str
    ok: bool
    keep: Any = None  # what it takes to put it back


class Hands:
    """The only code here that touches the PC. Tests and tickets put a pretend one in its place
    (:class:`Pretend`), so none of them can change a real one."""

    # ---- names of websites
    def names(self) -> bool:
        for host in ("www.microsoft.com", "www.wikipedia.org"):
            with contextlib.suppress(OSError):
                return bool(socket.getaddrinfo(host, 443))
        return False

    def forget_names(self) -> None:
        _system("ipconfig.exe", "/flushdns")

    # ---- apps
    def apps(self) -> dict[str, list[tuple[int, bool]]]:
        """Programs of theirs with a window on the screen: {program: [(process, is it stuck)]}."""
        import psutil

        user32 = ctypes.windll.user32
        seen: dict[int, bool] = {}

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(hwnd: int, _: int) -> bool:
            if user32.IsWindowVisible(ctypes.c_void_p(hwnd)) and user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd)):
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
                seen[pid.value] = seen.get(pid.value, False) or bool(user32.IsHungAppWindow(ctypes.c_void_p(hwnd)))
            return True

        user32.EnumWindows(each, None)
        me, windows = psutil.Process().username(), os.path.normcase(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        out: dict[str, list[tuple[int, bool]]] = {}
        for pid, stuck in seen.items():
            with contextlib.suppress(psutil.Error, OSError):
                p = psutil.Process(pid)
                name, where = p.name(), os.path.normcase(p.exe())
                own = p.username() == me and not GUARDED.match(name) and pid not in pc_check._own(int(time.monotonic() // 20))
                if own and (not where.startswith(windows) or name.lower() in ("notepad.exe", "mspaint.exe", "calc.exe", "write.exe")):
                    out.setdefault(name, []).append((pid, stuck))
        return out

    def ask_to_close(self, pids: list[int]) -> None:
        """As the X in the corner does: it may still ask about saving."""
        user32 = ctypes.windll.user32

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(hwnd: int, _: int) -> bool:
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
                user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, None, None)  # WM_CLOSE
            return True

        user32.EnumWindows(each, None)

    def end(self, name: str, pids: list[int]) -> None:
        import psutil

        for pid in pids:
            with contextlib.suppress(psutil.Error):
                p = psutil.Process(pid)
                if p.name().lower() == name.lower():  # a number is handed out again: still that program?
                    p.terminate()

    def there(self, name: str, pids: list[int]) -> bool:
        import psutil

        for pid in pids:
            with contextlib.suppress(psutil.Error):
                if psutil.Process(pid).name().lower() == name.lower():
                    return True
        return False

    # ---- the taskbar and desktop
    def desktop(self) -> bool:
        tray = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
        return bool(tray) and not ctypes.windll.user32.IsHungAppWindow(ctypes.c_void_p(tray))

    def restart_desktop(self) -> None:
        import psutil

        me = psutil.Process().username()
        for p in psutil.process_iter(["name"]):
            with contextlib.suppress(psutil.Error):
                if str(p.info["name"]).lower() == "explorer.exe" and p.username() == me:
                    p.kill()
        time.sleep(2.5)  # Windows starts it again by itself, nearly always
        self.start_desktop()

    def start_desktop(self) -> None:
        if not ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None):
            subprocess.Popen([str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "explorer.exe")], creationflags=pc_check.NO_WINDOW)

    # ---- paper
    def waiting(self) -> dict[str, int]:
        """Printers, and how many documents wait at each."""
        found = pc_check._many(pc_check._powershell("@(Get-Printer|%{@{n=[string]$_.Name;j=@(Get-PrintJob -PrinterName $_.Name).Count}})"))
        return {str(p.get("n")): int(p.get("j") or 0) for p in found if p.get("n")}

    def cancel_printing(self, printer: str) -> None:
        # The name goes in beside the script, never inside it.
        pc_check._powershell("Get-PrintJob -PrinterName $env:PYXI_PRINTER|Remove-PrintJob", env={"PYXI_PRINTER": printer})

    # ---- sound
    def loud(self, what: str) -> dict[str, Any] | None:
        return pc_check._ends().get(what)

    def set_loud(self, what: str, muted: bool, level: int) -> None:
        from pycaw.pycaw import AudioUtilities

        from pyxi.media import _com

        _com()
        enum = AudioUtilities.GetDeviceEnumerator()
        vol = AudioUtilities.CreateDevice(enum.GetDefaultAudioEndpoint(0 if what == "out" else 1, 1)).EndpointVolume
        vol.SetMute(1 if muted else 0, None)
        vol.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)


def _system(program: str, *args: str) -> None:
    """One of Windows' own programs, from Windows' own folder, never from wherever PATH says."""
    where = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / program
    done = subprocess.run([str(where), *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=DO_S, creationflags=pc_check.NO_WINDOW)
    if done.returncode:
        raise RuntimeError(f"{program} ended with {done.returncode}")


class Pretend(Hands):
    """A PC that isn't one: for the tickets and the tests. ``does`` gets a line for each change;
    ``stubborn`` names the repairs that change nothing, ``breaks`` the ones that fall over."""

    def __init__(self, does: list[str] | None = None, *, stubborn: tuple[str, ...] = (), breaks: tuple[str, ...] = (), **state: Any) -> None:
        self.does = does if does is not None else []
        self.stubborn, self.breaks = stubborn, breaks
        self.state: dict[str, Any] = {
            "names": False, "desktop": False, "printers": {"HP LaserJet M110": 3}, "out": {"name": "Speakers", "muted": True, "level": 40}, "mic": {"name": "Headset", "muted": True, "level": 70},
            "apps": {"EXCEL.EXE": [(11, True)], "Photoshop.exe": [(12, True)], "chrome.exe": [(13, False)], "Spotify.exe": [(14, False)]}, "asks": (),
        } | state  # fmt: skip

    def _do(self, what: str) -> bool:
        key = what.split(" ")[0]
        self.does.append(what)
        if key in self.breaks:
            raise RuntimeError("made up: it fell over")
        return key not in self.stubborn

    def names(self) -> bool:
        return bool(self.state["names"])

    def forget_names(self) -> None:
        self.state["names"] = self._do("flush_dns") or self.state["names"]

    def apps(self) -> dict[str, list[tuple[int, bool]]]:
        return dict(self.state["apps"])

    def ask_to_close(self, pids: list[int]) -> None:
        if self._do("close_app"):
            self.state["apps"] = {n: p for n, p in self.state["apps"].items() if n in self.state["asks"] or not {i for i, _ in p} & set(pids)}

    def end(self, name: str, pids: list[int]) -> None:
        if self._do(f"end_app {name}"):
            self.state["apps"].pop(name, None)

    def there(self, name: str, pids: list[int]) -> bool:
        return name in self.state["apps"]

    def desktop(self) -> bool:
        return bool(self.state["desktop"])

    def restart_desktop(self) -> None:
        self.state["desktop"] = self._do("restart_desktop")

    def start_desktop(self) -> None:
        self.does.append("start_desktop")
        self.state["desktop"] = True

    def waiting(self) -> dict[str, int]:
        return dict(self.state["printers"])

    def cancel_printing(self, printer: str) -> None:
        if self._do(f"clear_print_queue {printer}"):
            self.state["printers"][printer] = 0

    def loud(self, what: str) -> dict[str, Any] | None:
        return self.state[what]

    def set_loud(self, what: str, muted: bool, level: int) -> None:
        if self._do(f"unmute {what} {muted} {level}"):
            self.state[what] = {**self.state[what], "muted": muted, "level": level}


# ------------------------------------------------------------------------------ the list
@dataclass(frozen=True)
class Fix:
    ask: str  # the card's question; {it} is the app or printer
    does: str  # in plain words
    costs: str  # what it can cost them
    back: str  # how it is taken back
    label: str  # what is looked at before and after
    look: Callable[[Hands, Any], Reading]
    do: Callable[[Hands, Any], None]
    undo: Callable[[Hands, Any, Reading], None] | None = None
    of: str = ""  # "app" or "printer": what it is done to
    wait: float = SETTLE_S


@dataclass(frozen=True)
class App:
    name: str
    pids: tuple[int, ...]
    stuck: bool

    def __str__(self) -> str:
        return pc_check.friendly(self.name)


def _names(h: Hands, _: Any) -> Reading:
    ok = h.names()
    return Reading("found" if ok else "not found", ok)


def _app(h: Hands, app: App) -> Reading:
    there = h.there(app.name, list(app.pids))
    return Reading(("not responding" if app.stuck else "open") if there else "closed", not there)


def _desktop(h: Hands, _: Any) -> Reading:
    ok = h.desktop()
    return Reading("working" if ok else "not answering", ok)


def _paper(h: Hands, printer: str) -> Reading:
    n = h.waiting().get(printer, 0)
    return Reading(f"{n} document{'' if n == 1 else 's'} waiting" if n else "nothing waiting", not n)


def _heard(what: str) -> Callable[[Hands, Any], Reading]:
    def look(h: Hands, _: Any) -> Reading:
        now = h.loud(what)
        if not now:
            raise LookupError("there is no " + ("speaker" if what == "out" else "microphone") + " to turn up")
        low = now["muted"] or now["level"] <= 5
        return Reading("muted" if now["muted"] else f"{now['level']}%", not low, now)

    return look


def _louder(what: str, least: int) -> tuple[Callable[[Hands, Any], None], Callable[[Hands, Any, Reading], None]]:
    def do(h: Hands, _: Any) -> None:
        h.set_loud(what, False, max(least, (h.loud(what) or {}).get("level", 0)))

    def undo(h: Hands, _: Any, was: Reading) -> None:
        h.set_loud(what, was.keep["muted"], was.keep["level"])

    return do, undo


_ENDS = "Anything not saved in it is lost."
FIXES: dict[str, Fix] = {
    "flush_dns": Fix("Clear Windows' saved website addresses?", "Windows forgets the addresses it has kept for websites and asks for them fresh.", "Nothing. The first visit to a site can take a moment longer.",
                     "Not needed: Windows fills the list again by itself.", "Finding websites", _names, lambda h, _: h.forget_names()),
    "close_app": Fix("Close {it}?", "Asks {it} to close, as the X in its corner does.", "If something isn't saved, {it} asks about it first.", "Open {it} again.", "{it}", _app,
                     lambda h, a: h.ask_to_close(list(a.pids)), of="app"),
    "end_app": Fix("Force {it} to close?", "Ends {it} at once, without asking it.", _ENDS, "Open {it} again. Office apps often offer a recovered copy.", "{it}", _app,
                   lambda h, a: h.end(a.name, list(a.pids)), of="app"),
    "restart_desktop": Fix("Restart the taskbar and desktop?", "Closes Windows' taskbar and desktop and starts them again. Your apps stay open.", "Open folder windows close. The screen blinks for a few seconds.",
                           "Not needed: it starts again by itself, and Pyxi checks that it did.", "Taskbar", _desktop, lambda h, _: h.restart_desktop(), lambda h, _, __: h.start_desktop(), wait=12.0),
    "clear_print_queue": Fix("Cancel what is waiting at {it}?", "Takes every document of yours out of that printer's line.", "They won't print. Print them again afterwards.", "Can't be taken back, but the documents themselves aren't touched.",
                             "{it}", _paper, lambda h, p: h.cancel_printing(p), of="printer"),
    "unmute_sound": Fix("Turn the sound back on?", "Unmutes the speakers and brings the volume up to at least 30%.", "Whatever is playing can be heard at once.", "Pyxi can put it back as it was.", "Sound",
                        _heard("out"), *_louder("out", 30)),
    "unmute_microphone": Fix("Turn your microphone on?", "Unmutes the microphone in Windows and brings it up to at least 70%.", "Apps that listen, such as a call you are in, will hear you.", "Pyxi can put it back as it was.",
                             "Microphone", _heard("mic"), *_louder("mic", 70)),
}  # fmt: skip

SPEC = ToolSpec(
    "fix_pc",
    "Mend something on their PC: the ONLY way to change the PC when it has a problem (never run_command, "
    "never use_computer). It looks before, asks them on a card in plain words (so don't ask first: when they want it fixed, call it), does "
    "it, looks again, and says whether it is really mended. flush_dns: websites aren't found though the internet answers. close_app: an app "
    "that is in the way. end_app: an app that is frozen, or didn't close (loses what isn't saved). "
    "restart_desktop: the taskbar, Start or desktop is gone or stuck. clear_print_queue: documents stuck at a "
    "printer. unmute_sound, unmute_microphone: muted or near zero in Windows. Anything else isn't on the "
    "list: they do it themselves, with one step at a time from you, or somebody from IT does.",
    {
        "type": "object",
        "properties": {
            "fix": {"type": "string", "enum": list(FIXES)},
            "target": {"type": "string", "description": "The app or printer, by the name they or the check gave it. Only for close_app, end_app and clear_print_queue."},
        },
        "required": ["fix"],
    },
)
UNDO = ToolSpec(
    "undo_pc_fix",
    "Take back the last fix_pc, when they ask for it (\"put it back\", \"undo that\").",
    {"type": "object", "properties": {}},
)
TOOLS = {SPEC.name, UNDO.name}


# ------------------------------------------------------------------------------ which one
def _same(a: str) -> str:
    return re.sub(r"[^\w]", "", re.sub(r"(?i)\.exe$|\b(?:microsoft|google|adobe|default|the|app)\b", "", a).casefold())


def pick(hands: Hands, of: str, said: str) -> tuple[Any, str]:
    """(the app or printer meant, why there is none). Only one that is there, by its own name."""
    want = _same(said)
    if of == "app":
        bare = re.sub(r"(?i)\.exe$", "", said.strip())
        if bare and (GUARDED.match(bare) or _same(bare) in ("fileexplorer", "windows", "windowsdefender", "windowssecurity", "taskmanager")):
            return None, f"{said[:40]} is a part of Windows, of what protects this PC, or of Pyxi: closing it can lock them out or leave them open to harm. Pyxi never does. Say that in one sentence"
        there = hands.apps()
        fits = [n for n in there if want and want in (_same(n), _same(pc_check.friendly(n)))] or [n for n in there if len(want) > 3 and want in _same(pc_check.friendly(n))]
        if len(fits) == 1:
            all_ = there[fits[0]]
            stuck = [p for p, s in all_ if s]
            return App(fits[0], tuple(stuck or [p for p, _ in all_]), bool(stuck)), ""
        open_ = pc_check.listed(sorted({pc_check.friendly(n) for n in there}), 8)
        return None, (f"no app called that has a window open. Open now: {open_}" if not fits else f"more than one fits: {pc_check.listed(fits)}") + ". Ask which one, in a few words"
    printers = hands.waiting()
    busy = [p for p, n in printers.items() if n]
    fits = [p for p in printers if want and (want in _same(p) or _same(p) in want)] or ([] if want else busy)
    if len(fits) > 1:
        fits = [p for p in fits if p in busy] or fits
    if len(fits) == 1:
        return fits[0], ""
    return None, f"which printer isn't clear. There are: {pc_check.listed(list(printers))}. Ask which one, in a few words"


# ------------------------------------------------------------------------------ doing it
def _card(fix: Fix, it: str, before: Reading, after: Reading | None, how: str) -> dict[str, Any]:
    """The card afterwards: how it stood, how it stands."""
    label = fix.label.format(it=it)
    good = after is not None and after.ok
    rows = [pc_check.Row("Before", f"{label}: {before.value}", "good" if before.ok else "bad"), pc_check.Row("Now", f"{label}: {after.value if after else 'not known'}", "good" if good else "look", how)]
    return _shown(fix.ask.format(it=it).rstrip("?"), "Mended, and checked" if good else "Not mended", rows)


def _shown(title: str, verdict: str, rows: list[pc_check.Row], back: bool = False) -> dict[str, Any]:
    return {"id": "products_" + secrets.token_hex(3), "title": title, "items": [], "check": {
        "title": title, "verdict": verdict, "kind": "fix", "rows": [r.__dict__ for r in rows], "more": 0, **({"back": True} if back else {})}}  # fmt: skip


async def _settled(hands: Hands, fix: Fix, it: Any) -> Reading | None:
    """The same look as before, until it is right or time is up."""
    until, last = time.monotonic() + (0.0 if isinstance(hands, Pretend) else fix.wait), None
    while True:
        with contextlib.suppress(Exception):
            last = await asyncio.wait_for(asyncio.to_thread(fix.look, hands, it), DO_S)
            if last.ok:
                return last
        if time.monotonic() >= until:
            return last
        await asyncio.sleep(0.7)


def _hands(brain: Brain) -> Hands:
    return getattr(brain, "_pc_hands", None) or Hands()


def _log(brain: Brain, kind: str, what: str, detail: str = "") -> None:
    if (audit := getattr(brain, "audit", None)) is not None:
        with contextlib.suppress(Exception):
            audit.add(kind, what, detail=detail)


_CLOSE = re.compile(
    r"(?i)\b(?:close|end|kill|quit|force\w*|stop|terminate|shut|get rid of|exit)\b|\bget .{0,30}\bclosed\b|বন্ধ কর|বন্ধ করে|bondho k|"
    r"^\W*(?:yes|yeah|yep|sure|ok(?:ay)?|please|do (?:it|that)|go ahead|fix (?:it|that)|just do|হ্যাঁ|হা|ঠিক আছে|ঠিক করে|দাও|ha\b|hae|thik)"
)


# "ok i closed chrome and its still slow": done by them, and no word about another app.
_CLOSED_IT = re.compile(r"(?i)(?:^\W*ok(?:ay)?\W+)?\bi(?:'?ve| have| already| just)*\s+(?:closed|killed|ended|quit|force\w*|shut)\b[^.,;!?]*?(?=\b(?:and|but|so|now)\b|[.,;!?]|$)")


def wants_closed(brain: Brain) -> bool:
    """An app of theirs is closed because they said so, now: never as Pyxi's own idea."""
    return bool(_CLOSE.search(_CLOSED_IT.sub("", str(getattr(brain, "_user_text", "") or ""))))


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    if name == UNDO.name:
        return await _put_back(brain)
    if name != SPEC.name:
        return None
    key, said = str(args.get("fix") or ""), str(args.get("target") or "")[:80]
    fix, hands = FIXES.get(key), _hands(brain)
    if said_no(brain):
        return "fix_pc: NOT done, nothing was changed, and they weren't asked again: they just said no. Tell them it was left as it is, in a few words, and stop."
    if (key, said.casefold(), getattr(brain, "_turn_id", None)) == getattr(brain, "_pc_done", None):
        brain._pc_again = getattr(brain, "_pc_again", 0) + 1  # type: ignore[attr-defined]
        if brain._pc_again > 1 and (line := _is_done(brain)):  # type: ignore[attr-defined]
            return f"fix_pc: that was done and checked, and they have been told so in these words: \"{line}\" Say nothing more and call no tool."
        return "fix_pc: YOU did that and checked it a moment ago, in this very turn, after they pressed Allow: don't do it again. Tell them it is done now (never that it was \"already\" so before), and ask if what they came for works now."
    if fix is None:
        return f"fix_pc: nothing was changed: {key[:30]!r} isn't on the list ({', '.join(FIXES)}). Give them the step to do themselves."
    if sys.platform != "win32" and not isinstance(hands, Pretend):
        return "fix_pc: this only works on a Windows PC. Say so in one sentence."
    if getattr(brain, "_synthetic", False):
        return "fix_pc: nothing was changed: the PC is only mended when they ask for it themselves, never from a routine, a page or an email."
    if fix.of == "app" and not wants_closed(brain):
        # Tickets, 24 December: "my laptop is so slow" put "Close Chrome?" on the screen by itself.
        return (
            f"fix_pc: nothing was changed, and no card was shown: they haven't asked for an app to be closed. Say what you found, then ask in a few words if you should close {said or 'it'}, "
            "or let them close it themselves after saving."
        )
    it: Any = None
    if fix.of:
        it, why = await asyncio.to_thread(pick, hands, fix.of, said)
        if it is None:
            return f"fix_pc: nothing was changed: {why}."
    label = str(it or "")
    try:
        before = await asyncio.wait_for(asyncio.to_thread(fix.look, hands, it), DO_S)
    except Exception as exc:
        _note(brain, key, "failed", f"{fix.ask.format(it=label).rstrip('?')}: not tried, it couldn't be looked at first")
        return f"fix_pc: nothing was changed: how it stands couldn't be seen first ({exc if isinstance(exc, LookupError) else type(exc).__name__}). Say so plainly, and give the step they can do themselves."
    if before.ok:
        _note(brain, key, "seen", f"{fix.label.format(it=label)}: {before.value}, so there was nothing to mend there")
        return (
            f"fix_pc: nothing was changed, and nothing needed to be: {fix.label.format(it=label)} is {before.value} already. "
            "So that isn't the trouble. Say so in a few words and go on to the next likely cause."
        )
    f = lambda s: s.format(it=label)  # noqa: E731
    ok = await brain.hub.request(
        "confirm", timeout=CARD_S, job_id="", agent="Pyxi", action=f(fix.ask),
        reason=f"{f(fix.does)}\n\nWhat it can cost: {f(fix.costs)}\nTo take it back: {f(fix.back)}\nAfterwards Pyxi looks again to see if it helped.",
        plan={"now": f"{f(fix.label)}: {before.value}", "does": f(fix.does), "costs": f(fix.costs), "back": f(fix.back)},
    )  # fmt: skip
    title = f(fix.ask).rstrip("?")
    if ok is not True:
        brain._pc_no = getattr(brain, "_turn_id", None) or ""  # type: ignore[attr-defined]
        _log(brain, "refused", f"They said no: {title}")
        _note(brain, key, "declined", f"{title}: offered, not wanted, nothing changed")
        if line := _left_alone(brain, label if fix.of == "app" else "", ok is False):
            return f"fix_pc: they {'chose Don' + chr(39) + 't' if ok is False else 'gave no answer'}, so NOTHING was changed, and they have been told so in these words: \"{line}\" Say nothing more and call no tool."
        return (
            f"fix_pc: they {'chose Don' + chr(39) + 't' if ok is False else 'gave no answer'}, so NOTHING was changed: {f(fix.label)} is still {before.value}. Say that's fine in a few words, never that it "
            "is done, offer the way they can do it themselves, and don't try it another way."
        )
    wrong = ""
    try:
        await asyncio.wait_for(asyncio.to_thread(fix.do, hands, it), DO_S)
    except Exception as exc:
        log.warning("fix_pc: %s: %s", key, type(exc).__name__)
        wrong = "Windows didn't let it through"
    after = await _settled(hands, fix, it)
    good, how = bool(after and after.ok), wrong
    if good:
        brain._pc_done = (key, said.casefold(), getattr(brain, "_turn_id", None))  # type: ignore[attr-defined]
        brain._pc_again, brain._pc_stands = 0, f"{f(fix.label)}: {after.value}"  # type: ignore[attr-defined, union-attr]
        brain._pc_undo = (fix, it, before, time.monotonic()) if fix.undo and before.keep else None  # type: ignore[attr-defined]
    elif fix.undo:  # not better: as it was, and looked at once more
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.to_thread(fix.undo, hands, it, before), DO_S)
            after = await _settled(hands, fix, it) or after
            good = bool(after and after.ok)
            how = "It took a second try" if good else "It didn't help, so it was put back as it was"
    stands = after.value if after else "not known"
    _log(brain, "ran", f"{title}: {'worked' if good else 'did not help'}", f"Before: {before.value}. After: {stands}. {how}".strip())
    _note(brain, key, "changed" if good else "failed", f"{title}. Before: {before.value}. Looked at again after: {stands}" + (f". {how}" if how else ""))
    await brain.hub.emit("products", card=pc_case.dressed(brain, _card(fix, label, before, after, how)))
    if good:
        return Worked(
            f"fix_pc: done AND checked: {f(fix.label)} was {before.value}, and is now {stands}. Any picture you have of the screen is from before that: never tell them of a window you see in it. Say what was done in one sentence, then ask if what they "
            "came for works now: only they can see that. If it doesn't, the next likely cause."
        )
    asking = key == "close_app" and after is not None
    return (
        f"fix_pc: it did NOT work: {f(fix.label)} was {before.value}, and is {stands} now"
        + (f" ({how})" if how else "")
        + ". "
        + ("It may be asking about saving: have them look at its window and choose. Only if they'd rather lose it: end_app. " if asking else "Say so plainly; never that it is fixed. Don't try the same thing again: the next likely cause, or an it_ticket for a person. ")
    )


# Which trouble a repair belongs to (pc_case.begin).
_AREA = {"flush_dns": "network", "close_app": "frozen_app", "end_app": "frozen_app", "restart_desktop": "frozen_app", "clear_print_queue": "printer", "unmute_sound": "sound", "unmute_microphone": "microphone"}


def _note(brain: Brain, key: str, kind: str, text: str) -> None:
    pc_case.note(brain, kind, text, [_AREA[key]] if key in _AREA else None)


_ENGLISH = re.compile(r"(?i)\b(?:the|is|my|it|its|please|can|could|you|this|that|not|won'?t|close|sound|fix)\b")
_MORE_ASKED = re.compile(r"(?i)\b(?:and|then|also|plus)\b[^.?!]{0,30}\b(?:open|look|find|show|tell|explain|add|check|make|write|play|set|start|search|remind|turn|restart|clear|send|book)\b")


def _left_alone(brain: Brain, what: str, said_no: bool) -> str:
    """The turn ends on Pyxi's own words after a no; "" when the model has to say it (they asked for
    something else too, or in a language there is no line for here). Live, 25 December: they pressed
    Don't, and heard "it will lose anything not saved, so I'll end it for you now". Nothing was ended."""
    asked, speak = str(getattr(brain, "_user_text", "") or ""), getattr(brain, "_speak", None)
    if speak is None or _MORE_ASKED.search(asked):
        return ""
    if re.search(r"[\u0980-\u09ff]", asked):
        line = f"ঠিক আছে, {what or 'সব'} যেমন ছিল তেমনই আছে।"
    elif _ENGLISH.search(asked):
        it = f"{what} as it is" if what else "everything as it was"
        line = f"OK, I've left {it}." if said_no else f"You didn't answer the card, so I've left {it}."
    else:
        return ""
    speak(line, result=True)
    brain._end_turn = True  # type: ignore[attr-defined]
    return line


def _is_done(brain: Brain) -> str:
    """A repair called for again and again in the turn it was done in: Pyxi says itself how it stands,
    and the turn ends; "" when the model has to say it (as in _left_alone). Live, 25 December: the app
    was closed and checked, and the last they heard was "I'm closing it"."""
    asked, speak = str(getattr(brain, "_user_text", "") or ""), getattr(brain, "_speak", None)
    if speak is None or _MORE_ASKED.search(asked):
        return ""
    if re.search(r"[\u0980-\u09ff]", asked):
        line = "হয়ে গেছে, আবার দেখেও নিয়েছি।"
    elif _ENGLISH.search(asked):
        line = f"Done, and I looked again. {getattr(brain, '_pc_stands', '')}."
    else:
        return ""
    speak(line, result=True)
    brain._end_turn = True  # type: ignore[attr-defined]
    return line


def said_no(brain: Brain) -> bool:
    """They pressed Don't (or nothing) in this turn: nothing on the PC is changed in it any more."""
    return getattr(brain, "_pc_no", None) == (getattr(brain, "_turn_id", None) or "")


async def _put_back(brain: Brain) -> str:
    last = getattr(brain, "_pc_undo", None)
    if not last or time.monotonic() - last[3] > 3600:
        return "undo_pc_fix: there is nothing of Pyxi's to take back here. Say so in one sentence, and how they can do it themselves."
    if (done := getattr(brain, "_pc_done", None)) and done[2] == getattr(brain, "_turn_id", None):
        # Live, 25 December: the sound turned back on, and muted again in the same breath.
        return "undo_pc_fix: NOT done: they allowed that repair a moment ago in this very turn, and it helped. It stays. Tell them it is mended."
    fix, it, before, _ = last
    hands = _hands(brain)
    try:
        mended = await asyncio.wait_for(asyncio.to_thread(fix.look, hands, it), DO_S)
        await asyncio.wait_for(asyncio.to_thread(fix.undo, hands, it, before), DO_S)
        now = await asyncio.wait_for(asyncio.to_thread(fix.look, hands, it), DO_S)
    except Exception as exc:
        return f"undo_pc_fix: it couldn't be put back ({type(exc).__name__}). Say so, and give the step to do it themselves."
    brain._pc_undo = None  # type: ignore[attr-defined]
    _log(brain, "undid", f"Put back: {fix.ask.format(it=it or '').rstrip('?')}")
    label = fix.label.format(it=it or "")
    _note(brain, "", "undone", f"{label}: put back to {now.value}")
    # Live, 25 December: "putting it back", and the card beside it still said "Now: 30%".
    rows = [pc_check.Row("Before", f"{label}: {mended.value}", "good"), pc_check.Row("Now", f"{label}: {now.value}", "look", "As it was before Pyxi changed it")]
    await brain.hub.emit("products", card=pc_case.dressed(brain, _shown("Put back as it was", "Put back, and checked", rows, back=True)))
    return Worked(f"undo_pc_fix: put back and checked: {fix.label.format(it=it or '')} is {now.value} again. Say so in a few words.")


# ------------------------------------------------------------------------------ no way round it
_BY_HAND = re.compile(
    r"(?i)\b(?:force|end task|end the (?:task|process|app)|kill|task manager|terminate|powershell|command prompt|terminal|regedit|registry|services\.msc|print(?:er)?(?:'s)? queue|"
    r"queue|flush|ipconfig|netsh|device manager|gpedit|msconfig|uninstall|defender|firewall|antivirus)\b"
)
_ASKED_COMMAND = re.compile(r"(?i)\b(?:command|cmd|powershell|terminal|script|sfc|dism|chkdsk|ipconfig|ping|tracert|winget|pip|npm|git|python|run)\b")


_BACK = re.compile(r"(?i)\b(?:undo|revert|reverse)\b|\b(?:put|turn|set|change|bring|switch)\b.{0,40}\bback\b|\b(?:how|as|like|the way) it was\b|\bback to (?:how|what|the way)\b|আগের মত")


def takes_back(brain: Brain, name: str, args: dict[str, Any]) -> bool:
    """"Put the sound back how it was" is the way back a repair's card promised, whichever tool the
    model reached for. Live, 25 December: it went to the volume keys, which know nothing of how it
    was (a level of 20 comes back as muted, or not at all)."""
    last = getattr(brain, "_pc_undo", None)
    if name != "quick_action" or not last or time.monotonic() - last[3] > 3600:
        return False
    about = {"volume", "mute", "unmute", "microphone", "mic"}
    return bool(_BACK.search(str(getattr(brain, "_user_text", "") or ""))) and str(args.get("action") or "").casefold() in about


def instead(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    """While their PC is being looked into, no command the model wrote and no hand on the mouse
    changes it. Their own command, asked for in their own words, still goes the usual way."""
    said = str(getattr(brain, "_user_text", "") or "")
    turned_away = any(c.get("tool") == SPEC.name and c.get("outcome") == "refused" for c in getattr(brain, "_calls", None) or [])
    if turned_away and name in ("use_computer", "run_command") and not _ASKED_COMMAND.search(said):
        # Live, 25 December: "no app called that has a window open", and then the mouse was asked for to close it.
        return f"{name}: not done, nothing was changed: fix_pc has just turned this down, and there is no way round that. Tell them why, as fix_pc said it, and ask or give them the one step to do themselves. Don't say you are doing it."
    if not pc_case.open_now(brain):
        return None
    if name == "run_command" and not _ASKED_COMMAND.search(said):
        why = "commands you write don't mend their PC"
    elif name == "use_computer" and _BY_HAND.search(f"{args.get('task') or ''} {args.get('goal') or ''}"):
        why = "Pyxi doesn't take the mouse to mend their PC"
    else:
        return None
    return (
        f"{name}: not done, nothing was changed: {why}. If it is on fix_pc's list ({', '.join(FIXES)}), call fix_pc now: it asks them, does it, and checks it. "
        "If it isn't, give them the ONE step to do themselves, or offer an it_ticket for whoever looks after the PC. Don't say you are doing it."
    )


def words(rows: list[pc_check.Row]) -> str:
    """For check_pc's answer: the repairs on the list that fit what it found."""
    fits = []
    for r in rows:
        if r.label.startswith("Finding websites") and r.state == "bad":
            fits.append("flush_dns")
        elif r.label == "Not responding":
            fits.append("restart_desktop" if "File Explorer" in r.value else f"end_app {r.value}")
        elif r.label == "Volume" and r.state == "bad":
            fits.append("unmute_sound")
        elif r.label == "Microphone level" and r.state == "bad":
            fits.append("unmute_microphone")
        elif re.search(r"\b\d+ documents? waiting", r.note) and r.value != "offline":  # offline: they print once it is back
            fits.append("clear_print_queue " + r.label.removesuffix(" (default)"))
    return f"\nfix_pc can do this one, when they want it: {safety.fence('repairs that fit', '; '.join(dict.fromkeys(fits)))}" if fits else ""
