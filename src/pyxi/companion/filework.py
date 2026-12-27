"""The companion's file tools: hand conversions to Pixel and edits to Ledger, and (once the user
allows it) search and read their files. Kept out of brain.py; the brain calls :func:`handle`.

Everything here works on the files directly in the background. Nothing opens an app window or
moves the user's mouse.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pyxi import files_access
from pyxi.agents import written_from
from pyxi.agents.pixel import NEEDS_PASSWORD, OPERATIONS

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

FILE_TOOLS = {"convert_files", "edit_document", "search_files", "read_file"}

CONSENT_ACTION = "Let Pyxi search your files?"


OLD_OFFICE = {".doc", ".xls", ".ppt", ".rtf", ".odt", ".ods", ".odp"}


def _unreadable(tool: str, path: Path, exc: BaseException) -> str:
    """A file that could not be read, as a note the model can pass on: why in plain words
    and what they can do, never the error itself ("[Errno 13] Permission denied: 'C:\\...'")."""
    from pyxi import plainwords

    ext = path.suffix.lower()
    if ext in OLD_OFFICE and "can't read" in str(exc):
        # Not the end: saved in today's format, or as a PDF copy, it can be read.
        newer = ".xlsx" if ext in (".xls", ".ods") else ".pptx" if ext in (".ppt", ".odp") else ".docx"
        return (
            f"{tool}: {path.name} is an older kind of file ({ext}) that Pyxi can't read as it "
            f"is. Tell them in one short line: save it as {newer} from the app it opens in "
            "(File, Save As), or ask you for a PDF copy of it, and then ask again."
        )
    known = plainwords.explain(exc)
    why = known.line if known else plainwords.safe_line(
        str(exc), "It may be damaged, or open in another app.", 200
    )
    return (
        f"{tool}: couldn't read {path.name}. {why} Tell them that in one short line; don't "
        "guess at what the file says."
    )


def _paths(raw: Any) -> list[str]:
    items = raw if isinstance(raw, list) else [raw] if raw else []
    return [str(Path(str(f).strip().strip('"')).expanduser()) for f in items if str(f).strip()]


def _theirs(brain: Brain, files: list[str]) -> tuple[list[str], list[str]]:
    """(the files, Google links): a writer's draft in Pyxi's own folder is swapped for the copy
    they were given of it, which is the one they have open and mean."""
    jobs = getattr(getattr(brain, "jobs", None), "jobs", None) or {}
    given = {os.path.normcase(o): t for j in jobs.values() if (t := getattr(j, "theirs", None)) for o in j.outputs}
    out: list[str] = []
    links: list[str] = []
    for f in files:
        copies = given.get(os.path.normcase(f)) or []
        linked = [c for c in copies if c.startswith("https://")]
        links += linked
        if not linked:
            out += [c for c in copies if Path(c).is_file()] or [f]
    return list(dict.fromkeys(out)), list(dict.fromkeys(links))


# What the task calls the thing to change, for when several files of different kinds are open.
_KIND_WORDS = (
    ("excel", re.compile(r"(?i)\b(?:workbook|spreadsheet|worksheet|excel|sheet|formulas?|cells?)\b")),
    ("powerpoint", re.compile(r"(?i)\b(?:slides?|deck|presentation|powerpoint)\b")),
    ("word", re.compile(r"(?i)\b(?:word|document|letter|essay|report|paragraphs?)\b")),
)


def _kinds(app: str, task: str) -> tuple[str, ...]:
    """The kinds of file that can be meant: the app that was named, else the one kind the task
    speaks of. Live, 25 December: "in the open budget workbook", with a letter open in the tab
    beside it, was "which of the two?", and the mouse was asked for instead."""
    from pyxi.companion import opendoc

    app = _APP_WORDS.get(" ".join(app.lower().split()), " ".join(app.lower().split()))
    if app in opendoc.BY_APP:
        return opendoc.BY_APP[app]
    said = [kind for kind, words in _KIND_WORDS if words.search(task)]
    return opendoc.BY_APP[said[0]] if len(said) == 1 else opendoc.ALL


async def _emit_access(brain: Brain, access: files_access.FileAccess) -> None:
    await brain.hub.emit("file_access", **access.public())


async def consent(brain: Brain, paths: list[Path] | None = None) -> files_access.FileAccess | str:
    """File access if they allow it, or a note for the model saying why not. The card is shown
    once; after a "no", Pyxi asks for paths instead and points at Settings.

    ``paths``: the files it is for. When Pyxi made every one of them there is nothing to ask:
    the leave is for those files and no folder. Live, 24 December: "open the World War 2 quiz",
    made a minute before, asked to search all their folders."""
    data_dir = brain.settings.data_dir
    if paths:
        from pyxi.companion.opendoc import made_by_pyxi

        ours, wanted = set(made_by_pyxi(brain)), [Path(p).resolve() for p in paths]
        if all(p in ours for p in wanted):
            return files_access.FileAccess(True, [str(p) for p in wanted], True)
    access = files_access.load(data_dir)
    if access.enabled:
        return access
    if access.asked:
        return (
            "file search is off. Ask them for the file (they can drag it into the chat box or "
            "say where it is), and mention they can turn on 'Let Pyxi search my files' in Settings."
        )
    folders = ", ".join(Path(f).name for f in access.folders)
    ok = await brain.hub.request(
        "confirm",
        timeout=180,
        job_id="",
        agent="Pyxi",
        action=CONSENT_ACTION,
        reason=f"Only in {folders}. Pyxi finds files by name and reads them when you ask; "
        "nothing leaves this PC except what it reads for an answer. Change the folders or turn "
        "it off in Settings.",
    )
    if ok is None:  # they moved on, or never saw it: not a "no", so it can be asked again
        return "they didn't answer the card about searching their files. Leave it, or ask where the file is."
    access.asked = True
    access.enabled = bool(ok)
    files_access.save(data_dir, access)
    await _emit_access(brain, access)
    if not ok:
        return "they said no to file search. Ask them where the file is instead."
    return access


_GOOGLE_LINK = re.compile(r"/(spreadsheets|document|presentation)/d/[\w-]+")
_KIND = {"spreadsheets": "sheet", "document": "doc", "presentation": "deck"}
_NEW = {"sheet": "new sheet", "doc": "new doc", "deck": "new slides"}
_THIS = re.compile(r"(?i)^\W*(this|the open|the current|current|open|my open)\b")


_UNTITLED = re.compile(r"(?i)^\W*untitled (spreadsheet|document|presentation)\W*$")
_GOOGLE_TITLE = re.compile(r"(?i) - Google (Sheets|Docs|Slides)\b")


def _google_windows(brain: Brain) -> list[tuple[int, str]]:
    """Browser windows showing a Google Sheet or Doc, on any screen, the window under the mouse
    first, then front to back."""
    from pyxi import windows

    found = [(h, t) for h, t, _ in windows.open_windows() if _GOOGLE_TITLE.search(t)]
    w = brain._ctx.window if brain._ctx else None
    if w and w.hwnd:
        found = [(w.hwnd, w.title), *[(h, t) for h, t in found if h != w.hwnd]]
    return found


async def google_for_next(brain: Brain, then: Any) -> Any:
    """The Google Sheet, Doc or deck in front, for the documents teammate that comes second.

    Live, 5 December: "write a 250 word essay below it" with a Google Doc open. Quill wrote
    the essay and Ledger, handed only words, asked "Which file?". The file is the one on
    screen when they asked, so it is found now, while it is still in front."""
    if then is None or then.params.get("google") or getattr(brain, "registry", None) is None:
        return then
    agent = brain.registry.get(then.agent)
    if agent is None or agent.role != "documents":
        return then
    w = brain._ctx.window if getattr(brain, "_ctx", None) else None
    m = _GOOGLE_TITLE.search(str(getattr(w, "title", "") or ""))
    if not m:
        return then
    ref = {"sheets": "this sheet", "docs": "this doc", "slides": "this deck"}[m.group(1).lower()]
    link = await _open_google_file(brain, ref)
    if link and _GOOGLE_LINK.search(link):
        then.params = {**then.params, "google": [link]}
    return then


_NOT_WORDS = re.compile(r"(?i)\b(?:slides?|deck|presentation|powerpoint|pptx?|spreadsheet|excel|xlsx|workbook|sheets?)\b")


def writer_alone(brain: Brain, task: str, then: Any) -> tuple[str, Any]:
    """Quill's draft becomes a Word file by itself, so a second teammate to "make it a Word
    document" has no file to open. Live, 24 December: "write a 400 word essay in Word with an
    APA reference list" was written, then handed to Ledger, who asked "Which file?", and the
    essay was never seen. What the second one was to do goes into Quill's own task."""
    if then is None or then.params or getattr(brain, "registry", None) is None:
        return task, then
    agent = brain.registry.get(then.agent)
    if agent is None or agent.role != "documents" or _NOT_WORDS.search(then.task):
        return task, then
    return f"{task}\n\nHow it should be laid out: {then.task}", None


_WANTS_DOC = re.compile(r"(?i)\bgoogle docs?\b|docs\.new|\bin (?:a|the|this) (?:new )?doc\b")
_DOC_ID = re.compile(r"/document/d/([\w-]+)")
# "Create a presentation for this", "turn it into slides", "make a deck": a deck to make.
_MAKE_DECK = re.compile(
    r"(?i)\b(?:create|make|build|turn|put|design|prepare)\b[^.]{0,80}?\b(?:slides?|deck|presentation)\b"
)
_SHEET_ID = re.compile(r"/spreadsheets/d/([\w-]+)")


async def writer_with_google(brain: Brain, task: str, then: Any) -> tuple[str, Any]:
    """Quill (who reads and writes only files) given a Google Sheet to write from, or asked
    for the writing in a Google Doc: the sheet's cells go into its task, and Ledger takes the
    draft into the Doc.

    Live, 6 December: "open a Google Doc and write a report on the top five models in this
    data". Pyxi opened docs.new and handed Quill the sheet's link; Quill can't open links,
    said so, and wrote a text file from the task alone. The new Doc stayed empty, twice."""
    google = getattr(getattr(brain, "connectors", None), "google", None)
    if google is None or not google.connected() or getattr(google, "expired", False):
        return task, then
    if m := _SHEET_ID.search(task):
        try:
            meta = await google.sheets_meta(m.group(1))
            tabs = [s["properties"]["title"] for s in meta.get("sheets", [])][:3]
            ranges = [f"'{t}'!A1:Z200" for t in tabs]
            got = await google.sheets_values_batch(m.group(1), ranges)
            parts = []
            for t, rows in zip(tabs, got, strict=False):
                lines = [" | ".join(str(c) for c in row) for row in rows if any(str(c).strip() for c in row)]
                if lines:
                    parts.append(f"Tab '{t}':\n" + "\n".join(lines))
            if parts:
                task += (
                    "\n\nThe sheet's cells, read just now (use these figures exactly; this is "
                    "the data, there is nothing else to open):\n" + "\n\n".join(parts)
                )[:12000]
        except Exception as exc:
            log.info("writer: couldn't read the sheet for Quill: %s", type(exc).__name__)
    # The Doc they are asked about (its link in the task, or the one open in front): its text
    # goes into the task. Live, 17 December: "go through this statement of purpose and tell
    # me what problems it has" went to Quill as "Read the open Google Doc", Quill answered
    # "I can't open the Google Doc from here", and the review never came.
    read_doc = await _doc_for_writer(brain, google, task)
    if read_doc:
        task += (
            "\n\nThe Google Doc, read just now (its full text: this is the document, there is "
            "nothing else to open):\n" + read_doc
        )[:14000]
    asked = str(getattr(brain, "_user_text", "") or "")
    # Writing into a Doc is asked for in their words, or in a task that has no Doc to read:
    # a task that names the Doc it reads ("Read the open Google Doc") wants no new one.
    wants_doc = _WANTS_DOC.search(asked) or (not read_doc and _WANTS_DOC.search(task))
    if then is None and wants_doc and getattr(brain, "registry", None) is not None:
        from pyxi.agents.jobs import Handoff

        ledger = next((a for a in brain.registry.all() if a.role == "documents"), None)
        if ledger is not None:
            link = await _open_google_file(brain, "Untitled document")
            then = Handoff(
                agent=ledger.name,
                task=(
                    "Put the draft into the Google Doc as written: its title as the title, its "
                    "headings as headings, every paragraph and list, nothing added or left out."
                ),
                params={"google": [link if link and _GOOGLE_LINK.search(link) else "new doc"]},
            )
    return task, then


