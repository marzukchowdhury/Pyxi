"""scripts/release.py --preview: an early build goes out as a GitHub pre-release that only apps
with "Get early builds" on will take. Nothing is built or published here: the script's steps are
called one by one, and whole runs are made with the build, GitHub and Git replaced."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release  # noqa: E402

PYPROJECT = b'[project]\r\nname = "pyxi-buddy"\r\nversion = "0.1.24"\r\nrequires-python = ">=3.11"\r\n'
INIT = b'import os as _os\n\n__version__ = "0.1.24"\n'


# ------------------------------------------------------------------------------ the arguments
def test_a_public_version_and_an_early_build_are_told_apart():
    assert release.check_args(["0.1.25", "notes"]) == ("0.1.25", False)
    assert release.check_args(["0.1.25-beta.1", "notes", "--preview"]) == ("0.1.25-beta.1", True)
    assert release.check_args(["0.1.25-beta.12", "--preview", "--build-only"]) == ("0.1.25-beta.12", True)


def test_an_early_build_is_never_published_as_a_normal_release_by_accident():
    with pytest.raises(SystemExit) as stop:
        release.check_args(["0.1.25-beta.1", "notes"])
    assert "--preview" in str(stop.value) and "0.1.25-beta.1" in str(stop.value)
    with pytest.raises(SystemExit):
        release.check_args(["0.1.25-beta.1", "notes", "--publish-built"])


def test_a_public_version_is_never_published_as_an_early_build_by_accident():
    with pytest.raises(SystemExit) as stop:
        release.check_args(["0.1.25", "notes", "--preview"])
    assert "0.1.25-beta.1" in str(stop.value)


@pytest.mark.parametrize(
    "odd",
    ["", "0.1", "v0.1.25", "0.1.25-beta", "0.1.25-beta.0", "0.1.25-beta.01", "0.1.25-alpha.1", "0.1.25-rc.1", "0.1.25b1", "0.1.25-beta.1.2", "0.1.25-preview.1"],
)
def test_any_other_version_is_refused_with_the_help(odd):
    for flags in ([], ["--preview"]):
        with pytest.raises(SystemExit) as stop:
            release.check_args([odd, "notes", *flags] if odd else ["notes"][:0] + flags)
        assert "release.py" in str(stop.value)  # the usage text


# -------------------------------------------------------------------------------- the versions
def test_versions_sort_the_way_the_apps_updater_sorts_them():
    in_order = ["0.1.24", "0.1.25-beta.1", "0.1.25-beta.2", "0.1.25-beta.10", "0.1.25", "0.1.26-beta.1", "0.1.26", "0.2.0", "1.0.0"]
    assert sorted(reversed(in_order), key=release.version_key) == in_order
    with pytest.raises(ValueError):
        release.version_key("0.1.25-rc.1")


def test_python_gets_the_same_version_spelled_its_way():
    assert release.python_version("0.1.25") == "0.1.25"
    assert release.python_version("0.1.25-beta.1") == "0.1.25b1"
    assert release.python_version("0.1.25-beta.12") == "0.1.25b12"
    version = pytest.importorskip("packaging.version")
    spelled = version.Version(release.python_version("0.1.25-beta.2"))
    assert str(spelled) == "0.1.25b2"  # already the canonical spelling: nothing to normalise
    assert spelled == version.Version("0.1.25-beta.2")  # and the same version as the app's
    assert version.Version("0.1.24") < spelled < version.Version("0.1.25")


def _checkout(tmp_path: Path, monkeypatch) -> Path:
    (tmp_path / "src/pyxi").mkdir(parents=True)
    (tmp_path / "desktop/dist").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_bytes(PYPROJECT)
    (tmp_path / "src/pyxi/__init__.py").write_bytes(INIT)
    (tmp_path / "desktop/package.json").write_bytes(b'{\n  "name": "pyxi-desktop",\n  "version": "0.1.24"\n}\n')
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "DIST", tmp_path / "desktop/dist")
    return tmp_path


def test_the_version_is_written_everywhere_and_line_endings_are_kept(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    release.set_version("0.1.25-beta.1")
    assert (root / "pyproject.toml").read_bytes() == PYPROJECT.replace(b"0.1.24", b"0.1.25b1")
    assert (root / "src/pyxi/__init__.py").read_bytes() == INIT.replace(b"0.1.24", b"0.1.25-beta.1")
    assert json.loads((root / "desktop/package.json").read_bytes()) == {"name": "pyxi-desktop", "version": "0.1.25-beta.1"}
    assert b"\r" not in (root / "desktop/package.json").read_bytes()
    release.set_version("0.1.25")  # the public release that follows
    assert b'version = "0.1.25"\r\n' in (root / "pyproject.toml").read_bytes()
    assert b'__version__ = "0.1.25"\n' in (root / "src/pyxi/__init__.py").read_bytes()
    assert b"requires-python" in (root / "pyproject.toml").read_bytes()  # only the version line changed


def test_the_version_files_can_be_put_back_exactly(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    before = release.read_versions()
    release.set_version("0.1.25-beta.1")
    release.restore_versions(before)
    assert (root / "pyproject.toml").read_bytes() == PYPROJECT
    assert (root / "src/pyxi/__init__.py").read_bytes() == INIT
    assert json.loads((root / "desktop/package.json").read_bytes())["version"] == "0.1.24"


# ------------------------------------------------------------------------- the build in dist
def _yml(version: str) -> str:
    return f"version: {version}\nfiles:\n  - url: Pyxi-Setup.exe\n    sha512: abc\n    size: 1\npath: Pyxi-Setup.exe\n"


def test_an_update_file_names_one_version_exactly():
    assert release.built_version(_yml("0.1.25")) == "0.1.25"
    assert release.built_version(_yml("0.1.25-beta.1")) == "0.1.25-beta.1"
    assert release.built_version("version: '0.1.25'\r\npath: x\r\n") == "0.1.25"
    assert release.built_version("path: x\n") is None


def test_a_built_early_build_is_not_published_as_the_public_release(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    (root / "desktop/dist/latest.yml").write_bytes(_yml("0.1.25-beta.1").encode())
    with pytest.raises(SystemExit) as stop:  # "version: 0.1.25" is in that file, and is not its version
        release.update_file("0.1.25")
    assert "isn't 0.1.25" in str(stop.value)
    assert release.update_file("0.1.25-beta.1").name == "latest.yml"
    with pytest.raises(SystemExit):
        release.update_file("0.1.25-beta.2")


def test_a_built_public_release_is_not_published_as_an_early_build(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    (root / "desktop/dist/latest.yml").write_bytes(_yml("0.1.25").encode())
    with pytest.raises(SystemExit):
        release.update_file("0.1.25-beta.1")
    assert release.update_file("0.1.25").name == "latest.yml"


def test_an_early_builds_update_file_may_be_named_beta_yml(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as stop:
        release.update_file("0.1.25-beta.1")
    assert "didn't produce" in str(stop.value)
    (root / "desktop/dist/beta.yml").write_bytes(_yml("0.1.25-beta.1").encode())
    assert release.update_file("0.1.25-beta.1").name == "beta.yml"
    with pytest.raises(SystemExit):  # a public release never reads beta.yml
        release.update_file("0.1.25")


# ------------------------------------------------------------------------ what GitHub is asked
def test_an_early_build_is_a_pre_release_that_is_never_latest():
    asked = release.release_request("0.1.25-beta.1", "notes", preview=True)
    assert asked["prerelease"] is True and asked["make_latest"] == "false"
    assert asked["tag_name"] == "v0.1.25-beta.1" and asked["name"] == "Pyxi 0.1.25-beta.1 early build"


def test_a_public_release_is_asked_for_as_before():
    assert release.release_request("0.1.25", "notes", preview=False) == {
        "tag_name": "v0.1.25",
        "target_commitish": "main",
        "name": "Pyxi 0.1.25 beta",
        "body": "notes",
        "prerelease": False,
        "make_latest": "true",
    }


@pytest.mark.parametrize(("v", "preview"), [("0.1.25-beta.1", False), ("0.1.25", True), ("0.1.25-rc.1", True), ("0.1.25-rc.1", False)])
def test_the_request_itself_refuses_a_version_of_the_other_kind(v, preview):
    with pytest.raises(SystemExit):
        release.release_request(v, "notes", preview=preview)


def test_publishing_stops_before_github_when_version_and_kind_disagree(monkeypatch):
    monkeypatch.setattr(release, "github", lambda: (_ for _ in ()).throw(AssertionError("GitHub was reached")))
    with pytest.raises(SystemExit):
        release.publish("0.1.25-beta.1", "notes")
    with pytest.raises(SystemExit):
        release.publish("0.1.25", "notes", preview=True)


def _built(root: Path, version: str) -> None:
    dist = root / "desktop/dist"
    (dist / "latest.yml").write_bytes(_yml(version).encode())
    for name in ("Pyxi-Setup.exe", "Pyxi-Setup.exe.blockmap", "pyxi-voice-pack-abc123.zip"):
        (dist / name).write_bytes(b"x")


def test_an_early_build_goes_up_with_both_update_files_and_no_firefox_add_on(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    _built(root, "0.1.25-beta.1")
    xpi = [(root / "pyxi-firefox.xpi", "application/x-xpinstall"), (root / "pyxi-firefox-updates.json", "application/json")]
    files = release.release_files("0.1.25-beta.1", True, xpi)
    assert [name for _, name, _ in files] == ["Pyxi-Setup.exe", "Pyxi-Setup.exe.blockmap", "pyxi-voice-pack-abc123.zip", "beta.yml", "latest.yml"]
    assert {f.name for f, name, _ in files if name.endswith(".yml")} == {"latest.yml"}  # one file, two names


def test_a_public_release_goes_up_as_before(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    _built(root, "0.1.25")
    xpi = [(root / "pyxi-firefox.xpi", "application/x-xpinstall"), (root / "pyxi-firefox-updates.json", "application/json")]
    files = release.release_files("0.1.25", False, xpi)
    assert [name for _, name, _ in files] == [
        "Pyxi-Setup.exe", "Pyxi-Setup.exe.blockmap", "latest.yml", "pyxi-voice-pack-abc123.zip", "pyxi-firefox.xpi", "pyxi-firefox-updates.json",
    ]
    assert files[-2][2] == "application/x-xpinstall"


# ------------------------------------------------------------------- newer than what is public
def test_an_early_build_must_be_newer_than_the_public_release(capsys):
    release.check_preview_order("0.1.25-beta.1", "0.1.24")
    release.check_preview_order("0.2.0-beta.3", "0.1.24")
    for v in ("0.1.24-beta.1", "0.1.23-beta.4"):
        with pytest.raises(SystemExit) as stop:
            release.check_preview_order(v, "0.1.24")
        assert "0.1.25-beta.1" in str(stop.value)  # what to call it instead
    with pytest.raises(SystemExit):  # the public release can't be found out: nothing goes out
        release.check_preview_order("0.1.25-beta.1", None)
    release.check_preview_order("0.1.25-beta.1", None, build_only=True)  # a build alone is told
    assert "couldn't find out" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        release.check_preview_order("0.1.25-beta.1", "something else")


# ------------------------------------------------------------------------------- whole runs
class _Run:
    """A release run with the build, GitHub and Git replaced. `did` is what it went through."""

    def __init__(self, tmp_path: Path, monkeypatch, argv: list[str], tests_pass: bool = True):
        self.root = _checkout(tmp_path, monkeypatch)
        self.did: list[str] = []
        self.versions_at_build: dict[str, str] = {}
        monkeypatch.setattr(sys, "argv", ["release.py", *argv])
        monkeypatch.setattr(release, "sh", self._sh)
        monkeypatch.setattr(release, "automated_checks", lambda: self._tests(tests_pass))
        monkeypatch.setattr(release, "public_version", lambda: "0.1.24")
        monkeypatch.setattr(release, "latest_has_firefox", lambda: True)
        monkeypatch.setattr(release, "firefox_assets", lambda build_only=False: self.did.append("firefox") or [])
        monkeypatch.setattr(release, "check_app_packages", lambda: None)
        monkeypatch.setattr(release, "check_clean_build", lambda: None)
        monkeypatch.setattr(release, "manual_checklist", lambda: "")
        monkeypatch.setattr(release, "publish", lambda v, notes, extra=None, preview=False: self.did.append(f"publish {v} preview={preview}"))
        monkeypatch.setattr(release, "verify", lambda v: self.did.append(f"verify {v}"))
        monkeypatch.setattr(release.whats_new, "check", lambda v, build_only=False: None)
        monkeypatch.setattr(release.whats_new, "follow", lambda v: self.did.append(f"website {v}"))
        monkeypatch.setattr(release, "verify_preview", lambda v, public, had: self.did.append(f"verify_preview {v} public={public} firefox={had}"))
        monkeypatch.setattr(release, "finish", lambda v, message, firefox: self.did.append(f"commit {v}"))

    def _tests(self, ok: bool) -> None:
        self.did.append("tests")
        if not ok:
            raise SystemExit("a test failed")

    def _sh(self, *cmd: str, **kw) -> None:
        if "scripts/build_installer.py" in cmd:
            version = json.loads((self.root / "desktop/package.json").read_bytes())["version"]
            self.versions_at_build = {
                "package.json": version,
                "pyproject.toml": (self.root / "pyproject.toml").read_bytes().decode(),
                "__init__.py": (self.root / "src/pyxi/__init__.py").read_bytes().decode(),
            }
            _built(self.root, version)
            self.did.append(f"build {version}")
        elif "git" in cmd:
            self.did.append("git")

    def versions(self) -> tuple[bytes, bytes, str]:
        return (
            (self.root / "pyproject.toml").read_bytes(),
            (self.root / "src/pyxi/__init__.py").read_bytes(),
            json.loads((self.root / "desktop/package.json").read_bytes())["version"],
        )


def test_a_preview_run_publishes_a_pre_release_and_leaves_the_checkout_as_it_was(tmp_path, monkeypatch):
    run = _Run(tmp_path, monkeypatch, ["0.1.25-beta.1", "What to try.", "--preview"])
    release.main()
    assert run.did == [
        "tests",
        "build 0.1.25-beta.1",
        "publish 0.1.25-beta.1 preview=True",
        "verify_preview 0.1.25-beta.1 public=0.1.24 firefox=True",
    ]  # no Firefox add-on, no "latest" check of its own version, no commit
    assert run.versions_at_build["package.json"] == "0.1.25-beta.1"
    assert 'version = "0.1.25b1"' in run.versions_at_build["pyproject.toml"]
    assert '__version__ = "0.1.25-beta.1"' in run.versions_at_build["__init__.py"]
    assert run.versions() == (PYPROJECT, INIT, "0.1.24")


def test_a_preview_can_be_built_first_and_published_later(tmp_path, monkeypatch):
    run = _Run(tmp_path, monkeypatch, ["0.1.25-beta.1", "What to try.", "--preview", "--build-only"])
    release.main()
    assert run.did == ["tests", "build 0.1.25-beta.1"]
    assert run.versions() == (PYPROJECT, INIT, "0.1.24")
    run.did.clear()
    monkeypatch.setattr(sys, "argv", ["release.py", "0.1.25-beta.1", "What to try.", "--preview", "--publish-built"])
    release.main()
    assert run.did == ["publish 0.1.25-beta.1 preview=True", "verify_preview 0.1.25-beta.1 public=0.1.24 firefox=True"]
    assert run.versions() == (PYPROJECT, INIT, "0.1.24")


def test_a_built_preview_is_refused_as_the_public_release_and_the_reverse(tmp_path, monkeypatch):
    run = _Run(tmp_path, monkeypatch, ["0.1.25-beta.1", "What to try.", "--preview", "--build-only"])
    release.main()
    run.did.clear()
    monkeypatch.setattr(sys, "argv", ["release.py", "0.1.25", "notes", "--publish-built"])
    with pytest.raises(SystemExit) as stop:
        release.main()
    assert "isn't 0.1.25" in str(stop.value)
    monkeypatch.setattr(sys, "argv", ["release.py", "0.1.25-beta.2", "notes", "--preview", "--publish-built"])
    with pytest.raises(SystemExit):
        release.main()
    assert not [d for d in run.did if d.startswith(("publish", "commit"))]


def test_a_preview_whose_tests_fail_builds_nothing_and_puts_the_versions_back(tmp_path, monkeypatch):
    run = _Run(tmp_path, monkeypatch, ["0.1.25-beta.1", "What to try.", "--preview"], tests_pass=False)
    with pytest.raises(SystemExit):
        release.main()
    assert run.did == ["tests"]
    assert run.versions() == (PYPROJECT, INIT, "0.1.24")


def test_a_preview_that_is_not_newer_than_the_public_release_stops_at_the_start(tmp_path, monkeypatch):
    run = _Run(tmp_path, monkeypatch, ["0.1.24-beta.1", "What to try.", "--preview"])
    with pytest.raises(SystemExit):
        release.main()
    assert run.did == []
    assert run.versions() == (PYPROJECT, INIT, "0.1.24")


def test_the_wrong_flag_stops_before_anything_is_touched(tmp_path, monkeypatch):
    for argv in (["0.1.25-beta.1", "notes"], ["0.1.25", "notes", "--preview"]):
        run = _Run(tmp_path / argv[0], monkeypatch, argv)
        with pytest.raises(SystemExit):
            release.main()
        assert run.did == []
        assert run.versions() == (PYPROJECT, INIT, "0.1.24")


def test_a_public_release_after_a_preview_runs_as_it_always_did(tmp_path, monkeypatch):
    run = _Run(tmp_path, monkeypatch, ["0.1.25", "What's new."])
    release.main()
    assert run.did == ["firefox", "tests", "build 0.1.25", "publish 0.1.25 preview=False", "verify 0.1.25", "website 0.1.25", "commit 0.1.25"]
    assert run.versions()[2] == "0.1.25" and b'version = "0.1.25"' in run.versions()[0]  # left for the commit


# ------------------------------------------------------------------- checking it afterwards
def _answers(monkeypatch, files: dict[str, tuple[int, str]], size: int) -> None:
    class Answer:
        def __init__(self, status: int, text: str, headers: dict | None = None):
            self.status_code, self.text, self.headers = status, text, headers or {}

    def get(url: str, **kw):
        for name, (status, text) in files.items():
            if url.endswith(name):
                return Answer(status, text)
        if url.endswith("Pyxi-Setup.exe"):
            return Answer(206, "", {"content-range": f"bytes 0-0/{size}"})
        return Answer(404, "")

    monkeypatch.setattr(release.httpx, "get", get)


def test_afterwards_the_latest_link_must_still_give_the_public_version(tmp_path, monkeypatch, capsys):
    root = _checkout(tmp_path, monkeypatch)
    _built(root, "0.1.25-beta.1")
    monkeypatch.setattr(release, "latest_has_firefox", lambda: True)
    own = "releases/download/v0.1.25-beta.1"
    good = {f"{own}/beta.yml": (200, _yml("0.1.25-beta.1")), f"{own}/latest.yml": (200, _yml("0.1.25-beta.1"))}
    _answers(monkeypatch, good, size=1)
    monkeypatch.setattr(release, "public_version", lambda: "0.1.24")
    release.verify_preview("0.1.25-beta.1", "0.1.24", True)
    assert "still get 0.1.24" in capsys.readouterr().out

    monkeypatch.setattr(release, "public_version", lambda: "0.1.25-beta.1")  # the latest link moved
    with pytest.raises(SystemExit) as stop:
        release.verify_preview("0.1.25-beta.1", "0.1.24", True)
    assert "delete the release v0.1.25-beta.1" in str(stop.value)

    monkeypatch.setattr(release, "public_version", lambda: "0.1.24")
    monkeypatch.setattr(release, "latest_has_firefox", lambda: False)  # the add-on went missing
    with pytest.raises(SystemExit) as stop:
        release.verify_preview("0.1.25-beta.1", "0.1.24", True)
    assert "Firefox" in str(stop.value)

    monkeypatch.setattr(release, "latest_has_firefox", lambda: True)
    _answers(monkeypatch, {f"{own}/latest.yml": (200, _yml("0.1.25-beta.1"))}, size=1)  # no beta.yml
    with pytest.raises(SystemExit) as stop:
        release.verify_preview("0.1.25-beta.1", "0.1.24", True)
    assert "beta.yml" in str(stop.value)


def test_the_checks_still_come_before_an_early_build_is_published():
    src = (ROOT / "scripts" / "release.py").read_text(encoding="utf-8")
    body = src[src.index("def main()") :]
    steps = ("check_args(sys.argv[1:])", "automated_checks()", "check_clean_build()", "security_check.py", "manual_checklist()", "publish(v, notes, firefox, preview=True)")
    order = [body.rindex(s) for s in steps]  # the last mention: the release run itself
    assert order == sorted(order)
