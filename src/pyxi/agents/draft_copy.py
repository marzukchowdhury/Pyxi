"""The copy of a writer's draft that a person is handed: a Word document when this PC has an
app for one, else plain text that Notepad shows cleanly.

Live, 6 December: Quill's report came on a card as "job_a21599-quill.md". "Open file" did
nothing: no app on the PC opens .md (most PCs have none), and a .md opened in Notepad shows
its # and ** marks as if the text were broken. The .md stays as Quill's working copy (Ledger
takes it into a Doc); the person gets a file with the draft's own name that opens anywhere.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def can_open(ext: str) -> bool:
    """Has Windows an app that opens files of this type? (False off Windows, or on doubt.)"""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    buf = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(1024)
    # AssocQueryStringW(ASSOCF_NOTRUNCATE, ASSOCSTR_EXECUTABLE, ext, "open", buf, &size)
    try:
        hr = ctypes.windll.shlwapi.AssocQueryStringW(0x20, 2, ext, "open", buf, ctypes.byref(size))
    except Exception:
        return False
    # A type with no app still answers, with Windows' own "How do you want to open this?".
    return hr == 0 and bool(buf.value) and not buf.value.lower().endswith("openwith.exe")


_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^\s*[-*+]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_TABLE_ROW = re.compile(r"^\s*\|.+\|\s*$")
_TABLE_RULE = re.compile(r"^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$")
_INLINE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__|\*(.+?)\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)")


def plain(md: str) -> str:
    """Markdown as plain text a person reads: no # or ** marks, links as "words (address)"."""

    def inline(s: str) -> str:
        def one(m: re.Match[str]) -> str:
            if m.group(5) is not None:
                return f"{m.group(5)} ({m.group(6)})"
            return next(g for g in m.groups()[:4] if g is not None)

        return _INLINE.sub(one, s)

    out: list[str] = []
    for line in md.splitlines():
        if re.fullmatch(r"\s*([-*_])\1{2,}\s*", line):
            out.append("")
        elif h := _HEADING.match(line):
            text = inline(h.group(2)).strip()
            out += ["", text.upper() if len(h.group(1)) == 1 else text]
        elif b := _BULLET.match(line):
            out.append(f"  • {inline(b.group(1))}")
        else:
            out.append(inline(line))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def _docx(md: str, path: Path) -> None:
    from docx import Document

    doc = Document()

    def runs(par, text: str) -> None:  # bold where the draft marked it
        pos = 0
        for m in re.finditer(r"\*\*(.+?)\*\*", text):
            if m.start() > pos:
                par.add_run(plain(text[pos : m.start()]).rstrip("\n"))
            par.add_run(m.group(1)).bold = True
            pos = m.end()
        if pos < len(text):
            par.add_run(plain(text[pos:]).rstrip("\n"))

    rows: list[list[str]] = []

    def table() -> None:
        if not rows:
            return
        wide = max(map(len, rows))
        t = doc.add_table(rows=0, cols=wide, style="Light Grid Accent 1")
        for row in rows:
            for cell, text in zip(t.add_row().cells, [*row, *[""] * (wide - len(row))], strict=True):
                runs(cell.paragraphs[0], text)
        doc.add_paragraph()
        rows.clear()

    for line in md.splitlines():
        if _TABLE_ROW.match(line):
            if not _TABLE_RULE.match(line):
                rows.append([c.strip() for c in line.strip().strip("|").split("|")])
            continue
        table()
        if not line.strip() or re.fullmatch(r"\s*([-*_])\1{2,}\s*", line):
            continue
        if h := _HEADING.match(line):
            level = len(h.group(1))
            doc.add_heading(plain(h.group(2)).strip(), level=0 if level == 1 else min(level - 1, 4))
        elif b := _BULLET.match(line):
            runs(doc.add_paragraph(style="List Bullet"), b.group(1))
        elif n := _NUMBERED.match(line):
            runs(doc.add_paragraph(style="List Number"), n.group(1))
        else:
            runs(doc.add_paragraph(), line.strip())
    table()
    doc.save(str(path))


# Words to the person around the piece ("I can't save the .docx from here, but here is the
# text to paste"), which are not part of it. Live, 24 December: they were the first thing in
# the invitation, and its name.
_ASIDE = re.compile(
    r"(?i)\b(?:i can(?:'|\u2019)?t|i cannot|i(?:'|\u2019)m (?:not able|unable)|i don(?:'|\u2019)t have access|"
    r"here(?:'|\u2019|\si)s (?:the|your|a)\b[^.\n]{0,60}\b(?:draft|text|version|copy|letter|email|note|message|"
    r"document|invitation|post|speech)|ready[- ]to[- ](?:paste|copy)|copy (?:it|this|the text) into)\b"
)
_OFFER = re.compile(r"(?i)^\W*(?:if you (?:tell|give|send|share|want|would|'d)|let me know|want me to|just tell me|tell me)\b")
_RULE = re.compile(r"(?m)^[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*$")


