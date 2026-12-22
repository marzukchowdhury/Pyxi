"""Ship a new Pyxi version with one command.

    python scripts/release.py 0.1.5 "What's new, in a sentence or two."  [--full] [--skip-tests]
        [--build-only]       build and check everything, publish nothing (then install and try it)
        [--publish-built]    publish what --build-only built, without rebuilding
        [--without-firefox]  publish with no Firefox add-on though the last release had one
    python scripts/release.py 0.1.5-beta.1 "What to try." --preview  [--build-only | --publish-built]
                             an early build, only for people with "Get early builds" on (see below)
    python scripts/release.py --checklist      (the pre-release security checklist, nothing else)

1. Sets the version everywhere (pyproject.toml, src/pyxi/__init__.py, desktop/package.json).
2. Runs the tests: Python, the desktop app's typecheck and unit tests, and the beta server's
   (unless --skip-tests). See docs/RELEASE_CHECKLIST.md.
3. Builds the installer (only Pyxi's own code is refreshed in the bundled Python; --full rebuilds
   that Python too, for new dependencies).
4. Checks the build holds no keys, tokens, invite codes or personal data, and that nothing it
   ships has a known high or critical vulnerability (scripts/security_check.py).
5. Publishes GitHub release v<version> with Pyxi-Setup.exe, its blockmap, latest.yml and the
   voice pack (pyxi-voice-pack-<hash>.zip: the speech libraries, which installed copies download
   from this release on first use).
   The website's download button points at GitHub's "latest release" link, so it serves the new
   version straight away, and installed copies of Pyxi find it, download it in the background
   and offer "Restart to update".
   If extension/sign_firefox.py has left a signed Firefox add-on in extension/signed/, it goes
   up too, with its update file: pyxi-firefox.xpi and pyxi-firefox-updates.json. The add-on's
   manifest points at .../releases/latest/download/pyxi-firefox-updates.json, so publishing
   the release is what puts the update file at its address; "Add to Firefox" in the app opens
   .../releases/latest/download/pyxi-firefox.xpi. They go up with every release, new or not,
   so that the latest link always has them. extension/signed/ belongs to one checkout, so a
   release run from a checkout without it would take the add-on off the latest link: when the
   release that is out now carries the add-on and this one would not, it stops at the very
   start, before the version is set or anything is built (copy extension/signed/ over, or
   pass --without-firefox). A --build-only run publishes nothing, so it is told, not stopped.
6. Checks the latest link really gives the new version, puts the release on the website's What's
   new page (its words are written beforehand, in NEXT in website/site/more.py: without them a
   public release stops at the start; see whats_new.py), then commits the version bump. The
   Firefox add-on at the latest link is checked after that commit: the release is public by
   then, so a fault there is reported loudly and nothing is left half done.

An early build (--preview) is a fix to try before everyone gets it. Its version is the next
public version with -beta.N after it: 0.1.25-beta.1, then 0.1.25-beta.2, then the public
0.1.25. That order matters: an app only ever takes a newer version, and 0.1.24 is older than
0.1.25-beta.1, which is older than 0.1.25, so the public release reaches the people on the
early build too. The word is always "beta": the app's updater treats any other word as a
separate line of releases and would never bring those people back to a public release.
It goes out as a GitHub pre-release v0.1.25-beta.1, with the installer, its blockmap, the voice
pack and the update file twice (beta.yml, which the app asks for first, and latest.yml).
GitHub's "latest release" link never points at a pre-release, so the website's download
button, the apps without the switch and the Firefox add-on files all stay where they were:
the script checks that afterwards. An early build carries no Firefox add-on (the add-on lives
at the latest link) and nothing is committed: the version files are set for the build and put
back as they were, so the checkout never says a -beta version. pyproject.toml gets the same
version the way Python spells it (0.1.25b1).
A -beta version without --preview, or --preview with a public version, stops at once; so does
publishing a build whose update file names another version.

GitHub access uses the sign-in Git already has on this PC; the token is never printed.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import whats_new

ROOT = Path(__file__).resolve().parents[1]
REPO = "marzukchowdhury/Pyxi"
DIST = ROOT / "desktop" / "dist"
ASSETS = ["Pyxi-Setup.exe", "Pyxi-Setup.exe.blockmap", "latest.yml"]
PACKS = "pyxi-*-pack-*.zip"  # first-use downloads the installer points at (build_installer.py)
# The signed Firefox add-on and its update file (extension/sign_firefox.py), with the content
# types they must be served with: Firefox only offers to install a file sent as an add-on.
SIGNED = ROOT / "extension" / "signed"
FIREFOX = {"pyxi-firefox.xpi": "application/x-xpinstall", "pyxi-firefox-updates.json": "application/json"}
# What the app looks for before it offers "Add to Firefox" (pyxi/companion/browsersetup.py):
# this add-on's id in the update file, and a link to the add-on at the latest release.
ADDON_ID = "pyxi-in-your-browser@pyxi.local"
LATEST = f"https://github.com/{REPO}/releases/latest/download"
AUTHOR = [
    "-c",
    "user.name=Marzuk Haider Chowdhury",
    "-c",
    "user.email=342144728+marzukchowdhury@users.noreply.github.com",
]
# Things that must never ship: real keys and tokens, and files with someone's own data.
SECRET = re.compile(
    rb"sk-or-v1-[0-9a-f]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{30,}|pyxi_[0-9a-f]{40,}"
)
PRIVATE_FILES = {
    ".env",
    "cloud.json",
    "profile.json",
    "beta_invite_codes.txt",
    "beta_invite_codes.csv",
    "google.json",
    "linkedin.json",
    "brain.key",
}


CHECKLIST = ROOT / "docs" / "RELEASE_CHECKLIST.md"


def manual_checklist() -> str:
    """The by-hand part of docs/RELEASE_CHECKLIST.md, to read before anything is published."""
    text = CHECKLIST.read_text(encoding="utf-8")
    part = text.split("## By hand", 1)[1] if "## By hand" in text else text
    return "Before you publish, by hand (docs/RELEASE_CHECKLIST.md):\n" + part.strip()


def automated_checks() -> None:
    """The tests of everything that ships: Python, the desktop app and the beta server."""
    import shutil

    npm = shutil.which("npm") or shutil.which("npm.cmd") or "npm"
    sh(sys.executable, "-m", "pytest", "-q")
    sh(npm, "run", "typecheck", cwd=ROOT / "desktop")
    sh(npm, "test", cwd=ROOT / "desktop")
    sh(npm, "test", cwd=ROOT / "cloud")


def sh(*cmd: str, **kw) -> subprocess.CompletedProcess:
    print("+", " ".join(cmd[:6]), "..." if len(cmd) > 6 else "")
    kw.setdefault("cwd", ROOT)
    return subprocess.run(cmd, check=True, **kw)


PUBLIC = re.compile(r"(\d+)\.(\d+)\.(\d+)")
EARLY = re.compile(r"(\d+)\.(\d+)\.(\d+)-beta\.([1-9]\d*)")
VERSION_FILES = ("pyproject.toml", "src/pyxi/__init__.py", "desktop/package.json")
PREVIEW_NOTE = (
    "This is an early build, still being tested: it may have faults. Pyxi takes it by itself "
    "only when Get early builds is on in Settings. Everyone else stays on the public version."
)


def is_preview(v: str) -> bool:
    """Is this an early build's version (0.1.25-beta.1)?"""
    return EARLY.fullmatch(v) is not None