async def _doc_for_writer(brain: Brain, google: Any, task: str) -> str:
    """The text of the Google Doc a writer is given to read: the one linked in the task, or
    the one open in front when the task speaks of the document. '' when there is none."""
    ref = ""
    if m := _DOC_ID.search(task):
        ref = m.group(0)
    else:
        in_front = getattr(brain, "_google_in_front", None)
        if callable(in_front) and in_front() == "this doc" and re.search(
            r"(?i)\b(?:doc|document|statement|essay|letter|report|draft|text|this|it)\b", task
        ):
            ref = await _open_google_file(brain, "this doc")
    if not ref or "/document/" not in ref:
        return ""
    try:
        return str(await google.docs_read({"doc": ref}))
    except Exception as exc:
        log.info("writer: couldn't read the Doc for Quill: %s", type(exc).__name__)
        return ""


async def _deck_from_google(brain: Brain, sources: list[str], task: str) -> tuple[list[str], str]:
    """A deck asked for with only the Doc it is made from given as the Google file. Live, 17
    December: "create a presentation for this statement of purpose" went to Ledger with the
    Doc's link alone, so Ledger was in the Doc, could make no deck there, and failed in a
    second while Pyxi said the deck would open when ready. The Doc's text goes into the task,
    and the deck is the blank one just opened (slides.new) or a new one."""
    google = brain.connectors.google
    texts, title = [], ""
    for src in sources:
        if "/document/" not in src:
            continue
        try:
            text = str(await google.docs_read({"doc": src}))
        except Exception as exc:
            log.info("deck: couldn't read the Doc: %s", type(exc).__name__)
            continue
        texts.append(text)
        if not title and (m := re.match(r"Google Doc '([^']+)'", text)):
            title = m.group(1)
    if texts:
        task += (
            "\n\nMake the deck from this, and nothing else (read just now; there is nothing "
            "else to open):\n" + "\n\n".join(texts)
        )[:14000]
    opened = any(
        c.get("tool") == "quick_action" and "slides.new" in str((c.get("arguments") or {}).get("value", ""))
        for c in getattr(brain, "_calls", []) or []
    )
    target = await _open_google_file(brain, "this deck") if opened else ""
    if not target or "/presentation/" not in target:
        target = f"new slides: {title or 'Presentation'}"
    return [target], task


async def _open_google_file(brain: Brain, ref: str) -> str:
    """'this sheet', 'Untitled spreadsheet': the Sheet or Doc open in their browser, by its real
    link from the address bar. A name alone fails for a new file (they're all called Untitled:
    one evening Ledger edited the morning's 'Untitled spreadsheet' instead of the blank one on
    screen) and the screen shows the link cut short. Any screen counts, not just the one under
    the mouse. Returns "" for an Untitled file that isn't open anywhere: never guess by name."""
    if _GOOGLE_LINK.search(ref) or ref.lower().startswith("new "):
        return ref
    from pyxi.screen import uia

    want = ref.strip().lower()
    generic = bool(_THIS.match(ref)) or not want
    kind = (
        "Docs"
        if re.search(r"(?i)\bdoc", ref)
        else "Sheets"
        if re.search(r"(?i)sheet|spreadsheet", ref)
        else "Slides"
        if re.search(r"(?i)slide|deck|presentation", ref)
        else ""
    )
    for hwnd, title in _google_windows(brain):
        t = title.lower()
        if kind and f"google {kind.lower()}" not in t and _GOOGLE_TITLE.search(title):
            continue  # a Doc when they said sheet (a window whose title doesn't say is still tried)
        if generic or (want and want in t):
            url = await asyncio.to_thread(uia.browser_url, hwnd)
            if url and _GOOGLE_LINK.search(url):
                return url
    if generic:
        # "This sheet", and no window gave up its link (the address bar can't always be read):
        # the file Ledger made or edited a moment ago is the one they mean. Live: Ledger made
        # a new sheet, and the next request, "make the header bold" on "this sheet", ended
        # "I couldn't find a Google Sheet called 'this sheet'".
        return _just_worked_on(brain, kind)
    return "" if _UNTITLED.match(ref) else ref


_RECENT_S = 30 * 60  # how long "this sheet" still means the file Ledger last touched
_KIND_IN_LINK = {"Sheets": "spreadsheets", "Docs": "document", "Slides": "presentation"}


def _just_worked_on(brain: Brain, kind: str) -> str:
    """The link of the Google file Ledger last made or edited, if that was recent ('' if not).
    ``kind``: 'Sheets', 'Docs', 'Slides', or '' for whichever was last."""
    now = time.time()
    for job in reversed(brain.jobs.recent(12)):
        if job.agent_name != "Ledger" or job.status != "done":
            continue
        if job.ended_at is None or now - job.ended_at > _RECENT_S:
            continue
        for m in re.finditer(r"https://docs\.google\.com/(spreadsheets|document|presentation)/d/[\w-]+", job.summary or ""):
            if not kind or m.group(1) == _KIND_IN_LINK.get(kind):
                return m.group(0) + "/edit"
    return ""


# Ledger can't open the file, but the file is open in front of them: cells can still go in.
_PASTE_INSTEAD = (
    " BUT if what they asked for is cells put in (data, rows, a table, an empty table of some "
    "size), don't stop or offer anything: call paste_table now, which pastes it into the file "
    "that's open in front of them whatever account it's in."
)

_SAMPLE = re.compile(r"(?i)\b(sample|example|dummy|made[- ]up|fake|test|demo|practice)\b")
# A file named only by pointing at it: "this sheet", "the open spreadsheet", "current doc".
_VAGUE = re.compile(
    r"(?i)(?:this|that|the|my|current|open)(?:\s+(?:open|current|active|one))?\s*"
    r"(?:sheet|spreadsheet|workbook|file|doc|document|deck|presentation|slides|table)?s?"
)


async def _reachable(brain: Brain, ref: str) -> bool:
    """Can the connected Google account open this link? A Sheet open in their browser may
    belong to another of their Google accounts, and Google then says only "The caller does
    not have permission"."""
    m = _GOOGLE_LINK.search(ref)
    if not m:
        return True  # a name or "new sheet:": Ledger finds or makes it in the connected account
    from pyxi.connectors.google import OfficeInGoogle

    file_id = ref[m.start() :].split("/")[3]
    g = brain.connectors.google
    try:
        if m.group(1) == "spreadsheets":
            await g.sheets_meta(file_id)
        elif m.group(1) == "presentation":
            await g._api(
                "GET",
                f"https://slides.googleapis.com/v1/presentations/{file_id}",
                params={"fields": "title"},
            )
        else:
            await g._api("GET", f"https://docs.googleapis.com/v1/documents/{file_id}", params={"fields": "title"})
    except OfficeInGoogle:
        raise  # an Excel, Word or PowerPoint file in Google's editor: said before any job starts
    except Exception as exc:
        return not re.search(r"\b(403|404)\b", str(exc))
    return True


_APP_WORDS = {"ppt": "powerpoint", "power point": "powerpoint", "slides": "powerpoint", "xl": "excel"}


async def _open_app(brain: Brain, app: str) -> tuple[dict[str, Any] | None, str | None]:
    """The document open in Excel, Word or PowerPoint, for a direct edit: (what the job needs,
    None), or (None, a note for the model) when the app can't be reached right now, or
    (None, None) when no such app was named and none is in front.

    The look changes nothing and comes back within three seconds whatever the app is doing."""
    from pyxi import windows
    from pyxi.agents import ledger_live
    from pyxi.screen.context import WindowInfo

    app = " ".join(app.lower().split())
    app = _APP_WORDS.get(app, app)
    w = brain._ctx.window if brain._ctx else None
    front = ledger_live.app_of(w.process) if w else ""
    if not app:
        app = front  # they're looking at it, and named no file
    if not app:
        return None, None
    if app not in ledger_live.APPS:
        return None, "edit_document: app is excel, word or powerpoint."
    label = ledger_live.APPS[app]["label"]
    hwnd, title, exe = (w.hwnd, w.title, w.process) if w and front == app else (0, "", "")
    if not hwnd:  # named, not in front: its topmost window
        for h, t, e in await asyncio.to_thread(windows.open_windows):
            if ledger_live.app_of(e) == app:
                hwnd, title, exe = h, t, e
                break
    is_excluded = getattr(brain.screen, "is_excluded", None)
    if is_excluded and title and is_excluded(WindowInfo(title, exe)):
        return None, f"edit_document: that {label} window is one of their private apps, so Pyxi leaves it alone."
    why, name = await asyncio.to_thread(ledger_live.probe, app, hwnd or None)
    if why:
        return None, (
            f"edit_document: {why} So Pyxi can't change it directly right now. If {label} is open "
            "on their screen, do this with use_computer now through the app's own menus (or "
            "paste_table when it's only cells to put in), and don't mention this note; if it "
            f"isn't open, say in one short line that there's nothing open in {label}."
        )
    return {"app": app, "hwnd": int(hwnd or 0), "name": name, "label": label}, None


async def _open_when_done(brain: Brain, job_id: str) -> None:
    """A sheet or doc Pyxi made (asked for, or because the open one was out of reach): put it
    on their screen when it's ready."""
    try:
        job = await brain.jobs.wait(job_id)
    except KeyError:
        return  # no such job (it was never started): nothing to open
    data = job.data if isinstance(job.data, dict) else {}
    links = data.get("links") or []
    if job.status == "done" and links:
        await brain._quick_action("open_url", links[0])
    elif job.status == "done" and job.params.get("new") and job.outputs:
        # A workbook Ledger built from nothing: it opens in Excel (or whatever opens .xlsx).
        try:
            await asyncio.to_thread(open_path, Path(job.outputs[0]))
        except OSError:  # no app for it: the notice still has the file and its Open button
            pass


def open_path(path: Path) -> None:
    """Open a file in its usual app (Excel for a workbook). Replaced in tests."""
    import os

    os.startfile(str(path))  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------- one job, then another
# Words that say a second teammate works on the first one's result.
_AFTER = (
    r"(?:and then|then|after that|afterwards?|next|"
    r"once (?:that|it|she|he|they)(?:'s| is| has|'ve| are)? (?:done|finished|through)|"
    r"when (?:that|it)(?:'s| is) (?:done|ready))"
)


# A second step filled in only to say there is none.
_NO_TASK = re.compile(
    r"(?i)\W*(?:none|n/?a|nothing|no(?:t)? (?:further|more|other|additional|second|next|needed|required|task|action|step|work)\w*)\b"
)


def promised_next(spoken: str, starting: str, names: list[str]) -> str:
    """The teammate a spoken line says will take the result next, or "".

    Live, 13 November: "Pixel's turning your statement into Word first, then Quill gets the
    grammar". Pixel finished in 3.7 seconds, no Quill job was ever started, and nothing said
    so: the model had promised the second step and passed only the first."""
    for name in names:
        if not name or name.lower() == starting.lower():
            continue
        n = re.escape(name)
        if (
            re.search(rf"(?i)\b{_AFTER}\b[^.!?\n]{{0,60}}\b{n}\b", spoken)
            or re.search(rf"(?i)\b{n}\b[^.!?\n]{{0,60}}\b(?:after(?:wards)?|next|then)\b", spoken)
            or re.search(rf"(?i)\bfirst\b[^.!?\n]{{0,80}}\b{n}\b", spoken)
            or re.search(
                rf"(?i)\b(?:hand(?:s|ing)?|pass(?:es|ing)?|send(?:s|ing)?|giv(?:e|es|ing))\s+"
                rf"(?:it|that|them|the \w+)\s+(?:on |over |off )?to\s+{n}\b",
                spoken,
            )
        ):
            return name
    return ""


