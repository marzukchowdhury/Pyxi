"""Opt-in file access: "Let Pyxi search my files".

Off until the user turns it on (a consent card the first time Pyxi wants to look, or the switch
in Settings). It only ever looks inside the folders they allow (Documents, Desktop, Downloads
and Pictures to start with). The choice lives in the data dir as ``file_access.json``.

Search asks the Windows Search index first (instant, and it knows file contents), and falls
back to a quick walk of the allowed folders when the index isn't there or has nothing. Reading
gives the model plain text: text files as they are, Word, PDF, Excel and PowerPoint outlined.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

FILE = "file_access.json"
SKIP_DIRS = {
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "$recycle.bin",
    "appdata",
    ".cache",
    "site-packages",
}
TEXT_EXTS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".log", ".xml", ".html", ".htm", ".yaml", ".yml",
    ".ini", ".py", ".js", ".ts", ".tsx", ".css", ".sql", ".rtf",
}  # fmt: skip


def default_folders() -> list[str]:
    home = Path.home()
    return [str(home / name) for name in ("Documents", "Desktop", "Downloads", "Pictures")]


@dataclass
class FileAccess:
    enabled: bool = False
    folders: list[str] = field(default_factory=lambda: default_folders())
    asked: bool = False  # the consent card has been shown (so a "no" sticks)

    def public(self) -> dict:
        return asdict(self)


def load(data_dir: Path) -> FileAccess:
    try:
        raw = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return FileAccess()
    folders = [str(f) for f in raw.get("folders") or [] if str(f).strip()]
    return FileAccess(bool(raw.get("enabled")), folders, bool(raw.get("asked")))


def save(data_dir: Path, access: FileAccess) -> FileAccess:
    clean, seen = [], set()
    for f in access.folders:
        p = str(Path(str(f).strip().strip('"')).expanduser())
        if p and p.lower() not in seen:
            seen.add(p.lower())
            clean.append(p)
    access.folders = clean[:20]
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    (Path(data_dir) / FILE).write_text(json.dumps(access.public(), indent=2), encoding="utf-8")
    return access


def allowed(path: Path, access: FileAccess) -> bool:
    """Inside one of the allowed folders (after resolving .. and links)."""
    try:
        real = Path(path).resolve()
    except OSError:
        return False
    for folder in access.folders:
        try:
            real.relative_to(Path(folder).resolve())
            return True
        except (ValueError, OSError):
            continue
    return False


# ---------------------------------------------------------------------------- search
@dataclass
class Hit:
    path: str
    size: int
    modified: float

    def line(self) -> str:
        when = time.strftime("%Y-%m-%d", time.localtime(self.modified))
        kb = max(1, self.size // 1024)
        return f"{self.path} ({kb:,} KB, changed {when})"


def among(paths: list[Path], query: str, kind: str = "", limit: int = 8) -> list[Hit]:
    """Of these files, the ones whose name has every word asked for (none for no words)."""
    words, kinds, out = _words(query), _kinds(kind), []
    for p in paths if words else []:
        if (not kinds or p.suffix.lower() in kinds) and all(w in p.name.lower() for w in words):
            try:
                out.append(Hit(str(p), p.stat().st_size, p.stat().st_mtime))
            except OSError:
                continue
    return out[:limit]


def _words(query: str) -> list[str]:
    return [w for w in re.findall(r"[\w.-]+", query.lower()) if len(w) > 1][:6]


def _kinds(kind: str) -> set[str]:
    return {
        "pdf": {".pdf"},
        "image": {".jpg", ".jpeg", ".png", ".webp", ".heic", ".gif", ".bmp", ".tif", ".tiff"},
        "word": {".docx", ".doc", ".odt", ".rtf"},
        "excel": {".xlsx", ".xlsm", ".xls", ".csv", ".ods"},
        "powerpoint": {".pptx", ".ppt", ".odp"},
        "text": TEXT_EXTS,
    }.get(kind.lower().strip(), set())


def search_index(query: str, folders: list[str], limit: int = 20) -> list[Hit] | None:
    """The Windows Search index (None when it isn't available). Matches names and contents."""
    if os.name != "nt":
        return None
    try:
        import comtypes.client  # comes with uiautomation
    except ImportError:
        return None
    words = _words(query)
    if not words:
        return []
    scopes = " OR ".join(
        "SCOPE='file:" + Path(f).as_posix().replace("'", "''") + "'" for f in folders
    )
    # _words keeps only letters, digits, dots and dashes, so nothing here can break the query.
    terms = " AND ".join(
        f"(System.FileName LIKE '%{w}%' OR CONTAINS(*, '\"{w}*\"'))" for w in words
    )
    sql = (
        f"SELECT TOP {int(limit)} System.ItemPathDisplay, System.Size, System.DateModified "
        f"FROM SystemIndex WHERE ({scopes}) AND ({terms}) AND System.FileAttributes <> 16 "
        "ORDER BY System.DateModified DESC"
    )
    try:
        conn = comtypes.client.CreateObject("ADODB.Connection")
        conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        try:
            rs = comtypes.client.CreateObject("ADODB.Recordset")
            rs.Open(sql, conn)
            hits = []
            while not rs.EOF:
                path = str(rs.Fields.Item(0).Value or "")
                if path and Path(path).is_file():
                    st = Path(path).stat()
                    hits.append(Hit(path, st.st_size, st.st_mtime))
                rs.MoveNext()
            rs.Close()
            return hits
        finally:
            conn.Close()
    except Exception:
        return None


def search_walk(
    query: str,
    folders: list[str],
    limit: int = 20,
    budget_s: float = 3.0,
    kinds: set[str] | None = None,
) -> list[Hit]:
    """Walk the allowed folders for names containing every word, newest first. When no name has
    them all ("Resume v1 Resume v2"), names with the most of them come back instead."""
    words = list(dict.fromkeys(_words(query)))
    deadline = time.monotonic() + budget_s
    hits: list[Hit] = []
    partial: list[tuple[int, Hit]] = []
    for folder in folders:
        root = Path(folder)
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")
            ]
            for name in filenames:
                low = name.lower()
                if kinds and Path(low).suffix not in kinds:
                    continue
                score = sum(w in low for w in words)
                if words and not score:
                    continue
                p = Path(dirpath) / name
                try:
                    st = p.stat()
                except OSError:
                    continue
                hit = Hit(str(p), st.st_size, st.st_mtime)
                if score == len(words):
                    hits.append(hit)
                elif len(words) > 1 and len(partial) < limit * 20:
                    partial.append((score, hit))
            if time.monotonic() > deadline or len(hits) > limit * 10:
                break
        if time.monotonic() > deadline:
            break
    hits.sort(key=lambda h: h.modified, reverse=True)
    if not hits and partial:
        best = max(score for score, _ in partial)
        floor = max(1, best - 1) if best > 1 else 1
        partial = [(sc, h) for sc, h in partial if sc >= floor]
        partial.sort(key=lambda sh: (-sh[0], -sh[1].modified))
        return [h for _, h in partial[:limit]]
    return hits[:limit]


