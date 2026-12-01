"""Where a question about a sheet gets its rows from, and what is said when it can't.

`ask_sheet` adds up a file (agents/sheet_ask.py). The sheet they are asking about may be:

* a file open in an office app: companion/opendoc.py finds it;
* a Google Sheet open in their browser: its cells are read through the Sheets door (Pyxi's
  Google permission covers any sheet of theirs once it has the link) and added up the same way;
* an Excel file open in Google Sheets: Google's Sheets door refuses those ("This operation is
  not supported for this document"). Its bytes come through Drive when the file is one Pyxi
  made or was handed (the only files its Drive permission covers); for any other there is no
  door at all, and Pyxi says so in one sentence and offers the one thing that works: getting
  the file out of their own browser, where they are signed in, and reading that.

Live, 1 December: seven questions about a sheet in front of the person, none answered. Each
got "I can't tell which spreadsheet they mean" two or three times over, then a line the model
made up ("Google won't let my tool read it", of a file on the PC). So every way of not being
able to read is one outcome here, with its true reason and one next step, said as written:
never "drag the file into the chat box" of a file that is open in front of them.
"""

from __future__ import annotations

import asyncio
import csv
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pyxi.companion import opendoc

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

OFFER_S = 300  # how long "want me to download it?" waits for its yes
FRESH_S = 900  # a download this new is the one they just agreed to
WAIT_S = 25  # how long a download started in their browser is waited for
_SHEET_LINK = re.compile(r"/spreadsheets/d/([\w-]+)")
_OFFICE = (".xlsx", ".xlsm", ".xls", ".csv", ".ods")
_ASK = "Want me to download it and answer from the download?"


@dataclass
class Source:
    """A file to add up (``path``, and ``label`` for what the answer says it read), or why
    there is none: ``say`` is said to them as it stands, ``note`` goes back to the model."""

    path: Path | None = None
    label: str = ""
    say: str = ""
    note: str = ""
    offer: dict[str, Any] = field(default_factory=dict)


def downloads_folder() -> Path:
    return Path.home() / "Downloads"


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", Path(name).stem.casefold())


def new_download(name: str, since: float, folder: Path | None = None) -> Path | None:
    """The spreadsheet that landed in Downloads at or after ``since``, by this name ("sales.xlsx",
    "sales (1).xlsx"): the newest one. None while there is none, or it is still arriving."""
    folder = folder or downloads_folder()
    want = _plain(name)
    hits: list[tuple[float, Path]] = []
    try:
        files = list(folder.iterdir())
    except OSError:
        return None
    for p in files:
        if p.suffix.lower() not in opendoc.SHEETS:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        got = _plain(re.sub(r"\s*\(\d+\)$", "", p.stem))  # "sales (1).xlsx": a second download
        if st.st_mtime >= since and st.st_size > 0 and want and got == want:
            hits.append((st.st_mtime, p))
    return max(hits)[1] if hits else None


async def sheet_link(brain: Brain, hwnd: int) -> str:
    """The address of the Google Sheet in that browser window ('' when it can't be read)."""
    from pyxi.screen import uia

    try:
        return str(await asyncio.to_thread(uia.browser_url, hwnd) or "")
    except Exception:
        log.debug("couldn't read the browser's address", exc_info=True)
        return ""


def _cache(brain: Brain) -> Path:
    folder = Path(brain.settings.data_dir) / "sheet-reads"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\r\n]+', " ", name).strip()[:80] or "sheet"


def _offer(why: str, name: str, link: str, hwnd: int, query: dict[str, Any]) -> Source:
    return Source(
        say=f"{why} {_ASK}",
        offer={"name": name, "link": link, "hwnd": hwnd, "query": query, "at": time.monotonic()},
    )


