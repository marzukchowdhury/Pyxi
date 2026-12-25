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
_INLINE = re.compile(r"\*\*(.+?)\*\*|__(?![_\s])(.+?)(?<![_\s])__(?!_)|\*(.+?)\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)")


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


_SOURCES = re.compile(r"(?i)^#{0,6}\s*\**(references|works cited|bibliography|reference list)\**:?\s*$")
_COUNT = re.compile(r"(?is)\n+\s*[\[(]?\**word count\b[^\n]*\s*$")


def _paper(md: str, path: Path) -> None:
    """An essay with its sources: Times New Roman 12, double spaced, inch margins, the title in
    the middle, titles of books in italics, and each source hanging, on a page of its own. What
    APA and MLA both ask for; a student gets marks off without it."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Inches(1)
    for name in ("Normal", "Heading 1", "Heading 2", "Heading 3"):
        st = doc.styles[name]
        st.font.name, st.font.size = "Times New Roman", Pt(12)
        st.font.color.rgb = RGBColor(0, 0, 0)
        fonts = st.element.get_or_add_rPr().get_or_add_rFonts()
        for key in list(fonts.attrib):
            if "Theme" in key:
                del fonts.attrib[key]
        st.paragraph_format.line_spacing_rule = WD_LINE_SPACING.DOUBLE
        st.paragraph_format.space_before = st.paragraph_format.space_after = Pt(0)

    def runs(par: Any, text: str) -> None:
        pos = 0
        for m in re.finditer(r"\*\*(.+?)\*\*|(?<![\w*])[*_](?!\s)(.+?)(?<!\s)[*_](?![\w*])", text):
            par.add_run(text[pos : m.start()])
            run = par.add_run(m.group(1) or m.group(2))
            run.bold, run.italic = bool(m.group(1)) or None, bool(m.group(2)) or None
            pos = m.end()
        par.add_run(text[pos:])

    lines = [ln.strip() for ln in md.splitlines() if ln.strip() and not re.fullmatch(r"\s*([-*_])\1{2,}\s*", ln)]
    sources = False
    for i, line in enumerate(lines):
        h = _HEADING.match(line)
        bare = plain(h.group(2) if h else line).strip()
        if _SOURCES.match(line):
            sources = True
            par = doc.add_heading(bare.rstrip(":"), level=1)
            par.alignment, par.paragraph_format.page_break_before = WD_ALIGN_PARAGRAPH.CENTER, True
        elif i == 0 and (h or (len(bare) < 160 and not bare.endswith("."))):
            par = doc.add_paragraph()
            par.add_run(bare).bold = True
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif h:
            doc.add_heading(bare, level=2)
        elif sources:
            par = doc.add_paragraph()
            runs(par, re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line))
            par.paragraph_format.left_indent, par.paragraph_format.first_line_indent = Inches(0.5), Inches(-0.5)
        elif b := _BULLET.match(line):
            runs(doc.add_paragraph(style="List Bullet"), b.group(1))
        else:
            par = doc.add_paragraph()
            runs(par, line)
            par.paragraph_format.first_line_indent = Inches(0.5)
    doc.save(str(path))


def _docx(md: str, path: Path, *, one_page: bool = False) -> None:
    if any(_SOURCES.match(ln.strip()) for ln in md.splitlines()) and not any(_TABLE_ROW.match(ln) for ln in md.splitlines()):
        _paper(md, path)
        return
    from pyxi.agents import doc_looks

    doc_looks.write(md, path, one_page=one_page)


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


# Live, 24 December: a Word file that began "I can't save or create the file from here, but the
# email text is below, ready to paste into a new file", with the email under it.
_CANT_SAVE = re.compile(
    r"(?i)\A\W*(?:(?:i['\u2019]m |i am )?sorry[,.:]? (?:but )?|(?:just )?(?:a )?note:? )?i(?:['\u2019]m| am)? ?(?:can['\u2019]?t|cannot|unable to|not able to)\b"
    r"[^\n]{0,60}?\b(?:save|create|make|write|attach|export|produce|open|access|edit|name)\b[^\n]{0,40}?\b(?:file|document|folder|disk|computer)s?\b[^\n]*(?:\n[^\n]+)?\n\s*\n"
)


# Where the file goes was the writer's order, not a line of the document. Live, 25 December, under an
# action list's title: "Filed as a new Word document beside the original notes." Only a whole
# sentence, near the top or the end, that is about nothing else.
_FILED = re.compile(
    r"(?i)(?:(?<=[.!?:] )|(?<=^)|(?<=^[*_(]))(?:this (?:is|was) )?(?:filed|saved|delivered|created|provided|written) (?:as|in|to) (?:a |an |the )?(?:new |separate |single |one-page )*"
    r"(?:word |docx |pdf |\.docx )?(?:document|file|copy|docx)\b[^.\n|\"\u201c]{0,80}(?:\.(?=\s|$|[*_)])|(?=$))",
    re.M,
)


def the_piece(text: str) -> str:
    """The draft without what was said to the person around it, when a line across the page
    sets that apart. Only a short opening or closing goes, and never all there is."""
    text = text.strip()
    if (first := _CANT_SAVE.match(text)) and len(text) - first.end() > 60:
        text = re.sub(r"\A[-*_ \t]{3,}\n", "", text[first.end() :].strip()).strip()
    if (first := _RULE.search(text)) and 0 < first.start() <= 600 and _ASIDE.search(text[: first.start()]):
        text = text[first.end() :].strip() or text
    rules = list(_RULE.finditer(text))
    if rules and rules[0].start() > 0:
        last = rules[-1]
        after = text[last.end() :].strip()
        if not after or (len(after) <= 400 and _OFFER.search(after)):
            text = text[: last.start()].strip() or text
    for m in reversed(list(_FILED.finditer(text))):
        if (m.start() < 500 or len(text) - m.end() < 200) and len(text) > 200:
            text = text[: m.start()].rstrip(" ") + text[m.end() :]
    return _COUNT.sub("", text).strip() or text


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


def put_where_asked(files: list[str], task: str, beside: str = "") -> list[str]:
    """The person's copy, in the folder they named, else beside the file it was made from, else in Documents\\Pyxi with the rest of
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
            folder = asked_folder(task) or (Path(beside) if beside and Path(beside).is_dir() else pixel_common.pyxi_folder())
            folder.mkdir(parents=True, exist_ok=True)
            out.append(str(shutil.copy2(path, tidy._free(folder / path.name))))
        except OSError as exc:
            log.info("draft copy: left where it is (%s)", type(exc).__name__)
            out.append(name)
    return out