def handoff(brain: Brain, tool: str, starting: str, args: dict[str, Any]) -> tuple[Any, str | None]:
    """The ``then`` of a call that starts a teammate: (the hand-off or None, a note that sends
    the call back to the model or None).

    The call goes back, once a turn, when the line Pyxi is saying promises a second teammate
    and the call names none. A teammate that doesn't exist is said too: it used to be dropped
    without a word, which is the same broken promise."""
    from pyxi.agents.jobs import Handoff

    who = str(args.get("then_agent") or "").strip()
    if who.lower() in ("none", "null", "nobody", "no one", "n/a", "-"):
        who = ""  # nobody: the field was filled in all the same
    if getattr(brain, "registry", None) is None:
        return None, None
    if who:
        agent = brain.registry.get(who)
        if agent is None or agent.role == "companion":
            names = ", ".join(a.name for a in brain.registry.all() if a.role != "companion")
            return None, f"{tool}: there's no teammate called {who!r} for then_agent. The team: {names}."
        what = str(args.get("then_task") or "").strip()
        if _NO_TASK.match(what):
            # Live, 24 December: then_agent Pixel, "Nothing further needed; the redesigned deck is
            # ready", and what they saw last was "Pixel couldn't finish".
            return None, None
        return Handoff(agent=who, task=what or "Use the result."), None
    calls = getattr(brain, "_calls", None)
    if calls is not None and getattr(brain, "_handoff_sent_back", None) is calls:
        return None, None  # said once this turn already: the call goes ahead as it is
    spoken = " ".join([*getattr(brain, "_said", []), getattr(brain, "_round_say", "") or ""])
    names = [a.name for a in brain.registry.all() if a.role != "companion"]
    promised = promised_next(spoken, starting, names)
    if not promised:
        return None, None
    for call in calls or []:  # started in this same turn: the promise is kept another way
        a = call.get("arguments") or {}
        if promised.lower() in (str(a.get("agent", "")).lower(), str(a.get("then_agent", "")).lower()):
            return None, None
    brain._handoff_sent_back = calls
    return None, (
        f"{tool}: not started yet. You are telling them {promised} takes it next, but this call "
        f"has no then_agent, so {promised} would never start and nobody would tell them. Call "
        f'{tool} again now with then_agent "{promised}" and then_task (what {promised} does with '
        "the result, in full: the new file is handed over by itself). Or, when one teammate can "
        "do the whole thing (Quill fixes the grammar of a PDF and returns a Word file on its "
        "own), start only that one. No new line of your own first."
    )


def _same_file(brain: Brain, task: str) -> bool | None:
    """Did they ask for the change in the file itself ("on this file, not a separate file")?
    True, False (a copy, or the original left alone), or None when nobody said. Their own
    words this turn come first; the task written from them, when their words don't say."""
    from pyxi.agents import ledger_inplace

    own = ledger_inplace.wish(str(getattr(brain, "_user_text", "") or ""))
    return own if own is not None else ledger_inplace.wish(task)


def _original(brain: Brain, path: Path) -> Path:
    """The file a copy of Ledger's was made from (the path itself for any other file)."""
    from pyxi.agents import ledger_inplace

    jobs = getattr(getattr(brain, "jobs", None), "jobs", None) or {}
    return ledger_inplace.original_of(path, list(jobs.values()))


def _same_file_started(job: Any, names: list[str]) -> str:
    return (
        f"Started {job.id}: {job.agent_name} is changing {', '.join(names[:3])} itself, not a "
        "copy, as they asked. A copy of how it is now goes into Pyxi's backups first. If an app "
        "has the file locked, the change goes into a copy instead and the result says so. Say "
        "one short line that names the job and promises neither; they're told when it's done."
    )


def _just_made(brain: Brain, drafts_only: bool = False) -> tuple[list[str], str]:
    """The files the last finished job made, if that was recent, and where a new file from
    them should be saved ("" for beside them). A writer's draft comes under a real name."""
    from pyxi.agents.jobs import named_draft
    from pyxi.agents.pixel_common import pyxi_folder

    now = time.time()
    for job in reversed(brain.jobs.recent(12)):
        if job.status != "done" or job.ended_at is None or now - job.ended_at > _RECENT_S:
            continue
        if draft := named_draft(job):
            return [str(draft)], str(pyxi_folder())
        made = [o for o in job.outputs if Path(o).is_file()]
        if made:
            return ([], "") if drafts_only else (made, "")
    return [], ""


_NEW_FILE = re.compile(
    r"(?i)^\s*new\s+(xlsx|excel(?: file| workbook)?|workbook|spreadsheet|pptx|ppt|"
    r"powerpoint(?: file| deck| presentation)?|deck|presentation|slides?|slide deck)"
    r"\s*[:\-]\s*(.+?)\s*$"
)
# "new docx: Garden Party": a letter, an invitation, a report to write. Words are Quill's.
_NEW_DOC = re.compile(
    r"(?i)^\s*new\s+(?:docx?|word(?: file| document| doc)?|document|letter|report)\s*[:\-]\s*(.+?)\s*$"
)
# Something to keep and use, not an idea to be shown. Live, 24 December: "make a weekly schedule for
# me" was drawn as one weekday's timeline, gone with the next card.
_KEEPSAKE = re.compile(
    r"(?i)\b(?:make|create|build|write|prepare|set up|put together|give|plan|need|want|do)\b[^.?!\n]{0,60}?"
    r"\b(schedule|time ?table|planner|rota|roster|tracker|budget|check ?list|shopping list|meal plan|calendar|log ?sheet)s?\b"
)
_AS_A_PICTURE = re.compile(r"(?i)\b(?:draw|diagram|sketch|picture|chart|graph|explain|show me (?:how|what|why)|how (?:do|does|to)|what is)\b")


def a_file_not_a_drawing(words: str) -> str:
    """What they want made and kept ("schedule"), when the words ask for that and not a picture."""
    m = _KEEPSAKE.search(words)
    return m[1].lower() if m and not _AS_A_PICTURE.search(words) else ""


_DECK_WORD = re.compile(r"(?i)^(pptx?|powerpoint|deck|presentation|slide)")


_NEW_GOOGLE = re.compile(r"(?i)^\s*new\s+(?:google\s+)?(sheet|spreadsheet|doc|document|slides?|deck|presentation)s?\s*[:\-]\s*(.+?)\s*$")


def _new_on_this_pc(brain: Brain, args: dict[str, Any], given: list[Any]) -> tuple[dict[str, Any], list[Any]]:
    """A new Google file for somebody with no Google connected, who never said Google, is made
    on this PC instead. Live, 24 December: "make me a study timetable" was turned away with
    "connect Google first" and they got no timetable."""
    raw = args.get("google")
    google = [str(g) for g in (raw if isinstance(raw, list) else [raw]) if g and str(g).strip()]
    made = [_NEW_GOOGLE.match(g) for g in google]
    if not made or not all(made) or given:
        return args, given
    said = str(getattr(brain, "_user_text", "") or "")
    if re.search(r"(?i)\b(?:google|drive|gsheets?|gdocs?)\b", said) or brain.connectors.google.connected():
        return args, given
    kinds = {"she": "xlsx", "spr": "xlsx", "doc": "docx"}
    files = [f"new {kinds.get(m.group(1).lower()[:3], 'pptx')}: {m.group(2)}" for m in made if m]
    return {**args, "google": [], "files": files}, files


_NEW_BY_WORDS = re.compile(
    r"(?i)^\W*(?:create|build|make|start|set up|write|draft|prepare)\s+(?:(?:me|us|them|\w+)\s+)?an?\s+(?P<new>(?:brand[- ]?)?new\s+)?(?P<name>(?:(?!for\b|from\b|of\b|in\b|with\b|and\b|to\b)[\w&'-]+\s+){0,6}?)"
    r"(?P<kind>workbook|spreadsheet|excel(?: file)?|xlsx|power ?point|presentation|slide deck|deck|word (?:document|file|doc)|document)\b(?P<rest>[^\n]{0,120})"
)
# "Make a habit tracker for May 2027 as a new Excel workbook."
_AS_NEW = re.compile(
    r"(?i)^\W*(?:create|build|make|set up|prepare)\s+(?:an?\s+|the\s+)?(?P<name>[^\n.;:]{3,70}?)\s+(?:as|in)\s+an?\s+(?P<new>new\s+)(?P<kind>(?:excel\s+)?(?:workbook|spreadsheet|file)|xlsx|power ?point|presentation|slide deck|deck|word (?:document|file|doc))\b(?P<rest>[^\n]{0,120})"
)
_TITLED = re.compile(r"""(?i)\b(?:titled|called|named|title[d:]*)\s*[:]?\s*["'\u201c\u2018]([^"\u201d\n]{2,80}?)["'\u201d\u2019](?=\W|$)""")


def _new_by_its_words(task: str) -> list[str]:
    """"Create a new Excel workbook titled "Weekly Meal Plan" ..." with no file given: that is the
    new file's own entry. Live, 24 December, the workbook open from the job before was taken for
    it, and "make me a meal plan" ended "the files Ledger has open are a packing checklist"."""
    m = _AS_NEW.match(task) or _NEW_BY_WORDS.match(task)
    if not m or not (m["new"] or _TITLED.search(m["rest"])):
        return []
    kind = m["kind"].lower()
    ext = "pptx" if re.search(r"power|presentation|deck", kind) else "docx" if re.search(r"word|document", kind) else "xlsx"
    named = _TITLED.search(m["rest"])
    title = named[1] if named else re.sub(r"(?i)\b(?:new|excel|word|blank|simple)\b", " ", m["name"])
    title = re.sub(r"[\\/:*?\"<>|]+", " ", re.sub(r"(?i)\.(?:xlsx|docx|pptx)$", "", title))
    title = " ".join(title.split())
    return [f"new {ext}: {title[:1].upper()}{title[1:]}"] if title else []


def comparing_now(brain: Brain) -> bool:
    """Has this turn's comparison gone to Quill already (compare_files)?"""
    sent = getattr(brain, "_compare_sent", None)
    return bool(sent) and sent == getattr(brain, "_turn_id", "")


_ONLY_LOOKED = {
    "say", "search_files", "read_file", "web_search", "read_page", "look_again", "look_closer", "recall_memories",
    "recall_screen", "get_activity", "weather", "show_file", "more_tools", "remember",
}  # fmt: skip


def nobody_started(brain: Brain) -> str:
    """The teammate this turn's words say is at work when nobody was started, "" otherwise.
    Live, 24 December: "Quill's on the two quotes now", and Quill had never been asked."""
    from pyxi.voice import split_sentences

    if getattr(brain, "registry", None) is None or any(c.get("tool") not in _ONLY_LOOKED for c in getattr(brain, "_calls", None) or []):
        return ""
    jobs = getattr(brain, "jobs", None)
    busy = {j.agent_name.lower() for j in (*jobs.active(), *(j for j in jobs.recent() if time.time() - j.created_at < 120))} if jobs else set()
    for a in brain.registry.all():
        if a.role == "companion" or a.name.lower() in busy:
            continue
        at_work = re.compile(rf"(?i)\b{re.escape(a.name)}(?:['\u2019]s| is| has)\b(?: \w+){{0,2}}? (?:on (?:it|this|that|the|your|both)|got (?:it|this)|(?!going|nothing|missing)\w{{3,}}ing)\b")
        if any(at_work.search(s) and not s.rstrip().endswith("?") for said in getattr(brain, "_said", None) or [] for s in split_sentences(said)):
            return str(a.name)
    return ""


async def compare_files(brain: Brain, opening: str) -> str:
    """The comparison, started here: asked to hand it on, the model said it had and didn't."""
    two = await asyncio.to_thread(_to_compare, brain, opening)
    if not two or comparing_now(brain):
        return ""
    brain._compare_sent = getattr(brain, "_turn_id", "")  # type: ignore[attr-defined]
    await brain.jobs.start("quill", str(brain._user_text), files=two)
    away = await asyncio.to_thread(files_access.elsewhere, str(brain._user_text), two, files_access.load(brain.settings.data_dir))
    where = f" They aren't in {away}, as they said, but in {Path(two[0]).parent.name}: say that too." if away else ""
    return (
        f"read_file: Quill has been started on comparing {' and '.join(Path(f).name for f in two)}, and the answer "
        f"comes to them on a card of its own. Say one short line that Quill is on it, and no figure or answer of your own.{where}"
    )


