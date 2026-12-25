"""What an error code means, from a list written here and from Windows itself, never from memory.

A model asked about a code answers as surely about one that was made up. So: the common ones and
what mends them are below; a code Windows knows is read out of Windows; and for the rest it says
that it isn't known here, to be looked up word for word."""

from __future__ import annotations

import contextlib
import ctypes
import re
import sys

# code: (what it means, the first thing that mends it). In a help desk's order of how often.
KNOWN: dict[str, tuple[str, str]] = {
    # Windows Update and installing
    "0x80070005": ("Access is denied: Windows or the app wasn't allowed to change something", "restart and try again; an installer: right-click, Run as administrator (a work PC: IT does it)"),
    "0x80070643": ("An installation failed. For a Windows update it is often the .NET part, or a recovery partition that is too small for the WinRE update", "restart, try once more, then Settings, System, Troubleshoot, Other troubleshooters, Windows Update. If it is the WinRE recovery update alone, it can wait: it doesn't hold back the others"),
    "0x80070070": ("The disk is full", "make 20 GB of room on the Windows drive, then try again"),
    "0x80070002": ("A file the update needs is missing, often a half finished download", "restart, then the Windows Update troubleshooter; check the PC's date and time"),
    "0x80070003": ("A folder the update needs is missing", "restart, then the Windows Update troubleshooter"),
    "0x800f0922": ("The update couldn't finish: no room in the system partition, or it couldn't reach Microsoft through a VPN", "turn a VPN off, make room, restart, try again"),
    "0x800f081f": ("Windows couldn't find the files it needs to put a part of itself in or repair it", "Settings, System, Recovery, Fix problems using Windows Update"),
    "0x80073712": ("Files Windows needs to install updates are damaged or missing", "Settings, System, Recovery, Fix problems using Windows Update"),
    "0x80240034": ("The update didn't download", "restart, check the connection, try again"),
    "0x8024402c": ("Windows Update can't find Microsoft's servers: a proxy, a firewall or the connection", "check the connection and the proxy setting"),
    "0x8024401c": ("The update server took too long to answer. On a work PC that is the company's own server", "try later; a work PC: IT"),
    "0x80070422": ("The Windows Update service is turned off", "somebody or some tool turned it off: a work PC: IT; otherwise the Windows Update troubleshooter"),
    "0xc1900101": ("A driver stopped a big Windows upgrade", "unplug everything not needed, update the drivers, try again"),
    "0xc1900208": ("An app that doesn't get on with the new Windows is in the way", "update or remove that app, then try again"),
    "0x8007000e": ("Not enough memory for it", "close apps, restart, try again"),
    "0x80004005": ("Unspecified error: it says only that something failed", "what were they doing, in which app? The words beside the code matter more than the code"),
    "0x80070035": ("The network path wasn't found: that PC or share can't be reached", "is the other PC on, on the same network or VPN, and the name spelled right?"),
    "0x80070522": ("This account may not write there", "save it in Documents instead, or ask whoever owns the folder"),
    "0x80070570": ("A file or folder is damaged and can't be read", "copy what matters off that drive first, then have the drive checked"),
    "0x8007045d": ("The drive couldn't be read or written: a loose cable, a bad stick, or a failing disk", "copy what matters off it first, then another cable or socket"),
    # Apps
    "0xc0000005": ("Access violation: the app touched memory that wasn't its own and Windows closed it. A bug, an add-in, or something hooking into it; seldom the memory chips", "update the app, then start it without add-ins"),
    "0xc0000135": (".NET, or a file the app needs, isn't there", "install the .NET version the app's own page names"),
    "0xc0000142": ("The app couldn't start one of its parts", "restart; then repair or reinstall the app"),
    "0xc000007b": ("Mixed 32 and 64 bit parts, usually a broken Visual C++ or DirectX install", "reinstall the app; then the Visual C++ packages from Microsoft's own page"),
    "0xc0000409": ("The app noticed its own memory was damaged and stopped", "update it, then start it without add-ins"),
    "0xe0434352": ("A .NET app had an error it didn't handle", "update the app; its maker needs the details"),
    "0xc000021a": ("Windows' sign-in part stopped: often a bad update or driver", "Startup Settings, or System Restore to before it began; a work PC: IT"),
    # Printers, shares, VPN
    "0x0000011b": ("The PC and the print server disagree about security since a 2021 update", "IT updates the print server or its driver. Never the registry switch that turns that protection off"),
    "0x00000709": ("Windows couldn't set or reach that printer: often its name on the server changed", "remove it and add it again; from a work server: IT"),
    "0x00000bcb": ("The printer driver couldn't be put in", "the driver from the maker's own page; a work PC: IT"),
    "vpn 691": ("The VPN said no to the name or password", "type them again, look for a second step on the phone; then IT"),
    "vpn 789": ("The VPN's secure connection couldn't start: usually its settings or key", "IT checks the VPN profile"),
    "vpn 800": ("The VPN server can't be reached", "does the internet work without it? Then the address, then IT"),
    "vpn 809": ("Something between here and the VPN server blocks it: often the router, a firewall or a hotel network", "try a phone's hotspot: works there, it is this network; doesn't, it is for IT"),
    "vpn 868": ("The VPN server's name isn't found", "check the connection, then the server's name with IT"),
    # Signing in at work
    "aadsts50105": ("The account isn't given access to this app", "only IT can add it"), "aadsts50126": ("Wrong name or password", "type it by hand; then the reset page"),
    "aadsts50053": ("Too many wrong tries: the account is locked for now, or signing in from here is blocked", "wait 15 minutes, don't keep trying; then IT"),
    "aadsts50057": ("The account is turned off", "only IT can turn it on"), "aadsts50076": ("It wants the second step (the phone)", "finish it in the authenticator app"),
    "aadsts53003": ("A rule at work blocks this sign-in: the place, the device or the app", "IT; try from the work PC or VPN first"), "aadsts50020": ("That account doesn't belong to this organisation", "sign out everywhere, use the work account in a private window"),
    "aadsts700016": ("The app isn't set up at that organisation", "IT"), "aadsts65001": ("Nobody has agreed yet to what the app wants to see", "an administrator at work has to approve it"),
    "0x8004010f": ("Outlook can't find its data file or the mailbox", "a new Outlook profile (Control Panel, Mail); mail kept on the server comes back by itself"),
    "0x800ccc0e": ("Outlook can't reach the mail server", "check the connection and the account's server settings"),
    "0x80040610": ("Outlook couldn't finish sending or receiving", "Send/Receive again; then Work Offline off"),
    "0x8004de40": ("OneDrive can't connect", "check the connection, VPN and proxy; then sign out of OneDrive and in again"),
    "0x8004de90": ("OneDrive isn't signed in all the way", "sign out of OneDrive and in again"), "0x8007016a": ("The OneDrive file isn't on this PC and can't be fetched now", "is OneDrive running and signed in?"),
    "0x80070194": ("The cloud file no longer matches the one on the website", "look on onedrive.com; then sync again"),
    "h202": ("QuickBooks can't reach the PC that keeps the company file", "is that PC on, on the same network, and is QuickBooks' Database Server Manager running there? Then its firewall, with whoever looks after it"),
    # Blue screens
    "0x0000000a": ("IRQL_NOT_LESS_OR_EQUAL: a driver used memory it shouldn't", "what driver or device is new? Update or take it back off"),
    "0x0000001a": ("MEMORY_MANAGEMENT: something wrong with memory: a driver, or the chips", "Windows Memory Diagnostic overnight"),
    "0x0000003b": ("SYSTEM_SERVICE_EXCEPTION: a driver or Windows part failed", "Windows Update, then the graphics driver"),
    "0x00000050": ("PAGE_FAULT_IN_NONPAGED_AREA: a driver, protection software, or memory", "what is new? Then Windows Memory Diagnostic"),
    "0x0000007b": ("INACCESSIBLE_BOOT_DEVICE: Windows can't read its own drive", "undo a recent BIOS or drive change; then a repair shop. Copy files off first if it starts"),
    "0x0000007e": ("A driver failed in a way nothing caught", "the driver named on the screen, if any"),
    "0x0000009f": ("DRIVER_POWER_STATE_FAILURE: a device didn't wake or sleep properly", "update the Wi-Fi, graphics and dock drivers"),
    "0x000000d1": ("DRIVER_IRQL_NOT_LESS_OR_EQUAL: nearly always a network or other driver", "update the driver of the file named on the screen"),
    "0x000000ef": ("CRITICAL_PROCESS_DIED: a part Windows can't do without stopped", "undo what is new; then Settings, System, Recovery"),
    "0x00000116": ("VIDEO_TDR_FAILURE: the graphics card stopped answering", "the graphics driver, fresh; then heat"),
    "0x00000124": ("WHEA_UNCORRECTABLE_ERROR: the hardware itself reported a fault: heat, overclocking, power, memory or processor", "undo any overclock, check heat and dust; keeps coming: copy files off and a repair shop"),
    "0x00000133": ("DPC_WATCHDOG_VIOLATION: a driver took too long, often the drive's or a dock's", "update the drive's firmware and the chipset driver"),
    "0x00000139": ("KERNEL_SECURITY_CHECK_FAILURE: a driver or memory damaged something", "what is new? Then Windows Memory Diagnostic"),
    # Web pages
    "err_cert_date_invalid": ("The site's certificate looks out of date: the PC's clock is wrong, or the site forgot to renew it", "check the PC's date and time first. Every site: it is the clock. One site: it is theirs, don't click past it"),
    "err_cert_authority_invalid": ("Nobody trusted vouches for this site, or something sits in between (a hotel's sign-in page, work's filter, malware)", "don't type anything there; at a hotel or cafe sign in to the network first"),
    "err_proxy_connection_failed": ("Pages are sent through another computer that doesn't answer", "Proxy settings: turn it off if they didn't set it (a work PC: ask IT)"),
    "err_name_not_resolved": ("The site's name wasn't found: typed wrong, or looking up names is broken", "try another site; none work: it is the name lookup"),
    "dns_probe_finished_nxdomain": ("That name doesn't exist, or looking up names is broken", "check the spelling, then another site"),
    "dns_probe_finished_no_internet": ("There is no internet, so no name can be looked up", "the connection first"),
    "err_connection_refused": ("The site's own computer turned the connection down", "that site is down or blocks them: try later"),
    "err_connection_timed_out": ("The site never answered", "another site works? Then it is that site, or a firewall"),
    "err_too_many_redirects": ("The site sends the browser round in circles", "clear that site's cookies"),
}  # fmt: skip
STOPS = {v[0].split(":")[0].lower(): k for k, v in KNOWN.items() if re.match(r"[A-Z_]{8,}:", v[0])}
_HEX = re.compile(r"(?i)\b0x([0-9a-f]+)\b")


