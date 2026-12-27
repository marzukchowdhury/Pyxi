"""``check_pc``: what is wrong with their PC, looked up in one go, and how to put it right.

Tried as somebody who works from home, 24 December: "my laptop is slow", "I have no sound in my
meeting" and "am I running out of space?" each put a line of PowerShell on a card to be allowed,
one after another. Nobody who needs help can judge such a line, and nothing was found out until
they pressed. So the looking has a tool of its own:

* **It only looks.** Every probe below is written here and is the same for everybody: the model
  picks an area ("sound"), never a command. Nothing is changed, so nothing is asked.
* **It is judged here, not by the model**: 6% of a disk free is little, 30 days without a restart
  is long. Each finding is a :class:`Row` that says how it stands in plain words.
* **It says little about them.** Names of apps, devices, printers and folders, and sizes. Never
  a Wi-Fi name, an address on the network, a serial number, or what a window or file says.
* **What it can't tell, it says** (a probe that failed or ran out of time), so the model never
  fills it in.

The answer to the model ends with that area's own guide (:data:`GUIDES`): the likeliest causes in
order, the Settings page, and which steps ``fix_pc`` can do with their yes (pc_fix.py: a list, never
a command). It travels with the answer, so an everyday turn doesn't carry it.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from otto.llm.base import ToolSpec

from pyxi import safety

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

GB = 1024**3
NO_WINDOW = 0x08000000
PROBE_S = 14.0  # one probe at most; what isn't back by then is said to be unknown
SIZES_S = 8.0  # measuring folders stops here, and says "at least"
SHOWN = 8  # rows on the card
# What this one look is about: the app's name and the codes they gave. Compared with what is found
# (pc_more.p_app, p_code), never put into a script.
ASKED: ContextVar[dict[str, Any]] = ContextVar("pc_asked", default={})  # noqa: B039 (never changed in place)


@dataclass
class Row:
    """One finding. ``state``: "good", "look" (worth a look), "bad" (likely the trouble), "info"."""

    label: str
    value: str
    state: str = "good"
    note: str = ""
    page: str = ""  # a Windows page by name (desktop/src/main/windowsSettings.ts), for a button
    fill: int | None = None  # 0-100, for the ones that are a share of something: a bar on the card


# ------------------------------------------------------------------------------ asking Windows
def _run(argv: list[str], timeout: float = 12.0, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout, env={**os.environ, **env} if env else None,
        creationflags=NO_WINDOW if sys.platform == "win32" else 0,
    )  # fmt: skip
    raw = done.stdout or b""
    for enc in ("utf-8", "oem" if sys.platform == "win32" else "latin-1"):
        with contextlib.suppress(UnicodeDecodeError, LookupError):
            return raw.decode(enc)
    return raw.decode("latin-1")


def _powershell(script: str, timeout: float = 12.0, env: dict[str, str] | None = None) -> Any:
    """What one of the scripts written here answers, as data. Nobody else's words ever go into a
    script: a printer's own name goes beside it, in ``env``, where it is a value and never code."""
    from pyxi.companion.shell import _windows_powershell

    head = "$ErrorActionPreference='SilentlyContinue';$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    out = _run([_windows_powershell(), "-NoProfile", "-NonInteractive", "-Command", f"{head}$r=& {{{script}}};ConvertTo-Json -Compress -Depth 4 -InputObject $r"], timeout, env)
    out = out.strip().lstrip("\ufeff")
    return json.loads(out) if out else None


def _many(data: Any) -> list[dict[str, Any]]:
    """PowerShell hands back one thing bare and several as a list."""
    if isinstance(data, dict):
        data = [data]
    return [d for d in data or [] if isinstance(d, dict)]


def _reg(root: str, path: str, name: str) -> Any:
    import winreg

    with contextlib.suppress(OSError), winreg.OpenKey(getattr(winreg, root), path) as key:
        return winreg.QueryValueEx(key, name)[0]
    return None


def _reg_there(root: str, path: str) -> bool:
    import winreg

    with contextlib.suppress(OSError), winreg.OpenKey(getattr(winreg, root), path):
        return True
    return False


def _service(name: str) -> str:
    """"running", "stopped", or "" when it can't be told."""
    import psutil

    with contextlib.suppress(Exception):
        return str(psutil.win_service_get(name).status())
    return ""


# ------------------------------------------------------------------------------ in plain words
_FRIENDLY = {
    "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "brave": "Brave", "opera": "Opera", "explorer": "File Explorer",
    "ms-teams": "Teams", "teams": "Teams", "msteams": "Teams", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint",
    "outlook": "Outlook", "olk": "Outlook", "onedrive": "OneDrive", "onenote": "OneNote", "code": "VS Code", "msmpeng": "Windows Defender",
    "memory compression": "Windows (compressed memory)", "memcompression": "Windows (compressed memory)", "searchindexer": "Windows Search",
    "tiworker": "Windows Update", "trustedinstaller": "Windows Update", "wuauclt": "Windows Update", "svchost": "Windows services",
    "dwm": "Windows (the desktop)", "system": "Windows", "registry": "Windows", "mspaint": "Paint", "googledrivefs": "Google Drive",
    "msedgewebview2": "Edge WebView (used by apps)", "compattelrunner": "Windows (compatibility check)", "audiodg": "Windows sound",
    "wmiprvse": "Windows (management)", "vmmemwsl": "WSL", "vmmem": "a virtual machine", "photoshop": "Photoshop", "zoom": "Zoom",
}  # fmt: skip


def friendly(process: str) -> str:
    bare = re.sub(r"(?i)\.exe$", "", str(process or "").strip())
    return _FRIENDLY.get(bare.lower(), bare[:1].upper() + bare[1:] if bare.islower() else bare)


def size(n: float) -> str:
    if n >= 1024 * GB:
        return f"{n / 1024 / GB:.1f} TB"
    if n >= GB:
        return f"{n / GB:.1f} GB" if n < 100 * GB else f"{n / GB:.0f} GB"
    return f"{max(1, round(n / 1024**2))} MB"