async def hand_over(md_path: Path, title: str, google: Any = None, *, one_page: bool = False) -> tuple[list[str], str]:
    """(the files for the card, a link for it). A PC with an app for Word documents gets the
    Word copy. One without, with Google connected, gets the draft as a new Google Doc in their
    Drive (opened in the browser, where they already work), and the plain-text copy kept on
    the PC. Otherwise the plain-text copy alone."""
    import asyncio

    word_app = await asyncio.to_thread(can_open, ".docx")
    if word_app:
        return [str(await asyncio.to_thread(reader_copy, md_path, title, word=True, one_page=one_page))], ""
    if google is not None and google.connected() and not getattr(google, "expired", False):
        try:
            docx = await asyncio.to_thread(reader_copy, md_path, title, word=True, one_page=one_page)
            if docx.suffix == ".docx":
                link = await google.docx_to_doc(docx, title)
                txt = await asyncio.to_thread(reader_copy, md_path, title, word=False)
                return [str(txt)], link
        except Exception as exc:
            log.info("draft copy: no Google Doc (%s); the text copy instead", type(exc).__name__)
    return [str(await asyncio.to_thread(reader_copy, md_path, title, word=False))], ""


def reader_copy(md_path: Path, title: str, *, word: bool | None = None, one_page: bool = False) -> Path:
    """The draft as a file a person opens: "<title>.docx" when this PC opens Word documents,
    else "<title>.txt". Beside the draft, in a folder of its own. The draft itself on doubt."""
    try:
        md = md_path.read_text(encoding="utf-8")
        folder = md_path.parent / "for you" / md_path.stem
        folder.mkdir(parents=True, exist_ok=True)
        if word if word is not None else can_open(".docx"):
            path = folder / f"{title}.docx"
            _docx(md, path, one_page=one_page)
        else:
            path = folder / f"{title}.txt"
            path.write_text(plain(md), encoding="utf-8")
        return path
    except Exception as exc:
        log.info("draft copy: kept the .md (%s)", type(exc).__name__)
        return md_path