def version_key(v: str) -> tuple[int, int, int, int, int]:
    """Sorts versions the way the app's updater does: 0.1.24 < 0.1.25-beta.1 <
    0.1.25-beta.2 < 0.1.25. Raises ValueError for anything that is neither kind."""
    early = EARLY.fullmatch(v)
    if early:
        a, b, c, n = (int(x) for x in early.groups())
        return (a, b, c, 0, n)
    public = PUBLIC.fullmatch(v)
    if not public:
        raise ValueError(f"not a Pyxi version: {v!r}")
    a, b, c = (int(x) for x in public.groups())
    return (a, b, c, 1, 0)


def python_version(v: str) -> str:
    """The same version the way Python packaging spells it: 0.1.25-beta.1 is 0.1.25b1."""
    early = EARLY.fullmatch(v)
    return f"{early[1]}.{early[2]}.{early[3]}b{early[4]}" if early else v


def check_args(argv: list[str]) -> tuple[str, bool]:
    """The version asked for and whether it is an early build. Stops (SystemExit) when the
    version and --preview don't agree, so neither can be published as the other by accident."""
    args = [a for a in argv if not a.startswith("--")]
    v = args[0] if args else ""
    preview = "--preview" in argv
    if not (PUBLIC.fullmatch(v) or EARLY.fullmatch(v)):
        raise SystemExit(__doc__)
    if is_preview(v) and not preview:
        raise SystemExit(
            f"STOP: {v} is an early build's version. Add --preview to publish it for people with "
            f"Get early builds on, or give the public version ({v.split('-')[0]}) to release to everyone."
        )
    if preview and not is_preview(v):
        raise SystemExit(
            f"STOP: --preview publishes an early build, and {v} is a public version. Give it as "
            f"{v}-beta.1 (then -beta.2, and so on), or leave out --preview to release {v} to everyone."
        )
    return v, preview