def ago(seconds: float) -> str:
    days = int(seconds // 86400)
    if days >= 1:
        return f"{days} day{'' if days == 1 else 's'}"
    hours = int(seconds // 3600)
    return f"{hours} hour{'' if hours == 1 else 's'}" if hours else f"{int(seconds // 60)} min"


def listed(names: list[str], most: int = 4) -> str:
    names = [n for n in names if n]
    more = len(names) - most
    return ", ".join(names[:most]) + (f" and {more} more" if more > 0 else "")


# ------------------------------------------------------------------------------ the judging
# Kept apart from the asking, so each rule can be tried on numbers from any PC.
def judge_memory(used: float, total: float, top: list[tuple[str, float]], cached: float = 0) -> Row:
    share = 100 * used / max(total, 1)
    small = total < 8.6 * GB
    state = "bad" if share >= 93 else "look" if share >= 85 or (small and share >= 78) else "good"
    note = "Most used by " + listed([f"{n} ({size(b)})" for n, b in top], 4)
    if small and state != "good":
        note += f". {size(total)} in all is little for many tabs and a call at once"
    if cached >= GB:
        # Live, 25 December: "why does my RAM show 41.9 GB cache" was answered without the figure.
        note += f". {size(cached)} is cache: copies of files used lately, kept in memory nobody needs yet, and handed over the moment an app asks"
    return Row("Memory", f"{share:.0f}% used of {size(total)}", state, note, fill=round(share))


def judge_cpu(busy: float, top: list[tuple[str, float]]) -> Row:
    hogs = [(n, p) for n, p in top if p >= 1]
    state = "bad" if busy >= 85 else "look" if busy >= 55 or (hogs and hogs[0][1] >= 35) else "good"
    note = "Busiest now: " + listed([f"{n} {p:.0f}%" for n, p in hogs], 3) if hogs else "Nothing is working hard right now"
    return Row("Processor", f"{busy:.0f}% busy", state, note, fill=round(busy))


def judge_heat(busy: float, top: list[tuple[str, float]], card: tuple[float, float] | None) -> list[Row]:
    """Hot, or the fan loud: whatever is working, long before it makes anything slow. ``card`` is
    the graphics card's (degrees, percent busy), when it says."""
    hogs = [(n, p) for n, p in top if p >= 3]
    work = "Busiest now: " + listed([f"{n} {p:.0f}%" for n, p in hogs], 3) if hogs else ""
    if busy >= 25:
        rows = [Row("Processor", f"{busy:.0f}% busy", "bad" if busy >= 70 else "look", f"Enough to make it warm and spin the fan up. {work}".strip(), fill=round(busy))]
    else:
        rows = [Row("Processor", f"{busy:.0f}% busy", "good", work or "Nothing is working hard right now", fill=round(busy))]
    if card:
        hot, used = card
        state = "bad" if hot >= 87 else "look" if hot >= 78 or used >= 50 else "good"
        note = "Too hot: shut the game or app using it and check the vents" if state == "bad" else "A game, a video or an AI model is using it" if used >= 50 else ""
        rows.append(Row("Graphics card", f"{hot:.0f} \u00b0C, {used:.0f}% busy", state, note))
    return rows


def judge_space(drive: str, free: float, total: float, system: bool) -> Row:
    share = 100 * free / max(total, 1)
    if system:
        state = "bad" if free < 6 * GB or share < 3 else "look" if free < 20 * GB or share < 10 else "good"
        note = "Windows needs about 20 GB free on this drive to update and run well" if state != "good" else ""
    else:
        state = "look" if share < 5 and free < 20 * GB else "good"
        note = "Nearly full" if state != "good" else ""
    return Row(f"Drive {drive}", f"{size(free)} free of {size(total)}", state, note, "storage" if state != "good" else "", round(100 - share))


def judge_uptime(seconds: float) -> Row:
    days = seconds / 86400
    state = "look" if days >= 7 else "good"
    note = "Choose Restart, not Shut down: with Fast Startup, Shut down keeps Windows' old session" if state != "good" else ""
    return Row("Last restart", f"{ago(seconds)} ago", state, note)


def judge_startup(on: list[str], off: int) -> Row:
    state = "look" if len(on) >= 10 else "good"
    return Row("Opens at startup", f"{len(on)} app{'' if len(on) == 1 else 's'}", state, listed(on, 8) + (f" ({off} more are turned off)" if off else ""), "startup")


def judge_ping(what: str, times: list[float], sent: int) -> Row:
    lost = sent - len(times)
    if not times:
        return Row(what, "no answer", "bad", "")
    typical, worst = sorted(times)[len(times) // 2], max(times)
    state = "bad" if lost >= sent / 2 else "look" if lost or typical > 100 or worst > 250 else "good"
    note = f"{lost} of {sent} tries lost" if lost else f"Slowest try {worst:.0f} ms" if worst > 2 * typical + 40 else ""
    return Row(what, f"{typical:.0f} ms", state, note)


def judge_wifi(signal: int | None, band: str) -> Row:
    if signal is None:
        return Row("Wi-Fi", "connected", "good", "")
    state = "bad" if signal < 35 else "look" if signal < 60 else "good"
    note = "Weak here: move closer to the router, or use a cable" if state != "good" else ""
    if band.startswith("2.4") and not note:
        note = "On the 2.4 GHz band: slower and more crowded than 5 GHz"
    return Row("Wi-Fi signal", f"{signal}%" + (f", {band}" if band else ""), state, note, "wifi", signal)


def judge_battery(percent: float, plugged: bool, full: float, design: float) -> list[Row]:
    rows = [Row("Battery now", f"{percent:.0f}%, {'plugged in' if plugged else 'on battery'}", "look" if percent < 20 and not plugged else "good", "", "battery", round(percent))]
    if full > 0 and design > 0:
        health = min(100.0, 100 * full / design)
        state = "bad" if health < 50 else "look" if health < 75 else "good"
        rows.append(Row("Battery health", f"holds {health:.0f}% of what it did new", state, "A new battery is the real fix for short battery life" if health < 60 else "", fill=round(health)))
    return rows


# ------------------------------------------------------------------------------ the probes
def _named(pid: int, name: str) -> str:
    """Pyxi's own part is called Pyxi, whatever its program is called ("Python" while it is built)."""
    return "Pyxi" if pid in _own(int(time.monotonic() // 20)) else friendly(name)


# Windows' own small programs that Pyxi runs out of sight.
_OUT_OF_SIGHT = re.compile(r"(?i)^(?:conhost|openconsole|cmd|powershell|pwsh|ffmpeg|ffprobe|crashpad_handler)(?:\.exe)?$")


def _all_ours(root: Any, homes: tuple[str, ...]) -> set[int]:
    """What ``root`` started that is Pyxi's own: a program from one of ``homes``, or one that works in
    them (its own browser). An app Pyxi opened for them is started by Pyxi too, and is theirs. Found on
    25 December: such an app was counted as Pyxi's load, and couldn't be closed for them."""
    found, todo = set(), list(root.children())
    while todo:
        p = todo.pop()
        try:
            says = os.path.normcase(" ".join([p.exe(), *p.cmdline()]))
            ours = bool(_OUT_OF_SIGHT.match(p.name() or "")) or any(h in says for h in homes)
        except Exception:
            ours = True  # it can't be read: never offered to be closed
        if ours:
            found.add(p.pid)
            with contextlib.suppress(Exception):
                todo += p.children()
    return found


@lru_cache(maxsize=1)
def _own(_now: int = 0) -> frozenset[int]:
    """Pyxi's own programs: this one, the window it was started by, and what of its own that started."""
    import psutil

    mine = {os.getpid()}
    with contextlib.suppress(Exception):
        me = psutil.Process()
        shell = next((p for p in reversed(me.parents()) if re.match(r"(?i)(?:pyxi|electron)\b", p.name() or "")), me)
        homes = {str(Path(shell.exe()).parent), sys.prefix, sys.base_prefix, os.path.abspath(os.environ.get("PYXI_DATA_DIR") or ".pyxi")}
        mine |= {shell.pid, *_all_ours(shell, tuple(os.path.normcase(h) for h in homes if len(h) > 3))}
    return frozenset(mine)


def _cached() -> float:
    """What Task Manager calls Cached, in bytes (0 when Windows won't say)."""
    import ctypes

    size_t = ctypes.c_size_t

    class Info(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), *((n, size_t) for n in ("commit", "limit", "peak", "total", "free", "cache", "ktotal", "kpaged", "knon", "page")), *((n, ctypes.c_uint32) for n in ("handles", "processes", "threads"))]

    info = Info()
    info.cb = ctypes.sizeof(info)
    try:
        ok = ctypes.WinDLL("psapi").GetPerformanceInfo(ctypes.byref(info), info.cb)
    except (AttributeError, OSError):
        return 0.0
    return float(info.cache * info.page) if ok else 0.0


def p_memory() -> list[Row]:
    import psutil

    m = psutil.virtual_memory()
    by: Counter[str] = Counter()
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        mem = p.info.get("memory_info")
        if mem and p.info.get("name"):
            by[_named(p.info["pid"], p.info["name"])] += mem.rss
    return [judge_memory(m.total - m.available, m.total, by.most_common(4), _cached())]


def _working() -> tuple[float, list[tuple[str, float]]]:
    import psutil

    def times() -> dict[tuple[int, str], float]:
        out = {}
        for p in psutil.process_iter(["pid", "name", "cpu_times"]):
            t = p.info.get("cpu_times")
            if t and p.info["pid"] != 0:
                out[(p.info["pid"], p.info["name"] or "")] = t.user + t.system
        return out

    psutil.cpu_percent(None)
    before, t0 = times(), time.monotonic()
    time.sleep(1.6)
    after, spent = times(), time.monotonic() - t0
    by: Counter[str] = Counter()
    for key, t in after.items():
        if key in before:
            by[_named(*key)] += 100 * (t - before[key]) / spent / (psutil.cpu_count() or 1)
    return psutil.cpu_percent(None), by.most_common(3)


def p_cpu() -> list[Row]:
    return [judge_cpu(*_working())]


def p_heat() -> list[Row]:
    busy, top = _working()
    card = None
    with contextlib.suppress(Exception):  # only NVIDIA's own tool says, and only where it is
        said = _run(["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu", "--format=csv,noheader,nounits"], 5)
        hot, used = (float(x) for x in said.strip().splitlines()[0].split(","))
        card = (hot, used)
    return judge_heat(busy, top, card)


def _drives() -> list[tuple[str, float, float, bool]]:
    import psutil

    system = os.environ.get("SYSTEMDRIVE", "C:").upper()
    out = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or "remote" in part.opts or not part.fstype:
            continue
        with contextlib.suppress(OSError):
            u = psutil.disk_usage(part.mountpoint)
            name = part.device.rstrip("\\")
            out.append((name, float(u.free), float(u.total), name.upper() == system))
    return sorted(out, key=lambda d: not d[3])


def p_space() -> list[Row]:
    return [judge_space(n.rstrip(":"), f, t, s) for n, f, t, s in _drives()][:4]


def p_disk() -> list[Row]:
    data = _powershell(
        "$n=(Get-Partition -DriveLetter $env:SystemDrive[0]).DiskNumber;"
        "$d=Get-PhysicalDisk|?{$_.DeviceId -eq [string]$n}|select -First 1;"
        "$i=(Get-CimInstance Win32_PerfFormattedData_PerfDisk_LogicalDisk -Filter \"Name='$env:SystemDrive'\").PercentIdleTime;"
        "@{kind=[string]$d.MediaType;health=[string]$d.HealthStatus;idle=$i}"
    )
    d = (_many(data) or [{}])[0]
    kind, health = str(d.get("kind") or ""), str(d.get("health") or "")
    if not kind and not health:
        return []
    if health and health not in ("Healthy", "0"):
        return [Row("The drive itself", health, "bad", "Back up your files first: a drive that reports this can fail")]
    old = kind.upper() == "HDD"
    busy = 100 - int(d["idle"]) if d.get("idle") is not None else 0
    note = "Windows is on an old-style hard disk. An SSD makes the biggest difference of all" if old else f"{busy}% busy right now" if busy >= 70 else ""
    return [Row("The drive itself", f"Healthy{', ' + kind if kind and kind != 'Unspecified' else ''}", "look" if old or busy >= 90 else "good", note)]


def p_uptime() -> list[Row]:
    import psutil

    return [judge_uptime(time.time() - psutil.boot_time())]


def startup_apps() -> tuple[list[str], int]:
    """Names that open with Windows and are on, and how many are turned off (Task Manager keeps
    that apart: the first byte is odd for off)."""
    import winreg

    on: dict[str, bool] = {}
    base = r"Software\Microsoft\Windows\CurrentVersion"
    for root in ("HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"):
        places = [("Run", rf"{base}\Run")] + ([("Run32", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run")] if root == "HKEY_LOCAL_MACHINE" else [])
        for kept, path in places:
            with contextlib.suppress(OSError), winreg.OpenKey(getattr(winreg, root), path) as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    name = winreg.EnumValue(key, i)[0]
                    mark = _reg(root, rf"{base}\Explorer\StartupApproved\{kept}", name)
                    on[name or "(no name)"] = not (isinstance(mark, bytes) and mark and mark[0] % 2)
    for root, folder in (("HKEY_CURRENT_USER", os.environ.get("APPDATA", "")), ("HKEY_LOCAL_MACHINE", os.environ.get("PROGRAMDATA", ""))):
        place = Path(folder) / r"Microsoft\Windows\Start Menu\Programs\Startup"
        for f in place.glob("*") if folder and place.is_dir() else []:
            if f.name.lower() != "desktop.ini":
                mark = _reg(root, rf"{base}\Explorer\StartupApproved\StartupFolder", f.name)
                on[f.stem] = not (isinstance(mark, bytes) and mark and mark[0] % 2)
    # Store apps (Teams, Phone Link, Spotify) keep theirs apart: a State of 2 or 4 is on.
    store = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\SystemAppData"
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, store) as key:
        for package in [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]:
            with contextlib.suppress(OSError), winreg.OpenKey(key, package) as app:
                states = [_reg("HKEY_CURRENT_USER", rf"{store}\{package}\{winreg.EnumKey(app, i)}", "State") for i in range(winreg.QueryInfoKey(app)[0])]
                if states := [s for s in states if isinstance(s, int)]:
                    name = package.split("_")[0].split(".")[-1]
                    on[_FRIENDLY.get(name.lower(), re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name))] = any(s in (2, 4) for s in states)
    # Machine-made endings: "MicrosoftEdgeAutoLaunch_0A1B2C..." is Edge to a person.
    tidy = lambda n: re.sub(r"(?i)[_ -]*(?:autolaunch|auto ?start|autorun)?[_-]?[0-9A-F]{16,}$|\.exe$", "", n).strip() or n  # noqa: E731
    return sorted({tidy(n) for n, up in on.items() if up}, key=str.lower), sum(not up for up in on.values())


def p_startup() -> list[Row]:
    return [judge_startup(*startup_apps())]


def restart_wanted() -> bool:
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
    return _reg_there("HKEY_LOCAL_MACHINE", rf"{base}\WindowsUpdate\Auto Update\RebootRequired") or _reg_there(
        "HKEY_LOCAL_MACHINE", rf"{base}\Component Based Servicing\RebootPending"
    )


def p_restart() -> list[Row]:
    return [Row("Restart waiting", "yes", "look", "An update finishes at the next restart. Save your work first", "update")] if restart_wanted() else []


def judge_waiting(waiting: list[dict[str, Any]]) -> list[Row]:
    """What Windows has found and not put in yet: its own updates, and drivers it only offers.
    Live, 24 December: "nothing is waiting to install", said without having asked Windows."""
    # "Realtek - Net - 7/5/2017 12:00:00 AM - 10.19.705.2017" is "Realtek, Net" to a person.
    short = lambda n: re.sub(r"\s+-\s+", ", ", re.sub(r"\s+-\s+\d+[/.].*$", "", n))[:70]  # noqa: E731
    titles = lambda kind: [short(str(w.get("n") or "")) for w in waiting if bool(w.get("driver")) is kind]  # noqa: E731
    own, drivers = titles(False), titles(True)
    rows = [Row("Updates waiting", str(len(own)) if own else "none", "look" if own else "good", listed(own, 2), "update")]
    if drivers:
        rows.append(Row("Optional driver updates", str(len(drivers)), "info", "Only worth adding if that part gives trouble: " + listed(drivers, 2)))
    return rows


def p_waiting() -> list[Row]:
    # Asked of what Windows found at its own last look: nothing is fetched or put in.
    data = _powershell(
        "$s=(New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher();$s.Online=$false;"
        "$u=@($s.Search('IsInstalled=0 and IsHidden=0').Updates|%{@{n=[string]$_.Title;driver=($_.Type -eq 2);opt=[bool]$_.BrowseOnly}});@{u=$u}"
    )
    if data is None:
        raise ValueError("no answer")
    return judge_waiting([w for w in _many((_many(data) or [{}])[0].get("u")) if w.get("driver") or not w.get("opt")])


def p_updates() -> list[Row]:
    data = _powershell(
        "$h=Get-HotFix|?{$_.InstalledOn}|sort InstalledOn -Descending|select -First 1;"
        "$f=@(Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-WindowsUpdateClient';Id=20;StartTime=(Get-Date).AddDays(-14)} -MaxEvents 40);"
        "@{last=$(if($h){$h.InstalledOn.ToString('yyyy-MM-dd')});id=[string]$h.HotFixID;failed=@($f|%{[string]$_.Properties[1].Value}|sort -Unique|select -First 3);build=[Environment]::OSVersion.Version.Build}"
    )
    d = (_many(data) or [{}])[0]
    rows = []
    if last := str(d.get("last") or ""):
        days = (date.today() - datetime.strptime(last, "%Y-%m-%d").date()).days
        rows.append(Row("Last Windows update", "today" if days < 1 else f"{days} day{'' if days == 1 else 's'} ago", "look" if days > 45 else "good", "Over a month without one: check for updates" if days > 45 else "", "update"))
    failed = [str(x)[:90] for x in ([d["failed"]] if isinstance(d.get("failed"), str) else d.get("failed") or []) if x]
    # "9PLM9XGG6VKS-Contoso.Notes" is an app from the Store, not a part of Windows.
    store = [m.group(1).split(".")[-1] for x in failed if (m := re.fullmatch(r"[0-9A-Z]{12}-(.+)", x))]
    windows = [x for x in failed if not re.fullmatch(r"[0-9A-Z]{12}-(.+)", x)]
    if windows:
        rows.append(Row("Updates that failed", f"{len(windows)} in two weeks", "look", listed(windows, 2), "update"))
    if store:
        rows.append(Row("Store apps that didn't update", str(len(store)), "info", listed(store, 3)))
    build = int(d.get("build") or 0)
    if 10000 <= build < 22000:
        rows.append(Row("Windows 10", "no longer supported", "look", "Microsoft stopped its free security updates in October 2025", "update"))
    if _service("wuauserv") == "" and not rows:
        return []
    return rows


def p_power() -> list[Row]:
    import psutil

    rows: list[Row] = []
    b = psutil.sensors_battery()
    if b is not None:
        d = (_many(_powershell("@{full=(Get-CimInstance -Namespace root\\wmi BatteryFullChargedCapacity|select -First 1).FullChargedCapacity;design=(Get-WmiObject -Namespace root\\wmi BatteryStaticData|select -First 1).DesignedCapacity}")) or [{}])[0]
        rows += judge_battery(b.percent, bool(b.power_plugged), float(d.get("full") or 0), float(d.get("design") or 0))
    plan = _run(["powercfg", "/getactivescheme"], 5)
    if "a1841308" in plan.lower():
        rows.append(Row("Power plan", "Power saver", "look", "It slows the PC down to save battery", "power"))
    return rows


def p_battery() -> list[Row]:
    return p_power() or [Row("Battery", "none", "info", "This is a desktop PC, or Windows can't see the battery")]


def judge_keyboard(now: str, layouts: list[str], held: list[str], num_lock: bool, boards: int, mice: int) -> list[Row]:
    """Wrong letters are nearly always the layout, or a helper switched on by holding a key."""
    rows = []
    if now:
        others = [x for x in layouts if x != now]
        rows.append(Row("Typing as", now, "look" if others else "good", f"Also set up: {listed(others)}. Windows+Space goes from one to the next, and is easy to press by accident" if others else "The only layout set up"))
    rows += [Row(name, "on", "look", note) for name, note in (
        ("Sticky Keys", "Shift, Ctrl and Alt stay down after a press: five presses of Shift switch it on"),
        ("Filter Keys", "Short presses are ignored: holding the right Shift for 8 seconds switches it on"),
    ) if name in held]  # fmt: skip
    rows.append(Row("Num Lock", "on" if num_lock else "off", "info", "On some small laptops, on means letters such as J, K and L type numbers" if num_lock else "Off: the number pad moves the cursor and types nothing"))
    rows.append(Row("Keyboard and mouse", "both found" if boards and mice else "no keyboard found" if mice else "no mouse found", "good" if boards and mice else "bad"))
    return rows


def _layout_name(hkl: int) -> str:
    """"English (Canada), US" for the handle Windows gives a layout."""
    lang, layout = hkl & 0xFFFF, (hkl >> 16) & 0xFFFF
    buf = ctypes.create_unicode_buffer(120)
    ctypes.windll.kernel32.GetLocaleInfoW(lang, 0x2, buf, 120)  # LOCALE_SLOCALIZEDDISPLAYNAME
    path = "SYSTEM\\CurrentControlSet\\Control\\Keyboard Layouts\\"
    text = "" if layout >= 0xF000 else str(_reg("HKEY_LOCAL_MACHINE", f"{path}{layout:08x}", "Layout Text") or "")
    return f"{buf.value}, {text} keys" if text and text.lower() not in buf.value.lower() else buf.value


def p_keyboard() -> list[Row]:
    user32 = ctypes.windll.user32
    user32.GetKeyboardLayout.restype = ctypes.c_void_p
    got = (ctypes.c_void_p * 16)()
    n = user32.GetKeyboardLayoutList(16, got)
    layouts = list(dict.fromkeys(filter(None, (_layout_name(int(h or 0) & 0xFFFFFFFF) for h in got[:n]))))
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    thread = user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), None)
    now = _layout_name(int(user32.GetKeyboardLayout(thread) or 0) & 0xFFFFFFFF)

    def is_on(ask: int, words: int) -> bool:  # SPI_GET...KEYS fills a size, the flags, then numbers
        data = (ctypes.c_uint32 * words)(words * 4)
        return bool(user32.SystemParametersInfoW(ask, words * 4, data, 0) and data[1] & 1)

    held = [name for name, ask, words in (("Sticky Keys", 0x3A, 2), ("Filter Keys", 0x32, 6)) if is_on(ask, words)]
    # SM_MOUSEPRESENT; keyboards by what is plugged in.
    found = _many(_powershell("@{k=@(Get-PnpDevice -PresentOnly -Class Keyboard).Count}"))
    boards = int((found or [{"k": 1}])[0].get("k") or 0)
    return judge_keyboard(now, layouts, held, bool(user32.GetKeyState(0x90) & 1), boards, int(user32.GetSystemMetrics(19)))


def p_hung() -> list[Row]:
    """Apps whose window has stopped answering Windows, by name (never the window's title)."""
    import psutil

    user32 = ctypes.windll.user32
    stuck: set[str] = set()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd: int, _: int) -> bool:
        kind = ctypes.create_unicode_buffer(16)
        user32.GetClassNameW(ctypes.c_void_p(hwnd), kind, 16)
        # "Ghost" is the picture Windows itself puts over a stuck window: live, 25 December, the
        # card named "Windows (the desktop)" as frozen next to the app that was.
        if kind.value != "Ghost" and user32.IsWindowVisible(ctypes.c_void_p(hwnd)) and user32.IsHungAppWindow(ctypes.c_void_p(hwnd)):
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
            with contextlib.suppress(psutil.Error):
                stuck.add(psutil.Process(pid.value).name())
        return True

    user32.EnumWindows(each, None)
    if stuck:
        return [Row("Not responding", listed([friendly(n) for n in sorted(stuck)]), "bad", "Process: " + listed(sorted(stuck)))]
    return [Row("Frozen apps", "none right now", "good")]


def p_crashes() -> list[Row]:
    data = _powershell(
        "$s=(Get-Date).AddDays(-7);"
        "$a=@(Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error','Application Hang';StartTime=$s} -MaxEvents 80|%{[string]$_.Properties[0].Value});"
        "$b=@(Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-WER-SystemErrorReporting';StartTime=(Get-Date).AddDays(-30)} -MaxEvents 20|%{$_.TimeCreated.ToString('yyyy-MM-dd')+' '+([string]$_.Properties[0].Value).Substring(0,10)});"
        "$k=@(Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-Kernel-Power';Id=41;StartTime=(Get-Date).AddDays(-30)} -MaxEvents 20).Count;"
        "$r=Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='User32';Id=1074} -MaxEvents 1;"
        "@{apps=$a;blue=$b;off=$k;by=$(if($r){[string]$r.Properties[0].Value});at=$(if($r){$r.TimeCreated.ToString('s')})}"
    )
    if data is None:
        raise ValueError("no answer")
    d = (_many(data) or [{}])[0]
    many = lambda x: [x] if isinstance(x, str) else [str(i) for i in x or [] if i]  # noqa: E731
    blue, off = many(d.get("blue")), int(d.get("off") or 0)
    rows = []
    if blue:
        rows.append(Row("Blue screens", f"{len(blue)} in 30 days", "bad", "Stop codes: " + listed(blue, 3)))
    if off > len(blue):
        n = off - len(blue)
        rows.append(Row("Sudden power-offs", f"{n} in 30 days", "look", "It went off without shutting down: power lost, held off, overheated, or froze"))
    import psutil

    if not rows:
        rows += judge_starts(psutil.boot_time(), str(d.get("by") or ""), str(d.get("at") or ""))
    apps = Counter(friendly(a) for a in many(d.get("apps")))
    if apps:
        rows.append(Row("Apps that crashed", f"{sum(apps.values())} time{'' if sum(apps.values()) == 1 else 's'} in a week", "look" if max(apps.values()) >= 3 else "info", listed([f"{n} ({c})" if c > 1 else n for n, c in apps.most_common(4)])))
    else:
        rows.append(Row("Apps that crashed", "none in a week", "good"))
    return rows


_RESTARTED = re.compile(r"(?i)blue ?screen|bsod|restart|reboot|shut(?:s|ting)?\b.{0,12}\b(?:down|off)|turn(?:s|ed|ing)?\b.{0,12}\boff|power(?:s|ed)? off|switch(?:es|ed) off")
_NONE = "Blue screens and power cuts"


def judge_starts(booted: float, by: str, at: str) -> list[Row]:
    """No blue screen and no sudden power-off on record: said plainly, with the last start, which
    either one would have caused. Live, 24 December: "my pc got a blue screen yesterday" was
    agreed with, and blamed on two apps, on a PC that had been running for six days."""
    then = datetime.fromtimestamp(booted)
    rows = [Row(_NONE, "none on record", "good", f"In 30 days. Either one makes Windows start again, and it last started on {then:%A} {then.day} {then:%B} at {then:%H:%M}")]
    with contextlib.suppress(ValueError):
        # The last orderly restart, when it is the one that led to this start.
        if at and 0 <= (then - datetime.fromisoformat(at)).total_seconds() < 1800 and re.search(r"(?i)trustedinstaller|usocore|mousocore|usoclient|wuauclt|musnotif", by):
            rows.append(Row("The last restart", "by Windows Update", "info", "It restarts by itself outside the active hours you set", "update"))
    return rows


# What Windows' own number for a device's trouble means, and so what mends it.
_DEVICE_SAYS = {
    1: "its driver isn't set up right", 3: "its driver may be damaged", 10: "it couldn't start", 12: "it wants something another device has", 14: "it needs a restart", 18: "its driver has to be put in again",
    19: "its settings in Windows are damaged", 24: "it isn't there, or isn't working", 28: "it has no driver", 31: "Windows can't load its driver", 32: "its driver is turned off", 37: "its driver failed",
    38: "an old copy of its driver is still in memory: restart", 39: "its driver is damaged or missing", 43: "it reported a fault itself and was stopped", 45: "it isn't plugged in", 48: "its driver was blocked", 52: "its driver isn't signed",
}  # fmt: skip


def p_devices() -> list[Row]:
    found = _many(_powershell("@(Get-PnpDevice -PresentOnly|?{$_.Status -eq 'Error'}|select -First 12|%{@{n=[string]$_.FriendlyName;p=[int]$_.Problem}})"))
    says = lambda n: f"{_DEVICE_SAYS[n]} (code {n})" if n in _DEVICE_SAYS else f"code {n}"  # noqa: E731
    off = [d for d in found if d.get("p") == 22]  # 22: turned off by somebody, on purpose or not
    bad = [f"{d.get('n') or 'An unknown device'}: {says(int(d.get('p') or 0))}" for d in found if d.get("p") != 22]
    rows = [Row("Devices with a problem", str(len(bad)), "look", listed(list(dict.fromkeys(bad)), 3))] if bad else []
    if off:
        rows.append(Row("Devices turned off", str(len(off)), "info", listed([str(d.get("n") or "An unknown device") for d in off], 3)))
    return rows or [Row("Devices", "all working", "good")]


def _ends() -> dict[str, Any]:
    """The speakers and microphone in use: name, loudness and mute; and apps muted on their own.

    COM is set up on this thread and left so, as media.py does: taking it down while Python still
    held one of these objects crashed the whole program when it was cleared away later."""
    from pycaw.pycaw import AudioUtilities

    from pyxi.media import _com

    _com()
    out: dict[str, Any] = {}
    enum = AudioUtilities.GetDeviceEnumerator()
    for key, flow, role in (("out", 0, 1), ("out_calls", 0, 2), ("mic", 1, 1), ("mic_calls", 1, 2)):
        try:
            device = AudioUtilities.CreateDevice(enum.GetDefaultAudioEndpoint(flow, role))
            vol = device.EndpointVolume
            out[key] = {"name": str(device.FriendlyName or ""), "level": round(vol.GetMasterVolumeLevelScalar() * 100), "muted": bool(vol.GetMute())}
        except Exception:  # Windows says "not found" for a PC with no such device
            out[key] = None
    quiet = []
    with contextlib.suppress(Exception):
        for s in AudioUtilities.GetAllSessions():
            v = s.SimpleAudioVolume
            if s.Process and (v.GetMute() or v.GetMasterVolume() < 0.05):
                quiet.append(friendly(s.Process.name()))
    out["quiet"] = sorted(set(quiet))
    return out


def judge_sound(ends: dict[str, Any], service: str) -> list[Row]:
    rows = []
    speaker = ends.get("out")
    if service == "stopped":
        rows.append(Row("Windows sound service", "stopped", "bad", "Nothing can play until it runs again. A restart of the PC brings it back"))
    if not speaker:
        rows.append(Row("Speakers", "none found", "bad", "Windows has nothing to play sound through: plug in or connect a speaker or headset", "sound"))
        return rows
    if speaker["muted"] or speaker["level"] <= 5:
        rows.append(Row("Volume", "muted" if speaker["muted"] else f"{speaker['level']}%", "bad", "This is why there is no sound", "sound"))
    else:
        rows.append(Row("Volume", f"{speaker['level']}%", "look" if speaker["level"] < 20 else "good", "", "sound", speaker["level"]))
    rows.append(Row("Sound plays through", speaker["name"], "info", "If that isn't what you are listening on, choose the right one", "sound"))
    calls = ends.get("out_calls")
    if calls and calls["name"] != speaker["name"]:
        rows.append(Row("Calls play through", calls["name"], "look", "Windows keeps a separate choice for calls, and it isn't the same device", "sound"))
    if ends.get("quiet"):
        rows.append(Row("Apps turned down", listed(ends["quiet"]), "look", "These are muted on their own in the volume mixer", "mixer"))
    return rows


def p_sound() -> list[Row]:
    return judge_sound(_ends(), _service("audiosrv"))


# Windows keeps, for each app, whether it may use the camera and when it last did.
_CONSENT = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"


def _allowed(what: str) -> tuple[bool, str]:
    """(may desktop apps use it, what stands in the way)."""
    if str(_reg("HKEY_LOCAL_MACHINE", rf"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{what}", "Value") or "").lower() == "deny":
        return False, "it is turned off for the whole PC"
    if str(_reg("HKEY_CURRENT_USER", rf"{_CONSENT}\{what}", "Value") or "").lower() == "deny":
        return False, "apps aren't allowed to use it"
    if str(_reg("HKEY_CURRENT_USER", rf"{_CONSENT}\{what}\NonPackaged", "Value") or "").lower() == "deny":
        return False, "desktop apps and browsers aren't allowed to use it"
    return True, ""


def _using(what: str) -> list[str]:
    """Apps using it at this moment (Windows writes a stop time of 0 until they are done)."""
    import winreg

    out: set[str] = set()
    for sub in ("", r"\NonPackaged"):
        path = rf"{_CONSENT}\{what}{sub}"
        with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                name = winreg.EnumKey(key, i)
                if name != "NonPackaged" and _reg("HKEY_CURRENT_USER", rf"{path}\{name}", "LastUsedTimeStop") == 0:
                    out.add(friendly(name.split("#")[-1] if sub else name.split("_")[0].split(".")[-1]))
    return sorted(out)


def p_microphone() -> list[Row]:
    ends, rows = _ends(), []
    ok, why = _allowed("microphone")
    if not ok:
        rows.append(Row("Microphone permission", "off", "bad", why[:1].upper() + why[1:], "microphone"))
    mic = ends.get("mic")
    if not mic:
        return [*rows, Row("Microphone", "none found", "bad", "Plug in or connect a microphone or headset", "sound")]
    if mic["muted"] or mic["level"] <= 5:
        rows.append(Row("Microphone level", "muted" if mic["muted"] else f"{mic['level']}%", "bad", "Windows itself has it turned down", "sound"))
    else:
        rows.append(Row("Microphone level", f"{mic['level']}%", "look" if mic["level"] < 35 else "good", "", "sound", mic["level"]))
    rows.append(mic_in_use(mic["name"]))
    calls = ends.get("mic_calls")
    if calls and calls["name"] != mic["name"]:
        rows.append(Row("Microphone for calls", calls["name"], "look", "Windows keeps a separate choice for calls", "sound"))
    if using := _using("microphone"):
        rows.append(Row("Listening now", listed(using), "info", ""))
    return rows


def p_camera() -> list[Row]:
    cams = [str(c.get("n") or "Camera") + ("" if c.get("s") == "OK" else " (has a problem)") for c in _many(_powershell("@(Get-PnpDevice -PresentOnly -Class Camera,Image|%{@{n=[string]$_.FriendlyName;s=[string]$_.Status}})"))]
    rows = [Row("Camera", listed(cams), "look" if any("(has" in c for c in cams) else "good", "")] if cams else [Row("Camera", "none found", "bad", "Windows can't see one: check its cable, a cover or switch, or a camera key on the keyboard")]
    ok, why = _allowed("webcam")
    rows.append(Row("Camera permission", "on" if ok else "off", "good" if ok else "bad", "" if ok else why[:1].upper() + why[1:], "camera"))
    if using := _using("webcam"):
        rows.append(Row("Camera in use by", listed(using), "look", "Most cameras work in one app at a time: close it there first"))
    return rows


_VPN = re.compile(r"(?i)\b(?:vpn|tap-|wireguard|wintun|openvpn|nordlynx|tailscale|zerotier|anyconnect|warp|fortinet|globalprotect|pulse secure)")


def _ping(host: str, tries: int = 5) -> list[float]:
    out = _run(["ping", "-n", str(tries), "-w", "1200", host], 12)
    # "time=12ms", "Zeit=12ms", "temps<1ms": whatever the language, a reply has a TTL.
    return [float(m.group(1)) for line in out.splitlines() if "TTL" in line.upper() and (m := re.search(r"[=<]\s*(\d+)\s*ms", line, re.I))]


def wifi_facts(text: str) -> tuple[int | None, str]:
    """(signal, band) from "netsh wlan show interfaces" in any language. The network's name and
    the addresses in it are never kept."""
    signal = next((int(m.group(1)) for line in text.splitlines() if (m := re.search(r":\s*(\d{1,3})\s?%\s*$", line))), None)
    band = next((f"{m.group(1).replace(',', '.')} GHz" for line in text.splitlines() if (m := re.search(r":\s*(2[.,]4|5|6)\s*GHz", line))), "")
    return signal, band


def p_network() -> list[Row]:
    d = (_many(_powershell(
        "$g=(Get-NetRoute -DestinationPrefix '0.0.0.0/0'|sort {$_.RouteMetric+$_.InterfaceMetric}|select -First 1);"
        "$a=@(Get-NetAdapter|?{$_.Status -eq 'Up'}|%{@{d=[string]$_.InterfaceDescription;m=[string]$_.PhysicalMediaType;v=[bool]$_.Virtual;i=$_.ifIndex;s=[string]$_.LinkSpeed}});"
        "$x=@(Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-WLAN-AutoConfig/Operational';Id=8003;StartTime=(Get-Date).AddDays(-1)} -MaxEvents 60).Count;"
        "@{gate=[string]$g.NextHop;i=$g.ifIndex;up=$a;drops=$x}"
    )) or [{}])[0]  # fmt: skip
    up = _many(d.get("up"))
    if not up or not d.get("gate"):
        return [Row("Connection", "not connected", "bad", "No network has given this PC a way out", "wifi")]
    mine = next((a for a in up if a.get("i") == d.get("i")), up[0])
    wifi = "802.11" in str(mine.get("m"))
    rows = [judge_wifi(*wifi_facts(_run(["netsh", "wlan", "show", "interfaces"], 6)))] if wifi else [Row("Connected by", f"cable, not Wi-Fi ({mine.get('s')})" if "802.3" in str(mine.get("m")) else str(mine.get("d"))[:60], "good", "This PC's calls go through the cable, not the Wi-Fi: Wi-Fi advice doesn't fit it. Is it another device that drops, or is the cable sometimes out?" if "802.3" in str(mine.get("m")) else "", "network")]
    if (drops := int(d.get("drops") or 0)) and wifi:
        rows.append(Row("Wi-Fi dropped", f"{drops} time{'' if drops == 1 else 's'} in a day", "look" if drops >= 3 else "info", "Sleeping and waking count too", "wifi"))
    def names() -> tuple[bool, float]:
        t0 = time.monotonic()
        with contextlib.suppress(OSError):
            return bool(socket.getaddrinfo("www.microsoft.com", 443)), (time.monotonic() - t0) * 1000
        return False, 0.0

    with ThreadPoolExecutor(3) as pool:
        near = pool.submit(_ping, str(d["gate"])) if d.get("gate") not in ("0.0.0.0", "::") else None
        far, dns = pool.submit(_ping, "1.1.1.1"), pool.submit(names)
        router, world, (named, lookup) = near.result() if near else [], far.result(), dns.result()
    if router:
        rows.append(judge_ping("To your router", router, 5))
    if world:
        rows.append(judge_ping("To the internet", world, 5))
    elif named:
        rows.append(Row("To the internet", "connected", "good", "It answers, but doesn't take speed tests like this one"))
    else:
        rows.append(Row("To the internet", "no answer", "bad", "The router answers, the internet doesn't: the trouble is the router or the provider" if router else "Neither the router nor the internet answers", "network"))
    if world and not named:
        rows.append(Row("Finding websites (DNS)", "not working", "bad", "Connected, but names of sites can't be looked up", "network"))
    elif named and lookup > 800:
        rows.append(Row("Finding websites (DNS)", f"slow, {lookup / 1000:.1f} s", "look", "Pages start late because of this", "network"))
    if vpn := [str(a.get("d")) for a in up if _VPN.search(str(a.get("d")))]:
        rows.append(Row("VPN on", listed(vpn, 2), "info", "If a site or call misbehaves, try with it off", "vpn"))
    if _reg("HKEY_CURRENT_USER", r"Software\Microsoft\Windows\CurrentVersion\Internet Settings", "ProxyEnable") == 1:
        rows.append(Row("Proxy", "on", "look", "Pages go through another computer first. If you didn't set it, turn it off", "proxy"))
    return rows


_NOT_PAPER = re.compile(r"(?i)\bpdf\b|xps|fax|onenote|snagit|document writer|adobe")


def p_printer() -> list[Row]:
    data = _many(_powershell(
        "$d=(Get-CimInstance Win32_Printer|?{$_.Default}).Name;@(Get-Printer|%{$p=$_;@{n=[string]$p.Name;s=[string]$p.PrinterStatus;w=[bool]$p.WorkOffline;d=($p.Name -eq $d);j=@(Get-PrintJob -PrinterName $p.Name).Count}})"
    ))  # fmt: skip
    rows = []
    if _service("spooler") == "stopped":
        rows.append(Row("Print service", "stopped", "bad", "Nothing prints until it runs again. A restart of the PC brings it back"))
    real = [p for p in data if not _NOT_PAPER.search(str(p.get("n")))]
    if not real:
        return [*rows, Row("Printers", "none added", "bad", "Windows has only print-to-file ones, so nothing can come out on paper", "printers")]
    for p in real[:4]:
        status, jobs = str(p.get("s") or ""), int(p.get("j") or 0)
        off = bool(p.get("w")) or "offline" in status.lower()
        wrong = off or status.lower() not in ("normal", "0", "", "idle", "printing", "warmingup")
        note = "Check it is on, awake and on the same Wi-Fi" if off else ""
        if jobs:
            note = (note + ". " if note else "") + f"{jobs} document{'' if jobs == 1 else 's'} waiting"
        value = "offline" if off else re.sub(r"(?<=[a-z])(?=[A-Z])", " ", status).lower() if wrong else "ready"
        rows.append(Row(str(p.get("n")) + (" (default)" if p.get("d") else ""), value, "bad" if wrong else "look" if jobs else "good", note, "printers"))
    if not any(p.get("d") for p in real) and any(p.get("d") for p in data):
        rows.append(Row("Default printer", "print to a file", "look", "Print goes to a file unless you choose the paper printer", "printers"))
    return rows


def p_display() -> list[Row]:
    d = (_many(_powershell(
        "@{seen=@(Get-PnpDevice -PresentOnly -Class Monitor|?{$_.Status -eq 'OK'}).Count;"
        "cards=@(Get-CimInstance Win32_VideoController|%{@{n=[string]$_.Name;d=$(if($_.DriverDate){$_.DriverDate.ToString('yyyy-MM-dd')});w=$_.CurrentHorizontalResolution;h=$_.CurrentVerticalResolution;r=$_.CurrentRefreshRate}})}"
    )) or [{}])[0]  # fmt: skip
    used = int(ctypes.windll.user32.GetSystemMetrics(80))  # SM_CMONITORS: screens the desktop is on
    seen = int(d.get("seen") or 0)
    rows = [Row("Screens in use", str(used), "good", "Windows is sending every one of them a picture: one that stays black is off, on the wrong input, or its cable is loose" if used > 1 else "", "display")]
    if seen > used:
        rows = [Row("Screens in use", f"{used} of {seen} plugged in", "bad", "Press Windows+P and choose Extend", "display")]
    for c in _many(d.get("cards"))[:2]:
        name = str(c.get("n") or "")
        if re.search(r"(?i)basic (?:display|render)", name):
            rows.append(Row("Graphics driver", "missing", "bad", "Windows is using its spare one: everything looks blurry and slow until the real one is installed", "update"))
        elif c.get("w"):
            rows.append(Row("Graphics", name[:60], "info", f"{c['w']} by {c['h']} at {c.get('r')} Hz" + (f", driver from {str(c.get('d'))[:7]}" if c.get("d") else "")))
    return rows


def _no_radio(remembered: list[dict[str, Any]]) -> Row:
    """No Bluetooth at all, so nothing in Settings to turn on: did this PC ever have one?"""
    had = next((str(f.get("n")) for f in remembered if re.match(r"(?i)(?:USB|PCI|ACPI)", str(f.get("i")))), "")
    if had:
        return Row("Bluetooth", "gone missing", "bad", f"This PC had it ({had}), but Windows can't see it any more, so Settings has no switch for it")
    return Row("Bluetooth", "not on this PC", "bad", "Windows finds no Bluetooth part, so Settings has no switch for it. A small USB Bluetooth adapter adds it")


def p_bluetooth() -> list[Row]:
    found = _many(_powershell("@(Get-PnpDevice -Class Bluetooth -PresentOnly|%{@{n=[string]$_.FriendlyName;s=[string]$_.Status;i=[string]$_.InstanceId}})"))
    radio = [f for f in found if re.match(r"(?i)(?:USB|PCI|ACPI)", str(f.get("i")))]
    if not radio:
        return [_no_radio(_many(_powershell("@(Get-PnpDevice -Class Bluetooth|%{@{n=[string]$_.FriendlyName;i=[string]$_.InstanceId}})")))]
    rows = [Row("Bluetooth", "there and working" if all(f.get("s") == "OK" for f in radio) else "has a problem", "good" if all(f.get("s") == "OK" for f in radio) else "bad", "", "bluetooth")]
    paired = [str(f.get("n")) for f in found if re.match(r"(?i)BTHENUM\\DEV_|BTHLE\\DEV_", str(f.get("i")))]
    rows.append(Row("Paired with", listed(list(dict.fromkeys(paired)), 5) or "nothing yet", "info", "Paired isn't the same as connected right now" if paired else "", "bluetooth"))
    if _service("bthserv") == "stopped":
        rows.append(Row("Bluetooth service", "stopped", "bad", "A restart of the PC brings it back"))
    return rows


REMOTE = re.compile(r"(?i)^(?:anydesk|teamviewer|tv_w32|ultraviewer|supremo|rustdesk|screenconnect|connectwise|logmein|lmi_|aeroadmin|getscreen|showmypc|ammyy|remotepc|splashtop|srserver|zohoassist|za_connect)")


def p_security() -> list[Row]:
    import psutil

    d = (_many(_powershell(
        "$m=Get-MpComputerStatus;$v=@(Get-CimInstance -Namespace root/SecurityCenter2 AntiVirusProduct|%{@{n=[string]$_.displayName;s=[int]$_.productState}});"
        "@{on=$m.RealTimeProtectionEnabled;age=$m.AntivirusSignatureAge;scan=$m.QuickScanAge;av=$v;wall=@(Get-NetFirewallProfile|?{[string]$_.Enabled -eq 'False'}).Count}"
    )) or [{}])[0]  # fmt: skip
    others = [str(a.get("n")) for a in _many(d.get("av")) if (int(a.get("s") or 0) >> 12) & 1 and "defender" not in str(a.get("n")).lower()]
    rows = []
    if d.get("on"):
        age = int(d.get("age") or 0)
        rows.append(Row("Virus protection", "on, Windows Security", "look" if age > 7 else "good", f"Its list of viruses is {age} days old" if age > 7 else "", "security"))
    elif others:
        rows.append(Row("Virus protection", f"on, {listed(others, 2)}", "good", "", "security"))
    elif d.get("on") is False:
        rows.append(Row("Virus protection", "off", "bad", "Turn on real-time protection in Windows Security", "security"))
    if d.get("on") and d.get("scan") is not None:
        never = int(d["scan"]) > 3650  # Windows answers 4294967295 for never
        rows.append(Row("Last quick scan", "never" if never else "today" if not d["scan"] else f"{d['scan']} days ago", "look" if never or int(d["scan"]) > 14 else "good", "", "security"))
    if int(d.get("wall") or 0):
        rows.append(Row("Firewall", "partly off", "look", "", "security"))
    remote = {re.sub(r"(?i)[_ ]?(?:service|desktop|host)$", "", friendly(p.info["name"])) for p in psutil.process_iter(["name"]) if p.info.get("name") and REMOTE.match(p.info["name"])}
    if remote:
        rows.append(Row("Remote control app running", listed(sorted(remote)), "look", "Fine if you put it there. If someone on the phone asked you to, close it and take it off now", "apps"))
    return rows


# ------------------------------------------------------------------------------ what fills it
_SKIP_ATTRS = 0x400 | 0x1000 | 0x400000  # a link elsewhere, or a cloud file that isn't on the disk


def measure(folder: Path, until: float) -> tuple[int, bool]:
    """(bytes really on this disk, was all of it counted)."""
    total, todo = 0, [str(folder)]
    while todo:
        if time.monotonic() > until:
            return total, False
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    with contextlib.suppress(OSError):
                        st = e.stat(follow_symlinks=False)
                        if getattr(st, "st_file_attributes", 0) & _SKIP_ATTRS or e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                        else:
                            total += st.st_size
        except OSError:
            continue
    return total, True


def _bin_size() -> int:
    class Info(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_ulong), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]

    info = Info()
    info.cbSize = ctypes.sizeof(Info)
    return int(info.i64Size) if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) == 0 else 0