def folders_called(query: str, said: str, folders: list[str], budget_s: float = 1.5) -> tuple[list[Path], str]:
    """The folders these words name, and the query without that name. Their own words count when
    they put something in it ("the quotes in work7", "my Clients folder"), the query whenever the
    name is in it whole. Live, 24 December: "compare the two quotes in work7" compared the ones
    of the same names in work6."""
    flat = lambda t: " " + " ".join(re.findall(r"\w+", t.lower())) + " "  # noqa: E731
    asked, words, found = flat(query), flat(said), {}
    deadline = time.monotonic() + budget_s
    for root in map(Path, folders):
        for dirpath, dirnames, _ in os.walk(root) if root.is_dir() else ():
            deep = len(Path(dirpath).relative_to(root).parts)
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for d in dirnames:
                name = flat(d).strip()
                if len(name) < 3:
                    continue
                theirs = re.search(rf" (?:in|inside|from|under|within|into)(?: (?:my|the|our|a|that|this))?(?: folder)?(?: called| named)? {re.escape(name)} | {re.escape(name)} folder ", words)
                if theirs or f" {name} " in asked:
                    found.setdefault(name, (bool(theirs), []))[1].append(Path(dirpath) / d)
            if deep >= 4:
                dirnames[:] = []
            if time.monotonic() > deadline:
                break
    if not found:
        return [], query
    # Their own words before the query's, and the longest name of those.
    name = max(found, key=lambda n: (found[n][0], len(n)))
    left = asked.replace(f" {name} ", " ").replace(" folder ", " ").strip()
    return found[name][1], left


def elsewhere(said: str, paths: list[str], access: FileAccess) -> str:
    """The folder they put these in, when none of them is there ("" when they are, or named none).
    What stands somewhere else is theirs to be told about, never used as if it were the one."""
    where, _ = folders_called("", said, access.folders)
    if not where or not paths or any(w == Path(p) or w in Path(p).parents for w in where for p in paths):
        return ""
    return where[0].name


def other_kind(hits: list[Hit], kind: str) -> bool:
    """None of these is of the kind asked for: search() found them by name among the others."""
    kinds = _kinds(kind)
    return bool(kinds and hits) and not any(Path(h.path).suffix.lower() in kinds for h in hits)


