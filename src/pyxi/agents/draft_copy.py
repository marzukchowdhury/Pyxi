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

    for line in md.splitlines():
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
    doc.save(str(path))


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
