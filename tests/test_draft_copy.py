"""A writer's draft is handed over as a file any PC opens (agents/draft_copy.py)."""

from pathlib import Path

from docx import Document

from pyxi.agents.draft_copy import plain, reader_copy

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


def test_text_copy_when_the_pc_has_no_word_app(tmp_path: Path):
    md = tmp_path / "job_1-quill.md"
    md.write_text(MD, encoding="utf-8")
    out = reader_copy(md, "Top Five AI Models", word=False)
    assert out.name == "Top Five AI Models.txt"
    assert "**" not in out.read_text(encoding="utf-8")