def _big_apps() -> list[tuple[str, int, str]]:
    """(name, bytes, the drive it is on). Windows' own parts that can't be taken off are left out."""
    import winreg

    out: dict[str, tuple[int, str]] = {}

    def of(app: Any, name: str) -> str:
        try:
            return str(winreg.QueryValueEx(app, name)[0]).strip().strip('"')
        except OSError:
            return ""

    for root, path in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"), (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")):
        with contextlib.suppress(OSError), winreg.OpenKey(root, path) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                with contextlib.suppress(OSError), winreg.OpenKey(key, winreg.EnumKey(key, i)) as app:
                    if of(app, "SystemComponent") == "1" or of(app, "NoRemove") == "1":
                        continue
                    where = next((w[:2].upper() for n in ("InstallLocation", "DisplayIcon", "UninstallString") if re.match(r"[A-Za-z]:", w := of(app, n))), "")
                    out[str(winreg.QueryValueEx(app, "DisplayName")[0])] = (int(winreg.QueryValueEx(app, "EstimatedSize")[0]) * 1024, where)
    return sorted(((n, b, w) for n, (b, w) in out.items()), key=lambda a: -a[1])


def big_apps_row(apps: list[tuple[str, int, str]], system: str) -> Row | None:
    """Live, 24 December: a 70 GB game on D was named as what fills C, with "uninstall it"."""
    big = [a for a in apps if a[1] > GB][:4]
    if not big:
        return None
    away = sorted({w[0] for _, _, w in big if w and w != system})
    note = f"Taking off what is on {' or '.join(away)} frees nothing on {system[0]}" if away else ""
    return Row("Biggest apps", listed([f"{n} ({size(b)}{', on ' + w[0] if w and w != system else ''})" for n, b, w in big]), "info", note, "apps")