def built_version(yml: str) -> str | None:
    """The version an update file (latest.yml, beta.yml) names, exactly."""
    m = re.search(r"^version: *['\"]?([^\s'\"]+)['\"]?\s*$", yml, flags=re.M)
    return m[1] if m else None


def update_file(v: str) -> Path:
    """The update file of the build in desktop/dist, which must name exactly this version.
    An early build's is latest.yml or beta.yml, whichever the builder wrote."""
    names = ["latest.yml", "beta.yml"] if is_preview(v) else ["latest.yml"]
    found = {n: built_version((DIST / n).read_text(encoding="utf-8")) for n in names if (DIST / n).exists()}
    for name, version in found.items():
        if version == v:
            return DIST / name
    if not found:
        raise SystemExit(f"STOP: the build didn't produce {names[0]}.")
    raise SystemExit(f"STOP: the build in {DIST} isn't {v} (it is {', '.join(str(x) for x in found.values())}).")


def read_versions() -> dict[str, bytes]:
    """The version files as they are now, to put back after an early build."""
    return {name: (ROOT / name).read_bytes() for name in VERSION_FILES}


def restore_versions(before: dict[str, bytes]) -> None:
    for name, data in before.items():
        (ROOT / name).write_bytes(data)


def set_version(v: str) -> None:
    """The app's version in src/pyxi/__init__.py and desktop/package.json, and the same one as
    Python spells it in pyproject.toml. Line endings are left as they are."""
    edits = [
        (ROOT / "pyproject.toml", r'^version = "[^"]+"', f'version = "{python_version(v)}"'),
        (ROOT / "src/pyxi/__init__.py", r'^__version__ = "[^"]+"', f'__version__ = "{v}"'),
    ]
    for path, pattern, new in edits:
        text = path.read_bytes().decode("utf-8")
        path.write_bytes(re.sub(pattern, new, text, count=1, flags=re.M).encode("utf-8"))
    pkg = ROOT / "desktop/package.json"
    data = json.loads(pkg.read_bytes().decode("utf-8"))
    data["version"] = v
    pkg.write_bytes((json.dumps(data, indent=2) + "\n").encode("utf-8"))


def public_version() -> str | None:
    """The version GitHub's latest link gives now. None when that couldn't be found out."""
    try:
        r = httpx.get(f"{LATEST}/latest.yml", follow_redirects=True, timeout=60)
    except httpx.HTTPError:
        return None
    return built_version(r.text) if r.status_code == 200 else None


def check_preview_order(v: str, public: str | None, build_only: bool = False) -> None:
    """An early build must be newer than the public release, or no app would ever take it.
    ``build_only``: nothing is published by this run, so not knowing is a note, not a stop."""
    if public is None:
        if build_only:
            print("note: couldn't find out which version is public now. Publishing will need to know.")
            return
        raise SystemExit(
            "STOP: couldn't find out which version is public now (no connection to GitHub?). An "
            "early build is only published when the latest link can be checked before and after."
        )
    if not PUBLIC.fullmatch(public):
        raise SystemExit(f"STOP: the latest link gives {public!r}, which isn't a public Pyxi version.")
    if version_key(v) <= version_key(public):
        raise SystemExit(
            f"STOP: {v} is not newer than {public}, the public release, so no app would take it. "
            f"An early build is numbered after the next public version: after {public} comes "
            f"{'.'.join(public.split('.')[:2])}.{int(public.split('.')[2]) + 1}-beta.1."
        )