def _to_compare(brain: Brain, opening: str = "") -> list[str]:
    """Two files of theirs to compare are read together by Quill, who thinks it through and
    leaves a table. Live, 24 December: "which quote is the better deal over two years" was
    answered on the spot, $300 out: the first year of hosting was included."""
    from pyxi.agents.jobs import _COMPARES
    from pyxi.companion import named_files

    words = str(getattr(brain, "_user_text", "") or "")
    if not _COMPARES.search(words) or getattr(brain, "registry", None) is None or comparing_now(brain):
        return []
    # The files they named, or, when the names can't be told from the words around them ("compare
    # quote Brightline.docx and ..."), the ones being opened one after the other to compare.
    opened = [str((c.get("arguments") or {}).get("path") or "") for c in getattr(brain, "_calls", None) or [] if c.get("tool") == "read_file"]
    papers = {".docx", ".pdf", ".txt", ".md"}
    named = [f for f in named_files.find(brain, words) if Path(f).suffix.lower() in papers]
    read = [f for f in dict.fromkeys([*opened, opening]) if Path(f).suffix.lower() in papers and Path(f).is_file()]
    two = named if len(named) >= 2 else read
    return two if len(two) >= 2 else []


_SUMS_FILES = {".xlsx", ".xlsm", ".csv"}
_INVOICE = re.compile(r"(?i)\b(?:invoice|quote|quotation|estimate|receipt)\b")
_IN_WORDS = re.compile(r"(?i)\b(?:word|docx?|google docs?)\b")


def _new_kind(ref: str) -> str:
    """'new pptx: Tea' is a deck to build, 'new xlsx: Budget' a workbook."""
    m = _NEW_FILE.match(ref)
    return "pptx" if m and _DECK_WORD.match(m.group(1)) else "xlsx"


_DECK = r"(?:presentation|slide ?show|slide deck|slides?(?! \d)|(?:pitch )?deck|power ?point|pptx)\b"
_DECK_MADE = re.compile(
    r"(?i)\b(?:make|create|build|prepare|put together|do|need|want|give|draft|design)\b(?:\s+(?:me|us))?\s+"
    rf"(?:(?!(?:for|in|on|to|of|from|with|into|and)\b)[\w'-]+\s+){{0,5}}{_DECK}"
    rf"|\b(?:turn|make|convert|put|change)\b[^.?!]{{1,80}}?\binto\s+(?:(?!(?:my|the|this|that)\b)[\w'-]+\s+){{0,4}}{_DECK}"
)
_DECK_EDITED = re.compile(rf"(?i)\b(?:my|the|this|that|these|those|existing|current|open)\s+(?:(?!(?:in|into|to|as|out|for)\b)[\w'-]+\s+){{0,2}}{_DECK}")


def a_deck_from(files: list[str], said: str, task: str) -> bool:
    """Do their own words ask for a new presentation made from these files (none of them a deck)?"""
    from pyxi.agents import deck_build

    kinds = {Path(f).suffix.lower() for f in files}
    if not kinds or kinds & {".pptx", ".ppt"} or not kinds <= set(deck_build.SOURCE_EXTS):
        return False
    return bool(_DECK_MADE.search(said) and re.search(_DECK, task, re.I)) and not _DECK_EDITED.search(said)


def _deck_not_ready(task: str, new: list[str], files: list[str], google: Any) -> str:
    """Why a new deck can't be started as asked ("" when it can): said to the model, which
    asks them or calls again."""
    from pyxi.agents import deck_build

    if len(new) > 1 or google:
        return (
            "edit_document: a new deck is made on its own: one 'new pptx: <title>' in files, "
            "with the files it is made from beside it if there are any, and nothing in google."
        )
    odd = [Path(f).name for f in files if Path(f).suffix.lower() not in deck_build.SOURCE_EXTS]
    if odd:
        return (
            f"edit_document: a deck can be made from Word, PDF, text, Markdown, Excel and CSV "
            f"files, not {', '.join(odd[:3])}. Tell them in one short line (Pixel can turn "
            "most files into a PDF first)."
        )
    if not files and not deck_build.has_topic(task, new[0] if new else ""):
        return (
            "edit_document: not started. They haven't said what the deck is about, and a deck "
            "about nothing would be made up. Ask them in one short line what it is about (or "
            "which file to make it from), then call again with their answer in the task."
        )
    return ""


# A blank new Google file, by its address.
_BLANK_FILE = re.compile(
    r"(?i)^(?:https?://)?(?:www\.)?(?:(docs?|sheets?|slides?)\.new\b"
    r"|docs\.google\.com/(document|spreadsheets|presentation)/(?:u/\d+/)?create\b)"
)
_BLANK_KIND = {"doc": "doc", "sheet": "sheet", "slide": "slides", "document": "doc", "spreadsheet": "sheet", "presentation": "slides"}
_BLANK_ASKED = re.compile(
    r"(?i)\b(?:new|blank|empty|fresh|open|start|another)\b"
    # "make me a Google Doc": the file itself is what they asked for
    r"|\b(?:make|create|get|give|need|want)\b(?: me| us)? (?:an?|one)(?: google)? "
    r"(?:docs?|document|sheets?|spreadsheet|slides|deck|presentation)\b(?! (?:of|with|for|about|that|called|titled))"
)
# The file's own name ("a new Google Doc called Meeting Notes"), not a heading's in it.
_NAMED = re.compile(
    r"(?i)\b(?:docs?|document|sheets?|spreadsheet|slides|deck|presentation|file)\s+"
    r"(?:called|named|titled)\s+[\"']?([^\"'.,?!]{1,80})"
)
_WORK_ASKED = re.compile(
    r"(?i)\b(make|create|add|write|put|insert|type|fill|draft|build|total|sum|chart|format|list)\b"
)


def is_blank_file(url: str) -> bool:
    """Is this the address that makes a new, empty Google Doc, Sheet or deck?"""
    return _BLANK_FILE.match((url or "").strip()) is not None


def blank_for_work(url: str, asked: str) -> str | None:
    """The note back when a blank new Google Doc, Sheet or deck is being opened by its address
    for a request that asked for work in one and never for a blank one: else None.

    Live, 1 December: "In Google Docs, make a heading called Weekly Report", with no Doc
    open. Pyxi opened docs.new itself and went on with the mouse in the empty tab (or
    stopped at "opening a blank Google Doc"). Ledger makes the file, does the work in it and
    puts it on screen, in one call. Their own "open a new doc" opens one as it always did."""
    m = _BLANK_FILE.match(url.strip())
    if not m or not asked.strip():
        return None
    kind = _BLANK_KIND[(m.group(1) or m.group(2)).lower().rstrip("s")]
    if named := _NAMED.search(asked):
        # Live, 5 December: "make a new Google Doc called Meeting Notes" opened docs.new, and
        # the rename after it failed: Google lets Pyxi rename only the files it made itself.
        title = named.group(1).strip(" .\"'")[:80]
        return (
            f"open_url: not opened. A blank tab would be an Untitled {kind} that Pyxi can't name. "
            f'Call edit_document now with google ["new {kind}: {title}"] and their request as '
            "the task: that makes the file under that name in their Drive and opens it. Say "
            "one short line that names it."
        )
    if _BLANK_ASKED.search(asked) or not _WORK_ASKED.search(asked):
        return None
    return (
        f"open_url: not opened. They asked for work in a Google {kind} file, not for a blank "
        "one, and an empty tab would only leave that work to the mouse. Call edit_document "
        f'now with their whole request as the task: google ["this {"deck" if kind == "slides" else kind}"] '
        f'when theirs is open on screen, else ["new {kind}: <a title>"], which makes the '
        "file, does the work in it and opens it. Never use_computer for this, and say one "
        "short line that names the job."
    )


# A table kept as text: Pixel makes it a workbook (csv_to_excel), Ledger cannot open it.
_TABLE_TEXT = {".csv", ".tsv"}
# Words that ask for more than the conversion: work in the cells, which is Ledger's.
_EDIT_ASKED = re.compile(
    r"(?i)\b(add|totals?|sum|subtotals?|averages?|charts?|graphs?|pivots?|sort(?:ed)?|filters?|"
    r"format(?:ted|ting)?|colou?rs?|bold|highlight|remove|delete|clean(?: up)?|dedupe|"
    r"duplicates?|formulas?|rename|freeze|fill in|widths?|merge|tabs?)\b"
)


_SITE = re.compile(r"(?i)\b(?:https?://)?((?:[a-z0-9-]+\.)+(?:com|ai|org|net|io|co|dev|info|gov|edu))\b")
# A source named, not addressed: "use the club tables from Wikipedia", "per ESPN's standings".
_NAMED_SOURCE = re.compile(
    r"\b(?:from|per|according to|via|using|off|on)\s+(?:the\s+)?"
    r"(Wikipedia|[A-Z][\w&.-]+(?:\s[A-Z][\w&.-]+)?)(?:'s)?\s+"
    r"(?:tables?|pages?|site|website|list|data|figures|stats|statistics|leaderboard|rankings|article|standings)\b"
    r"|\b(?:from|per|according to|via|on)\s+(Wikipedia)\b"
)
_FIGURE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w])")
_FROM_THE_WEB = re.compile(
    r"(?i)\b(?:from|per|according to|based on|using) (?:these |the |this )?(?:sources?|sites?|websites?|pages?)\b|"
    r"\bsources?\b|\bleaderboard|\brankings?\b|\bstandings\b|\bas of \d|\b(?:from|per|according to|on) [\w-]+\.(?:com|ai|org|net|io)\b"
)


SOURCES_CHARS = 48000  # two players' whole careers on Wikipedia: about 34,000


_ADDS_CONTENT = re.compile(
    r"(?i)\b(?:add|adds|adding|fill|build|create|write|put|insert|paste|table|list|data|figures?|"
    r"stats|statistics|report|summar\w*|rows? (?:for|of|with)|from (?:the|that|this|it))\b"
)


def _read_this_turn(brain: Brain, task: str = "") -> str:
    """What Pyxi read for this, word for word, for Ledger: web pages, Wikipedia's tables,
    their own browser tab, a shop's listing, the screen. This turn's first, then the last
    turns' while still fresh (the question is often one turn, "put that in a sheet" the next).

    Live, 6 December: two footballers' careers. Wikipedia's season-by-season tables were
    read in full, but the task told Ledger to "use the club tables from Wikipedia", which
    Ledger can't open: every season came out as zeros. What was read now goes with the task,
    so the figures come from the source, not from the model's retelling of it."""
    from pyxi.companion import pages

    got = [r for r in pages.reads(brain) if r.text.strip()]
    if not got and _ADDS_CONTENT.search(task):
        # Nothing read this turn: the last turns' reads, for a task that adds content (never
        # for "make the header bold", which they would only clutter).
        got = [r for r in pages.recent_reads(brain) if r.text.strip()]
    if not got:
        return ""
    # Tables first (they hold the figures), then newest first.
    got.sort(key=lambda r: r.how != "tables")
    parts = [f"From {r.url or r.how}:\n{r.text.strip()}" for r in got]
    return (
        "\n\nWhat Pyxi read for this, word for word (every figure comes from here, row by row "
        "and season by season as it is given; a figure that is here is never left blank or 0, "
        "and one that isn't here is left out, never invented):\n" + "\n\n".join(parts)
    )[:SOURCES_CHARS]


async def _here_link(hwnd: int) -> str:
    """The Google file's link in that browser window's address bar ('' if unreadable)."""
    from pyxi.screen import uia

    try:
        url = await asyncio.to_thread(uia.browser_url, hwnd)
    except Exception:
        return ""
    return url if url and _GOOGLE_LINK.search(url) else ""