def the_piece(text: str) -> str:
    """The draft without what was said to the person around it, when a line across the page
    sets that apart. Only a short opening or closing goes, and never all there is."""
    text = text.strip()
    if (first := _RULE.search(text)) and 0 < first.start() <= 600 and _ASIDE.search(text[: first.start()]):
        text = text[first.end() :].strip() or text
    rules = list(_RULE.finditer(text))
    if rules and rules[0].start() > 0:
        last = rules[-1]
        after = text[last.end() :].strip()
        if not after or (len(after) <= 400 and _OFFER.search(after)):
            text = text[: last.start()].strip() or text
    return text


_SAVE = re.compile(r"(?i)\b(?:sav(?:e|ed|ing)|put|keep|store|leave)\b")
_PATH = re.compile(r"[A-Za-z]:[\\/][^\"<>|?*\r\n]+")
_FOLDER = re.compile(
    r"(?i)\b(?:in|into|to|on)\s+(?:(?:my|the|their|your)\s+)?((?:[\w&'.-]+\s+){1,5}?folder|desktop|documents|downloads)\b"
)
_NAMED = re.compile(r"(?i)\b(?:named|called|titled|(?:save|saved) (?:it )?as)\s+[\"\u201c']([^\"\u201d'\\/:*?<>|]{2,80})[\"\u201d']")
_NOT_THERE = ("windows", "program files", "program files (x86)", "programdata", "appdata")


def _theirs(path: Path) -> bool:
    """A folder of the person's own, not one of Windows' or an app's (temp folders are fine)."""
    import tempfile

    if path.is_relative_to(Path(tempfile.gettempdir())):
        return True
    return not {p.lower() for p in path.parts} & set(_NOT_THERE)


def asked_folder(task: str) -> Path | None:
    """The folder the task says to save in, when there is one of that name on this PC."""
    from pyxi import tidy

    if not _SAVE.search(task):
        return None
    for m in _PATH.finditer(task):
        words = m.group(0).rstrip()
        while len(words) > 3:  # "C:\\..\\Party folder). Leave the time": the longest part that is one
            words = words.rstrip(" .,;:)]'")
            path = Path(words)
            if path.is_dir():
                return path if _theirs(path) else None
            cut = max(words.rfind(c) for c in " .,;)")
            if cut <= 3:
                break
            words = words[:cut]
    for m in _FOLDER.finditer(task[_SAVE.search(task).start() :]):
        if found := tidy.find_folder(m.group(1)):
            return found
    return None


def asked_name(task: str) -> str:
    """The file name the task gives it, without its ending."""
    m = _NAMED.search(task)
    return re.sub(r"(?i)\.(?:docx?|txt|md|pdf|rtf)$", "", m.group(1).strip()).strip(" .") if m else ""


def put_where_asked(files: list[str], task: str) -> list[str]:
    """The person's copy, in the folder they named, else in Documents\\Pyxi with the rest of
    what Pyxi makes. Never over a file that is there; where it is, when it can't be moved."""
    import shutil

    from pyxi import tidy
    from pyxi.agents import pixel_common

    out: list[str] = []
    for name in files:
        path = Path(name)
        try:
            if "for you" not in path.parts:
                raise OSError("Quill's own draft: it stays")
            folder = asked_folder(task) or pixel_common.pyxi_folder()
            folder.mkdir(parents=True, exist_ok=True)
            out.append(str(shutil.copy2(path, tidy._free(folder / path.name))))
        except OSError as exc:
            log.info("draft copy: left where it is (%s)", type(exc).__name__)
            out.append(name)
    return out


async def hand_over(md_path: Path, title: str, google: Any = None) -> tuple[list[str], str]:
    """(the files for the card, a link for it). A PC with an app for Word documents gets the
    Word copy. One without, with Google connected, gets the draft as a new Google Doc in their
    Drive (opened in the browser, where they already work), and the plain-text copy kept on
    the PC. Otherwise the plain-text copy alone."""
    import asyncio

    word_app = await asyncio.to_thread(can_open, ".docx")
    if word_app:
        return [str(await asyncio.to_thread(reader_copy, md_path, title, word=True))], ""
    if google is not None and google.connected() and not getattr(google, "expired", False):
        try:
            docx = await asyncio.to_thread(reader_copy, md_path, title, word=True)
            if docx.suffix == ".docx":
                link = await google.docx_to_doc(docx, title)
                txt = await asyncio.to_thread(reader_copy, md_path, title, word=False)
                return [str(txt)], link
        except Exception as exc:
            log.info("draft copy: no Google Doc (%s); the text copy instead", type(exc).__name__)
    return [str(await asyncio.to_thread(reader_copy, md_path, title, word=False))], ""


def reader_copy(md_path: Path, title: str, *, word: bool | None = None) -> Path:
    """The draft as a file a person opens: "<title>.docx" when this PC opens Word documents,
    else "<title>.txt". Beside the draft, in a folder of its own. The draft itself on doubt."""
    try:
        md = md_path.read_text(encoding="utf-8")
        folder = md_path.parent / "for you" / md_path.stem
        folder.mkdir(parents=True, exist_ok=True)
        if word if word is not None else can_open(".docx"):
            path = folder / f"{title}.docx"
            _docx(md, path)
        else:
            path = folder / f"{title}.txt"
            path.write_text(plain(md), encoding="utf-8")
        return path
    except Exception as exc:
        log.info("draft copy: kept the .md (%s)", type(exc).__name__)
        return md_path