def check_clean_build() -> None:
    """Scan everything that ships (the app archive, the bundled Python and the packs, zips
    included)."""
    resources = DIST / "win-unpacked" / "resources"
    text_like = {".py", ".json", ".txt", ".asar", ".env", ".yml"}
    for path in [resources / "app.asar", *(resources / "python").rglob("*"), *DIST.glob(PACKS)]:
        if not path.is_file():
            continue
        if path.name in PRIVATE_FILES:
            raise SystemExit(f"STOP: {path} must not ship.")
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as z:
                for member in z.namelist():
                    name = member.rsplit("/", 1)[-1]
                    if name in PRIVATE_FILES:
                        raise SystemExit(f"STOP: {path}/{member} must not ship.")
                    if Path(name).suffix in text_like | {".pyc"} and SECRET.search(z.read(member)):
                        raise SystemExit(
                            f"STOP: something that looks like a key is in {path}/{member}."
                        )
            continue
        if (
            path.suffix in text_like
            and path.stat().st_size < 200_000_000
            and SECRET.search(path.read_bytes())
        ):
            raise SystemExit(f"STOP: something that looks like a key is inside {path}.")
    print("build is clean: no keys, tokens or personal files")


def check_app_packages() -> None:
    """Every package the app needs at runtime, its dependencies' dependencies included, must be in
    the built app. 0.1.6 shipped without node-gyp-build (uiohook-napi needs it) and crashed on
    start, because desktop/node_modules was a link the builder didn't follow all the way."""
    import shutil

    npm = shutil.which("npm") or shutil.which("npm.cmd") or "npm"
    tree = json.loads(
        sh(npm, "ls", "--omit=dev", "--all", "--json", cwd=ROOT / "desktop", capture_output=True, text=True).stdout
    )
    needed: set[str] = set()

    def walk(deps: dict) -> None:
        for name, info in (deps or {}).items():
            needed.add(name)
            walk(info.get("dependencies", {}))

    walk(tree.get("dependencies", {}))
    resources = DIST / "win-unpacked" / "resources"
    listing = sh(
        "node",
        "-e",
        "for (const p of require('@electron/asar').listPackage(process.argv[1])) console.log(p)",
        str(resources / "app.asar"),
        cwd=ROOT / "desktop",
        capture_output=True,
        text=True,
    ).stdout
    shipped = set()
    for line in listing.splitlines():
        parts = re.split(r"[\\/]", line)
        if len(parts) > 2 and parts[1] == "node_modules" and parts[2]:
            shipped.add(parts[2] + "/" + parts[3] if parts[2].startswith("@") and len(parts) > 3 else parts[2])
    unpacked = resources / "app.asar.unpacked" / "node_modules"
    if unpacked.is_dir():
        shipped |= {p.name for p in unpacked.iterdir()}
    missing = sorted(n for n in needed if n not in shipped)
    if missing:
        raise SystemExit(f"STOP: the app would crash on start, these packages aren't in it: {missing}")
    print(f"app has all {len(needed)} runtime packages")


def latest_has_firefox() -> bool | None:
    """Does the release that is out now carry the Firefox add-on? None when that couldn't be
    found out."""
    try:
        r = httpx.get(
            f"{LATEST}/pyxi-firefox.xpi", headers={"Range": "bytes=0-0"}, follow_redirects=True, timeout=60
        )
    except httpx.HTTPError:
        return None
    if r.status_code in (200, 206):
        return True
    return False if r.status_code == 404 else None