def listed(said: str, access: FileAccess, limit: int = 12) -> tuple[str, list[str]]:
    """The folder they named, one of the allowed ones or one inside them, and the names of the
    newest files in it: what is there when no name fits the words. ("", []) when they named none."""
    words = " ".join(re.findall(r"\w+", said.lower()))
    named = [Path(f) for f in access.folders if (n := " ".join(re.findall(r"\w+", Path(f).name.lower()))) and re.search(rf"\b{re.escape(n)}\b", words)]
    for folder in [*folders_called("", said, access.folders)[0], *named]:
        files: list[tuple[float, str]] = []
        try:
            for e in os.scandir(folder):
                if e.is_file() and not e.name.startswith((".", "~$")) and e.name.lower() != "desktop.ini":
                    files.append((e.stat().st_mtime, e.name))
        except OSError:
            continue
        if files:
            return folder.name, [name for _, name in sorted(files, reverse=True)[:limit]]
    return "", []


def search(
    query: str, access: FileAccess, kind: str = "", limit: int = 15, use_index: bool = True, said: str = ""
) -> list[Hit]:
    """The files that fit. The kind is often the model's own guess: when no file of it fits, those
    of any other kind with every word in their name (other_kind tells). Live, 25 December: "the
    minutes in my Docs folder" was looked for as a Word file, and minutes.txt stood there."""
    where, left = folders_called(query, said, access.folders)
    hits = _search(query, access, kind, limit, use_index, where, left)
    if hits or not _kinds(kind):
        return hits
    wanted = [w for w in (_words(query), _words(left)) if w]
    found = _search(query, access, "", limit * 3, use_index, where, left)
    return [h for h in found if any(all(w in Path(h.path).name.lower() for w in words) for words in wanted)][:limit]


def _search(query: str, access: FileAccess, kind: str, limit: int, use_index: bool, where: list[Path], left: str) -> list[Hit]:
    kinds = _kinds(kind)
    if where:
        inside = [h for h in search_walk(left, [str(f) for f in where], limit, kinds=kinds or None) if allowed(Path(h.path), access)]
        if inside:
            return inside
    hits = search_index(query, access.folders, limit * 3) if use_index else None
    if hits:
        hits = [h for h in hits if allowed(Path(h.path), access)]
        if kinds:
            hits = [h for h in hits if Path(h.path).suffix.lower() in kinds]
    if not hits:  # no index, or it found nothing (new files, folders it doesn't cover)
        hits = search_walk(query, access.folders, limit, kinds=kinds or None)
    return hits[:limit]


# ---------------------------------------------------------------------------- read
def _pdf_text(path: Path, max_chars: int) -> str:
    """A PDF for the model: columns in reading order, tables as tables, the running header and
    footer left out (agents/pdf_layout.py). "" when that reader can't read it: the plain one
    is used then. No OCR here: a quick look at a file never waits on a scan."""
    try:
        from pyxi.agents import pdf_layout

        layout = pdf_layout.read(path, ocr=False, max_chars=max_chars)
    except Exception:
        return ""
    pages = [f"[page {i}]\n{t}" for i, t in enumerate(layout.page_texts(marks=True), 1) if t]
    if not pages:
        return ""
    return f"PDF, {layout.pages} pages.\n" + "\n\n".join(pages)


def read_text(path: Path, max_chars: int = 8000) -> str:
    ext = path.suffix.lower()
    if ext in TEXT_EXTS:
        text = path.read_text(encoding="utf-8", errors="replace")
    elif ext == ".pdf" and (text := _pdf_text(path, max_chars)):
        pass
    elif ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if reader.is_encrypted and reader.decrypt("") == 0:
            raise ValueError(f"{path.name} is password-protected. Ask Pixel to unlock it first.")
        pages = []
        for i, page in enumerate(reader.pages, 1):
            pages.append(f"[page {i}] {page.extract_text() or ''}")
            if sum(map(len, pages)) > max_chars:
                break
        text = f"PDF, {len(reader.pages)} pages.\n" + "\n".join(pages)
    elif ext in (".docx", ".xlsx", ".xlsm", ".pptx"):
        from pyxi.agents.ledger import open_local

        text = open_local(path).describe()
    elif ext in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}:
        from PIL import Image

        with Image.open(path) as img:
            text = f"An image, {img.width}x{img.height} px, {img.format}, {path.stat().st_size // 1024:,} KB."
    else:
        raise ValueError(f"I can't read {ext or 'that kind of'} files.")
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n... (cut; {len(text):,} characters in all)"
    return text