# ------------------------------------------------------------------------------ what was deleted
def recycled(roots: list[Path] | None = None) -> list[tuple[float, Path]]:
    """What is in the Recycle Bin: (when it was deleted, where it was), newest first. Windows
    keeps that beside each thing, in a small file whose name starts with $I."""
    if roots is None:
        import psutil

        roots = [Path(p.mountpoint) / "$Recycle.Bin" for p in psutil.disk_partitions() if "fixed" in p.opts]
    out: list[tuple[float, Path]] = []
    for root in roots:
        with contextlib.suppress(OSError):
            for mine in root.iterdir():
                with contextlib.suppress(OSError):  # somebody else's
                    for f in mine.glob("$I*"):
                        with contextlib.suppress(OSError, ValueError, UnicodeDecodeError):
                            raw = f.read_bytes()[:1200]
                            at = 28 if raw[:8] == b"\x02" + bytes(7) else 24
                            was = raw[at:].decode("utf-16-le", "ignore").split("\x00")[0]
                            if was and (f.parent / f.name.replace("$I", "$R", 1)).exists():
                                out.append((int.from_bytes(raw[16:24], "little") / 1e7 - 11644473600, Path(was)))
    return sorted(out, key=lambda o: -o[0])


def when_deleted(at: float, now: datetime | None = None) -> str:
    now, then = now or datetime.now(), datetime.fromtimestamp(at)
    days = (now.date() - then.date()).days
    day = {0: "today", 1: "yesterday"}.get(days) or (f"{days} days ago" if days < 14 else f"{then.day} {then:%B}")
    return f"{day}, {then:%H:%M}" if days < 2 else day