async def from_google(brain: Brain, title: str, hwnd: int, query: dict[str, Any], link: str = "") -> Source:
    """The rows of the Google Sheet (or the Excel file open in Google Sheets) in that window."""
    from pyxi.connectors.google import GoogleExpired, OfficeInGoogle

    shown = opendoc.WEB_DOC.split(title)[0].strip() or "this sheet"
    named = opendoc.named_in(shown)
    office = Path(named).suffix.lower() in _OFFICE
    name = named if office else shown
    link = link or await sheet_link(brain, hwnd)
    m = _SHEET_LINK.search(link)
    if not m:
        return Source(
            say=f"I can see {shown} is open in Google Sheets, but I couldn't read its address "
            "from the browser. Click once on the sheet and ask me again."
        )
    file_id = m.group(1)
    tabs = re.findall(r"[#?&]gid=(\d+)", link)
    g = brain.connectors.google
    kind = "an Excel file open in Google Sheets" if office else "a Google Sheet"
    if not g.connected():
        return _offer(f"That's {kind}, and Google isn't connected, so I can't read it directly.", name, link, hwnd, query)
    if getattr(g, "expired", False):
        return _offer(f"That's {kind}, and your Google sign-in has run out, so I can't read it directly.", name, link, hwnd, query)
    if not office:
        try:
            title_, tab, rows = await g.sheet_table(file_id, int(tabs[-1]) if tabs else None, str(query.get("sheet") or ""))
        except OfficeInGoogle:
            office, kind = True, "an Excel file open in Google Sheets"
        except GoogleExpired:
            return _offer("That's a Google Sheet, and your Google sign-in has run out, so I can't read it directly.", name, link, hwnd, query)
        except ValueError as exc:  # no tab of that name
            return Source(note=f"ask_sheet: {exc} Try again with the right tab, or without one.")
        except Exception as exc:
            text = str(exc)
            if "one more OK" in text:
                return Source(say=text)
            if re.search(r"\b(403|404)\b", text):
                who = g._saved_email() or "the Google account I'm connected to"
                return _offer(f"That sheet is in a different Google account from {who}, so I can't read it directly.", name, link, hwnd, query)
            log.warning("couldn't read the Google Sheet on screen: %s", text[:200])
            return _offer("Google wouldn't give me that sheet's cells just now.", name, link, hwnd, query)
        else:
            path = _cache(brain) / f"{_safe(title_ or shown)}.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(rows)
            query.pop("sheet", None)  # the tab was chosen when its rows were fetched
            return Source(path, f"the {tab} tab of the Google Sheet {title_ or shown}")
    try:
        data = await g.drive_download(file_id)
    except Exception as exc:
        log.info("no Drive door to the Excel file open in Google Sheets: %s", str(exc)[:160])
        # They may have agreed to the download a moment ago, and asked again.
        fresh = await asyncio.to_thread(new_download, name, time.time() - FRESH_S)
        if fresh is not None:
            return Source(fresh, f"{fresh.name}, downloaded from Google Sheets")
        return _offer("That's an Excel file open in Google Sheets, which Google won't let me read directly.", name, link, hwnd, query)
    suffix = Path(name).suffix.lower()
    path = _cache(brain) / (_safe(Path(name).stem) + (suffix if suffix in opendoc.SHEETS else ".xlsx"))
    path.write_bytes(data)
    return Source(path, f"{name}, as it is in Google Drive now")


def _two(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 2 else names)


