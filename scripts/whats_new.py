"""The website's What's new page follows every public release. release.py calls this; by hand:

    python scripts/whats_new.py            is the page level with the newest public release?
    python scripts/whats_new.py --publish  bring it level, commit it and put the website live

The words are written before the release, in NEXT at the top of website/site/more.py:

    NEXT = ("0.1.27", "One line that says the best of it.", [
        ("New", ["What people can do now, in their words."]),
    ])

release.py won't start a public release without them. Once the release is out, `follow` moves NEXT
to the top of CHANGES with the day it came out, adds the release to site/releases.json, sets the
version and the size in site.config.json, builds the pages, commits those files and deploys.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "website"
RELEASE = "https://api.github.com/repos/marzukchowdhury/Pyxi/releases/latest"
AUTHOR = ["-c", "user.name=Marzuk Haider Chowdhury", "-c", "user.email=342144728+marzukchowdhury@users.noreply.github.com"]
# what a release changes on the website, and all that is committed for it
FILES = ("site/more.py", "site/releases.json", "site.config.json", "changelog.html")


def _parts(source: str) -> dict[str, tuple[ast.Assign, object]]:
    """NEXT and CHANGES as they are written in more.py, read without running it."""
    found = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("NEXT", "CHANGES"):
            found[node.targets[0].id] = (node, ast.literal_eval(node.value))
    return found


def written(web: Path = WEB) -> set[str]:
    """The versions the page has words for: the ones it lists, and the one waiting to come out."""
    parts = _parts((web / "site/more.py").read_text(encoding="utf-8"))
    waiting = parts["NEXT"][1]
    return {c[0] for c in parts["CHANGES"][1]} | ({waiting[0]} if waiting else set())


def check(v: str, build_only: bool = False, web: Path = WEB) -> None:
    """Before a public release: stop unless its words for What's new are written."""
    if v in written(web):
        return
    say = f"the website's What's new page has no words for {v}: write them in NEXT, at the top of website/site/more.py"
    if not build_only:
        raise SystemExit(f"STOP: {say}.")
    print(f"WARNING: {say}, before this build is published.")


def _entry(v: str, date: str, head: str, groups: list) -> str:
    rows = "".join(f"        ({json.dumps(k)}, {json.dumps(lines, ensure_ascii=False)}),\n" for k, lines in groups)
    return f"    ({json.dumps(v)}, {json.dumps(date)}, {json.dumps(head, ensure_ascii=False)}, [\n{rows}    ]),\n"


def apply(release: dict, web: Path = WEB) -> bool:
    """Write a published release into the page's sources. False when they already have it."""
    v = release["tag_name"].lstrip("v")
    more = web / "site/more.py"
    source = more.read_text(encoding="utf-8")
    parts = _parts(source)
    if v not in {c[0] for c in parts["CHANGES"][1]}:
        node, waiting = parts["NEXT"]
        if not waiting or waiting[0] != v:
            raise SystemExit(f"STOP: Pyxi {v} is out, but NEXT in website/site/more.py has no words for it.")
        out = datetime.fromisoformat(release["published_at"].replace("Z", "+00:00")).astimezone()
        lines = source.splitlines(keepends=True)
        lines[node.lineno - 1 : node.end_lineno] = ["NEXT = None\n"]
        source = "".join(lines)
        entry = _entry(v, f"{out.day} {out:%B %Y}", waiting[1], waiting[2])
        more.write_text(source.replace("\nCHANGES = [\n", "\nCHANGES = [\n" + entry, 1), encoding="utf-8", newline="\n")
    kept = web / "site/releases.json"
    known = json.loads(kept.read_text(encoding="utf-8"))
    if release["tag_name"] not in {r["tag"] for r in known}:
        known.insert(0, {"tag": release["tag_name"], "name": release["name"], "published": release["published_at"], "notes": release["body"]})
        kept.write_text(json.dumps(known, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    config = web / "site.config.json"
    text = before = config.read_text(encoding="utf-8")
    size = next(a["size"] for a in release["assets"] if a["name"] == "Pyxi-Setup.exe")
    text = re.sub(r'("version": )"[^"]*"', rf'\1"{v}"', text, count=1)
    text = re.sub(r'("downloadSize": )"[^"]*"', rf'\1"{round(size / 2**20)} MB"', text, count=1)
    config.write_text(text, encoding="utf-8", newline="\n")
    return text != before


def newest() -> dict:
    got = httpx.get(RELEASE, follow_redirects=True, timeout=60)
    got.raise_for_status()
    return got.json()


def _run(*cmd: str, cwd: Path = WEB) -> str:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", shell=cmd[0] in ("npm", "npx") and sys.platform == "win32")
    if done.returncode:
        raise SystemExit(f"{' '.join(cmd[:3])} failed:\n{(done.stdout + done.stderr)[-1500:]}")
    return done.stdout


def follow(v: str | None = None) -> None:
    """After a release is public: the page says so too, live. A half-made website is never deployed."""
    release = newest()
    if v and release["tag_name"] != f"v{v}":
        raise SystemExit(f"GitHub's latest release is {release['tag_name']}, not v{v}")
    v = release["tag_name"].lstrip("v")
    apply(release)
    _run(sys.executable, "site/build.py")
    _run("npm", "run", "build")
    _run("git", "add", *FILES)
    if subprocess.run(["git", "diff", "--cached", "--quiet", "--", *FILES], cwd=WEB).returncode:
        _run("git", *AUTHOR, "commit", "-q", "-m", f"Website: version {v}", "--", *FILES)
    unfinished = _run("git", "status", "--porcelain", "--untracked-files=no", "--", ".").strip()
    if unfinished:
        raise SystemExit(f"the page is ready, but the website has other changes that aren't committed, so it was not deployed:\n{unfinished}")
    _run("npx", "vercel", "deploy", "--prod", "--yes", "--scope", "marzuks-projects")
    live = httpx.get("https://www.heypyxi.com/changelog", follow_redirects=True, timeout=60).text
    if f"The newest is version {v}," not in live:
        raise SystemExit("the website was deployed, but its What's new page doesn't show the version yet")
    print(f"What's new on the website now starts at {v}.")


def main() -> None:
    if "--publish" in sys.argv:
        follow()
        return
    v = newest()["tag_name"].lstrip("v")
    on_page = json.loads((WEB / "site.config.json").read_text(encoding="utf-8"))["version"]
    if on_page != v:
        raise SystemExit(f"What's new is behind: it starts at {on_page}, and {v} is out.")
    print(f"What's new is level with the newest release, {v}.")


if __name__ == "__main__":
    main()
