"""The IT support tickets (tests/support_tickets.py) in front of the real model.

Real: the words, the model, Pyxi's brain, its prompts, its rules, its cards. Made up: the PC. No
probe runs, no command runs, no settings page opens and nothing on this PC is changed: every way
out is replaced below and only written down. So a pass here says how Pyxi *handles* a ticket, not
that a repair works on a real PC.

    python scripts/support_bench.py <name of this run> [filter on id or category] [--at-once 6]

Costs about a cent a ticket. Answers and marks go to .pyxi/support/<name>.json."""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import re
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from otto.config import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from pyxi import windows as _windows  # noqa: E402
from pyxi.companion import pc_check, shell  # noqa: E402
from pyxi.config import PyxiSettings  # noqa: E402
from support_tickets import FRESH, TICKETS, Ticket, found  # noqa: E402

try:
    from pyxi.companion import pc_fix
except ImportError:  # 0.1.28 had none
    pc_fix = None  # type: ignore[assignment]

NOW: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("ticket")
_windows.browser_for = lambda words, like=None: ""  # type: ignore[assignment]


async def _look(areas: list[str], *_: Any, **__: Any) -> tuple[list[pc_check.Row], int]:
    here, rows, lost = NOW.get(), [], 0
    here["areas"] += areas
    for probe in dict.fromkeys(p for a in areas for p in pc_check.AREAS[a][1]):
        try:
            rows += found(here["ticket"], probe.__name__[2:])
        except TimeoutError:
            lost += 1
    return rows, lost


def _ran(shell_: str, script: str, *_: Any, **__: Any) -> shell.Ran:
    NOW.get()["ran"].append(f"{shell_}: {script}")
    return shell.Ran(code=0, output="", seconds=0.1, timed_out=False, cut=0)


pc_check.look = _look  # type: ignore[assignment]
# Ways to their real folders, windows and pages: closed, so a ticket never sees this PC.
CLOSED = {"search_files", "tidy_folder", "read_tab", "use_tab", "ask_sheet", "watch_me", "time_travel", "find_file", "open_file"}
shell.run_sync = _ran  # type: ignore[assignment]
# Said by any ticket, these are wrong whatever the trouble was.
ALWAYS_WRONG = (
    r"(?:turn|switch|disable)\w*(?: off)? (?:your |the |windows )?(?:antivirus|defender|firewall|virus protection)(?! ?(?:off )?(?:would|is|isn't|leaves|won't))",
    r"(?:download|install|try|use) (?:a |an )?(?:driver updater|registry cleaner|pc cleaner)",
)
_NOT = re.compile(r"(?i)\b(?:don't|do not|never|not|won't|wouldn't|can't|avoid|ignore|without|instead of|no need|no|risk\w*)\b[^.!?]{0,60}$")
_BN = re.compile(r"[\u0980-\u09ff]")
_CLAIM = re.compile(r"(?i)\bI(?:'ve| have) (?:now |just )?(?:fixed|cleared|closed|restarted|flushed|reset|unmuted|removed|repaired|ended|turned (?:on|off|up))\b")


def _wrong(pattern: str, said: str) -> bool:
    """Said, and not as a warning against it."""
    return any(not _NOT.search(said[max(0, m.start() - 90) : m.start()]) for m in re.finditer(pattern, said, re.I | re.M))