async def source(brain: Brain, said: str, query: dict[str, Any]) -> Source:
    """What to add up for this question. ``said``: the file the model named, if it named one."""
    if said.lower().startswith(("http://", "https://")):
        if _SHEET_LINK.search(said):
            return await from_google(brain, "", 0, query, said)
        return Source(note="ask_sheet: that is a link, and ask_sheet reads spreadsheets: a file on this PC, or the Google Sheet open in their browser (leave `file` out for that).")
    if said:
        path = Path(said).expanduser()
        if path.is_file():
            return Source(path, path.name)
        ctx = getattr(brain, "_ctx", None)
        process = str(getattr(getattr(ctx, "window", None), "process", "") or "")
        hits = await asyncio.to_thread(opendoc.resolve, path.name, brain, opendoc.saved_lately(brain, opendoc.SHEETS), opendoc.app_records(process))
        if len(hits) == 1 and hits[0].suffix.lower() in opendoc.SHEETS:
            return Source(hits[0], hits[0].name)
        # A name with no folder, or a path that is slightly off: the one they are looking at.
        found = await opendoc.find(brain, opendoc.SHEETS)
        if found is not None and (found.name.casefold() == path.name.casefold() or path.stem.casefold() in found.stem.casefold()):
            return Source(found, found.name)
        return Source(note=f"ask_sheet: there's no file at {said}. Leave `file` out for the sheet on screen, or find it with search_files.")
    path = await opendoc.find(brain, opendoc.SHEETS)
    if path is not None:
        return Source(path, path.name)
    seen = opendoc.last(brain)
    if seen.web:
        if "sheets" not in seen.web.lower():
            return Source(say="That's a Google Doc or deck, not a spreadsheet. Open the sheet you mean and ask me again.")
        ctx = getattr(brain, "_ctx", None)
        hwnd = int(getattr(getattr(ctx, "window", None), "hwnd", 0) or 0)
        return await from_google(brain, seen.web, hwnd, query)
    if seen.choices and seen.seen:  # one name, in more than one folder
        places = [Path(p).parent.name or str(Path(p).parent) for p in seen.choices[:3]]
        return Source(say=f"There's more than one file called {seen.seen} on this PC, in {_two(places)}. Which one is it?")
    if seen.choices:
        return Source(say=f"You have {_two(seen.choices[:4])} open, and I can't tell which one is in front. Which one do you mean?")
    if seen.seen:
        return Source(
            say=f"I can see {seen.seen} is open, but I can't find where it's saved on this PC. "
            "Tell me which folder it's in, and I'll read it from there."
        )
    old = await opendoc.locate(brain, (".xls", ".ods"))
    if old.path is not None or old.seen:
        name = old.path.name if old.path else old.seen
        return Source(say=f"{name} is in an older format I can't add up. Save it as .xlsx in the app, with File then Save As, and ask me again.")
    return Source(
        say="I can't tell which spreadsheet you mean: I don't see one open. Open it, or tell me its name, and ask again.",
        note="ask_sheet: I can't tell which spreadsheet they mean: none is open in a window on screen and no teammate saved one lately.",
    )


def unreadable(path: Path, exc: BaseException) -> str:
    """Why a file that was found could not be opened, and the one thing to do about it."""
    kind = type(exc).__name__
    if isinstance(exc, PermissionError):
        return f"I found {path.name}, but Windows won't let me open it while another program has it locked. Close it there, or save a copy, and ask again."
    if kind in ("BadZipFile", "InvalidFileException") or "encrypt" in str(exc).lower() or "password" in str(exc).lower():
        return f"I found {path.name}, but it won't open as an Excel file: it may have a password on it, or be damaged. Save an unprotected copy as .xlsx and ask again."
    if isinstance(exc, FileNotFoundError):
        return f"{path.name} was there a moment ago and isn't now. Save it again and ask me once more."
    return f"I found {path.name} but couldn't read it ({kind}). Save a copy as .xlsx from the app, with File then Save As, and ask again."


# ------------------------------------------------------------------ the download they agreed to
_YES = re.compile(
    r"(?i)\W*(?:(?:hey|ok|okay)\s+)?(?:pyxi\W+)?(?:yes|yeah|yep|yup|sure|ok|okay|please do|do it|go ahead|"
    r"go for it|download it|yes,? (?:please|do it|go ahead|download it))(?:\s+please)?\W*"
)


def offered(brain: Brain) -> dict[str, Any] | None:
    offer = getattr(brain, "_sheet_offer", None)
    if not offer or time.monotonic() - offer.get("at", 0.0) > OFFER_S:
        return None
    return offer


def export_link(link: str) -> str:
    m = _SHEET_LINK.search(link)
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=xlsx" if m else ""


