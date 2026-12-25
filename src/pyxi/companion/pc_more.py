"""More of what ``check_pc`` can look at: one app, the browser, Microsoft 365, syncing, sign-in and
who runs this PC, plugged in things, the clock, what changed lately, and an error code.

The same rules as pc_check.py: every probe only looks, is written here, says nothing that tells who
they are, and leaves out what it couldn't find out. What the model may add (an app's name, a code)
is only ever compared with what was found, never put into a command."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import socket
import sys
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from pyxi.companion import pc_codes
from pyxi.companion.pc_check import ASKED, Row, _many, _powershell, _reg, _run, friendly, listed

DAYS = 14  # how far back "lately" goes


# ------------------------------------------------------------------------------ the way out
@lru_cache(maxsize=1)
def _hello(_now: int) -> tuple[int, str, float | None]:
    """The page Windows itself asks to see whether it is online: (status, its first words, how many
    seconds this PC's clock is ahead). Nothing about them goes along."""
    way = http.client.HTTPConnection("www.msftconnecttest.com", 80, timeout=5)
    try:
        asked = datetime.now(UTC)
        way.request("GET", "/connecttest.txt", headers={"User-Agent": "Microsoft NCSI"})
        got = way.getresponse()
        said, when = got.read(400).decode("latin-1"), got.getheader("Date")
        ahead = (asked - parsedate_to_datetime(when)).total_seconds() if when else None
        return got.status, said, ahead
    finally:
        way.close()


def _online() -> tuple[int, str, float | None]:
    return _hello(int(datetime.now().timestamp() // 15))


def judge_clock(ahead: float) -> Row:
    off = abs(ahead)
    if off < 120:
        return Row("Clock", "right", "good", "Compared with Microsoft's just now", "clock")
    much = f"{off / 86400:.0f} days" if off >= 2 * 86400 else f"{off / 3600:.0f} hours" if off >= 2 * 3600 else f"{off / 60:.0f} minutes"
    return Row("Clock", f"{much} {'fast' if ahead > 0 else 'behind'}", "bad" if off >= 300 else "look", "Secure sites and work sign-ins refuse a PC whose time is wrong: Date and time settings, Sync now", "clock")


def p_clock() -> list[Row]:
    status, said, ahead = _online()
    if ahead is None or status != 200 or "Microsoft Connect Test" not in said:
        return []  # a hotel's own page has a clock of its own
    return [judge_clock(ahead)]


def judge_signin(status: int, said: str) -> list[Row]:
    if status == 200 and "Microsoft Connect Test" in said:
        return []
    return [Row("Sign-in page", "waiting", "bad", "This network wants you to sign in, or agree, on its own page first. It opens by itself when you go to a plain page such as neverssl.com", "wifi")]


def p_signin() -> list[Row]:
    try:
        status, said, _ = _online()
    except OSError:
        return []  # no way out at all: the connection says so itself
    return judge_signin(status, said)


def judge_hosts(text: str) -> list[Row]:
    """Names of sites sent somewhere else by a line in Windows' own list. How many, never which."""
    sent = [x.split("#")[0].split() for x in text.splitlines()]
    names = [n for x in sent if len(x) > 1 for n in x[1:] if not re.search(r"(?i)^localhost$|^broadcasthost$|\.docker\.internal$|\.local(?:host)?$|\.test$", n)]
    return [Row("Sites sent elsewhere", str(len(names)), "look", "Windows' hosts file sends these names to another address. Blockers and developers do that; if nobody did it on purpose, have the PC scanned")] if names else []


def p_hosts() -> list[Row]:
    return judge_hosts((Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / r"System32\drivers\etc\hosts").read_text(encoding="utf-8", errors="replace")[:400_000])


# ------------------------------------------------------------------------------ browsers
_BROWSERS = {"Chrome": r"Google\Chrome\User Data", "Edge": r"Microsoft\Edge\User Data", "Brave": r"BraveSoftware\Brave-Browser\User Data"}


def may_notify(prefs: dict[str, Any]) -> int:
    """How many sites may put messages in the corner of the screen, from a browser's settings."""
    there = (((prefs.get("profile") or {}).get("content_settings") or {}).get("exceptions") or {}).get("notifications") or {}
    return sum(isinstance(v, dict) and v.get("setting") == 1 for v in there.values())


def p_browsers() -> list[Row]:
    rows, base = [], Path(os.environ.get("LOCALAPPDATA", ""))
    chosen = str(_reg("HKEY_CURRENT_USER", r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice", "ProgId") or "")
    name = next((n for k, n in (("chrome", "Chrome"), ("edge", "Edge"), ("firefox", "Firefox"), ("brave", "Brave"), ("opera", "Opera")) if k in chosen.lower()), "")
    if name:
        rows.append(Row("Opens links in", name, "info"))
    for browser, where in _BROWSERS.items():
        n = 0
        for profile in ("Default", "Profile 1", "Profile 2"):
            with contextlib.suppress(OSError, ValueError):
                n += may_notify(json.loads((base / where / profile / "Preferences").read_text(encoding="utf-8")))
        if n:
            rows.append(Row(f"Sites that may show messages from {browser}", str(n), "info", "Pop-ups in the corner about viruses or prizes come from one of these: in the browser's settings, Notifications, remove the ones they don't know"))
    return rows


# ------------------------------------------------------------------------------ one app
_WHY = {
    "0xc0000005": "it touched memory that wasn't its own", "0xc0000409": "it noticed its own memory was damaged", "0xe0434352": "an error inside a .NET app", "0xc0000374": "its memory was damaged",
    "0xc00000fd": "it went round in circles", "0xc0000006": "it couldn't read its files from the disk or network", "0x80000003": "it stopped itself", "0xe06d7363": "an error inside the app",
}  # fmt: skip


def _bare(name: str) -> str:
    return re.sub(r"[^\w]", "", re.sub(r"(?i)\.exe$|\b(?:microsoft|google|adobe|the|app)\b", "", name).casefold())


def judge_app(want: str, installed: list[tuple[str, str]], running: list[tuple[str, bool]], crashes: list[dict[str, Any]]) -> list[Row]:
    """``installed``: (name, version); ``running``: (process, has a window); ``crashes``: app, part, code."""
    key = _bare(want)
    fits = lambda n: len(key) > 1 and (key == _bare(n) or key == _bare(friendly(n)) or (len(key) > 3 and key in _bare(friendly(n))))  # noqa: E731
    mine, here = [(n, v) for n, v in installed if fits(n)], [(n, w) for n, w in running if fits(n)]
    fell = [c for c in crashes if fits(str(c.get("a") or ""))]
    named = friendly(here[0][0]) if here else mine[0][0][:40] if mine else ""
    if not named and not fell:
        return [Row("The app", "not found", "look", "Windows has no app of that name on its list, open or installed: a Store app, a web page, another name, or not on this PC")]
    rows = []
    if mine:
        rows.append(Row(mine[0][0][:40], f"version {mine[0][1]}"[:40] if mine[0][1] else "installed", "info"))
    if here:
        seen = any(w for _, w in here)
        rows.append(Row(f"{named} now", "open" if seen else "running with no window", "good" if seen else "look", "" if seen else "It may be stuck out of sight, or sit beside the clock: look there first; ending it and opening it again often brings the window back"))
    else:
        rows.append(Row(f"{named or want[:40]} now", "not running", "info"))
    if fell:
        parts = Counter(str(c.get("m") or "") for c in fell if c.get("m"))
        code = Counter(f"0x{str(c.get('c') or '').lower().removeprefix('0x').zfill(8)}" for c in fell if c.get("c")).most_common(1)
        part = parts.most_common(1)[0][0] if parts else ""
        note = ""
        if part and _bare(part) not in ("ntdlldll", "kernelbasedll", "ucrtbasedll", "unknown") and _bare(part).removesuffix("dll") not in key:
            note = f"Mostly in {part[:40]}"
        if code:
            note += (", " if note else "") + f"code {code[0][0]}" + (f": {_WHY[code[0][0]]}" if code[0][0] in _WHY else "")
        rows.append(Row("Crashes", f"{len(fell)} in a week", "bad" if len(fell) >= 3 else "look", note[:1].upper() + note[1:]))
    else:
        rows.append(Row("Crashes", "none on record in a week", "good"))
    return rows


def installed_apps() -> list[tuple[str, str, str]]:
    """(name, version, the day it was put in as YYYYMMDD) of every program on Windows' own list."""
    import winreg

    out: dict[str, tuple[str, str, str]] = {}
    base = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, base), (winreg.HKEY_LOCAL_MACHINE, base.replace("Software\\", "Software\\WOW6432Node\\")), (winreg.HKEY_CURRENT_USER, base)):
        with contextlib.suppress(OSError), winreg.OpenKey(root, path) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                with contextlib.suppress(OSError), winreg.OpenKey(key, winreg.EnumKey(key, i)) as app:
                    def of(name: str, app: Any = app) -> str:
                        with contextlib.suppress(OSError):
                            return str(winreg.QueryValueEx(app, name)[0])
                        return ""

                    if (n := of("DisplayName").strip()) and of("SystemComponent") != "1" and not of("ParentKeyName"):
                        out[n] = (n, of("DisplayVersion"), of("InstallDate"))
    return list(out.values())


def _fell() -> list[dict[str, Any]]:
    return _many(_powershell(
        "@(Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error','Application Hang';StartTime=(Get-Date).AddDays(-7)} -MaxEvents 120|"
        "%{$e=$_;$w=$e.Id -eq 1000;@{a=[string]$e.Properties[0].Value;m=$(if($w){[string]$e.Properties[3].Value});c=$(if($w){[string]$e.Properties[6].Value});d=$e.TimeCreated.ToString('yyyy-MM-dd')}})"
    ))  # fmt: skip


def p_app() -> list[Row]:
    import psutil

    want = str(ASKED.get().get("app") or "")
    if not want:
        return []
    from pyxi.companion.pc_fix import Hands

    windows = {n.lower() for n in Hands().apps()}
    running = {str(p.info["name"]) for p in psutil.process_iter(["name"]) if p.info.get("name")}
    return judge_app(want, [(n, v) for n, v, _ in installed_apps()], [(n, n.lower() in windows) for n in sorted(running)], _fell())


# ------------------------------------------------------------------------------ Microsoft 365
def _reach(host: str) -> bool:
    with contextlib.suppress(OSError), socket.create_connection((host, 443), timeout=4):
        return True
    return False


def _addins(app: str) -> list[str]:
    """Add-ins of others that open with it (LoadBehavior 3), by name."""
    import winreg

    out: set[str] = set()
    for root, path in ((winreg.HKEY_CURRENT_USER, "Software"), (winreg.HKEY_LOCAL_MACHINE, "Software"), (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node")):
        with contextlib.suppress(OSError), winreg.OpenKey(root, rf"{path}\Microsoft\Office\{app}\Addins") as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                sub = winreg.EnumKey(key, i)
                with contextlib.suppress(OSError), winreg.OpenKey(key, sub) as one:
                    if winreg.QueryValueEx(one, "LoadBehavior")[0] == 3:
                        name = sub
                        with contextlib.suppress(OSError):
                            name = str(winreg.QueryValueEx(one, "FriendlyName")[0])
                        out.add(re.sub(r"\.Connect$|\.AddIn$", "", name)[:40])
    return sorted(out)


def p_office() -> list[Row]:
    version = str(_reg("HKEY_LOCAL_MACHINE", r"SOFTWARE\Microsoft\Office\ClickToRun\Configuration", "VersionToReport") or "")
    rows = [Row("Microsoft 365 apps", f"version {version}" if version else "not on this PC", "info", "" if version else "Office in the browser or an older edition isn't on this list")]
    ok = _reach("outlook.office365.com")
    rows.append(Row("Microsoft's mail and sign-in", "reachable" if ok else "not reachable", "good" if ok else "bad", "" if ok else "This PC can't get to Microsoft 365: the connection, a VPN, or a service outage"))
    if version and (addins := _addins("Outlook")):
        rows.append(Row("Outlook add-ins", str(len(addins)), "look" if len(addins) > 5 else "info", listed(addins, 4) + ". They open with Outlook, and are the commonest reason it crashes or is slow"))
    return rows


# ------------------------------------------------------------------------------ copies of their files
def judge_sync(clouds: list[tuple[str, bool]], inside: list[str], outside: list[str]) -> list[Row]:
    """``clouds``: (name, is it running); ``inside``/``outside``: which main folders are in one."""
    rows = [Row(n, "running" if on else "not running", "good" if on else "look", "" if on else "Nothing is copied until it runs: open it from Start and see that it is signed in") for n, on in clouds]
    if inside:
        rows.append(Row("Kept in OneDrive", listed(inside), "good", "A synced folder isn't a full backup: what is deleted here goes there too, and waits in its bin on the website about 30 days"))
    if outside:
        rows.append(Row("Only on this PC", listed(outside), "look", "No cloud folder holds these. An external drive or another copy can't be seen from here"))
    return rows


def p_sync() -> list[Row]:
    import psutil

    on = {str(p.info["name"]).lower() for p in psutil.process_iter(["name"]) if p.info.get("name")}
    where = [str(_reg("HKEY_CURRENT_USER", rf"Software\Microsoft\OneDrive\Accounts\{a}", "UserFolder") or "") for a in ("Personal", "Business1", "Business2")]
    folders = [w for w in where if w]
    clouds = [("OneDrive", "onedrive.exe" in on)] if folders else []
    clouds += [(n, True) for p, n in (("googledrivefs.exe", "Google Drive"), ("dropbox.exe", "Dropbox"), ("iclouddrive.exe", "iCloud Drive"), ("box.exe", "Box")) if p in on]
    main = {n: str(_reg("HKEY_CURRENT_USER", r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", k) or "") for n, k in (("Desktop", "Desktop"), ("Documents", "Personal"), ("Pictures", "My Pictures"))}
    held = [n for n, p in main.items() if any(os.path.normcase(os.path.expandvars(p)).startswith(os.path.normcase(f)) for f in folders)]
    rows = judge_sync(clouds, held, [n for n in main if n not in held])
    return rows if clouds else [Row("OneDrive", "not set up", "look", "Not signed in on this PC, so it copies nothing"), *rows]


# ------------------------------------------------------------------------------ whose PC it is
def judge_work(joined: str, admin: bool | None) -> list[Row]:
    """``joined``: what dsregcmd says, of which only yes or no to three questions is used."""
    yes = lambda k: bool(re.search(rf"{k}\s*:\s*YES", joined))  # noqa: E731
    managed = yes("AzureAdJoined") or yes("DomainJoined") or yes("EnterpriseJoined")
    rows = [Row("This PC", "belongs to a work or school" if managed else "not run by a work or school", "info", "Its IT sets rules here: what they block, only they can allow" if managed else "")]
    if not managed and yes("WorkplaceJoined"):
        rows.append(Row("Work account", "added to this PC", "info", "Work may ask some things of it", "work"))
    if admin is not None:
        rows.append(Row("Your account", "administrator" if admin else "standard", "info", "" if admin else "Installing for everybody, and system settings, need an administrator's password"))
    return rows


def p_work() -> list[Row]:
    joined = _run(["dsregcmd", "/status"], 8)
    groups = _run(["whoami", "/groups", "/fo", "csv", "/nh"], 8)
    return judge_work(joined, "S-1-5-32-544" in groups if groups.strip() else None)


# ------------------------------------------------------------------------------ plugged in
def judge_plugged(drives: list[dict[str, Any]]) -> list[Row]:
    rows = []
    for d in drives[:3]:
        name, letters = str(d.get("n") or "USB drive")[:40], [str(x) for x in ([d["l"]] if isinstance(d.get("l"), str) else d.get("l") or []) if x]
        raw = "RAW" in [str(x).upper() for x in ([d["f"]] if isinstance(d.get("f"), str) else d.get("f") or [])]
        if raw or not int(d.get("p") or 0):
            rows.append(Row(name, "seen, but can't be read", "bad", "Windows may offer to format it: that empties it, so not if the files matter. Try another socket and another PC first"))
        elif not letters:
            rows.append(Row(name, "seen, but has no letter", "look", "That's why File Explorer doesn't show it: Disk Management, right-click it, Change Drive Letter, Add"))
        else:
            rows.append(Row(name, "there, as " + listed([x + ":" for x in letters]), "good"))
    return rows or [Row("USB drives", "none seen", "info", "Windows doesn't see one at all: another socket straight on the PC, another cable, then another PC tells whether the drive itself is dead")]


def p_plugged() -> list[Row]:
    return judge_plugged(_many(_powershell(
        "@(Get-Disk|?{[string]$_.BusType -in 'USB','SD','MMC'}|%{$p=@(Get-Partition -DiskNumber $_.Number|?{$_.Type -notin 'Reserved','System','Recovery'});"
        "@{n=[string]$_.FriendlyName;p=$p.Count;l=@($p|?{$_.DriveLetter -match '[A-Z]'}|%{[string]$_.DriveLetter});f=@($p|Get-Volume|%{[string]$_.FileSystemType})}})"
    )))  # fmt: skip


# ------------------------------------------------------------------------------ what is new
def judge_changes(updates: list[dict[str, Any]], apps: list[tuple[str, str]], crashes: list[dict[str, Any]], today: date) -> list[Row]:
    """By day, newest first: what was put in, and what fell over. Side by side is not proof."""
    days: dict[str, list[str]] = defaultdict(list)
    since = (today - timedelta(days=DAYS)).isoformat()
    rows = []
    for u in updates:
        day, title = str(u.get("d") or ""), re.sub(r"\s+", " ", str(u.get("t") or ""))
        if day < since or not title or re.search(r"(?i)defender|security intelligence|malicious software", title):
            continue
        kb = re.search(r"KB\d+", title)
        short = re.sub(r"\s*\(?KB\d+\)?.*", "", title)[:44] + (f" ({kb.group(0)})" if kb else "")
        if int(u.get("r") or 0) == 4:
            code = f"0x{int(u.get('h') or 0) & 0xFFFFFFFF:08X}"
            rows.append(Row("Update that failed", short, "look", f"Code {code}: {pc_codes.meaning(code)[0]}"[:220], "update"))
        else:
            days[day].append(short)
    for name, day in apps:
        # YYYYMMDD by the rule; some installers write their own country's order ("11522026"), which is left out.
        with contextlib.suppress(ValueError):
            if since <= (iso := datetime.strptime(day, "%Y%m%d").date().isoformat()) <= today.isoformat():
                days[iso].append(name[:40])
    fell: dict[str, Counter[str]] = defaultdict(Counter)
    for c in crashes:
        fell[str(c.get("d") or "")][friendly(str(c.get("a") or ""))] += 1
    out = []
    for day in sorted({*days, *(d for d in fell if d >= since)}, reverse=True)[:6]:
        when = datetime.strptime(day, "%Y-%m-%d")
        new, bad = list(dict.fromkeys(days.get(day, []))), fell.get(day)
        out.append(Row(f"{when:%A} {when.day} {when:%B}", ("new: " + listed(new, 3)) if new else "nothing new", "info", "Crashed: " + listed([f"{n} ({k})" if k > 1 else n for n, k in bad.most_common(3)]) if bad else ""))
    return [*rows[:2], *out] or [Row("New in two weeks", "nothing", "info", "No app or update was put in")]


def p_changes() -> list[Row]:
    updates = _many(_powershell(
        "$s=(New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher();$n=[Math]::Min(60,$s.GetTotalHistoryCount());"
        "@($s.QueryHistory(0,$n)|%{@{t=[string]$_.Title;d=$_.Date.ToString('yyyy-MM-dd');r=[int]$_.ResultCode;h=[int]$_.HResult}})"
    ))  # fmt: skip
    return judge_changes(updates, [(n, d) for n, _, d in installed_apps()], _fell(), date.today())


# ------------------------------------------------------------------------------ codes, Caps Lock
def p_code() -> list[Row]:
    rows = []
    for code in ASKED.get().get("codes") or []:
        means, mend, known = pc_codes.meaning(code)
        rows.append(Row(str(code).upper().replace("0X", "0x")[:60], means, "info" if known else "look", f"First: {mend}" if mend else ""))
    return rows


def p_caps() -> list[Row]:
    import ctypes

    if sys.platform == "win32" and ctypes.windll.user32.GetKeyState(0x14) & 1:
        return [Row("Caps Lock", "on", "look", "Everything comes out in capitals: press Caps Lock once, on the left of the keyboard")]
    return [Row("Caps Lock", "off", "good")]


