"""The installer's Python is built from a hash-pinned lock (requirements/installer.txt)."""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "requirements" / "installer.txt"
sys.path.insert(0, str(ROOT / "scripts"))


def test_every_locked_package_has_an_exact_version_and_hashes():
    text = LOCK.read_text(encoding="utf-8")
    blocks = re.split(r"\n(?=[A-Za-z0-9])", text.strip())
    assert len(blocks) > 100
    for block in blocks:
        head = block.splitlines()[0]
        assert re.match(r"^[A-Za-z0-9_.-]+==\S+( ; [^\\]+)? \\$", head), head  # markers allowed
        assert "--hash=sha256:" in block, head
    assert re.search(r"^pip==(\d+)", text, re.M) and int(re.search(r"^pip==(\d+)", text, re.M).group(1)) >= 26
    assert "Users/" not in text and "Users\\" not in text  # no one's home folder in the repo


def test_the_lock_covers_what_pyxi_and_otto_ask_for():
    import build_installer

    if not (build_installer.OTTO / "pyproject.toml").exists():
        pytest.skip("Otto's checkout isn't beside this one")
    build_installer.check_lock()  # raises SystemExit if a dependency isn't locked
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    locked_in = (LOCK.with_suffix(".wanted")).read_text(encoding="utf-8").splitlines()
    assert all(d in locked_in for d in deps if not d.startswith("otto-browser-buddy"))


def test_the_build_installs_with_require_hashes(monkeypatch):
    import build_installer

    calls: list[list[str]] = []
    monkeypatch.setattr(build_installer, "check_lock", lambda: None)
    monkeypatch.setattr(build_installer, "run", lambda cmd, check=True: calls.append(cmd))
    build_installer.install_packages()
    installs = [c[c.index("install") + 1 :] for c in calls if "install" in c]
    assert installs[0][-3:] == ["--require-hashes", "-r", str(build_installer.LOCK)]
    assert all("--no-deps" in c for c in installs[1:])  # only the local checkouts, nothing unpinned


def test_a_dependency_added_without_relocking_stops_the_build(monkeypatch):
    import build_installer

    if not (build_installer.OTTO / "pyproject.toml").exists():
        pytest.skip("Otto's checkout isn't beside this one")
    monkeypatch.setattr(build_installer, "requirements", lambda: ["left-pad>=1.0"])
    with pytest.raises(SystemExit, match="aren't in the lock"):
        build_installer.check_lock()


def test_dependabot_bumps_pins_and_never_re_resolves_the_lock_off_windows():
    # A .in beside the lock, or pip-compile's header in it, makes Dependabot recompile the whole
    # lock on Linux: Windows-only packages drop out and other platforms' ones come in.
    folder = LOCK.parent
    assert not list(folder.glob("*.in")), "name the wanted list anything but .in"
    assert "pip-compile" not in LOCK.read_text(encoding="utf-8").split("\n", 1)[0]
    assert (folder / "installer.wanted").exists()


def test_dependabot_is_told_the_installers_python():
    import lock_installer_deps

    said = (LOCK.parent / ".python-version").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"3\.\d+", said), said
    if lock_installer_deps.FULL.exists():
        import subprocess

        real = subprocess.run(
            [str(lock_installer_deps.FULL), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()  # fmt: skip
        assert said == real