async def _new_or_here(brain: Brain, nothing_named: bool = False) -> list[str] | str | None:
    """A new file asked for while they said "here": the Google file "here" is (its link, to
    edit instead), a note asking which (two could be meant) or saying which file it is (one
    that isn't a Google file), or None: a new file it is."""
    from pyxi.companion import here as where
    from pyxi.companion import opendoc

    h = where.here(brain)
    if h is None:
        return None
    if h.choices:
        return where.ask_which("edit_document", h.choices)
    if h.window is None:
        return None
    if h.google and (link := await _here_link(h.window[0])):
        return [link]
    if nothing_named and not h.google and await opendoc.find(brain) is not None:
        # "Add it on this file" with their file open in an app: no new file was asked for, and
        # the file on screen is found below, as for any edit that names none.
        return None
    return (
        f"edit_document: not started. They said 'here': that is {where._short(h.window[1])!r}, "
        "the document open on their screen, not a new file. Put it there: paste_table for a "
        "table, or edit_document with that file. No new line of your own first."
    )


async def table_here(brain: Brain, args: dict[str, Any]) -> str | None:
    """paste_table when they said "here": into the document they last used, on any screen.
    A Google Doc or Sheet gets it through Ledger (its own look, the read figures filled in);
    another document window gets the paste; two that could be meant are asked about. None:
    the paste goes ahead as it is."""
    from pyxi.companion import here as where

    h = where.here(brain)
    if h is None or (h.window is None and not h.choices):
        return None
    if h.choices:
        return where.ask_which("paste_table", h.choices)
    assert h.window is not None
    google = getattr(getattr(brain, "connectors", None), "google", None)
    ready = google is not None and google.connected() and not getattr(google, "expired", False)
    rows = args.get("rows")
    if h.google and ready and isinstance(rows, list) and rows and (link := await _here_link(h.window[0])):
        lines = "\n".join(" | ".join("" if c is None else str(c) for c in r) for r in rows if isinstance(r, list))
        task = (
            f"Add this table at the end of the {'sheet' if 'Sheets' in h.window[1] else 'document'}, "
            f"one row a line, cells split by |:\n{lines}"
        )
        return await handle(brain, "edit_document", {"task": task, "google": [link]})
    brain._here_window = (getattr(brain, "_calls", None), h.window[0])
    return None


def _their_words(brain: Brain, read_now: str) -> str:
    """Their own words for Ledger, and where each figure they asked for is in what was read.

    Live, 19 December: "a footballer's goals and assist ... year by year". The stats page read had
    the assists, year by year, but the task the model wrote said "leave the assists blank",
    and Ledger, given only that task, did. Ledger now sees what they asked, and where each
    figure is; source_fill.py fills what is still left blank, in code."""
    from pyxi.agents import source_fill

    words = " ".join(str(getattr(brain, "_user_text", "") or "").split())[:600]
    if not words or not read_now:
        return ""  # nothing read: their words are already the task's
    out = f"\n\nTheir own words: \u00ab{words.replace(chr(187), '')}\u00bb"
    asked = list(dict.fromkeys(source_fill._STATS[w] for w in source_fill._words(words) if w in source_fill._STATS))
    if not asked or not read_now:
        return out
    where = _asked_and_read(brain, asked)
    if not where:
        return out
    lines = [f"- {stat}: " + "; ".join(dict.fromkeys(w))[:300] for stat, w in where.items()]
    return out + (
        "\nFigures they asked for, and where they are in what Pyxi read (below):\n" + "\n".join(lines)
        + "\nEach of these goes in its own column, row by row from there, even if the task "
        "above says to leave it blank or that it isn't available: it is. Rows are labelled the "
        "way that table labels them (a season stays a season). A figure read only for club and "
        "international together is one column that says so."
    )


def _asked_and_read(brain: Brain, asked: list[str] | None = None) -> dict[str, list[str]]:
    """Each figure they asked for by name that a table Pyxi read has: where it is."""
    from pyxi.agents import source_fill
    from pyxi.companion import pages

    if asked is None:
        words = str(getattr(brain, "_user_text", "") or "")
        asked = list(dict.fromkeys(source_fill._STATS[w] for w in source_fill._words(words) if w in source_fill._STATS))
    where: dict[str, list[str]] = {}
    if not asked:
        return where
    for r in [r for r in pages.reads(brain) or pages.recent_reads(brain) if r.text.strip()]:
        for col in source_fill._read_columns(r.text):
            if col.stat in asked:
                where.setdefault(col.stat, []).append(f"'{col.head}' in the table from {r.url or r.how}")
    return where


def _no_figures_from_the_web(brain: Brain, task: str) -> str | None:
    """A sheet or doc of figures from websites, with the figures left out of the task: sent
    back once a turn to read the page first. Ledger can't search or open pages.

    Live, 6 December: "detailed data on the top 10 AI models". One search, no page read, and
    a task naming four leaderboards with not one score or price in it. Ledger left every
    figure blank, wrote "not stated in the sources provided" in ten rows, and four rows had
    no model at all."""
    sites = [m.group(1) for m in _SITE.finditer(task) if not m.group(1).lower().startswith("docs.google")]
    named = [m.group(1) or m.group(2) for m in _NAMED_SOURCE.finditer(task)]
    if not named and (not sites or not _FROM_THE_WEB.search(task)):
        return None
    sites += named
    figures = [f for f in _FIGURE.findall(task) if not re.fullmatch(r"(?:19|20)\d\d|[0-3]?\d", f)]
    if len(figures) >= 8:
        return None
    calls = getattr(brain, "_calls", None)
    if calls is not None and getattr(brain, "_figures_sent_back", None) is calls:
        return None  # said once this turn: it goes ahead as it is
    brain._figures_sent_back = calls
    return (
        "edit_document: not started. Ledger can't search or open pages, and this task names "
        f"{', '.join(dict.fromkeys(sites))} without their figures, so every cell would be blank. "
        f"read_page the source's own list now ({sites[0]}), then call edit_document again with "
        "each row and its figures written out in task. Rows you can't fill from what you read "
        "are left out, never written as blank rows. No new line of your own first."
    )


# A figure written as a guess: "~44", "about 50", "roughly 30", "16?", "(... use 16)".
_HEDGED = re.compile(
    r"(?i)(?:~\s?|\b(?:approx(?:imately|\.)?|roughly|around|about|estimated|est\.|circa)\s+)"
    r"\d[\d,.]*+(?!\s*(?:words?|paragraphs?|pages?|lines?|sentences?|slides?|rows?|columns?|"
    r"points?|pt|px|items?|bullets?|sections?|minutes?|seconds?|cm|in)\b|%)"
    r"|\d[\d,.]*+\s*\?(?!\S)"
)
# The task says its figures are stand-ins: a season's total called a calendar year's, an
# estimate. Live, 19 December: "club goals 16 (their club's 2007-08 season ...; calendar-year
# approximation)" under the row "2008".
_HEDGE_WORDS = re.compile(r"(?i)\bapproximat\w*|\bestimat\w*|\bballpark\b|\bstand-?ins?\b")
# The task gives up on figures they asked for.
_GAVE_UP = re.compile(
    r"(?i)\bnot sourced\b|\bunsourced\b|\bn/a\b|\bnot available\b|\bnot (?:in|found in) (?:the )?"
    r"(?:figures|sources?|tables?|search results|what (?:was|I|you) read)\b|\baren'?t in what\b|"
    r"\bno per[- ](?:year|season|game|match)\b|\bnot in the sources?\b|\bcould(?:n'?t| not) find\b"
)
# The task drops something: "Leave the Year Founded and Website columns out entirely".
_LEAVES_OUT = re.compile(
    r"(?i)\b(?:leave|leaving|left)\s+(?:out\s+)?(?P<a>[^.\n;]{3,90}?)\s+(?:columns?|fields?|figures|rows?)\b[^.\n;]{0,12}\bout\b"
    r"|\b(?:omit|skip|drop|without|do(?:n'?t| not) (?:add|include))\s+(?P<b>[^.\n;]{3,90}?)\s+(?:columns?|fields?)\b"
)
# When something is: a clock time, a day of a month. A plan is made of these, and nobody reads
# them off a page. Live, 24 December: a study timetable was sent back as "guesses, not read:
# 28, 29, 30, 31, 00 ..." and never made.
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?"
_WHEN = re.compile(
    r"(?i)\b\d{1,2}[:.h]\d\d(?:\s*[ap]\.?m\b)?|\b\d{1,2}\s*[ap]\.?m\b"
    r"|\b(?:\d{1,2}(?:st|nd|rd|th)?\s*(?:-|to|and|\u2013)\s*)?\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH + r"(?:\s+\d{4})?(?!\w)"
    r"|\b" + _MONTH + r"\s+\d{1,2}(?:st|nd|rd|th)?(?:\s*(?:-|to|\u2013)\s*\d{1,2})?\b"
    r"|\b\d{4}-\d\d-\d\d\b|\b(?:week|day|chapter|unit|page|period|block|session)s?\s+\d+(?:\s*(?:-|to|\u2013)\s*\d+)?\b"
    r"|\b\d+\s*(?:-|\s)?(?:minutes?|mins?|hours?|hrs?)\b"
)
_TASK_FIGURE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")


def _dropped_columns(brain: Brain, task: str, tool: str) -> str | None:
    """A column they asked for by name that the task leaves out: sent back once a turn, to
    look it up. Live, 24 December: "with city, year founded, number of students and website"
    came back with no year founded and no website, and nobody was told."""
    m = _LEAVES_OUT.search(task)
    if m is None:
        return None
    asked = {w for w in re.findall(r"[a-z]{4,}", str(getattr(brain, "_user_text", "") or "").lower())}
    left = (m.group("a") or m.group("b") or "").strip()
    if not asked & set(re.findall(r"[a-z]{4,}", left.lower())):
        return None
    calls = getattr(brain, "_calls", None)
    if calls is not None and getattr(brain, "_dropped_sent_back", None) is calls:
        return None
    brain._dropped_sent_back = calls
    return (
        f"{tool}: not started. They asked for {left} by name, and the task leaves it out. Keep "
        "every column they asked for. Look the missing ones up now (web_search naming them), and "
        "put in what you find; a settled fact you are sure of, such as a founding year, a city "
        "or an official website, needs no page. Only if a value can't be found, leave that one "
        "cell empty and name it in your one line to them. No new line of your own first."
    )


_SAMPLE = re.compile(
    r"(?i)\b(?:sample|(?<!for )example|dummy|fake|mock|made[- ]up|placeholder|pretend|imaginary)\b"
    r"|\b(?:test|demo|random) (?:data|numbers?|figures?|values?|rows?|table|sheet)\b"
)


def _made_up_wanted(brain: Brain) -> bool:
    """They asked for sample data: its figures are meant to be invented. Not when a page was
    looked up for it now ("sample data on two players' real careers"). Live, 25 December: "give
    me a sample sales data" was sent back as guesses, twelve seconds went by, and they were told
    about a table that was "already building"."""
    if not _SAMPLE.search(str(getattr(brain, "_user_text", "") or "")):
        return False
    return not any(c.get("tool") in ("web_search", "read_page") for c in getattr(brain, "_calls", None) or [])