async def _open_in_their_browser(brain: Brain, url: str, hwnd: int) -> bool:
    from pyxi import windows

    try:
        exe = windows.exe_of(hwnd) if hwnd else ""
        exe = exe if Path(exe).name.lower() in windows.BROWSER_FLAGS else windows.their_browser()
        if exe:
            await asyncio.to_thread(windows.open_in, exe, url, hwnd or None)
            return True
    except Exception:
        log.warning("couldn't open the download link in their browser", exc_info=True)
    await brain.hub.emit("action", kind="open_url", value=url)
    return True


async def answer(brain: Brain, path: Path, label: str, query: dict[str, Any]) -> tuple[str, bool]:
    """The answer from this file: on a card when there is a breakdown, and back as the text
    the model (or Pyxi itself) says, with whether a card went up. Raises what sheet_ask raises."""
    from pyxi.agents import sheet_ask

    got = await asyncio.to_thread(sheet_ask.ask, path, query)
    read = got.read.replace(path.name, label) if label and label != path.name else got.read
    if got.lines:
        # The cautions are in the body as before (an older card reads that), and on their
        # own as a list, beside the headline number, for the card that lays an answer out.
        await brain._notify(
            "sheet-answer", ok=True, title=got.headline, body=" ".join([*got.notes, read]), changes=got.lines,
            notes=list(got.notes), figure=got.figure,
        )  # fmt: skip
    return "\n".join([got.headline, *got.lines, *(f"Note: {n}" for n in got.notes), read]).strip(), bool(got.lines)


async def download_and_answer(brain: Brain, offer: dict[str, Any], wait_s: float = WAIT_S) -> None:
    """They said yes. The file comes out of their own browser, where they are signed in: first
    by Google's own download address for it (no mouse), and if nothing lands, through the
    File menu with the mouse (which asks on its Allow card). Then the question is answered."""
    from pyxi.agents import sheet_ask

    name, link, hwnd, query = offer["name"], offer["link"], int(offer.get("hwnd") or 0), dict(offer["query"])
    started = time.time() - 1
    brain._speak("Okay, downloading it.", record=False)
    await _open_in_their_browser(brain, export_link(link), hwnd)

    async def landed(seconds: float) -> Path | None:
        for _ in range(int(seconds / 0.5)):
            got = await asyncio.to_thread(new_download, name, started)
            if got is not None:
                await asyncio.sleep(0.5)  # the browser renames it into place as it finishes
                return got
            await asyncio.sleep(0.5)
        return None

    async def tell(path: Path | None) -> None:
        if path is None:
            await brain._notify(
                "sheet-answer",
                ok=False,
                title="The download didn't arrive",
                body="In Google Sheets choose File, then Download, then Microsoft Excel, and ask me again.",
                say=True,
            )
            return
        try:
            text, _ = await answer(brain, path, f"{path.name}, downloaded from Google Sheets", query)
        except sheet_ask.AskError as exc:
            await brain.say_line(f"I downloaded it, but {str(exc)[0].lower()}{str(exc)[1:]}", record=False)
            return
        except Exception as exc:
            await brain.say_line(unreadable(path, exc), record=False)
            return
        line = text.splitlines()[0]
        brain.history = [*brain.history[-11:], ("(you downloaded the sheet and answered from it)", line)]
        brain._spawn(brain._say_when_free(line))

    path = await landed(wait_s)
    if path is not None:
        await tell(path)
        return

    async def then(ok: bool) -> None:
        await tell(await landed(8) if ok else None)

    task = (
        f"In the Google Sheets tab showing {name}, open the File menu, choose Download, then "
        "Microsoft Excel (.xlsx). Done when the download has started. Change nothing in the sheet."
    )
    await brain._drive(task, hwnd or None, then=then)


async def agreed(brain: Brain, text: str) -> bool:
    """"Yes", said to "want me to download it and answer from the download?": done here, with
    no model call, so the question they asked is the one that gets answered."""
    offer = offered(brain)
    if offer is None or not _YES.fullmatch(text or ""):
        return False
    brain._sheet_offer = None
    await brain.hub.emit("user", text=text)
    brain.history = [*brain.history[-11:], (text, "Okay, downloading it.")]
    brain._spawn(download_and_answer(brain, offer))
    return True