def mic_in_use(name: str) -> Row:
    """Live, 24 December: "people can't hear me on Zoom", and Windows was listening to a game
    controller lying on the desk. Its name was on the card as plain information."""
    if re.search(r"(?i)\b(?:dualsense|dualshock|xbox|controller|gamepad|virtual|cable output|stereo mix)\b", name):
        return Row("Microphone in use", name, "look", "That isn't a headset or the PC's own microphone, so it may hear nothing: choose the one you talk into, in Sound settings and in the call", "sound")
    return Row("Microphone in use", name, "info", "Calls may choose another one in their own settings", "sound")


def p_deleted() -> list[Row]:
    got = recycled()
    if not got:
        return [Row("Recycle Bin", "empty", "look", "It isn't there: a cloud folder has a bin of its own on its website, and an older copy may be left")]
    return [Row(was.name, when_deleted(at), "info", f"was in {was.parent.name or was.parent}") for at, was in got]


def deleted_told(rows: list[Row], said: str) -> list[Row]:
    """For the model: how many and since when, and the one they named. The other names of what
    they threw away stay on their screen."""
    if not rows or rows[0].label == "Recycle Bin":
        return rows
    days = Counter(r.value.split(",")[0] for r in rows)
    out = [Row("In the Recycle Bin", f"{len(rows)} thing{'' if len(rows) == 1 else 's'}: " + listed([f"{n} deleted {d}" for d, n in days.items()], 5), "info", f"The card names the {min(SHOWN, len(rows))} newest")]
    words = {w for w in re.findall(r"[^\W_]{3,}", said.lower())} - _BIN_WORDS
    named = [r for r in rows if words & set(re.findall(r"[^\W_]{3,}", r.label.lower()))][:3]
    return out + [Row("It may be this one", f"{r.label}, deleted {r.value}", "good", r.note) for r in named]


_BIN_WORDS = {
    "the", "and", "file", "files", "folder", "document", "documents", "doc", "docx", "pdf", "xlsx", "pptx", "txt", "png", "jpg", "photo", "picture",
    "deleted", "delete", "accident", "accidentally", "mistake", "yesterday", "today", "back", "get", "how", "can", "you", "for", "from", "was", "did",
    "its", "that", "this", "find", "restore", "recover", "again", "please", "pyxi", "lost", "gone", "last", "week", "work",
}  # fmt: skip


def p_filling() -> list[Row]:
    home, until = Path.home(), time.monotonic() + SIZES_S
    system = os.environ.get("SYSTEMDRIVE", "C:").upper()
    places = {"Downloads": home / "Downloads", "Documents": home / "Documents", "Desktop": home / "Desktop", "Pictures": home / "Pictures", "Videos": home / "Videos", "Music": home / "Music",
              "Apps' own data": home / "AppData", "Windows' old copy": Path(system + r"\Windows.old"), "Update leftovers": Path(system + r"\Windows\SoftwareDistribution\Download")}  # fmt: skip
    there = {n: p for n, p in places.items() if p.is_dir()}
    with ThreadPoolExecutor(len(there) + 1) as pool:
        waiting = {n: pool.submit(measure, p, until) for n, p in there.items()}
        temp = pool.submit(measure, home / r"AppData\Local\Temp", until)
        sizes = {n: f.result() for n, f in waiting.items()}
        junk = temp.result()[0]
    biggest = max((b for b, _ in sizes.values()), default=1) or 1
    rows = [Row(n, ("" if whole else "over ") + size(b), "info", fill=round(100 * b / biggest)) for n, (b, whole) in sorted(sizes.items(), key=lambda s: -s[1][0]) if b > 0.3 * GB][:5]
    if junk > 0.3 * GB:
        rows.append(Row("Temporary files", size(junk), "look" if junk > 3 * GB else "info", "Safe to clear", "cleanup"))
    if (binned := _bin_size()) > 0.3 * GB:
        rows.append(Row("Recycle Bin", size(binned), "look" if binned > 3 * GB else "info", "Emptying it can't be undone: look inside first", "storage"))
    if apps := big_apps_row(_big_apps(), system):
        rows.insert(0, apps)
    return rows