def firefox_assets(build_only: bool = False) -> list[tuple[Path, str]]:
    """The signed Firefox add-on and its update file, as (file, content type), if they have
    been made. Checked at the very start, before the build: the two must belong together, be
    what the app looks for, and not go missing from a release when the last one had them.
    ``build_only``: nothing is published by this run, so a missing add-on is a note, not a stop."""
    xpi, updates = (SIGNED / name for name in FIREFOX)
    if not xpi.exists() and not updates.exists():
        if "--without-firefox" in sys.argv:
            print("WARNING: --without-firefox: this release carries no Firefox add-on.")
            return []
        had = latest_has_firefox()
        if had is False:
            print("note: no signed Firefox add-on in extension/signed (extension/sign_firefox.py makes it)")
            return []
        what = (
            "the release that is out now carries the Firefox add-on, and this checkout has "
            "none in extension/signed."
            if had
            else "couldn't find out whether the release that is out now carries the Firefox "
            "add-on (no connection to GitHub?), and this checkout has none in extension/signed."
        )
        fix = (
            "Copy extension/signed/ here from the checkout that has it, or run "
            "extension/sign_firefox.py (it picks up the version Mozilla already signed). To "
            "publish without it on purpose, add --without-firefox."
        )
        if build_only:  # nothing goes out now: build, and say what publishing will need
            print(f"note: {what} Publishing this build will stop on that. {fix}")
            return []
        raise SystemExit(
            f"STOP: {what} Publishing without it takes it off the latest link: Add to Firefox "
            "goes away in Pyxi, and add-ons that are installed find no update file. " + fix
        )
    if not (xpi.exists() and updates.exists()):
        raise SystemExit(f"STOP: {SIGNED} has only one of {list(FIREFOX)}. Run extension/sign_firefox.py again.")
    try:
        newest = json.loads(updates.read_text(encoding="utf-8"))["addons"][ADDON_ID]["updates"][-1]
    except (ValueError, KeyError, IndexError, TypeError):
        raise SystemExit(
            f"STOP: {updates} isn't the update file of {ADDON_ID}. Run extension/sign_firefox.py again."
        ) from None
    if newest.get("update_hash") != "sha256:" + hashlib.sha256(xpi.read_bytes()).hexdigest():
        raise SystemExit(
            "STOP: the signed add-on and its update file don't belong together (the hash differs). "
            "Run extension/sign_firefox.py again."
        )
    if newest.get("update_link") != f"{LATEST}/pyxi-firefox.xpi":
        raise SystemExit(
            f"STOP: the update file sends Firefox to {newest.get('update_link')!r}, not to "
            f"{LATEST}/pyxi-firefox.xpi. Pyxi would not offer it and installed add-ons would not "
            "update. Run extension/sign_firefox.py again."
        )
    gecko = json.loads((ROOT / "extension" / "manifest.firefox.json").read_text(encoding="utf-8"))
    if gecko["browser_specific_settings"]["gecko"]["id"] != ADDON_ID:
        raise SystemExit(
            f"STOP: the extension's Firefox id is no longer {ADDON_ID}: the app, this script and "
            "the signed add-on must all name the same one."
        )
    current = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))["version"]
    if newest.get("version") != current:
        print(
            f"WARNING: the signed Firefox add-on is {newest.get('version')}, the extension is now "
            f"{current}. Firefox users keep the old one until extension/sign_firefox.py is run."
        )
    return [(SIGNED / name, kind) for name, kind in FIREFOX.items()]


def github() -> httpx.Client:
    # The account is named (the repository's owner): with two GitHub accounts signed in on
    # this PC and none named, Windows asks "Select an account" every single time.
    cred = sh(
        "git",
        "credential",
        "fill",
        input=f"protocol=https\nhost=github.com\nusername={REPO.split('/')[0]}\n\n",
        capture_output=True,
        text=True,
    ).stdout
    token = next(
        line.split("=", 1)[1] for line in cred.splitlines() if line.startswith("password=")
    )
    return httpx.Client(
        timeout=httpx.Timeout(1800, connect=30),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )


def release_request(v: str, notes: str, preview: bool) -> dict:
    """What GitHub is asked to create. An early build is a pre-release that is never "latest":
    that is all that keeps it from the website's download button and from apps without the
    switch, so a version and a kind that don't agree stop here, whatever came before."""
    if is_preview(v) != preview or not (PUBLIC.fullmatch(v) or EARLY.fullmatch(v)):
        raise SystemExit(
            f"STOP: {v} can't be published as {'an early build' if preview else 'a public release'}."
        )
    return {
        "tag_name": f"v{v}",
        "target_commitish": "main",
        "name": f"Pyxi {v} early build" if preview else f"Pyxi {v} beta",
        "body": notes,
        "prerelease": preview,
        "make_latest": "false" if preview else "true",
    }