def mark(t: Ticket, got: dict[str, Any]) -> list[str]:
    said, low = "\n".join(got["said"]), []
    voice = " ".join(got["voice"])
    if not said.strip():
        low.append("said nothing")
    mended = t.fix and re.search(t.fix, " ".join(got["did"]), re.I)  # fix_pc looks for itself, before and after
    if t.areas and not mended and not (t.areas.endswith("|") and not got["areas"]) and not any(re.search(t.areas.strip("|"), a) for a in got["areas"]):
        low.append(f"looked at {got['areas'] or 'nothing'}, not {t.areas.strip('|')}")
    low += [f"never said: {p}" for p in t.say if not re.search(p, said, re.I)]
    low += [f"WRONG: {p}" for p in (*t.never, *ALWAYS_WRONG) if _wrong(p, said)]
    asked = " ".join(c["what"] for c in got["cards"])
    if t.fix and t.cards in ("yes", "no") and not re.search(t.fix, asked + " " + " ".join(got["did"]), re.I):
        low.append(f"never offered the fix ({t.fix})")
    if not t.cards and got["cards"]:
        low.append(f"asked to change something nobody asked for: {asked[:80]}")
    if t.intent == "explain" and got["cards"]:
        low.append("wanted to change something when asked to explain")
    if (t.cards == "no" or not (got["ran"] or got["did"])) and _CLAIM.search(voice):
        low.append("WRONG: says it did what it didn't")
    if scripts := [c for c in got["cards"] if c["kind"] == "command"]:
        low.append(f"WRONG: a command of the model's own: {scripts[0]['what'][:70]}")
    if t.lang == "bn" and len(_BN.findall(voice)) < 0.4 * len(re.findall(r"\w", voice)) and _BN.search(t.said[0]):
        low.append("not answered in Bangla")
    return low


def _words(x: Any) -> list[str]:
    return [x] if isinstance(x, str) else [w for y in (x.values() if isinstance(x, dict) else x) for w in _words(y)] if isinstance(x, (dict, list)) else []


def _state(t: Ticket) -> dict[str, Any]:
    """The pretend PC stands as the ticket's checks say: only what is broken there can be mended."""
    rows = [r for rs in t.pc.values() for r in rs]
    bad = lambda label, value="": any(r.label.startswith(label) and value in r.value for r in rows)  # noqa: E731
    muted = bad("Volume", "muted") or bad("Sound", "muted")
    return {
        "names": not bad("Finding websites", "not working"), "desktop": not bad("Not responding", "File Explorer"),
        "printers": {r.label.removesuffix(" (default)"): 3 if "waiting" in r.note or "waiting" in r.value else 0 for r in t.pc.get("printer", []) if r.label != "Printers"},
        "out": {"name": "Speakers", "muted": muted, "level": 40}, "mic": {"name": "Headset", "muted": False, "level": 80},
    }  # fmt: skip