def find(text: str) -> list[str]:
    """The codes in these words, as they are written on a screen."""
    out = [m.group(0) for m in re.finditer(r"(?i)\b0x[0-9a-f]{2,16}\b|\baadsts\d{5,7}\b|\b(?:net::)?(?:err|dns_probe)_[a-z_]{5,60}\b|\b[A-Z]+(?:_[A-Z]+){2,}\b|\bh20[1-5]\b", text or "")]
    out += [f"vpn {m.group(1)}" for m in re.finditer(r"(?i)\bvpn\b.{0,20}\b(\d{3})\b", text or "")]
    return list(dict.fromkeys(out))[:3]


def _windows(n: int) -> str:
    """Windows' own words for it, "" when it has none."""
    if sys.platform != "win32":
        return ""
    with contextlib.suppress(Exception):
        said = str(ctypes.FormatError(ctypes.c_long(n).value)).strip()
        return "" if "<no description>" in said else said
    return ""


def meaning(code: str) -> tuple[str, str, bool]:
    """(what it means, what mends it, is it known here at all)."""
    key = re.sub(r"(?i)^net::", "", str(code or "").strip()).lower()
    key = STOPS.get(key, key)
    if m := _HEX.fullmatch(key):
        digits = m.group(1).lstrip("0") or "0"
        if len(digits) > 8:
            return "Not a Windows code: those have at most eight figures after 0x. It may be misread, or made up", "have them read it out again, or send a picture of it", False
        key = "0x" + digits.zfill(8)
    if key in KNOWN:
        return (*KNOWN[key], True)
    if _HEX.fullmatch(key):
        n = int(key, 16)
        # 0x8007nnnn carries one of Windows' own numbers.
        if said := _windows(n) or (_windows(n & 0xFFFF) if n >> 16 == 0x8007 else ""):
            return f"Windows says: {said}", "", True
    return "Not on the list here, and Windows has no words for it", "look the exact code up (web_search) with the app's name before saying what it means", False