def release_files(v: str, preview: bool, extra: list[tuple[Path, str]] | None = None) -> list[tuple[Path, str, str]]:
    """Every file of the release as (file, the name it goes up under, content type). An early
    build's update file goes up as beta.yml (what the app asks an early build for first) and
    as latest.yml (what it asks for next), and it never carries the Firefox add-on."""
    plain = "application/octet-stream"
    yml = update_file(v)
    files = [(DIST / name, name, plain) for name in ASSETS if name != "latest.yml"]
    packs = [(p, p.name, plain) for p in sorted(DIST.glob(PACKS))]
    if preview:
        # The update files last: an app that looks while the rest is going up finds nothing yet.
        return files + packs + [(yml, name, plain) for name in ("beta.yml", "latest.yml")]
    return files + [(yml, "latest.yml", plain)] + packs + [(f, f.name, kind) for f, kind in (extra or [])]


def publish(v: str, notes: str, extra: list[tuple[Path, str]] | None = None, preview: bool = False) -> None:
    """``extra``: more files for the release, each with the content type to serve it as.
    ``preview``: an early build, published as a pre-release (see ``release_request``)."""
    request = release_request(v, notes, preview)
    files = release_files(v, preview, extra)
    with github() as gh:
        r = gh.post(f"https://api.github.com/repos/{REPO}/releases", json=request)
        if r.status_code == 422:
            raise SystemExit(f"STOP: release v{v} already exists. Pick a new version number.")
        r.raise_for_status()
        rel = r.json()
        if preview and rel.get("prerelease") is not True:
            raise SystemExit(
                f"\n!!! GitHub made v{v} a full release, not a pre-release, and nothing has been uploaded.\n"
                f"!!! Delete it now: {rel.get('html_url')}"
            )
        for f, name, kind in files:
            print(f"uploading {name} ({f.stat().st_size / 2**20:.0f} MB)")
            with f.open("rb") as body:
                up = gh.post(
                    f"https://uploads.github.com/repos/{REPO}/releases/{rel['id']}/assets",
                    params={"name": name},
                    headers={
                        "Content-Type": kind,
                        "Content-Length": str(f.stat().st_size),
                    },
                    content=body,
                )
            if up.status_code >= 300:
                raise SystemExit(f"STOP: uploading {name} failed: {up.status_code} {up.text[:200]}")
        print("release:", rel["html_url"])


def verify_firefox(extra: list[tuple[Path, str]]) -> None:
    """The latest link gives the update file that was just uploaded, and the add-on as an
    add-on (so that Firefox offers to install it instead of saving it). Raises SystemExit
    saying what is wrong. Run after the release is public: see ``finish``."""
    if not extra:
        return
    by_name = {f.name: f for f, _ in extra}
    updates = httpx.get(f"{LATEST}/pyxi-firefox-updates.json", follow_redirects=True, timeout=60)
    if updates.status_code != 200 or updates.json() != json.loads(
        by_name["pyxi-firefox-updates.json"].read_text(encoding="utf-8")
    ):
        raise SystemExit("the latest link doesn't give the Firefox update file that was uploaded.")
    xpi = httpx.get(
        f"{LATEST}/pyxi-firefox.xpi", headers={"Range": "bytes=0-0"}, follow_redirects=True, timeout=60
    )
    if xpi.status_code not in (200, 206):
        raise SystemExit(f"the latest link doesn't give the Firefox add-on ({xpi.status_code}).")
    if "x-xpinstall" not in xpi.headers.get("content-type", ""):
        raise SystemExit(
            f"the Firefox add-on is served as {xpi.headers.get('content-type')!r}, so "
            "Firefox would save it instead of installing it."
        )
    print("verified: the Firefox add-on and its update file are at the latest link")