def p_about() -> list[Row]:
    d = (_many(_powershell(
        "$o=Get-CimInstance Win32_OperatingSystem;$c=Get-CimInstance Win32_ComputerSystem;$p=Get-CimInstance Win32_Processor|select -First 1;"
        "@{os=[string]$o.Caption;v=(Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion').DisplayVersion;b=[string]$o.BuildNumber;maker=[string]$c.Manufacturer;model=[string]$c.Model;cpu=[string]$p.Name;ram=[double]$c.TotalPhysicalMemory;gpu=@(Get-CimInstance Win32_VideoController|%{[string]$_.Name})}"
    )) or [{}])[0]  # fmt: skip
    gpu = [d["gpu"]] if isinstance(d.get("gpu"), str) else [str(g) for g in d.get("gpu") or []]
    gpu = [g for g in gpu if not re.search(r"(?i)virtual|remote|mirror", g)] or gpu
    rows = [Row("Windows", f"{str(d.get('os') or 'Windows').replace('Microsoft ', '')} {d.get('v') or ''}".strip(), "info", f"Build {d.get('b')}", "about")]
    maker = f"{d.get('maker') or ''} {d.get('model') or ''}".strip()
    if maker and not re.search(r"(?i)to be filled|system (?:manufacturer|product)|o\.e\.m", maker):
        rows.append(Row("PC", maker[:60], "info"))
    rows.append(Row("Processor", re.sub(r"\((?:R|TM|C)\)|CPU|@.*", "", str(d.get("cpu") or "")).strip()[:60], "info"))
    if d.get("ram"):
        rows.append(Row("Memory", f"{float(d['ram']) / GB:.0f} GB", "info"))
    if gpu:
        rows.append(Row("Graphics", listed(gpu, 2), "info"))
    return rows


# ------------------------------------------------------------------------------ the areas
def _more(name: str) -> Callable[[], list[Row]]:
    """A probe of pc_more.py, which is only read in when it is asked for."""

    def probe() -> list[Row]:
        from pyxi.companion import pc_more

        return getattr(pc_more, name)()

    probe.__name__ = name
    return probe


AREAS: dict[str, tuple[str, list[Callable[[], list[Row]]]]] = {
    "checkup": ("Your PC, checked over", [p_space, p_memory, p_cpu, p_disk, p_uptime, p_restart, p_updates, p_startup, p_security, p_crashes, p_devices, p_power]),
    "slow": ("Why it's slow", [p_cpu, p_memory, p_space, p_disk, p_uptime, p_restart, p_startup, p_power, p_hung]),
    "memory": ("Your memory", [p_memory, p_uptime]),
    "hot": ("Heat and fan noise", [p_heat, p_power, p_uptime, p_updates]),
    "frozen_app": ("What has frozen", [p_hung, p_memory, p_cpu]),
    "storage": ("What's using your space", [p_space, p_disk, p_filling]),
    "sound": ("Sound", [p_sound]),
    "microphone": ("Your microphone", [p_microphone]),
    "camera": ("Your camera", [p_camera]),
    "network": ("Your connection", [p_network, _more("p_signin")]),
    "browser": ("Websites and your browser", [_more("p_signin"), _more("p_clock"), p_network, _more("p_hosts"), _more("p_browsers")]),
    "printer": ("Printing", [p_printer]),
    "display": ("Your screens", [p_display]),
    "bluetooth": ("Bluetooth", [p_bluetooth]),
    "keyboard": ("Keyboard and mouse", [p_keyboard, _more("p_caps")]),
    "devices": ("Plugged in things and drivers", [p_devices, _more("p_plugged")]),
    "updates": ("Windows Update", [p_waiting, p_updates, p_restart, p_space]),
    "app": ("That app", [_more("p_app"), p_hung]),
    "office": ("Outlook, Teams and Office", [_more("p_office"), _more("p_clock"), p_hung]),
    "sync": ("Your files' other copies", [_more("p_sync")]),
    "access": ("Sign-in and permissions", [_more("p_work"), _more("p_clock")]),
    "clock": ("The clock", [_more("p_clock")]),
    "error": ("That code", [_more("p_code")]),
    "history": ("What changed lately", [_more("p_changes"), p_uptime]),
    "crashes": ("Crashes and restarts", [p_crashes, p_devices, p_disk, p_memory, p_updates]),
    "battery": ("Battery", [p_battery, p_cpu]),
    "startup": ("What opens at startup", [p_startup, p_uptime]),
    "security": ("Is this PC safe?", [p_security, p_updates]),
    "deleted": ("In your Recycle Bin", [p_deleted]),
    "about": ("About this PC", [p_about, p_space]),
}