def _guessed_figures(brain: Brain, task: str, read_now: str, tool: str = "edit_document") -> str | None:
    """A doc or sheet task whose figures were guessed, not read: sent back once a turn.

    The rule underneath every figure fix: a number Ledger writes must be one Pyxi read (or
    they said). Ledger writes exactly what it is given, so a guess becomes a wrong fact in
    their file. Two signs of a guess: the task says so itself ("~44", "about 50", "use 16?"),
    or Pyxi read pages and most of the task's figures are in none of them.

    Live, 19 December: a footballer's goals by calendar year. Wikipedia gives them by season, so
    the task carried "2010 ~44, 2011 ~54 ..." and "2008 club goals 14 (... use 16)", passed
    the older check (it had figures, just not read ones), and went into their doc."""
    if not _ADDS_CONTENT.search(task) or _made_up_wanted(brain):
        return None
    calls = getattr(brain, "_calls", None)
    if calls is not None and getattr(brain, "_guess_sent_back", None) is calls:
        return None  # said once this turn: it goes ahead as it is
    asked = [c for c in calls or [] if c.get("tool") in ("web_search", "read_page")]
    # Sent back only when nothing was searched at all. Live, 19 December: sent back after a
    # search, twice, the model ended the turn on "Okay." with no table at all. A search makes a
    # second one itself for figures still missing (pages.search_and_read), and a column with
    # no figures never reaches their file (source_fill.without_empty).
    sent = getattr(brain, "_gave_up_sent_back", None)
    times = sent[1] if isinstance(sent, tuple) and sent[0] is calls else 0
    if (gave := _GAVE_UP.search(task)) and not asked and times == 0:
        # (When the figures are in what was read, it goes ahead: they are filled from there.)
        brain._gave_up_sent_back = (calls, times + 1, len(asked))
        return (
            f"{tool}: not started. The task marks figures they asked for as missing "
            f"({gave.group(0)!r}) after {len(asked) or 'no'} search{'es' if len(asked) != 1 else ''}. "
            "Look for exactly those figures first: web_search naming the figure and the breakdown "
            "(for example 'Kade Orlo assists per season club and international'), then "
            "read_page the result whose page has them as a table (stats sites keep them). Then "
            "send it again with them. Only if no page has them, send it without that "
            "column at all (never a column of 'not sourced' or 'n/a') and say in one line which "
            "figures you couldn't find. No new line of your own first."
        )
    hedged = [m.group(0).strip() for m in _HEDGED.finditer(task)]
    hedged += [m.group(0).strip() for m in _HEDGE_WORDS.finditer(task)]
    figures = [
        # Not years (founded in 1827 is a date, not a count), nor numbers inside an address or "2024/25".
        f
        for f in (x.rstrip(",") for x in _TASK_FIGURE.findall(_WHEN.sub(" ", re.sub(r"https?://\S+|\b(?:19|20)\d\d[/-]\d\d\b(?!-)", " ", task))))
        if len(f.replace(",", "")) > 1 and not re.fullmatch(r"(?:1\d|20)\d\d", f)
    ]
    unread: list[str] = []
    if read_now and len(figures) >= 8:
        from pyxi.companion import pages

        known = pages._numbers(read_now) | pages._numbers(str(getattr(brain, "_user_text", "") or ""))
        unread = [f for f in figures if not pages._numbers(f) <= known]
        if len(unread) < max(5, len(figures) // 2):
            unread = []
    if len(hedged) < 2 and not unread:
        return None
    brain._guess_sent_back = calls
    shown = ", ".join(dict.fromkeys(f.rstrip(",.") for f in hedged or unread))[:160]
    return (
        f"{tool}: not started. Some figures in this task are guesses, not read: "
        f"{shown}. Ledger writes exactly what it is given, so a guess becomes a wrong fact in "
        "their file. Either read_page a page that has these figures in the breakdown they "
        "asked for (a stats site's own table by year, by season, by country...) and send the "
        "task again with the figures as that page gives them; or send it with only the figures "
        "you read, leave the others out (no ~, about or n/a stand-ins), and say plainly in your "
        "reply which ones are missing and why. Never drop a whole column they asked for without "
        "a web_search for it first; a settled fact you are sure of (a founding year, a city, an "
        "official website) stays in as it is. Rows are labelled the way the page gives them "
        "(a season '2011-12' stays a season, never called the year '2012'). Leave totals to "
        "Ledger: it adds them up itself. No new line of your own first."
    )


_SHEET_NOUN = r"(?:spread ?sheets?|excel(?: file| sheet| workbook)?|workbooks?|xlsx)\b"
_WANTS_SHEET = re.compile(
    rf"(?i)\b(?:into|as|in)\s+(?:an?|one|my own|a new)\s+(?:(?!of\b|from\b|about\b|on\b|for\b|with\b|in\b|and\b)[\w&'-]+\s+){{0,4}}?{_SHEET_NOUN}|"
    rf"\b(?:make|create|build|put together|start|set up)\s+(?:me\s+|us\s+)?(?:an?|one)\s+(?:(?!of\b|from\b|about\b|on\b|for\b|with\b|in\b|and\b)[\w&'-]+\s+){{0,3}}?{_SHEET_NOUN}"
)


def wants_sheet(words: str) -> bool:
    """Is a spreadsheet what they want at the end (never one they only write about)?"""
    return bool(_WANTS_SHEET.search(words or ""))


def sheet_name(words: str, files: list[str]) -> str:
    """A name for it: what they called it ("an expenses spreadsheet"), else the notes' own."""
    m = _WANTS_SHEET.search(words or "")
    said = re.sub(rf"(?i)^.*?\b(?:an?|one)\s+(?:new\s+)?|\s*{_SHEET_NOUN}.*$", "", m[0]).strip() if m else ""
    stem = Path(files[0]).stem if files else ""
    if said and stem and said.casefold() not in stem.casefold():
        return f"{said.capitalize()} ({stem})"[:80]
    return (stem or said.capitalize() or "Spreadsheet")[:80]


_DECK_WORDS = re.compile(r"(?i)\b(?:slides?|slide ?show|decks?|presentations?|power ?points?|pptx)\b")


def remembered_in(brain: Brain, task: str) -> str:
    """A sum of money Pyxi remembered from before that went into this job, when they didn't
    mention it now: said on the card. Live, 25 December: "make me a budget with rent, groceries and
    savings" came with a phone bill they had spoken of earlier, and what was left was $65 less than
    they had just worked out, with not a word about why. (A line in the rules didn't do it.)"""
    from pyxi import onboarding
    from pyxi.companion import answers

    said = str(getattr(brain, "_user_text", "") or "").casefold()
    if not said or not re.search(r"\d", task):
        return ""
    try:
        kept = brain.memory.all(onboarding.SCOPE, 200)
    except Exception:
        return ""
    here = {n.replace(",", "").removesuffix(".00") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", task)}
    spoken = {n.replace(",", "").removesuffix(".00") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", said)}
    out = []
    for m in kept:
        name = " ".join(re.sub(r"[_\W]+", " ", m.key).split())
        words = {w for w in name.casefold().split() if len(w) > 2}
        sums = answers.amounts(m.content)
        if len(sums) != 1 or not words or any(w in said for w in words) or not all(w in task.casefold() for w in words):
            continue  # talked about just now, or not in the job
        if (sums & here) - spoken:
            out.append(f"{name[:1].upper()}{name[1:]} (${next(iter(sums))})" if "$" in m.content else f"{name[:1].upper()}{name[1:]} ({next(iter(sums))})")
    if not out:
        return ""
    return f"{' and '.join(out[:3])} {'is' if len(out) == 1 else 'are'} in it too, from what you told me before."


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    note = await _handle(brain, name, args)
    if name == "edit_document" and note and (m := re.match(r"Started (job_\w+)", note)):
        job = (getattr(getattr(brain, "jobs", None), "jobs", None) or {}).get(m.group(1))
        if job is not None and (also := remembered_in(brain, str(args.get("task") or ""))):
            job.params["also"] = also
    return note


async def _handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    if name == "convert_files":
        op = str(args.get("operation") or "")
        if op not in OPERATIONS:
            return f"convert_files: operation must be one of {', '.join(OPERATIONS)}."
        files = _theirs(brain, _paths(args.get("files")))[0]
        if op == "pdf_to_excel" and files and all(Path(f).suffix.lower() in _TABLE_TEXT for f in files):
            op = "csv_to_excel"  # "into Excel", of a .csv: seen live, and no PDF is in it
        missing = [f for f in files if not Path(f).is_file()]
        save_in = ""
        if not files or missing:
            # "Just convert it to PDF", about the plan Quill wrote a minute ago: the file
            # is one Pyxi made, so it needs no search of theirs to find it. (Live: "I
            # can't find the Word plan without file search, and I need its location".)
            # A path that isn't there (the model's guess at "the Word plan") is taken to
            # mean a draft only, and only on its way to a PDF: never some other file.
            found, where = _just_made(brain, drafts_only=bool(missing))
            if found and (not missing or op in ("to_pdf", "word_to_pdf")):
                files, save_in, missing = found, where, []
        if not files or missing:
            return (
                f"convert_files: I can't find {', '.join(Path(f).name for f in missing) or 'the file'}. "
                "Find the exact path with search_files first, or ask them."
            )
        raw = args.get("options") if isinstance(args.get("options"), dict) else {}
        # A password never travels through the model or the job record: Pixel asks for it on a
        # masked card. Saved details are read on this PC by the job itself.
        options = {k: v for k, v in raw.items() if k not in ("password", "details", "out_dir", "placed", "labels")}
        if op == "compare_documents" and len(files) != 2:
            return "convert_files: compare_documents needs exactly two files, the old one first."
        names = ", ".join(Path(f).name for f in files[:3])
        then, note = handoff(brain, "convert_files", "Pixel", args)
        if note:
            return note
        job = await brain.jobs.start(
            "pixel",
            f"{op.replace('_', ' ')}: {names}",
            files=files,
            params={"operation": op, "options": options, **({"save_in": save_in} if save_in else {})},
            then=then,
        )
        if then is not None:
            return (
                f"Started {job.id}: {job.agent_name} is on it, and the new file goes straight to "
                f"{then.agent} when it's done ({then.task[:120]}). Say one short line that names "
                "both steps; they're told when the last one is finished."
            )
        if op == "fill_form":
            return (
                f"Started {job.id}: {job.agent_name} is reading the form and will put a card on "
                "their screen with every question it asks; their name, email, phone and the like "
                "are typed in already, and they type the rest. Don't ask them for the answers "
                "yourself. Say one short line, like 'I'll ask you for the answers on a card.'"
            )
        if op in NEEDS_PASSWORD:
            return (
                f"Started {job.id}: a card is asking them to type the password (never ask for it "
                "yourself). Say one short line, like 'Type the password on the card.'"
            )
        return (
            f"Started {job.id}: {job.agent_name} is on it in the background. Say one short line "
            "that names the job; they're told when the new file is ready."
        )
    if name == "edit_document":
        task = str(args.get("task") or "").strip()
        given = args.get("files")
        given = given if isinstance(given, list) else [given] if given else []
        args, given = _new_on_this_pc(brain, args, given)
        if not given and not args.get("google") and not args.get("app") and (made := _new_by_its_words(task)):
            given = made
            args = {**args, "files": given}
        # "Make this PowerPoint more beautiful": every slide drawn again (deck_restyle.py). Their
        # own words go too, since they may have named a look, or asked for more than one.
        looks: dict[str, Any] = {}
        if args.get("new_look") is True:
            looks = {"new_look": True, "asked": str(getattr(brain, "_user_text", "") or "").strip()[:2000]}
        # "new xlsx: NEXORA": a workbook that doesn't exist yet, built from the brief.
        new = [m.group(2).strip().strip('"')[:80] for f in given if (m := _NEW_FILE.match(str(f)))]
        deck = any(_new_kind(str(f)) == "pptx" for f in given if _NEW_FILE.match(str(f)))
        # "new docx: Garden Party": a document to write from nothing, which is Quill's job. Live,
        # 24 December: it was looked for as a file, "can't find" it twice over, and what they
        # got in the end was another file of theirs made into a PDF.
        letters = [m.group(1).strip().strip('"')[:80] for f in given if (m := _NEW_DOC.match(str(f)))]
        words = str(getattr(brain, "_user_text", "") or "")
        if letters and not new and _INVOICE.search(letters[0]) and _INVOICE.search(words) and not _IN_WORDS.search(words):
            new, letters = letters[:1], []  # its sums are live, on a designed page (ledger_invoice.py)
        files, docs = _theirs(brain, _paths([f for f in given if not _NEW_FILE.match(str(f)) and not _NEW_DOC.match(str(f))]))
        raw = [*(g if isinstance(g := args.get("google"), list) else [g]), *docs]
        google = [
            str(g).strip()
            for g in (raw if isinstance(raw, list) else [raw])
            if g and str(g).strip()
        ]
        missing = [f for f in files if not Path(f).is_file()]
        if (missing or not given) and not google and not new and not letters:
            # The right name with a wrong or missing folder: found by its name (named_files.py).
            from pyxi.companion import named_files

            names = " ".join(f"'{Path(f).name}'" for f in missing)
            found = await asyncio.to_thread(named_files.find, brain, str(getattr(brain, "_user_text", "") or ""), names, task)
            if not missing:  # notes to be put in the document in front are that, not a file to change
                found = [f for f in found if Path(f).suffix.lower() not in {".txt", ".md"}]
            if found and (not missing or {Path(f).name.casefold() for f in missing} <= {Path(f).name.casefold() for f in found}):
                files = [*(f for f in files if f not in missing), *(f for f in found if not missing or Path(f).name.casefold() in names.casefold())]
                missing = []
        if files and not (missing or new or google or letters) and a_deck_from(files, str(getattr(brain, "_user_text", "") or ""), task):
            # "Make me a five slide presentation from my sales spreadsheet": live, 25 December, sent
            # with the spreadsheet alone, it was taken as an edit of it, and came back "I can't
            # create a new presentation". The same words had made a deck an hour before.
            new, deck = [Path(files[0]).stem[:70]], True
            args = {**args, "files": [f"new pptx: {new[0]}", *files]}
        if files and not (missing or new or google or letters) and (piece := written_from.a_piece_from(files, words, task)):
            # "Write a report for my manager from my sales spreadsheet": live, 25 December, sent
            # with the spreadsheet alone, it was an edit, and "I can't write the Word report".
            stem = Path(next(f for f in files if Path(f).suffix.lower() in written_from.FIGURES)).stem
            letters = [stem if piece in stem.lower() else f"{stem} {piece}"[:80]]
            args = {**args, "files": [f"new docx: {letters[0]}", *files]}
        if (letters or deck) and not (files or google or missing):
            # What it is made from, named in the task and not in the files. Live, 25 December: the
            # writer got "based on C:\\...\\Bakery sales autumn.xlsx" and no file, and left blanks.
            from pyxi.agents.deck_build import SOURCE_EXTS
            from pyxi.companion import named_files

            title = (letters or new)[0].rsplit(".", 1)[0].casefold()
            named = await asyncio.to_thread(named_files.find, brain, words, task)
            files = [f for f in named if Path(f).suffix.lower() in SOURCE_EXTS - {".pptx"} and Path(f).stem.casefold() != title]
            args = {**args, "files": [*given, *files]}
        if deck and not missing and (note := _deck_not_ready(task, new, files, google)):
            return note
        if not task:
            return "edit_document: say what to change."
        # No file of theirs named: a new one, a name that isn't a file ("new docx: .."), or
        # none at all. When they said "here", it is the document they last used, not a new
        # file. Live, 19 December: files ["new xlsx: .."], google ["new sheet: .."] and files
        # ["new docx: .."] for "insert it over here", with their Google Doc open.
        no_file_of_theirs = len(missing) == len(files) and all(g.lower().startswith("new ") for g in google)
        if not deck and no_file_of_theirs:
            got = await _new_or_here(brain, nothing_named=not given and not google)
            if isinstance(got, str):
                return got
            if got:
                google, new, files, missing, letters = got, [], [], [], []
                args = {**args, "google": got, "files": []}
                task = (
                    "They asked for this in the document open on their screen (they said 'here'): "
                    "put it there, as a table at the end, not in a new file. Where the task below "
                    "says workbook, sheet, tab or spreadsheet, it means that table in this "
                    "document; its title is the table's heading.\n" + task
                )
        read_now = _read_this_turn(brain, task)
        if not read_now and (note := _no_figures_from_the_web(brain, task)):
            return note
        if note := _dropped_columns(brain, task, "edit_document") or _guessed_figures(brain, task, read_now):
            return note
        task += _their_words(brain, read_now)
        if read_now:
            task += read_now
        if missing:
            return (
                f"edit_document: I can't find {', '.join(Path(f).name for f in missing)}. Find the "
                "exact path with search_files first, or ask them."
            )
        then, note = handoff(brain, "edit_document", "Quill" if letters else "Ledger", args)
        if note:
            return note
        if letters:
            from pyxi.agents.deck_build import SOURCE_EXTS

            odd = [Path(f).name for f in files if Path(f).suffix.lower() not in SOURCE_EXTS - {".pptx"}]
            if odd or new or google or len(letters) > 1:
                return (
                    "edit_document: a new Word document is written on its own: one 'new docx: "
                    "<title>' in files, with the files it is made from beside it (Word, PDF, text, Excel or CSV), and "
                    "nothing in google."
                )
            title = re.sub(r"(?i)\.docx?$", "", letters[0])
            job = await brain.jobs.start(
                "quill", f'{task}\nSave it as a Word file named "{title}".', files=files, then=then, **({"params": {"new_piece": True}} if files else {})
            )
            made_of = f" from {', '.join(Path(f).name for f in files[:2])}" if files else ""
            return (
                f"Started {job.id}: {job.agent_name} (not Ledger) is writing {title}.docx{made_of}, and a card "
                f"comes up when it's ready. Say one short line that names {job.agent_name}."
            )
        # "Add it on this file, not a separate file": the file itself is changed, never a
        # second copy (agents/ledger_inplace.py). Their own words say it, or the task does.
        same = _same_file(brain, task)
        if same and files:
            files = [str(_original(brain, Path(f))) for f in files]
        if files and not new and not google and all(Path(f).suffix.lower() in {".txt", ".md"} for f in files):
            # Notes are what the file is made FROM, and Ledger opens none of them. Live, 24
            # December: "turn my meeting notes into an action list as a word doc" came here and
            # ended "Which file?".
            asked = f"{getattr(brain, '_user_text', '') or ''} {task}"
            names = ", ".join(Path(f).name for f in files[:3])
            if wants_sheet(str(getattr(brain, "_user_text", "") or "")) or wants_sheet(task):
                new = [sheet_name(str(getattr(brain, "_user_text", "") or ""), files)]
            elif _DECK_WORDS.search(asked):
                new, deck = [Path(files[0]).stem[:80]], True
            else:
                job = await brain.jobs.start("quill", task, files=files, then=then)
                return (
                    f"Started {job.id}: {job.agent_name} (not Ledger) is making it from {names}, and a card comes "
                    "up when it's ready. Say one short line that names the job."
                )
        if files and not new and not google and all(Path(f).suffix.lower() in _TABLE_TEXT for f in files):
            # A .csv is not a file Ledger can open ("Ledger works on Excel, Word and PowerPoint
            # files, not .csv" was how that job ended): making it a workbook is a conversion,
            # and Pixel's. Live, 1 December: "turn sales.csv into an Excel file" came here
            # two times in three. When more was asked than the conversion, Ledger does that
            # on the workbook Pixel makes.
            from pyxi.agents.jobs import Handoff

            asked = str(getattr(brain, "_user_text", "") or "") or task
            if then is None and _EDIT_ASKED.search(asked):
                # The workbook is minutes old and Pyxi's own: Ledger finishes that one. Live,
                # 24 December, they were left with sales.xlsx and "sales (edited by Pyxi).xlsx".
                then = Handoff(agent="Ledger", task=task, params={"in_place": True})
            names = ", ".join(Path(f).name for f in files[:3])
            job = await brain.jobs.start(
                "pixel", f"csv to excel: {names}", files=files, params={"operation": "csv_to_excel", "options": {}}, then=then
            )
            if then is not None:
                return (
                    f"Started {job.id}: {job.agent_name} is making {names} an Excel workbook, and "
                    f"the workbook goes straight to {then.agent} for the rest. Say one short line "
                    "that names both steps; they're told when the last one is finished."
                )
            return (
                f"Started {job.id}: {job.agent_name} (not Ledger) is making {names} an Excel "
                "workbook, saved beside it. Say one short line that names the job; they're told "
                "when the new file is ready."
            )
        if new and deck:
            # "new pptx: Tea": a deck that doesn't exist yet, planned and built from the brief
            # and, when files are given, from them and nothing else (agents/deck_build.py).
            job = await brain.jobs.start(
                "ledger", task, files=files, params={"new": [{"kind": "pptx", "title": new[0]}]}, then=then
            )
            if then is None:
                brain._spawn(_open_when_done(brain, job.id))
            made_from = f" from {', '.join(Path(f).name for f in files[:2])}" if files else ""
            return (
                f"Started {job.id}: {job.agent_name} is building {new[0]}.pptx{made_from} in the "
                "background: a plan of the slides, then the slides, then a check that nothing "
                "runs off a slide and every figure is the source's (about a minute). It opens "
                "on their screen when it's ready. Say one short line that names the job."
            )
        if new:
            notes = files if all(Path(f).suffix.lower() in {".txt", ".md"} for f in files) else []
            if (files and not notes) or google or len(new) > 1:
                return (
                    "edit_document: a new workbook is made on its own: one 'new xlsx: <title>' "
                    "in files, and nothing else in files or google."
                )
            job = await brain.jobs.start(
                "ledger", task, files=notes,
                params={"new": [{"kind": "xlsx", "title": new[0]}], **({"new_dir": str(Path(notes[0]).parent)} if notes else {})}, then=then,
            )
            if then is None:
                brain._spawn(_open_when_done(brain, job.id))
            return (
                f"Started {job.id}: {job.agent_name} is building {new[0]}.xlsx in the background, "
                "sheet by sheet (a big workbook takes a minute or two), and it opens on their "
                "screen when it's ready. Say one short line that names the job."
            )
        if google and not files and all(_VAGUE.fullmatch(g.strip()) for g in google):
            # "this sheet", "the open spreadsheet" given as a Google file while an office app
            # is in front with a file behind it: that file is what they mean.
            w = brain._ctx.window if getattr(brain, "_ctx", None) else None
            in_browser = bool(w and re.search(r"(?i)chrome|firefox|msedge|brave|opera|vivaldi", getattr(w, "process", "") or ""))
            on_google = bool(w and "google " in (getattr(w, "title", "") or "").lower())
            if not in_browser and not on_google:
                from pyxi.companion import opendoc

                if await opendoc.find(brain) is not None:
                    google = []
        if not files and not google:
            # The workbook, document or deck open in Excel, Word or PowerPoint: edited where it
            # is (agents/ledger_live.py), when the app can be reached right now.
            ref, note = await _open_app(brain, str(args.get("app") or ""))
            if looks and ref:
                # A whole new look is drawn from the file: it can't be done inside the app.
                from pyxi.companion import opendoc

                if await opendoc.find(brain) is not None:
                    ref = None
            if note and "private apps" in note:
                return note  # a window they keep from Pyxi: its file is left alone too
            if ref:
                job = await brain.jobs.start(
                    "ledger", task, files=[], params={"live": [ref]}, then=then
                )
                return (
                    f"Started {job.id}: {job.agent_name} is changing {ref['name']} right in "
                    f"{ref['label']}, where it's open; it takes a few seconds and nothing is saved. "
                    "Say one short line that names the job; they're told when it's done."
                )
            # Open in some other office app (or the one Pyxi saved a minute ago): Ledger works
            # on the file itself (companion/opendoc.py). Live, with the sheet open in an app
            # Ledger has no door into, this was done with the mouse, or not at all.
            from pyxi.companion import opendoc

            kinds = _kinds(str(args.get("app") or ""), task)
            found = await opendoc.find(brain, kinds)
            if found is None and kinds != opendoc.ALL and not opendoc.last(brain).choices and not args.get("app"):
                found = await opendoc.find(brain)  # the task's own words may name another kind in passing
            if found is None and same:
                # The file and the copy Ledger made of it, both open: "this file, not a
                # separate file" is the file, and nothing to ask about.
                found = await opendoc.find_original(brain)
            if found is None:
                # No file to be found: a new document nobody has saved yet, open in an app
                # Ledger has no door into. Then the app's own menus are the way, and the model
                # is told so plainly (it must not take this for "it can't be done").
                if len(several := opendoc.last(brain).choices) > 1:
                    return (
                        f"edit_document: {len(several)} files could be the one: {'; '.join(several[:6])}. If what "
                        "they said, or what you two were just talking about, says which, call edit_document "
                        "again now with that one in files. If not, ask them which in one short line."
                    )
                w = brain._ctx.window if getattr(brain, "_ctx", None) else None
                title = str(getattr(w, "title", "") or "")
                office = bool(opendoc.named_in(title)) or bool(
                    re.search(r"(?i)\b(untitled|spreadsheet|workbook|document|presentation|calc|writer|impress|office)\b", title)
                )
                if office and not (note and "nothing open" in note):
                    return (
                        "edit_document: the document in front isn't saved as a file Pyxi can find "
                        "(new and unsaved, or kept somewhere Windows doesn't list), so Ledger can't "
                        "open it. Do this NOW with use_computer through the app's own menus (or "
                        "paste_table when it's only cells to put in), in this same reply. Don't "
                        "call edit_document again. `say` one short line that only names what "
                        "you're doing (\"Building the pivot in the app now.\"): nothing about a "
                        "tool, a helper or a file that couldn't be reached, and never \"can't\"."
                    )
                return note or (
                    "edit_document: which file? Give files (paths on this PC), google (a link or the "
                    "file's name), or app (excel, word or powerpoint) for the one open in that app."
                )
            if same:
                # A copy Ledger made a moment ago is not "this file": the file it was made
                # from is. (Live, 1 December: the second ask was saved as copy number 2.)
                seen, found = found, _original(brain, found)
                params: dict[str, Any] = {"google": [], "in_place": True, **looks}
                if found == seen:
                    params["open"] = True  # it is the one on their screen right now
                job = await brain.jobs.start("ledger", task, files=[str(found)], params=params, **({"then": then} if then else {}))
                return _same_file_started(job, [found.name])
            params = {"google": [], **looks} if same is None else {"google": [], "in_place": False, **looks}
            job = await brain.jobs.start("ledger", task, files=[str(found)], params=params, **({"then": then} if then else {}))
            if then is None:
                brain._spawn(_open_when_done(brain, job.id))
            return (
                f"Started {job.id}: {job.agent_name} is working on {found.name} in the background. "
                "The changed copy is saved beside it and opens when it's ready. Say one short "
                "line that names the job; never say the file couldn't be found."
            )
        if google and not brain.connectors.google.connected():
            return (
                "edit_document: Google isn't connected. Tell them to connect it in Settings first."
            )
        if google and getattr(brain.connectors.google, "expired", False):
            # Known since Google refused the sign-in earlier: say so now, with the button,
            # not "Ledger's on it" and a failure half a second later (26 November, three times).
            await brain.google_expired_card()
            return (
                "edit_document: their Google sign-in has run out, so Pyxi can't work in Google "
                "files until they sign in again. A card with a Sign in to Google button is on "
                "screen now. Tell them in one short line to press it and then ask again. Don't "
                "say a teammate is working on it, and don't call edit_document again in this reply."
            )
        google = [await _open_google_file(brain, g) for g in google]
        if (
            google
            and "" not in google
            and _MAKE_DECK.search(task)
            and not any("/presentation/" in g or g.lower().startswith("new slides") for g in google)
            and any("/document/" in g for g in google)
        ):
            google, task = await _deck_from_google(brain, google, task)
        if "" in google:
            return (
                "edit_document: I can't tell which file they mean: none is open in a browser "
                "window I can read, and there is none I worked on in the last half hour. Ask "
                "them to bring it to the front (or say its name or paste its link), and never "
                "guess by the name Untitled. Don't call edit_document again in this reply: say "
                "that in one short line and stop."
            )
        from pyxi.connectors.google import OfficeInGoogle

        try:
            out_of_reach = [g for g in google if not await _reachable(brain, g)]
        except OfficeInGoogle:
            # Known before a job starts. Live, 1 December: "Ledger's on it", then "Ledger
            # couldn't finish that. Google said 400", twice, for a read-only question.
            return (
                "edit_document: not started. The file on their screen is an Excel file open in "
                "Google Sheets (or a Word or PowerPoint file in Docs or Slides), and Google lets "
                "Pyxi change only its own kind of file. Tell them that in one short sentence, "
                "with the one thing to do: in the editor, File, then Save as Google Sheets, "
                "and ask again on the copy that opens. For a question about its numbers call "
                "ask_sheet (no file): it can read it. Don't call edit_document again in this reply."
            )
        made_instead = False
        if out_of_reach:
            who = brain.connectors.google._saved_email() or "the connected Google account"
            kind = _KIND[_GOOGLE_LINK.search(out_of_reach[0]).group(1)]
            needs_ok = getattr(brain.connectors.google, "needs_ok", None)
            if label := (needs_ok(kind) if needs_ok else ""):
                # Not another account: Google hasn't been asked for this app yet, so Pyxi can
                # open only the files it made itself. (One test: "that doc belongs to a
                # different account", about a doc in the very account Pyxi was connected to.)
                return (
                    f"edit_document: Pyxi can't open that {kind} yet. Google has only let Pyxi "
                    f"into {kind}s it made itself; one more OK lets it edit theirs. Tell them in "
                    f"one short line: open Settings and press {label} next to Google, then ask "
                    f"again. Or offer to make a new {kind} now instead. Don't say it's a "
                    "different account." + _PASTE_INSTEAD
                )
            if not _SAMPLE.search(task):
                return (
                    f"edit_document: the {kind} open on their screen is in a different Google "
                    f"account; Pyxi is connected as {who}, which can't open it. Tell them in one "
                    f"short line, and offer to make a new {kind} in {who} instead (or they can "
                    "connect the other account in Settings)." + _PASTE_INSTEAD
                )
            # Sample data doesn't need that file: make a new one where Pyxi can, and show it.
            title = "Sample data" if kind == "sheet" else "Sample document"
            google = [f"{_NEW[kind]}: {title}" if g in out_of_reach else g for g in google]
            made_instead = True
        params = {"google": google, **looks}  # (typed above: dict[str, Any])
        if said := str(getattr(brain, "_user_text", "") or "").strip():
            # Their own words, beside the task the model wrote: "make a presentation about X"
            # is a whole deck to build even when the task came out as edits of slide 1.
            params["asked"] = said[:2000]
        if files and same is not None:
            params["in_place"] = same
        job = await brain.jobs.start(
            "ledger", task, files=files, params=params, **({"then": then} if then else {})
        )
        if files and same and not google:
            return _same_file_started(job, [Path(f).name for f in files])
        if not made_instead and any(g.lower().startswith("new ") for g in google):
            # "Open a new Google Doc and write...": a file made in their Drive goes on screen.
            brain._spawn(_open_when_done(brain, job.id))
        if made_instead:
            brain._spawn(_open_when_done(brain, job.id))
            brain._speak(
                f"That {kind} is in a different Google account, so I'm making a fresh one in "
                "yours and opening it."
            )
            return (
                f"Started {job.id}: the {kind} on their screen is in another Google account, so "
                f"{job.agent_name} is making a new {kind} in {who} and it opens on their screen "
                "in a few seconds. Say that in one short line."
            )
        return (
            f"Started {job.id}: {job.agent_name} is on it in the background. Say one short line "
            "that names the job; they're told when it's done."
        )
    if name in ("search_files", "read_file"):
        if not files_access.load(brain.settings.data_dir).enabled:
            from pyxi.companion.opendoc import made_by_pyxi  # Pyxi's own work first: see consent

            ours = made_by_pyxi(brain)
            if name == "search_files" and sum(c.get("tool") == name for c in getattr(brain, "_calls", None) or []) < 2:
                kind = str(args.get("kind") or "")
                hits = files_access.among(ours, str(args.get("query") or ""), kind) or files_access.among(ours, str(args.get("query") or ""))
                if hits:
                    return (
                        "search_files: files Pyxi made for them, newest first:\n"
                        + _not_that_kind(hits, kind)
                        + "\n".join(f"- {h.line()}" for h in hits)
                        + "\nIf one is what they mean, use it now with one short `say` (to open it on "
                        "their screen: show_file with its path). If they mean a file of their own, call "
                        "search_files once more: that looks in their folders."
                    )
        one = _paths(args.get("path")) if name == "read_file" else []
        access = await consent(brain, [Path(p) for p in one])
        if isinstance(access, str):
            return f"{name}: {access}"
        if name == "search_files":
            query, kind = str(args.get("query") or "").strip(), str(args.get("kind") or "")
            theirs = str(getattr(brain, "_user_text", "") or "")
            hits = await asyncio.to_thread(files_access.search, query, access, kind, said=theirs)
            if not hits:
                nothing = f"search_files: nothing matching {query!r} in {', '.join(Path(f).name for f in access.folders)}."
                where, names = await asyncio.to_thread(files_access.listed, theirs, access)
                if names:  # a name in other words: "meeting notes" for minutes.txt
                    nothing += (
                        f"\nThe newest files right in {where}, the folder they named:\n" + "\n".join(f"- {n}" for n in names)
                        + "\nIf one of these is clearly what they mean, search_files for its name and go on. If not, tell them it isn't there."
                    )
                return nothing
            away = await asyncio.to_thread(files_access.elsewhere, str(getattr(brain, "_user_text", "") or ""), [h.path for h in hits], access)
            return (
                "search_files: in the folders they allowed (their real files), newest first:\n"
                + (f"(NOTHING like it is in {away}, where they said it is. Say that, and which folder these are in, in your first line.)\n" if away else "")
                + _not_that_kind(hits, kind)
                + "\n".join(f"- {h.line()}" for h in hits)
                + "\nIf one clearly fits, hand it over now with one short `say`; don't mention "
                "the search. If several fit, ask which. To open one on their screen: show_file with its path."
            )
        path = Path(str(args.get("path") or "").strip().strip('"')).expanduser()
        if started := await compare_files(brain, str(path)):
            return started
        if not path.is_file():
            return f"read_file: there's no file at {path}. Use search_files to find it."
        if not files_access.allowed(path, access):
            return "read_file: that file is outside the folders they allowed (Settings > Let Pyxi search my files)."
        try:
            text = await asyncio.to_thread(files_access.read_text, path)
        except Exception as exc:
            return _unreadable("read_file", path, exc)
        if path.suffix.lower() in _SUMS_FILES:
            text += (
                "\n(Figures worked out from this, a total, hours, what somebody is owed, come from ask_sheet "
                f"with file {path}: it adds up every row in code. Never add them up yourself.)"
            )
        return f"read_file {path.name}:\n{text}"
    return None


def _not_that_kind(hits: list[Any], kind: str) -> str:
    if not files_access.other_kind(hits, kind):
        return ""
    return f"(None of them is of the kind you asked for, {kind}. Did they say that kind themselves? Then tell them what this file really is. If it was your guess, just use the file.)\n"


def guessed_table(brain: Brain, rows: Any) -> str | None:
    """The same check for a table pasted straight into an app (paste_table): its figures are
    read ones, or it goes back. Live, 19 December: a table of "n/a" and "not in source"
    assists was pasted into a text file, skipping the check edit_document has."""
    if not isinstance(rows, list):
        return None
    from pyxi.agents.source_fill import empty_columns, period

    table = [r for r in rows if isinstance(r, list)]
    calls = getattr(brain, "_calls", None)
    if (gone := empty_columns(table)) and getattr(brain, "_empty_sent_back", None) is not calls:
        brain._empty_sent_back = calls
        names = ", ".join(repr(str(table[0][j])) for j in gone)
        by_year = sum(1 for r in table[1:] if r and period(str(r[0])) and "-" not in period(str(r[0])))
        why = (
            " If the page gives those figures by season (2008-09) and not by calendar year, they "
            "can't sit under the years: make the rows the seasons, as the page has them, or put "
            "them in a second table by season."
            if by_year >= 3
            else ""
        )
        return (
            f"paste_table: not done. {names} {'has' if len(gone) == 1 else 'have'} no figures at "
            f"all.{why} Otherwise leave {'it' if len(gone) == 1 else 'them'} out, and say in one "
            "line which figures you couldn't find. No new line of your own first."
        )
    text = "Add a table: " + "; ".join(" | ".join(str(c) for c in r) for r in table)
    return _guessed_figures(brain, text, _read_this_turn(brain, text), tool="paste_table")