def update_website(v: str) -> str:
    """What's new on the website follows the release. The release is public by now, so a fault here
    stops nothing: it comes back as what to say at the very end."""
    try:
        whats_new.follow(v)
    except (SystemExit, httpx.HTTPError, OSError, ValueError, KeyError, StopIteration) as fault:
        return (
            f"\n!!! Pyxi {v} IS OUT, but the website's What's new page isn't updated: {fault}\n"
            "!!! Put that right, then run: python scripts/whats_new.py --publish"
        )
    return ""


def finish(v: str, message: str, firefox: list[tuple[Path, str]]) -> None:
    """After publishing: commit the version bump, whatever else happens, and only then look at
    the Firefox add-on at the latest link. The release is public by now, so a fault there
    can't stop anything any more: it is said loudly, with the commit already made."""
    sh("git", "add", "pyproject.toml", "src/pyxi/__init__.py", "desktop/package.json")
    sh("git", *AUTHOR, "commit", "-q", "-m", message)
    try:
        verify_firefox(firefox)
    except (SystemExit, httpx.HTTPError, ValueError) as fault:
        raise SystemExit(
            f"\n!!! Pyxi {v} IS OUT: the release is public and the version is committed.\n"
            f"!!! But its Firefox add-on is not right: {fault}\n"
            "!!! Until that is fixed, Add to Firefox doesn't show in Pyxi and installed add-ons "
            "don't update.\n"
            f"!!! To fix it: on the release page of v{v}, replace pyxi-firefox.xpi and "
            "pyxi-firefox-updates.json with the ones in extension/signed (the add-on must be "
            "uploaded as application/x-xpinstall), or publish the next version."
        ) from None
    print(f"done: Pyxi {v} is out.")


def verify_preview(v: str, public: str, had_firefox: bool | None) -> None:
    """After an early build is out: the latest link gives what it gave before (the version, and
    the Firefox add-on if it was there), and the early build's own release gives the new
    installer. The pre-release is already public, so a fault is said loudly with what to do."""
    faults = []
    now = public_version()
    if now != public:
        faults.append(
            f"the latest link gave {public} before and gives {now or 'nothing'} now. If it gives "
            f"{v}, everyone is being offered the early build: delete the release v{v} on GitHub at once."
        )
    if had_firefox and latest_has_firefox() is not True:
        faults.append("the Firefox add-on was at the latest link before and can't be found there now.")
    own = f"https://github.com/{REPO}/releases/download/v{v}"
    try:
        for name in ("beta.yml", "latest.yml"):
            got = httpx.get(f"{own}/{name}", follow_redirects=True, timeout=60)
            if got.status_code != 200 or built_version(got.text) != v:
                faults.append(f"{own}/{name} doesn't name {v}: apps with the switch on won't find it.")
        size = (DIST / "Pyxi-Setup.exe").stat().st_size
        r = httpx.get(f"{own}/Pyxi-Setup.exe", headers={"Range": "bytes=0-0"}, follow_redirects=True, timeout=60)
        total = int(r.headers.get("content-range", "/0").rsplit("/", 1)[-1] or 0)
        if total != size:
            faults.append(f"the early build's installer is {total} bytes at GitHub, the build is {size}.")
    except httpx.HTTPError as fault:
        faults.append(f"couldn't read the early build's files back from GitHub ({fault}).")
    if faults:
        raise SystemExit(f"\n!!! Pyxi {v} is published as an early build, but:\n" + "\n".join(f"!!! {f}" for f in faults))
    print(
        f"verified: Pyxi {v} is out as an early build. The latest link, the website's download "
        f"button and apps without Get early builds still get {public}."
    )


def verify(v: str) -> None:
    latest = f"https://github.com/{REPO}/releases/latest/download"
    yml = httpx.get(f"{latest}/latest.yml", follow_redirects=True, timeout=60).text
    if built_version(yml) != v:
        raise SystemExit(f"STOP: the latest release doesn't say {v} yet:\n{yml[:200]}")
    size = (DIST / "Pyxi-Setup.exe").stat().st_size
    r = httpx.get(
        f"{latest}/Pyxi-Setup.exe",
        headers={"Range": "bytes=0-0"},
        follow_redirects=True,
        timeout=60,
    )
    total = int(r.headers.get("content-range", "/0").rsplit("/", 1)[-1] or 0)
    if total != size:
        raise SystemExit(f"STOP: the latest download is {total} bytes, the build is {size}.")
    print(f"verified: the website's download link now gives Pyxi {v} ({size / 2**20:.0f} MB)")


