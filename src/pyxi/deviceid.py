"""Which computer this is, for one purpose: so the free trial is free once.

Pyxi's server gives each new account a 7-day trial. A new Google address is not a new person,
so the server counts how many accounts started a trial from one computer and stops after a few
(cloud/lib/accounts.ts). To do that the app sends a value that is the same every time on this
computer and tells the server nothing else: the SHA-256 of the machine's own id, salted with a
fixed word so the value is of no use to anything but Pyxi.

The machine id itself never leaves the PC, is never logged and is never written to a file.
A computer with no readable id sends nothing, and signs in exactly as before.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

_SALT = "pyxi-trial:"


def _machine_id() -> str:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
                0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            ) as key:
                return str(winreg.QueryValueEx(key, "MachineGuid")[0])
        if sys.platform == "darwin":
            out = subprocess.run(
                ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            ).stdout
            found = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
            return found.group(1) if found else ""
        for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            p = Path(path)
            if p.is_file():
                return p.read_text(encoding="utf-8", errors="replace")
    except Exception:  # no id is not an error: the sign-in goes ahead without one
        return ""
    return ""


def trial_id() -> str:
    """64 hex characters that are the same every time on this computer, or "" when the
    computer has no id that can be read."""
    raw = _machine_id().strip().lower()
    if len(raw) < 8:
        return ""
    return hashlib.sha256((_SALT + raw).encode("utf-8")).hexdigest()
