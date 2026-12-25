"""Ledger changing the file itself, when that is what they asked for.

Ledger saves its work as a copy beside the original ("budget (edited by Pyxi).xlsx"), and that
stays the default: nothing of theirs is written over unasked. Live, 1 December: "Add a total
row at the bottom", then "I want you to add it on this file, not a separate file. Can you do
that?" got a second copy, "(edited by Pyxi) (2)", and the row never reached the file they had
open. This is the other way, taken only when they say so:

1. ``wish`` reads the wish out of their own words (or the task written from them): "in this
   file", "not a separate file", "not a copy", "in place", "the same file".
2. ``original_of`` goes from a copy Ledger made back to the file it was made from, so "this
   file, not a separate file" said right after a copy means the original, never the copy.
3. ``save`` keeps a copy of the original as it was in Pyxi's backups, then puts the changed
   file in its place. When the original can't be written (an office app holds it, or it is
   read-only) the change goes to a copy as before, and the result says so.
4. ``sentences`` says which of those happened, in the job's result. Never "changed the file"
   for a copy.

Nothing is ever deleted here: not the original, not a backup.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pyxi.agents.pixel_common import out_dir_for, unique_path

log = logging.getLogger(__name__)

BACKUPS = "backups"  # under Pyxi's data folder
TOLD = "told-same-file"  # in the data folder, once the offer below has been made
OFFER = 'Say "in this file" next time and I\'ll change the original instead.'

# A whole file, by any of its names. Never "sheet" or "one": "on the same sheet" and "not a
# new one" are said about a tab or a chart far more often than about the file.
_FILE = r"(?:file|workbook|spreadsheet|document|doc|deck|presentation)"
_EXTRA = r"(?:separate\s+|new\s+|different\s+|second\s+|other\s+|extra\s+)*"
# Said about the file itself: change this one. ("In this file" is their word for it; "in this
# sheet" is not, it is how anyone names what they are looking at.)
_YES = re.compile(
    r"(?ix)"
    r"\b(?:in|on|to|into|inside)\s+(?:this|that)\s+(?:very\s+|same\s+|exact\s+)?file\b"
    rf"|\b(?:the|this|that)\s+same\s+{_FILE}\b"
    r"|\b(?:in|on|to|into|inside|overwrite|change|edit|update|modify)\s+(?:the|my)\s+(?:original|actual)"
    rf"(?:\s+{_FILE}\b|(?=\s*(?:[.,;!?]|$))|(?=\s+(?:and|not|instead|itself|please|one)\b))"
    r"|\bin[- ]?place\b(?!\s+of\b)"
    rf"|\bnot\s+(?:in\s+|on\s+|to\s+|as\s+)?(?:a|an|another|some|any)\s+{_EXTRA}(?:copy|{_FILE})\b"
    rf"|\b(?:no|without)\s+(?:a\s+|an\s+|any\s+)?{_EXTRA}(?:copy|copies)\b"
    r"|\b(?:don'?t|do\s+not|never|without)\s+(?:make|making|create|creating|save|saving)\s+(?:it\s+)?(?:as\s+)?"
    rf"(?:a|an|another)\s+{_EXTRA}(?:copy|{_FILE})\b"
    rf"|\binstead\s+of\s+(?:a|another|making\s+a|saving\s+a)\s+{_EXTRA}(?:copy|{_FILE})\b"
    rf"|\b(?:this|the|my)\s+{_FILE}\s+itself\b"
    rf"|\bdirectly\s+(?:in|on|to|into)\s+(?:this|the|my)\s+{_FILE}\b"
    r"|\b(?:overwrite|save\s+over|write\s+over)\s+(?:it|this|that|the\s+file|the\s+original)\b"
)
# Said the other way: a copy is wanted, or the original is to be left alone. This wins.
_NO = re.compile(
    r"(?ix)"
    r"\b(?:save|make|keep|as|create|want|in|on|to|into)\s+(?:it\s+)?(?:as\s+|in\s+|on\s+|to\s+)?(?:a|another)\s+(?:separate\s+|new\s+|different\s+|second\s+)*copy\b"
    r"|\bas\s+a\s+(?:separate|new|different)\s+file\b"
    r"|\b(?:keep|leave|don'?t\s+(?:touch|change|overwrite|edit|modify)|do\s+not\s+(?:touch|change|overwrite|edit|modify)|"
    r"without\s+(?:touching|changing|overwriting))\s+(?:the\s+|my\s+)?original\b"
    rf"|\bnot\s+(?:in|on|to|into)\s+(?:this|that|the\s+same|the\s+original|the)\s+{_FILE}\b"
    r"|\bnot\s+in[- ]?place\b"
)


def wish(text: str) -> bool | None:
    """Do these words ask for the change in the file itself? True: yes ("add it on this file,
    not a separate file"). False: they ask for a copy, or for the original to be left alone.
    None: they don't say either way."""
    text = " ".join(str(text or "").split())
    if not text:
        return None
    # "not a copy" reads as a wish for a copy to the looser pattern below: the yes is taken
    # out of the sentence first, and what is left is read for a no.
    rest = _YES.sub(" ", text)
    if _NO.search(rest):
        return False
    return True if rest != text else None


def wants_same_file(text: str) -> bool:
    """True when the words ask for the change in the file itself, not in a copy."""
    return wish(text) is True


def decide(said: str, task: str) -> bool:
    """Whether a job changes the file itself: what they said themselves comes first, and the
    task written from it only when their own words don't say either way."""
    own = wish(said)
    return own if own is not None else wants_same_file(task)


# ------------------------------------------------------------------ which file "this file" is
def _base(name: str) -> str:
    """A copy's name without "(edited by Pyxi)" and its number: the original's own stem."""
    from pyxi.agents.ledger import _EDITED

    return _EDITED.sub("", Path(name).stem).casefold()


def is_copy(path: Path | str) -> bool:
    """Is this named as one of Ledger's copies ("sales (edited by Pyxi) (2).xlsx")?"""
    from pyxi.agents.ledger import _EDITED

    return bool(_EDITED.search(Path(path).stem))


def _is(a: Path | str, b: Path | str) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def original_of(path: Path, jobs: Iterable[Any] = ()) -> Path:
    """The file a copy of Ledger's was made from, when ``path`` is such a copy and that file
    is still there; else ``path`` itself. The jobs that made copies say which file each came
    from; for a copy from before Pyxi started, the file of the original's name beside it."""
    path = Path(path)
    known = sorted(jobs or [], key=lambda j: -(getattr(j, "ended_at", 0) or getattr(j, "created_at", 0) or 0))
    for _ in range(5):  # a copy of a copy of a copy: a few steps back, never a loop
        if not is_copy(path):
            return path
        source: Path | None = None
        for job in known:
            if not any(_is(o, path) for o in getattr(job, "outputs", None) or []):
                continue
            for f in getattr(job, "files", None) or []:
                f = Path(str(f))
                if not _is(f, path) and _base(f.name) == _base(path.name) and f.is_file():
                    source = f
                    break
            if source is not None:
                break
        if source is None:
            # The same kind of file only; a copy of an old sales.xls is a .xlsx.
            for ext in (path.suffix, path.suffix[:-1] if path.suffix.lower() in (".xlsx", ".docx", ".pptx") else ""):
                beside = path.with_name(_original_name(path) + ext) if ext else None
                if beside is not None and beside.is_file() and not _is(beside, path):
                    source = beside
                    break
        if source is None:
            return path
        path = source
    return path


def _original_name(path: Path) -> str:
    from pyxi.agents.ledger import _EDITED

    return _EDITED.sub("", path.stem)


def without_copies(names: list[str]) -> list[str]:
    """Several files open, and they said "this file, not a separate file": the copies Ledger
    made are not what they mean. A copy is dropped when the file it was made from is among
    the names too; nothing else is."""
    plain = {(_base(n), Path(n).suffix.lower()) for n in names if not is_copy(n)}
    return [n for n in names if not (is_copy(n) and (_base(n), Path(n).suffix.lower()) in plain)]


# ------------------------------------------------------------------ saving over the original
@dataclass
class Saved:
    """Where one file's change went. ``in_place``: into the original itself, with ``backup``
    the copy of how it was. Else ``path`` is a copy and ``why`` says what stopped it:
    "locked" (an app holds the file), "read_only", "no_backup" (no safety copy could be
    kept, so the original was left alone) or "old" (a .xls, .doc or .ppt)."""

    original: Path
    path: Path
    in_place: bool = False
    backup: Path | None = None
    why: str = ""

    def record(self) -> dict[str, str]:
        """For the job's record: plain text only."""
        return {
            "file": str(self.original),
            "saved": str(self.path),
            "in_place": "yes" if self.in_place else "no",
            "backup": str(self.backup) if self.backup else "",
            "why": self.why,
        }


def backup_dir(data_dir: Path) -> Path:
    return Path(data_dir) / BACKUPS


def _stamp() -> str:
    return time.strftime("%Y-%m-%d %H.%M.%S")


def keep_backup(original: Path, folder: Path) -> Path:
    """A copy of the original as it is now, in Pyxi's backups: "sales (2026-12-01 14.03.22).xlsx".
    Raises OSError when it can't be kept whole."""
    folder.mkdir(parents=True, exist_ok=True)
    backup = unique_path(folder, f"{original.stem} ({_stamp()}){original.suffix}")
    shutil.copy2(original, backup)
    if backup.stat().st_size != original.stat().st_size:
        raise OSError(f"the safety copy of {original.name} came out a different size")
    return backup


def _held(original: Path) -> str:
    """Why the original can't be written right now: "read_only", "locked" (another program
    has it open and lets nobody else write), or "" when nothing stops it."""
    if not os.access(original, os.W_OK):
        return "read_only"
    try:
        original.open("r+b").close()  # opens for writing and changes nothing
    except OSError:  # a sharing violation is a PermissionError, which is one of these
        return "locked"
    return ""


def _put(tmp: Path, original: Path) -> None:
    """The finished file into the original's place, in one step: the original is whole
    before it and whole after it. Windows refuses while another program holds the file."""
    os.replace(tmp, original)


def _as_copy(target: Any, original: Path, tmp: Path | None) -> Path:
    """The change as a copy beside the original, the way Ledger saves by default. The file
    already written for the original's place is used when there is one."""
    from pyxi.agents.ledger import edited_name

    if tmp is not None and tmp.is_file():
        folder = out_dir_for(original)
        copy = unique_path(folder, edited_name(original))
        try:
            shutil.move(str(tmp), str(copy))
            return copy
        except OSError:
            log.info("ledger: the finished file could not be moved to %s", copy.name, exc_info=True)
    return target.save()


def save(target: Any, original: Path, backups: Path) -> Saved:
    """Save an opened file's changes into the original itself: a safety copy first, then the
    changed file in its place. When that can't be done the change is saved as a copy, and
    what comes back says why. The original is never left half-written, and never lost."""
    original = Path(original)
    if not _is(getattr(target, "path", original), original):
        # An old .xls opened as .xlsx: there is no writing that back into the .xls.
        return Saved(original, target.save(), why="old")
    if why := _held(original):
        return Saved(original, _as_copy(target, original, None), why=why)
    try:
        backup = keep_backup(original, backups)
    except OSError:
        log.warning("ledger: no safety copy of %s could be kept; it is left alone", original.name, exc_info=True)
        return Saved(original, _as_copy(target, original, None), why="no_backup")
    tmp: Path | None = None
    try:
        handle, name = tempfile.mkstemp(prefix=".pyxi-", suffix=original.suffix, dir=original.parent)
        os.close(handle)
        tmp = Path(name)
        target.save(tmp)
        _put(tmp, original)
    except OSError:
        # Held by the app after all (it lets others write, not replace), or the folder
        # can't be written: the original is as it was, and the change goes to a copy.
        log.info("ledger: %s could not be written over", original.name, exc_info=True)
        why = _held(original) or "locked"
        copy = _as_copy(target, original, tmp)
        return Saved(original, copy, backup=backup, why=why)
    finally:
        if tmp is not None and tmp.is_file():
            try:
                tmp.unlink()  # Pyxi's own half-second working file, never theirs
            except OSError:
                log.info("ledger: couldn't clear %s", tmp.name, exc_info=True)
    return Saved(original, original, in_place=True, backup=backup)


# ------------------------------------------------------------------ what the result says
def _where(copy: Path, original: Path) -> str:
    return "beside it" if _is(copy.parent, original.parent) else f"in {copy.parent}"


def open_in_genoffice(saved: list[Saved]) -> bool:
    """Is a file that was changed itself open in GenOffice, by its own list? It shows the file as it
    was until it is opened again."""
    from pyxi.companion.opendoc import genoffice_open

    return any(s.in_place and any(_is(s.original, p) for p in genoffice_open()) for s in saved)


def sentences(outputs: list[str], saved: list[Saved], shown: bool | None = None) -> list[str]:
    """Where a job's changes are, for its result: which file was changed itself, which
    change is in a copy and why. ``shown``: the file is open in an app right now (True), or
    nobody knows (None)."""
    out: list[str] = []
    mine = {os.path.normcase(os.path.abspath(str(s.path))) for s in saved}
    plain = [Path(o).name for o in outputs if os.path.normcase(os.path.abspath(str(o))) not in mine]
    if plain:
        out.append(f"Saved as {', '.join(plain)}, beside the original.")
    done = [s for s in saved if s.in_place]
    if done:
        names = " and ".join(s.original.name for s in done)
        kept = "a copy of how it was is" if len(done) == 1 else "copies of how they were are"
        changed = f"Changed {names} itself ({kept} kept in Pyxi's backups)."
        it = "it" if len(done) == 1 else "them"
        # An app that has the file open still shows it as it was, and saving from there
        # would put the old contents back over the change.
        if shown:
            # First, so that the card shows it: what is on their screen is the file as it was.
            out += [f"Close {names} without saving and open {it} again to see the change.", changed]
        elif len(done) == 1:
            out += [changed, "If it is open, close it without saving and open it again to see the change."]
        else:
            out += [changed, "If they are open, close them without saving and open them again to see the change."]
    for s in saved:
        if s.in_place:
            continue
        name, copy, where = s.original.name, s.path.name, _where(s.path, s.original)
        if s.why == "locked":
            out.append(
                f"{name} is open and locked by the app, so the change is in the copy {copy}, {where}. "
                "Close the file and ask again, and I'll put it in the original."
            )
        elif s.why == "read_only":
            out.append(
                f"{name} is read-only, so the change is in the copy {copy}, {where}. "
                "Turn read-only off and ask again, and I'll put it in the original."
            )
        elif s.why == "old":
            out.append(
                f"{name} is an old Office file I can't write back into, so the change is in the copy {copy}, {where}."
            )
        else:
            out.append(
                f"I couldn't keep a safety copy of {name}, so I left it alone. The change is in the copy {copy}, {where}."
            )
    return out


def offer_once(data_dir: Path | None) -> str:
    """The one sentence that says the original can be changed instead, the first time a
    copy is saved and never again ("" after that, or when it can't be noted as said)."""
    if data_dir is None:
        return ""
    mark = Path(data_dir) / TOLD
    try:
        if mark.exists():
            return ""
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(_stamp(), encoding="utf-8")
    except OSError:
        return ""
    return OFFER