_RULES = (
    "How to help: tell them the likeliest cause in one plain sentence, then the ONE next step, and stop; "
    "give the next step when they say how it went. Speak only of what was found above or what they told you; "
    "never say nothing was found, or that it is clean or safe, while a line above is marked LIKELY TROUBLE or worth "
    "a look: name that line. If nothing above explains it, say that plainly and ask the one thing that would tell (when does it "
    "happen, in which app, what does it say?), and still give one safe thing to try now. Advice must fit THIS PC as found. A card with "
    "these findings is already on their screen, each with a button to its Settings page: don't draw another "
    "and don't read it out. What is marked fine is ruled out: never send them to its settings, start with what "
    "the check can't see. If what they need next is one Settings page, open it for them (quick_action "
    "open_app with the page's name) and say what to press there. To change the PC itself there is only fix_pc: "
    "when its list has what fits and they want it mended, call it (its card asks them, so you don't); if they only "
    "asked why or what, tell them and offer it. Never a command of your own, never the mouse. "
    "Tell what was seen apart from what you think: 'it shows' for the lines above, 'most likely' for the rest. "
    "Settings that are theirs to choose (turning an app off at startup, removing an app) they press themselves."
)
GUIDES: dict[str, str] = {
    "checkup": "Say how it stands overall in one sentence, then the one or two things most worth doing, worst first. All good is a fine answer: don't invent a problem.",
    "slow": "In order: 1. one app using most of the processor or memory: close it (they save first). 2. A restart waiting, or a week without one: Restart, not Shut down. 3. System drive nearly full: check_pc storage. 4. Many startup apps: Settings, Apps, Startup, turn off what isn't needed daily (not the touchpad, sound, graphics or virus protection ones). 5. Power saver plan, or running on battery: plug in, Power mode Best performance. 6. An old-style hard disk, or 8 GB or less of memory that is always full: an upgrade is the honest answer. If everything is fine now, say so and ALWAYS ask WHEN it is slow and in which app, and check again while it happens. Never suggest 'PC cleaner' or 'registry cleaner' apps.",
    "memory": "Answer the question they asked first, with their own figure in it. Cache is not used up: it is copies of files that are safe on the drive, so clearing it loses nothing, and it makes the PC no faster: Windows fills it again, and until then things open slower. Never offer to clear it, nor a 'RAM cleaner' app. Not much memory left: name the app using the most and say to close it, saving first.",
    "hot": "Days since the last restart don't make heat: a restart is only something to try. Something busy: name it, say it is what makes the heat. An app they would know by its name: suggest closing it, saving first. A name they may not know (Python, Node, a server, a service): ask what they have running, never say to close it. Pyxi's own part is small and rests when it isn't asked anything. Nothing busy: air. On a table, not a bed or a lap; vents clear; dust blown out with it switched off; a laptop raised at the back. Virus scans, Windows updates and photo sorting run for a while and stop by themselves. Quieter at once: Settings, Power, Power mode, Best power efficiency. Shuts itself off, or too hot to touch: switch it off and have the fan looked at. A swollen battery: stop using it. This check can't read the processor's own temperature: never name one.",
    "frozen_app": "The whole PC freezes solid, the mouse too, and they hold the power button: the sudden power-offs on record are that button, not the cause. Most likely, in order: the graphics driver (update it), heat (vents, fans), then memory or the drive wearing out. First the driver through Windows Update; still freezing: Windows' own memory test, then a repair shop. Named as not responding: wait half a minute first if it was saving or opening something big. Then offer to close it: it loses what wasn't saved, so say that, then fix_pc end_app. Office apps often offer the lost file again when reopened (AutoRecover). Taskbar, Start or desktop gone or frozen: fix_pc restart_desktop. The whole PC frozen: Windows+Ctrl+Shift+B restarts the graphics; last of all hold the power button 10 seconds.",
    "storage": "Asked if the drive is failing or if anything is wrong with it: answer that from its health and the room left, and leave the tidying out. Asked for room: say what takes the most and what is safest to clear. Safe: temporary files, update leftovers, Windows' old copy (it means no going back to the last version) and thumbnails, all in Settings, System, Storage, Temporary files: untick Downloads there, it empties their Downloads folder. Downloads, Desktop, Documents, Pictures and Videos are THEIR files: never call one safe to clear, or give its size as room to win back; at most suggest looking through it, biggest first. Name what fills the drive that is short of room, not the other one. Then the Recycle Bin after a look inside, then big apps they don't use, then moving videos and photos to another drive or the cloud. 'Apps' own data' (AppData) is never deleted by hand. Never delete anything of theirs without them choosing it.",
    "sound": "In order: 1. muted, or volume near zero: fix_pc unmute_sound. 2. Playing through the wrong device (a monitor, a headset that is off): pick the right one in Sound settings. 3. Only one app is silent: Volume mixer, or the speaker choice inside the app itself (Teams, Zoom and Meet each have their own, and a browser tab can be muted: right-click the tab). 4. Sound service stopped or still nothing: restart the PC. 5. Then the driver: Device Manager, Sound, right-click the device, Uninstall device (not the driver box), restart. In a call, others may simply be muted: play any video to tell the PC's sound from the call's. Sound that comes late, behind the picture: Bluetooth's own delay (see there); with a cable or the PC's speakers it is gone.",
    "microphone": "In order: 1. permission off: open 'microphone privacy' and turn on both Microphone access and Let desktop apps. 2. Muted on the headset itself, on the keyboard's mic key, or in the call. 3. The call uses another microphone: choose it in the call's own audio settings. 4. Muted in Windows or level low: fix_pc unmute_microphone. 5. In a browser: the padlock or camera icon beside the address, allow the microphone, reload.",
    "camera": "Found and allowed: open nothing here; the likeliest is that the call uses another camera, or none: tell them to pick the one named above in the call's own video settings. In order: 1. a cover, a switch or the camera key on the keyboard. 2. Permission off: open 'camera privacy', turn on both switches. 3. Another app has it: close that one. 4. The call uses another camera: choose it in the call's video settings; in a browser allow it at the padlock and reload. 5. Not found at all: unplug and plug in again in another socket, restart, then Windows Update, optional updates, for its driver.",
    "network": "Where it breaks tells whose trouble it is. Router slow or losing tries: it is the Wi-Fi: move closer, use 5 GHz, or a cable. Router fine, internet not: the router or the provider: unplug the router 30 seconds, look for an outage on a phone. Connected but names not found: fix_pc flush_dns, then turn a VPN or proxy off. All good here but one site or call is bad: that service, or the VPN. A sign-in page is waiting (hotel, cafe, school): open a plain page such as neverssl.com and it shows itself; the VPN off until then. A VPN error: its code says whose it is (check_pc error); the settings on the other side are IT's. Drops again and again: forget the network and join again (they need its password), update the Wi-Fi driver, and in Device Manager, the Wi-Fi adapter, Power Management, untick letting Windows turn it off. Before a call: a cable, close other video, camera off saves the most. Last of all Network reset in Settings: it removes every saved Wi-Fi and VPN.",
    "printer": "In order: 1. none added: Printers settings, Add device; it must be on and on the same Wi-Fi (many printers only join 2.4 GHz). 2. Offline: turn it off and on, check its Wi-Fi light or cable; in its queue's Printer menu untick Use Printer Offline. 3. Documents stuck: fix_pc clear_print_queue. 4. Wrong one is the default. 5. Remove it and add it again. Something urgent: save it as PDF and print from a phone.",
    "display": "In order: 1. plugged in but unused: Windows+P, Extend (never this when the check says every screen is in use: then it is the monitor's power, its own input button, or the cable). 2. Not seen at all: the cable at both ends, the monitor's own input or source button (HDMI 1, HDMI 2, DisplayPort), then a different cable or socket; through a dock, unplug the dock 10 seconds; a USB-C socket must be one that carries video. 3. Blurry or wrong size: Display settings, Scale and Display resolution, both at (Recommended). 4. Screens in the wrong places: drag them in Display settings. 5. Flicker or a black screen: Windows+Ctrl+Shift+B, then the graphics driver.",
    "keyboard": "All capitals: Caps Lock. The cursor jumps while typing: a palm on the touchpad: touchpad settings, lower its sensitivity. Wrong letters, first: another layout is on: Windows+Space until it is the right one; to be rid of the other for good, open 'language settings', the language, its options, remove that keyboard. Quote mark and @ swapped: English (United Kingdom) against (United States). Numbers for letters: Num Lock. Sticky or Filter Keys on: open 'accessibility keyboard settings' and turn it off. All fine here: one key alone is dirt or wear (switched off, turned over, tapped; compressed air); the wrong letter in one app only is that app's own language; after a spill: off, unplugged, upside down, a day. Dead keyboard or mouse: another USB socket, its batteries, its receiver. Touchpad not working: its key (often F-something with a pad on it), then open 'touchpad settings'. They may not be able to type: say what to press, briefly.",
    "bluetooth": "Missing altogether: there is nothing to turn on or open in Settings, so don't. If the PC had it: 1. shut down fully, pull the power (a laptop: hold the power button) for 30 seconds, start again: that often brings it back. 2. The Bluetooth or wireless driver from the PC or board maker's site; in the BIOS, that it is on. 3. A small USB Bluetooth adapter. If it never had it: the adapter, or the headphones' cable. It is there: 1. turn Bluetooth off and on in its settings. 2. The thing itself: charged, near, and not joined to a phone that takes it first. 3. Remove it in Bluetooth settings, hold its own button until the light blinks, Add device. 4. A headset that sounds bad in calls: Windows switches to its call mode when its microphone is used; choose the laptop's microphone and the music sound comes back. Sound that lags behind the picture: Bluetooth's own delay, nothing is broken: a cable or the PC's speakers have none, a video player can shift the sound (VLC: J and K), and headphones with a game or low-latency mode have less. 5. Restart, then Windows Update for the driver.",
    "updates": "Asked whether it is up to date, and no updates of its own are waiting: the answer is yes. Optional driver updates don't change that, and nobody has to add them. Something is wrong with it: 1. a restart waiting: save and restart. 2. Under 20 GB free: make room first (check_pc storage). 3. Failed: try again once more after a restart; the same one failing again and again: Settings, System, Troubleshoot, Other troubleshooters, Windows Update. 4. Stuck at one percent: leave it an hour with the power in; never switch off in the middle. Not now, in a working day: Pause for 1 week, and set Active hours. An error code: check_pc error with it, never from memory.",
    "crashes": "The whole PC freezes solid, the mouse too, and they hold the power button: the sudden power-offs on record are that button, not the cause. Most likely, in order: the graphics driver (update it), heat (vents, fans), then memory or the drive wearing out. First the driver through Windows Update; still freezing: Windows' own memory test, then a repair shop. None on record though they saw one: it may have been one screen or one app going black, or another PC: ask what the screen said. An app that crashes never restarts the PC. A stop code: check_pc error with it, never from memory. In order: 1. what is new: an app, a driver, a device: take it back off. 2. Windows Update with the optional driver updates. 3. One app crashing again and again: update it, then repair it in Settings, Apps. 4. Sudden power-offs without a blue screen: heat (vents, dust), the charger or battery. 5. Often, or different codes each time: Windows Memory Diagnostic, and a copy of their files now. Never guess at hardware as certain.",
    "battery": "What uses it now, then: screen brightness, Energy saver, closing calls and many tabs. Health under 60%: the battery is worn and only a new one helps. Always plugged in: many makers' own apps have a limit at 80%, which is good for it. Swollen, or very hot: stop using it and have it seen to.",
    "startup": "Name the ones worth turning off first (chat, games, launchers, updaters, a second cloud drive) and the ones to leave (virus protection, touchpad, sound, graphics, the cloud drive they work in). They turn them off in Settings, Apps, Startup, or right here if they ask you to open it. Turning one off removes nothing: the app still opens when they want it.",
    "deleted": "In order: 1. deleted a moment ago in File Explorer: Ctrl+Z there brings it back. 2. In the Recycle Bin: open it for them (quick_action open_app 'recycle bin'): right-click the file, Restore, and it goes back to the folder it was in. 3. Not there: the bin of the cloud it was in (OneDrive, Google Drive, Dropbox keep things about 30 days, on their website), then right-click the folder it was in, Restore previous versions; then another copy (search_files, or what they mailed). 4. Deleted with Shift, from a memory stick or a shared drive, or the bin was emptied: it never was in the bin. Windows File Recovery from the Microsoft Store may get it back; use that drive as little as possible until then, and say that on a modern drive it often can't. Never empty the bin.",
    "security": "A remote control app that is running is said first of all, by name: with a scam pop-up it matters most (did somebody on the phone have you put it there?). A pop-up with a phone number, a countdown or a siren is always a scam: Microsoft never puts a number there. Don't call, don't pay, don't install anything. Close the browser with Task Manager (Ctrl+Shift+Esc, the browser, End task) and don't let it restore the tabs; it is often a site's notifications: turn those off in the browser's settings. ONLY if they called or let someone in: disconnect from the internet, remove the remote app, change passwords from another device starting with email and bank, call the bank on the number on the card. Then a full scan in Windows Security. Say what was found in the check without alarm.",
    "app": "In order: 1. running with no window: look beside the clock (the small arrow) and on the other screen; still nothing: fix_pc end_app, then open it again. 2. Crashes in somebody else's part (an add-in, a graphics or overlay file): that part first: update it, or start the app without add-ins (Office: hold Ctrl while opening it, for safe mode). 3. Update the app itself. 4. Settings, Apps, Installed apps, the app, Advanced options, Repair (Reset empties its settings: only after they know). 5. Take it off and put it in again from its maker's own page, once their files and sign-in are safe. Not found: ask what it is called on the icon.",
    "browser": "The clock wrong: Date and time settings, Set time automatically on, Sync now: nothing else about certificates until it is right, and never 'proceed anyway'. One site only: that site, or its cookies (padlock, Cookies, remove), or a private window to try without extensions. Every site: the connection or a proxy. Pop-ups in the corner: a site was allowed to send notifications, it isn't a virus and they shouldn't click or pay: browser settings, Notifications, remove what they don't know. Video buffers and the rest is fast: that site or its quality setting; try another browser. Extensions: turn them all off, then on one by one. Clearing everything signs them out everywhere: say so first.",
    "office": "Outlook 'Disconnected' or 'Working offline': Send / Receive tab, Work Offline off; then the connection; then outlook.office.com: mail there and not here means this PC's Outlook, not there either means the account or Microsoft. Outlook crashing or slow: start it with outlook /safe or Ctrl held down; fine there means an add-in: File, Manage Add-ins, off one by one. 'Unlicensed' or can't edit: File, Account: signed in with the account that has the subscription? Sign out, in again; a work account: IT gives the licence. Still odd: Settings, Apps, Microsoft 365, Modify, Quick Repair. Teams: quit it from beside the clock and open it again, or teams.microsoft.com for a meeting right now. Read only file: someone has it open, it is a copy from mail (Enable Editing), or it is marked final: Save As a copy keeps their changes now. A code: check_pc error.",
    "sync": "Say which folders are kept elsewhere and which are only here. OneDrive with a red x: its cloud beside the clock says which file and why: a full cloud, a name with characters it doesn't take, a file open somewhere, signed out. Pause and Resume syncing; quit it and open it again. Never delete the OneDrive folder or 'unlink' before they know the files are on onedrive.com. Backed up means a copy that survives this PC AND a mistake: a cloud folder, plus an external drive now and then (Windows: Settings, Accounts, Windows Backup). Never say they are backed up because one folder is.",
    "access": "This PC run by a work or school: what it blocks, only their IT can allow; no way round it, and offer an it_ticket. 'Access denied' on a shared folder: only its owner or IT gives permission; signed in with the right account, on the VPN? 'Needs an administrator': their own PC: they type that password themselves; a work PC: IT. A locked account: wait 15 minutes without trying, then IT; their own: the service's reset page. Never ask for a password, type one, guess one, or say how to get past one. Never takeown or icacls on something that isn't theirs.",
    "clock": "Wrong: Settings, Time and language, Date and time: Set time automatically and Set time zone automatically on, Sync now. Wrong again after every time it is off: the little battery on the board (a repair shop, cheap). A work PC: IT.",
    "devices": "The code in brackets says what mends it: no driver or a damaged one: Windows Update, Advanced options, Optional updates, then the PC maker's page (never a 'driver updater'). Couldn't start, or reported a fault: unplug it 30 seconds, another socket on the PC itself, a restart; then its driver taken off in Device Manager and a restart puts it back. Turned off: Device Manager, right-click, Enable. A USB drive: seen but no letter, or can't be read: as the card says. Never press Format on a drive whose files matter. Not seen in any socket nor on another PC: it is the thing itself.",
    "history": "Put what they said (since when?) beside what was put in on those days: the closest one BEFORE it began is the first suspect, not proof: say 'most likely'. Take that one back: an app in Settings, Apps; an update in Settings, Windows Update, Update history, Uninstall updates. Several troubles at once: say in one line each which belong together (little memory makes everything slow and drops calls) and start with the one that explains most.",
    "error": "Say what it means in plain words and the one first step. Marked as not known: say you don't know that code, that it may be misread, and ask for it again exactly with the app it came from: never make up a meaning.",
    "about": "Answer what they asked from these. Whether it can run something: look that thing's requirements up first.",
}

# Everything this check can see is fine: where to look next, since it isn't Windows. Live, 24
# December: "I can't see my second monitor", both in use, and the advice was still Windows+P.
_BEYOND = {
    "display": "every screen Windows knows of is in use, so Windows+P isn't it: is that monitor switched on, and on the right input (its own button: HDMI 1, HDMI 2, DisplayPort)? Then its cable",
    "camera": "the call's own video settings: pick the camera named above there",
    "microphone": "the call's own audio settings: pick the microphone named above there, and look for a mute",
    "sound": "the app itself: its own speaker choice or mute, then the volume on the speakers or headset",
    "slow": "when is it slow, and in which app? The next time it happens they can tell you right then, and you look while it lasts",
    "network": "the one site, app or call that is slow: try another one",
    "keyboard": "only one layout is set up and no helper is on, so it isn't Windows: is it one key, or every key, and in one app or everywhere? Try another keyboard, or the on-screen one (Windows+Ctrl+O), to tell the keyboard from the PC",
    "bluetooth": "the thing itself: charged, near, in pairing mode, and not joined to a phone",
    "devices": "the thing itself: another socket straight on the PC, another cable, then another PC",
    "printer": "the printer itself: switched on, paper, no light blinking, on the same Wi-Fi",
}

_POINTER = "a jumping or stubborn pointer is mostly the touchpad: a palm brushes it while typing: open 'touchpad settings' and lower its sensitivity, or have it turn off while a mouse is plugged in. With a mouse: another surface, its battery, another socket"

SPEC = ToolSpec(
    "check_pc",
    "Look at how their own Windows PC is doing, at once and without asking (it only looks, nothing "
    "changes), and put the findings on a card. In the same reply, first one short `say` (\"Let me "
    "look.\"), then this. ALWAYS the first step for anything wrong with the PC "
    "or a question about it: slow, laggy, hot or loud; an app frozen; disk full or what takes the "
    "space; no sound; the mic or camera not working in a call; Wi-Fi slow or dropping; printer; a "
    "second screen; Bluetooth; keyboard typing the wrong letters, mouse or touchpad; Windows Update; blue screens, crashes, restarting by itself; battery; "
    "what opens at startup; a virus warning or scam pop-up, is it safe; a file deleted by accident; which PC; memory (RAM), what uses it, its cache (memory); "
    "one app that crashes or won't open; Outlook, Teams or Office trouble; websites or certificate warnings; files not syncing, or are they backed up; "
    "access denied, blocked by an administrator, account locked; an error code (error); trouble 'since Tuesday' or more than one at once (history); "
    "'check my PC over'. It answers with what it found and how to fix it. Not for a phone or a Mac, one app's own "
    "feature or an error in their code.",
    {
        "type": "object",
        "properties": {
            "areas": {
                "type": "array",
                "items": {"type": "string", "enum": list(AREAS)},
                "description": "What to look at, one or two: the trouble they named. 'checkup' is a look over everything, only when they name nothing.",
            },
            "app": {"type": "string", "description": "With 'app': the app's name as they said it."},
            "code": {"type": "string", "description": "With 'error': the code exactly as they gave it (0x80070005, AADSTS50105, VPN 809, a stop code's name)."},
        },
        "required": ["areas"],
    },
)
TOOLS = {SPEC.name}


