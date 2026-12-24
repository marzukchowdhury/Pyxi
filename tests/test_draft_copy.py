"""A writer's draft is handed over as a file any PC opens (agents/draft_copy.py)."""

from pathlib import Path

from docx import Document

from pyxi.agents.draft_copy import (
    asked_folder,
    asked_name,
    plain,
    put_where_asked,
    reader_copy,
    the_piece,
)

MD = """# Top Five AI Models

An opening line with **bold** words and a [link](https://example.com).

## The five

- Alpha Nine: 93.7
- Beta Two: 92.5

1. First point
2. Second point

---

## Conclusion

Alpha Nine is the pick.
"""


def test_plain_text_has_no_markdown_marks():
    text = plain(MD)
    assert "#" not in text and "**" not in text and "---" not in text
    assert "TOP FIVE AI MODELS" in text and "The five" in text
    assert "bold words and a link (https://example.com)" in text
    assert "  • Alpha Nine: 93.7" in text


def test_word_copy_keeps_headings_lists_and_bold(tmp_path: Path):
    md = tmp_path / "job_1-quill.md"
    md.write_text(MD, encoding="utf-8")
    out = reader_copy(md, "Top Five AI Models", word=True)
    assert out.name == "Top Five AI Models.docx" and out.is_file()
    doc = Document(str(out))
    styles = [(p.style.name, p.text) for p in doc.paragraphs]
    assert ("Title", "Top Five AI Models") in styles
    assert ("Heading 1", "Conclusion") in styles
    assert ("List Bullet", "Alpha Nine: 93.7") in styles
    assert ("List Number", "Second point") in styles
    bold = [r.text for p in doc.paragraphs for r in p.runs if r.bold]
    assert bold == ["bold"]


class FakeGoogle:
    def __init__(self, ok: bool = True):
        self.ok, self.sent = ok, []
        self.expired = False

    def connected(self) -> bool:
        return True

    async def docx_to_doc(self, path, title):
        self.sent.append((Path(path).suffix, title))
        if not self.ok:
            raise RuntimeError("Google said no")
        return "https://docs.google.com/document/d/new1/edit"


async def test_no_word_app_and_google_connected_gets_a_google_doc(tmp_path: Path, monkeypatch):
    from pyxi.agents import draft_copy

    monkeypatch.setattr(draft_copy, "can_open", lambda ext: False)
    md = tmp_path / "job_1-quill.md"
    md.write_text(MD, encoding="utf-8")
    g = FakeGoogle()
    files, link = await draft_copy.hand_over(md, "Top Five AI Models", g)
    assert link == "https://docs.google.com/document/d/new1/edit"
    assert g.sent == [(".docx", "Top Five AI Models")]  # the Word copy, so headings carry over
    assert files[0].endswith("Top Five AI Models.txt")  # and a copy that opens on the PC


async def test_word_app_gets_the_word_file_and_no_upload(tmp_path: Path, monkeypatch):
    from pyxi.agents import draft_copy

    monkeypatch.setattr(draft_copy, "can_open", lambda ext: True)
    md = tmp_path / "job_1-quill.md"
    md.write_text(MD, encoding="utf-8")
    g = FakeGoogle()
    files, link = await draft_copy.hand_over(md, "Report", g)
    assert files[0].endswith("Report.docx") and link == "" and not g.sent


async def test_google_refusing_falls_back_to_text(tmp_path: Path, monkeypatch):
    from pyxi.agents import draft_copy

    monkeypatch.setattr(draft_copy, "can_open", lambda ext: False)
    md = tmp_path / "job_1-quill.md"
    md.write_text(MD, encoding="utf-8")
    files, link = await draft_copy.hand_over(md, "Report", FakeGoogle(ok=False))
    assert link == "" and files[0].endswith("Report.txt")


