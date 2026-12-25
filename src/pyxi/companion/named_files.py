"""The files a request names, found by those names.

Live, 24 December: "compare 'quote Brightline.docx' and 'quote Northpeak.docx' in Desktop\\...\\work4"
was handed to Quill in words, with no file, and he said he couldn't open them. The names and the
folder were both there. So a job started without its files gets the ones it names, when a file of
exactly that name is there: in the folder they said, where people keep things, among what Pyxi
made, or in the folders they let Pyxi search. Nothing is guessed: a name that isn't found, or that
two files share, is left for the model to ask about.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

_EXT = r"docx?|pdf|txt|md|xlsx?|xlsm|csv|tsv|pptx?|rtf|odt"
_QUOTED = re.compile(rf"[\"'\u201c\u2018]([^\"'\u201c\u201d\u2018\u2019\n\\/:*?<>|]{{1,120}}\.(?:{_EXT}))[\"'\u201d\u2019]", re.I)
_BARE = re.compile(rf"(?<![\w\\/.'\"-])([\w()&-][\w()&.-]{{0,80}}\.(?:{_EXT}))\b", re.I)
_WHOLE = re.compile(rf"[A-Za-z]:[\\/][^\"'<>|?*\n]{{1,240}}?\.(?:{_EXT})\b", re.I)
_FOLDER = re.compile(r"(?i)(?:[A-Za-z]:[\\/]|\b(?:Desktop|Documents|Downloads|Pictures|OneDrive)\b)[^\"'\u201c\u201d<>|?*\n,;]{0,200}")


def _folders(text: str) -> list[Path]:
    """The folders the words spell out: the longest part of each that is really there."""
    from pyxi.tidy import known_folder

    out: list[Path] = []
    for m in _FOLDER.finditer(text):
        said = m[0].strip()
        first = re.match(r"(?i)(desktop|documents|downloads|pictures|onedrive)\b[\\/]?", said)
        if first:
            root = known_folder(first[1].lower())
            rest = said[first.end() :]
        else:
            root, rest = Path(said[:3]), said[3:]
        if root is None:
            continue
        words = re.split(r"(?=[ \\/])", rest)
        for n in range(len(words), -1, -1):
            try:
                folder = root / "".join(words[:n]).strip(" .\\/")
                if folder.is_dir() and folder != Path(folder.anchor):
                    out.append(folder)
                    break
            except OSError:
                continue
    return list(dict.fromkeys(out))


def names_in(text: str) -> list[str]:
    names = [m[1].strip() for m in _QUOTED.finditer(text)]
    names += [m[1] for m in _BARE.finditer(_QUOTED.sub(" ", text))]
    return list(dict.fromkeys(names))


def find(brain: Brain, *texts: str) -> list[str]:
    """Full paths of the files these words name (their own words first), each found for certain."""
    from pyxi import files_access
    from pyxi.companion.opendoc import made_by_pyxi
    from pyxi.tidy import known_folder

    text = "\n".join(t for t in texts if t)
    out = [m[0] for m in _WHOLE.finditer(text) if Path(m[0]).is_file()]
    names = [n for n in names_in(_WHOLE.sub(" ", text)) if all(Path(o).name.casefold() != n.casefold() for o in out)][:6]
    if not names:
        return list(dict.fromkeys(out))
    said = _folders(text)
    usual = [f for k in ("desktop", "documents", "downloads") if (f := known_folder(k)) is not None]
    for name in names:
        hits = [f / name for f in said if (f / name).is_file()][:1]
        if not hits:
            hits = [f / name for f in usual if (f / name).is_file()]
        if not hits:
            try:
                hits = [p for p in made_by_pyxi(brain) if p.name.casefold() == name.casefold()][:1]
            except Exception:
                hits = []
        if not hits:
            try:
                access = files_access.load(brain.settings.data_dir)
                if access.enabled:
                    hits = [Path(h.path) for h in files_access.search(name, access, "") if Path(h.path).name.casefold() == name.casefold()]
            except Exception:
                hits = []
        if len(hits) == 1:
            out.append(str(hits[0]))
    return list(dict.fromkeys(out))