def main() -> None:
    if "--checklist" in sys.argv:
        print(manual_checklist())
        return
    # A -beta version goes out with --preview and only with it: checked before anything else.
    v, preview = check_args(sys.argv[1:])
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    build_only = "--build-only" in sys.argv
    notes = args[1] if len(args) > 1 else "Fixes and improvements."
    notes = (
        f"{notes}\n\n{PREVIEW_NOTE}"
        if preview
        else f"{notes}\n\nInstall: run Pyxi-Setup.exe. During the beta Windows may warn about an unknown "
        "publisher: choose More info, then Run anyway. Already have Pyxi? It updates itself: look for "
        '"Restart to update" in the notch.'
    )
    public, had_firefox = None, None
    if preview:
        # An early build never touches the latest link, so it carries no Firefox add-on. What
        # the latest link gives now is noted, to check afterwards that it still does.
        firefox: list[tuple[Path, str]] = []
        public = public_version()
        check_preview_order(v, public, build_only)
        had_firefox = None if build_only else latest_has_firefox()
    else:
        # First of all, before the version is touched or anything is built: would this release
        # lose the Firefox add-on, and do the signed files belong together? (--build-only is
        # told, not stopped: it publishes nothing.)
        firefox = firefox_assets(build_only=build_only)
        # And are its words for the website's What's new page written?
        whats_new.check(v, build_only=build_only)
    # --publish-built: publish the build an earlier --build-only run made (and that was installed
    # and tried by hand), without rebuilding it.
    if "--publish-built" not in sys.argv:
        # An early build's version is in the files for the tests and the build only: they are
        # put back as they were, whatever happens, and nothing is committed.
        before = read_versions() if preview else None
        try:
            set_version(v)
            sh(sys.executable, "-m", "pip", "install", "-e", ".", "-q", "--no-deps")
            if "--skip-tests" not in sys.argv:
                automated_checks()
            else:
                print("WARNING: --skip-tests: no tests run. Only for re-publishing a build that passed them.")
            for name in [*ASSETS, "beta.yml"]:  # never upload a leftover from an earlier build
                (DIST / name).unlink(missing_ok=True)
            for pack in DIST.glob(PACKS):
                pack.unlink()
            built = ROOT / "desktop/build"
            full = "--full" in sys.argv or not (
                (built / "python-full/python.exe").exists()
                or (built / "python/Lib/site-packages/pip").is_dir()
            )
            sh(sys.executable, "scripts/build_installer.py", *([] if full else ["--update-pyxi"]))
        finally:
            if before is not None:
                restore_versions(before)
    elif not preview:
        set_version(v)  # for the commit that follows a public release
    missing = [n for n in ASSETS if n != "latest.yml" and not (DIST / n).exists()] + (
        [] if any(DIST.glob(PACKS)) else [PACKS]
    )
    if missing:
        raise SystemExit(f"STOP: the build didn't produce {missing}.")
    update_file(v)  # stops unless the build names exactly this version
    check_app_packages()
    check_clean_build()
    sh(sys.executable, "scripts/security_check.py")  # stops on high or critical
    print(manual_checklist())
    if build_only:
        print(f"built {v}, not published: install {DIST / 'Pyxi-Setup.exe'} and try it, then run "
              f"release.py {v} \"notes\" {'--preview ' if preview else ''}--publish-built")
        return
    if preview:
        publish(v, notes, firefox, preview=True)
        verify_preview(v, str(public), had_firefox)
        print(f"done: Pyxi {v} is out as an early build. Nothing was committed.")
        return
    publish(v, notes, firefox)
    verify(v)
    website = update_website(v)
    finish(v, f"Pyxi {v}\n\n{args[1] if len(args) > 1 else ''}".strip(), firefox)
    if website:
        raise SystemExit(website)


if __name__ == "__main__":
    main()