async def test_the_upload_asks_google_to_make_a_doc(tmp_path: Path, monkeypatch):
    import httpx

    from pyxi.connectors.google import GoogleConnector

    seen = {}

    def answer(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(req.url), req.content
        seen["type"] = req.headers["content-type"]
        return httpx.Response(200, json={"id": "abc"})

    g = GoogleConnector(tmp_path / "c", tmp_path / "d")

    async def token() -> str:
        return "t"

    monkeypatch.setattr(g, "_token", token)
    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(g, "_client", lambda: client)
    f = tmp_path / "r.docx"
    f.write_bytes(b"PK\x03\x04 word bytes")
    link = await g.docx_to_doc(f, "My Report")
    assert link == "https://docs.google.com/document/d/abc/edit"
    assert seen["url"].startswith("https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart")
    assert seen["type"].startswith("multipart/related; boundary=")
    assert b'"mimeType": "application/vnd.google-apps.document"' in seen["body"]
    assert b'"name": "My Report"' in seen["body"] and b"PK\x03\x04 word bytes" in seen["body"]


def test_text_copy_when_the_pc_has_no_word_app(tmp_path: Path):
    md = tmp_path / "job_1-quill.md"
    md.write_text(MD, encoding="utf-8")
    out = reader_copy(md, "Top Five AI Models", word=False)
    assert out.name == "Top Five AI Models.txt"
    assert "**" not in out.read_text(encoding="utf-8")


ASIDE = """I can't create or save the .docx file directly from here. But here is the complete,
ready-to-paste invitation text. Copy it into Word.

---

**You're Invited!**

Saturday 10 January, 2pm

---

If you tell me the address, I'll fill it in for you."""


def test_words_to_the_person_are_not_part_of_the_piece():
    """Live, 24 December: a party invitation opened with them, and was named after them."""
    assert the_piece(ASIDE) == "**You're Invited!**\n\nSaturday 10 January, 2pm"


def test_a_piece_with_lines_across_it_is_left_whole():
    for text in (
        MD.strip(),
        "Here's a truth about bread.\n\n---\n\nIt takes time.",
        "One.\n\n---\n\nTwo.",
        "I can't save this file.",
    ):
        assert the_piece(text) == text


def test_the_folder_and_name_they_gave(tmp_path: Path, monkeypatch):
    folder = tmp_path / "Party stuff"
    folder.mkdir()
    task = (
        f'Write a Word document. Save it as a Word file named "Garden Party.docx" in the Party stuff folder '
        f"on the desktop ({folder}). Leave the place for the host."
    )
    assert asked_folder(task) == folder and asked_name(task) == "Garden Party"
    assert asked_folder(f"Write about {folder}") is None  # nothing about saving there
    assert asked_folder("Save it in C:\\Windows") is None
    assert asked_name("Write a letter to Sam") == ""
    seen = []
    monkeypatch.setattr("pyxi.tidy.find_folder", lambda name: seen.append(name) or folder)
    assert asked_folder("Write it, and save it in my Party stuff folder") == folder
    assert seen == ["Party stuff folder"]


def test_it_is_put_there_and_never_over_another_file(tmp_path: Path):
    folder = tmp_path / "Party"
    folder.mkdir()
    (folder / "Invite.txt").write_text("theirs")
    md = tmp_path / "job_1-quill.md"
    md.write_text("Hello", encoding="utf-8")
    made = reader_copy(md, "Invite", word=False)
    out = put_where_asked([str(made)], f"Write it and save it in {folder}")
    assert out == [str(folder / "Invite (2).txt")] and (folder / "Invite.txt").read_text() == "theirs"
    assert Path(put_where_asked([str(made)], "Write it")[0]).parent.name == "Pyxi"


def test_a_table_is_a_table_in_word(tmp_path: Path):
    md = tmp_path / "job_1-quill.md"
    md.write_text("Prices:\n\n| Item | Price |\n|---|---:|\n| Bread | **$4** |\n| Jam |\n\nThanks", encoding="utf-8")
    doc = Document(str(reader_copy(md, "Prices", word=True)))
    [t] = doc.tables
    assert [[c.text for c in r.cells] for r in t.rows] == [["Item", "Price"], ["Bread", "$4"], ["Jam", ""]]
    assert [p.text for p in doc.paragraphs if p.text] == ["Prices:", "Thanks"]