async def look(areas: list[str]) -> tuple[list[Row], int]:
    """Every probe of these areas at once: (what was found, how many couldn't be told)."""
    probes = list(dict.fromkeys(p for a in areas for p in AREAS[a][1]))

    async def one(probe: Callable[[], list[Row]]) -> list[Row] | None:
        try:
            return await asyncio.wait_for(asyncio.to_thread(probe), PROBE_S)
        except Exception as exc:  # one thing Windows won't say never costs them the rest
            log.info("check_pc: %s: %s", probe.__name__, type(exc).__name__)
            return None

    got = await asyncio.gather(*(one(p) for p in probes))
    missing = [p.__name__[2:] for p, rows in zip(probes, got, strict=True) if rows is None]
    if missing:
        log.info("check_pc: not told: %s", ", ".join(missing))
    return [r for rows in got for r in rows or []], len(missing)


_ORDER = {"bad": 0, "look": 1, "good": 2, "info": 3}


def card_of(areas: list[str], rows: list[Row], unknown: int = 0) -> dict[str, Any]:
    """The card: what is wrong first, and only then what is fine. Pure facts (what fills the
    disk) keep their own order: they are the answer there."""
    ranked = sorted(rows, key=lambda r: _ORDER.get(r.state, 3))
    worst = sum(r.state in ("bad", "look") for r in rows)
    facts = all(r.state in ("info", "good") for r in rows)
    verdict = "All good" if not worst else f"{worst} thing{'' if worst == 1 else 's'} to look at"
    room = next((r.value.split(" of ")[0] for r in rows if r.label.startswith("Drive ")), "")
    if set(areas) == {"about"}:
        verdict = ""
    elif areas[0] == "storage" and not worst and room:
        verdict = room
    elif areas[0] == "deleted" and not worst:
        verdict = f"{len(rows)} in the bin"
    elif unknown and not worst:
        verdict = "Nothing wrong found"
    title = AREAS[areas[0]][0]
    return {
        "id": "products_" + secrets.token_hex(3),
        "title": title,
        "items": [],
        "check": {"title": title, "verdict": verdict, "fine": facts, "rows": [asdict(r) for r in ranked[:SHOWN]], "more": max(0, len(ranked) - SHOWN)},
    }


def told(areas: list[str], rows: list[Row], unknown: int, said: str = "") -> str:
    """What the model gets: every finding, what couldn't be told, and that area's guide."""
    marks = {"bad": "LIKELY TROUBLE", "look": "worth a look", "good": "fine", "info": "fact"}
    lines = [f"- [{marks.get(r.state, 'fact')}] {r.label}: {r.value}" + (f". {r.note}" if r.note else "") for r in sorted(rows, key=lambda r: _ORDER.get(r.state, 3))]
    facts = "\n".join(lines) or "(nothing could be found out)"
    guide = "\n".join(f"{a}: {GUIDES[a]}" for a in areas)
    # Something to tidy is no trouble while there is room. Live, 25 December: "is my hard drive failing"
    # was answered with "most likely the Recycle Bin", over a drive that is healthy and a quarter free.
    short = any(r.label.startswith("Drive ") and r.state in ("bad", "look") for r in rows)
    worst = min((r for r in rows if r.state in ("bad", "look") and (short or r.label != "Recycle Bin" or r.value == "empty")), key=lambda r: (_ORDER[r.state], not r.label.startswith("Remote control")), default=None)
    first = f"\nYour next line has to name this one: {worst.label} ({worst.value}). Unless you said it already." if worst else ""
    if worst and worst.state == "look":
        # Live, 25 December: "the call hears a bad source and crackles", of a microphone choice that only might be why.
        first += " It is worth a look, not proven: when you name it as the cause of a trouble they told you of, say 'most likely' or 'could be'."
    pointer = areas == ["keyboard"] and re.search(r"(?i)\b(?:cursor|pointer|mouse|touch ?pad|trackpad)\b", said)
    beyond = (_POINTER if pointer else _BEYOND.get(areas[0])) if len(areas) == 1 and rows and not worst and not unknown else None
    if beyond:
        first = f"\nAll of that is right on this PC: say so in a few words, then this one next step, and no Windows setting: {beyond}."
    none = next((r for r in rows if r.label == _NONE), None)
    if none and _RESTARTED.search(said):
        since = none.note.rsplit("last started on ", 1)[-1]
        return (
            f"check_pc looked at {' and '.join(areas)} just now (nothing was changed):\n"
            + safety.fence("what Windows says about this PC", facts)
            + f"\nWindows has no blue screen and no power cut on record, and it has been running since {since}: so what they "
            "describe didn't happen to this PC since then, or it was something else that looked like it (one screen or one "
            "app going black, another PC). An app that crashes never restarts a PC, so blame none. Say exactly that in two "
            "short sentences, with the day, then ask what the screen said or showed. Name no likely cause and open nothing."
        )
    lost = f"\n{unknown} of the checks gave no answer: don't guess at those." if unknown else ""
    return (
        f"check_pc looked at {' and '.join(areas)} just now (nothing was changed):\n"
        + safety.fence("what Windows says about this PC", facts)
        + f"{lost}{first}\n{_RULES}\nGuide, in order:\n{guide}"
        + (f"\nYour reply, two short sentences: that part is fine on this PC; then: {beyond}." if beyond else
           "\nYour reply is these two, both said out loud: 1. what is wrong in one sentence; 2. the one next step, as something they can do now (or a fix_pc call). A cause without a step is half an answer.")
        + (" Every word in Bengali script, app names too." if re.search(r"[\u0980-\u09ff]", said) else "")
    )


_PAGES = {
    "camera": r"camera|webcam", "microphone": r"micro?phone", "update": r"update", "bluetooth": r"bluetooth", "sound": r"\bsound|audio",
    "security": r"security|defender|virus", "network": r"network|internet|wi-?fi", "printers": r"printer", "power": r"power|battery",
}  # fmt: skip


def ruled_out(rows: list[Row]) -> set[str]:
    """The Settings pages where all the check saw was fine."""
    return {r.page for r in rows if r.page and r.state == "good"} - {r.page for r in rows if r.page and r.state != "good"}


def looked(brain: Brain) -> bool:
    """Has the PC been looked at in this very turn?"""
    return getattr(brain, "_pc_looked", ("", 0))[0] == (getattr(brain, "_turn_id", None) or None)


def untold(brain: Brain) -> str:
    """The turn is about to end with a card and not a word about it. Tickets, 24 December: "people
    can't hear me, meeting in 5 minutes!!" got "Let me look.", a Settings page, and silence."""
    if not looked(brain) or getattr(brain, "_pc_untold", None) == brain._turn_id:  # type: ignore[attr-defined]
        return ""
    # "Got it." and "Let me look." tell them nothing. Tickets, 25 December: a turn ended on "Got it."
    if len(" ".join((getattr(brain, "_said", None) or [])[brain._pc_looked[1]:]).split()) > 3:  # type: ignore[attr-defined]
        return ""
    brain._pc_untold = brain._turn_id  # type: ignore[attr-defined]
    return "The PC was looked at and you haven't told them what it showed. Say it now: what is wrong in one sentence, then the one next step. Call no other tool."


def needless(brain: Brain, args: dict[str, Any]) -> bool:
    """Opening a Settings page the check just found right. Live, 24 December: the camera was found
    and allowed, and they were sent to the page that allows it "to be sure". Asked for by them, it opens."""
    turn, fine = getattr(brain, "_pc_fine", ("", set()))
    value = str(args.get("value") or "")
    if args.get("action") != "open_app" or not fine or turn != getattr(brain, "_turn_id", None) or not re.search(r"(?i)settings|privacy", value):
        return False
    if re.search(r"(?i)\b(?:open|show|settings|take me)\b", str(getattr(brain, "_user_text", "") or "")):
        return False
    return any(re.search(_PAGES[p], value, re.I) for p in fine if p in _PAGES)


_MEMORY = re.compile(r"(?i)\bram\b|\bmemory\b(?! (?:card|stick))")
_DRIVE = re.compile(r"(?i)\b(?:disk|drive|ssd|storage|space|[a-z]:)(?!\w)")


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    if name != SPEC.name:
        return None
    from pyxi.companion import pc_case, pc_codes, pc_fix  # they read this file's rows

    asked = args.get("areas") or args.get("area") or []
    asked = [asked] if isinstance(asked, str) else list(asked) if isinstance(asked, (list, tuple)) else []
    areas = [a for a in dict.fromkeys(str(x).strip().lower().replace(" ", "_") for x in asked) if a in AREAS][:3] or ([] if asked else ["checkup"])
    said = "" if getattr(brain, "_synthetic", False) else str(getattr(brain, "_user_text", "") or "")
    codes = pc_codes.find(" ".join(f"{c}" for c in (args.get("code") or "", said)))
    if (code := str(args.get("code") or "").strip()[:60]) and not codes:
        codes = [f"vpn {code}" if re.fullmatch(r"\d{3}", code) and re.search(r"(?i)\bvpn\b", said) else code]
    if _MEMORY.search(said) and "memory" not in areas and asked:
        # Their memory was asked about, and the card said "What's using your space".
        areas = ["memory", *(a for a in areas if a != "storage" or _DRIVE.search(said))][:3]
    if codes and "error" not in areas:
        areas.append("error")
    elif "error" in areas and not codes:
        areas.remove("error")
        if not areas:
            return "check_pc: nothing was looked at: no code was given. Ask what it says exactly, letter by letter, or to show it on the screen."
    if not areas:  # Live, 24 December: "keyboard" was asked for before there was one, and they got a check of the whole PC
        return (
            f"check_pc: nothing was looked at: it can't check {listed([str(a)[:30] for a in asked])}. Don't check anything else instead. "
            "Help from what you know: the likeliest cause in one sentence, then the one next step."
        )
    if sys.platform != "win32":
        return "check_pc: this only works on a Windows PC. Say so in one sentence."
    if (first := pc_case.look_first(said)) and first not in areas and not looked(brain):
        # Tickets, 24 December: "writes everything in big letters" had the screen looked at, and
        # Caps Lock was on. Where their own words point is always looked at too.
        areas = [first, *(a for a in areas if a != "checkup")][:3]
    t0 = time.monotonic()
    ASKED.set({"app": str(args.get("app") or "")[:60], "codes": codes})
    try:
        rows, unknown = await look(areas)
    except Exception as exc:  # live, 25 December: the look broke, and Pyxi said it had "tried to fix the sound"
        log.exception("check_pc: the look itself broke")
        return (
            f"check_pc: the look itself broke ({type(exc).__name__}): nothing was seen, nothing was tried and nothing was changed. Say you couldn't look at the PC this time "
            "(never that you tried to mend something), then give the likeliest cause as a guess and the one step they can take."
        )
    log.info("check_pc: %s in %.1f s, %d findings, %d unknown", "+".join(areas), time.monotonic() - t0, len(rows), unknown)
    brain._pc_looked = (getattr(brain, "_turn_id", None), len(getattr(brain, "_said", None) or []))  # type: ignore[attr-defined]
    pc_case.saw(brain, areas, rows, unknown)
    brain._long_form = True  # type: ignore[attr-defined]  # two sentences left no room for the step after the cause
    if rows:
        await brain.hub.emit("products", card=pc_case.dressed(brain, card_of(areas, rows, unknown)))
    brain._pc_fine = (getattr(brain, "_turn_id", None), ruled_out(rows))  # type: ignore[attr-defined]
    if areas == ["deleted"]:
        rows = deleted_told(rows, str(getattr(brain, "_user_text", "") or ""))
    return told(areas, rows, unknown, str(getattr(brain, "_user_text", "") or "")) + pc_fix.words(rows)