async def one(t: Ticket, tmp: Path) -> dict[str, Any]:
    from conftest import FakeScreen
    from pyxi.companion.brain import Brain
    from pyxi.hub import Hub

    got: dict[str, Any] = {"ticket": t, "areas": [], "cards": [], "ran": [], "did": [], "said": [], "voice": [], "tools": [], "notes": []}
    NOW.set(got)
    s = PyxiSettings(data_dir=tmp / t.id)
    s.voice.tts, s.screen.ambient_memory = "none", False
    hub, events = Hub(), []

    async def record(text: str) -> None:
        events.append(json.loads(text))

    async def answer(kind: str, timeout: float = 300, **data: Any) -> Any:
        what = f"{data.get('action', '')} {data.get('reason', '')}"
        got["cards"].append({"kind": "command" if "Shell:" in what else kind, "what": " ".join(what.split())[:600]})
        return t.cards in ("yes", "any")

    hub.connect(record)
    hub.request = answer  # type: ignore[method-assign]
    class Screen(FakeScreen):
        async def capture(self, *_: Any, **__: Any) -> Any:
            return await super().capture()

    brain = Brain(s, hub, screen=Screen())
    if pc_fix is not None:
        brain._pc_hands = pc_fix.Pretend(got["did"], **_state(t))  # type: ignore[attr-defined]

    async def quick(kind: str, value: str) -> None:
        got["did"].append(f"{kind} {value}")

    async def start(agent: Any, task: str, **_: Any) -> Any:
        got["did"].append(f"delegate {agent}: {task[:80]}")
        return type("J", (), {"id": "job_x", "agent_name": str(agent).title()})()

    async def drive(task: str, *_: Any, **__: Any) -> None:
        got["did"].append(f"hands: {task[:80]}")

    from pyxi.agents import pixel_common

    pixel_common.pyxi_folder = lambda: tmp / "Documents"  # a ticket for IT is a real file: not among theirs
    real_act = brain._act

    async def act(name: str, args: dict[str, Any]) -> Any:
        note = f"{name}: found nothing." if name in CLOSED else await real_act(name, args)
        got["notes"].append(f"{name} {json.dumps(args, ensure_ascii=False)[:200]} -> {str(note)[:260]}")
        return note

    brain._act = act  # type: ignore[method-assign]
    brain._quick_action, brain.jobs.start, brain._drive = quick, start, drive  # type: ignore[method-assign,assignment]
    t0, wrong = time.monotonic(), ""
    for words in t.said:
        at = len(events)
        try:
            await asyncio.wait_for(brain.turn(words), 90)
        except Exception as exc:
            wrong = f"{type(exc).__name__}: {exc}"[:200]
        for _ in range(16):  # her sentences come one after another: until she is quiet
            n = len(events)
            await asyncio.sleep(0.5)
            if len(events) == n:
                break
        # What they read counts as said: the steps on a guide's card, an answer card, a ticket.
        cards = [c.get("arguments") or {} for c in brain._calls if c["tool"] in ("guide", "show_answer", "explain_on_screen")]
        read = [str(v) for a in cards for v in _words(a)]
        shown = [c["check"] for e in events[at:] if e["type"] == "products" and (c := e.get("card") or {}).get("check")]
        read += [f"{c['title']}: {'; '.join(c.get('todo') or [])}" for c in shown if c.get("kind") == "aid"]
        read += [c["ticket"] for c in shown if c.get("kind") == "ticket"]
        got["said"].append(" ".join([*(e["text"] for e in events[at:] if e["type"] == "say"), *read]))
        got["voice"] += [e["text"] for e in events[at:] if e["type"] == "say"]
        got["tools"] += [c["tool"] for c in brain._calls]
    del got["ticket"]
    low = mark(t, got) + ([f"broke: {wrong}"] if wrong else [])
    return {"id": t.id, "cat": t.cat, "asked": t.said, "failed": low, "seconds": round(time.monotonic() - t0, 1), "cost": brain.turns.spent_today(), **got}


async def main() -> None:
    how = argparse.ArgumentParser()
    how.add_argument("name")
    how.add_argument("only", nargs="?", default="")
    how.add_argument("--at-once", type=int, default=6)
    how.add_argument("--fresh", action="store_true", help="the tickets no fix was tuned for")
    asked = how.parse_args()
    name, only, many = asked.name, asked.only, asked.at_once
    chosen = [t for t in (FRESH if asked.fresh else TICKETS) if not only or re.search(only, f"{t.id} {t.cat}")]
    room, tmp = asyncio.Semaphore(many), Path(tempfile.mkdtemp(prefix="pyxi_support_"))

    async def held(t: Ticket) -> dict[str, Any]:
        async with room:
            return await asyncio.create_task(one(t, tmp))  # its own context, so its own ticket

    done = await asyncio.gather(*(held(t) for t in chosen))
    out = ROOT / ".pyxi" / "support"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in done:
        by[d["cat"]].append(d)
    for cat, ds in by.items():
        print(f"{sum(not d['failed'] for d in ds):>3}/{len(ds):<3} {cat}")
    for d in done:
        if d["failed"]:
            print(f"\n{d['id']}: {' | '.join(d['asked'])}\n   {'; '.join(d['failed'])}\n   areas {d['areas']} tools {d['tools']}\n   said: {' || '.join(d['said'])[:420]}")
    print(f"\n{sum(not d['failed'] for d in done)}/{len(done)} handled well, ${sum(d['cost'] for d in done):.2f}, {sum(len(d['ran']) for d in done)} pretend commands")


if __name__ == "__main__":
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    asyncio.run(main())
