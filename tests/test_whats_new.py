"""The website's What's new page follows every public release (scripts/whats_new.py): no release
without its words, and once it is out the page's sources say so. Nothing is published here."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release  # noqa: E402
import whats_new  # noqa: E402

MORE = '''"""words"""
NEXT = ("0.2.0", "It's “quicker”.", [
    ("New", ["One thing.", "Another."]),
])

CHANGES = [
    ("0.1.9", "1 December 2026", "Before.", [
        ("", ["Old."]),
    ]),
]
'''
OUT = {
    "tag_name": "v0.2.0",
    "name": "Pyxi 0.2.0 beta",
    "published_at": "2026-12-15T20:00:00Z",
    "body": "notes",
    "assets": [{"name": "latest.yml", "size": 3}, {"name": "Pyxi-Setup.exe", "size": 180 * 2**20}],
}


@pytest.fixture
def web(tmp_path):
    (tmp_path / "site").mkdir()
    (tmp_path / "site/more.py").write_text(MORE, encoding="utf-8")
    (tmp_path / "site/releases.json").write_text('[{"tag": "v0.1.9"}]', encoding="utf-8")
    (tmp_path / "site.config.json").write_text('{\n  "version": "0.1.9",\n  "downloadSize": "1 MB"\n}\n', encoding="utf-8")
    return tmp_path


def test_a_public_release_without_its_words_stops(web, capsys):
    whats_new.check("0.2.0", web=web)
    whats_new.check("0.1.9", web=web)  # one the page already lists, published again
    with pytest.raises(SystemExit) as stop:
        whats_new.check("0.3.0", web=web)
    assert "0.3.0" in str(stop.value) and "NEXT" in str(stop.value)
    whats_new.check("0.3.0", build_only=True, web=web)  # a build publishes nothing: told, not stopped
    assert "WARNING" in capsys.readouterr().out


def test_a_release_that_is_out_moves_to_the_top_of_the_page(web):
    assert whats_new.apply(OUT, web=web)
    source = (web / "site/more.py").read_text(encoding="utf-8")
    space: dict = {}
    exec(compile(ast.parse(source), "more.py", "exec"), space)
    assert space["NEXT"] is None
    assert space["CHANGES"][0] == ("0.2.0", "15 December 2026", "It's “quicker”.", [("New", ["One thing.", "Another."])])
    assert [c[0] for c in space["CHANGES"]] == ["0.2.0", "0.1.9"]
    assert [r["tag"] for r in json.loads((web / "site/releases.json").read_text(encoding="utf-8"))] == ["v0.2.0", "v0.1.9"]
    assert json.loads((web / "site.config.json").read_text(encoding="utf-8")) == {"version": "0.2.0", "downloadSize": "180 MB"}
    before = source
    assert not whats_new.apply(OUT, web=web)  # run again, it changes nothing
    assert (web / "site/more.py").read_text(encoding="utf-8") == before


def test_a_website_that_fails_never_hides_that_the_release_is_out(monkeypatch):
    def broken(v):
        raise SystemExit("no network")

    monkeypatch.setattr(whats_new, "follow", broken)
    said = release.update_website("0.2.0")
    assert "0.2.0 IS OUT" in said and "no network" in said and "whats_new.py --publish" in said


def test_the_real_page_has_words_waiting_or_none():
    parts = whats_new._parts((ROOT / "website/site/more.py").read_text(encoding="utf-8"))
    waiting = parts["NEXT"][1]
    assert waiting is None or (len(waiting) == 3 and waiting[0] not in {c[0] for c in parts["CHANGES"][1]})
