"""How a Word document looks, for the built-in PDF renderer (pixel_render.py): each paragraph's
font, size, spacing, indents and alignment, the page's margins, and its header and footer.

Without it every Word file came out in one plain Arial: a paper laid out in APA lost its title
page, its double spacing and its page numbers on the way to the PDF a student hands in.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from docx.oxml.ns import qn

log = logging.getLogger(__name__)
_ALIGN = {"center": 1, "right": 2, "end": 2, "both": 4, "distribute": 4, "left": 0, "start": 0}
_FACES = ("", " Bold", " Italic", " Bold Italic")
LINE = {"calibri": 1.22, "consolas": 1.17, "cambria": 1.17, "segoe ui": 1.33, "georgia": 1.14}


@lru_cache(maxsize=1)
def _installed() -> dict[str, Path]:
    """Font names as Windows lists them ("georgia bold"), with their files."""
    out: dict[str, Path] = {}
    try:
        import winreg

        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                    for i in range(winreg.QueryInfoKey(key)[1]):
                        name, file, _ = winreg.EnumValue(key, i)
                        path = Path(str(file))
                        path = path if path.is_absolute() else Path(r"C:\Windows\Fonts") / path
                        for part in re.sub(r"\s*\((TrueType|OpenType)\)$", "", name).split(" & "):
                            out.setdefault(part.strip().lower(), path)
            except OSError:
                continue
    except ImportError:
        pass
    return out


@lru_cache(maxsize=64)
def family(face: str) -> str:
    """The face registered with reportlab (its bold and italic mapped); "" when it isn't on this PC."""
    have = _installed()
    if not face or face.lower() not in have:
        return ""
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    base = "W" + re.sub(r"\W", "", face)
    names = []
    try:
        for extra in _FACES:
            path = have.get((face + extra).lower())
            if path is None:
                names.append(names[0])
                continue
            name = base + extra.replace(" ", "")
            pdfmetrics.registerFont(TTFont(name, str(path)))
            names.append(name)
    except Exception as exc:  # a font reportlab can't embed (PostScript outlines): Arial then
        log.info("word looks: %s can't be embedded (%s)", face, type(exc).__name__)
        return ""
    for i, (b, it) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
        addMapping(base, b, it, names[i])
    return base


def _num(value: Any, per: float = 20.0) -> float | None:
    try:
        return float(value) / per
    except (TypeError, ValueError):
        return None


class Looks:
    """Reads the looks of one open document: what is set on the paragraph, else its style and the
    styles that one is based on, else the document's defaults."""

    def __init__(self, doc: Any) -> None:
        self.doc = doc
        root = doc.styles.element
        self.styles = {s.get(qn("w:styleId")): s for s in root.findall(qn("w:style"))}
        self.normal = next(
            (i for i, s in self.styles.items() if s.get(qn("w:type")) == "paragraph" and s.get(qn("w:default")) in ("1", "true")), "Normal"
        )
        defaults = root.find(qn("w:docDefaults"))
        self.base_r = defaults.find(f"{qn('w:rPrDefault')}/{qn('w:rPr')}") if defaults is not None else None
        self.base_p = defaults.find(f"{qn('w:pPrDefault')}/{qn('w:pPr')}") if defaults is not None else None
        self.theme = {"major": "", "minor": ""}
        try:
            part = next(r.target_part for r in doc.part.rels.values() if r.reltype.endswith("/theme"))
            for which in self.theme:
                if m := re.search(rf"<a:{which}Font>.*?<a:latin typeface=\"([^\"]+)\"", part.blob.decode("utf-8", "ignore"), re.S):
                    self.theme[which] = m.group(1)
        except (StopIteration, AttributeError):
            pass
        self._chains: dict[str, list[Any]] = {}

    def chain(self, style_id: str | None) -> list[Any]:
        key = style_id or self.normal
        if key not in self._chains:
            out, at = [], key
            while at in self.styles and self.styles[at] not in out:
                out.append(self.styles[at])
                based = self.styles[at].find(qn("w:basedOn"))
                at = based.get(qn("w:val")) if based is not None else None
            self._chains[key] = out
        return self._chains[key]

    @staticmethod
    def _first(layers: list[Any], tag: str, *attrs: str) -> str | None:
        for layer in layers:
            el = layer.find(qn(tag)) if layer is not None else None
            if el is not None:
                for a in attrs:
                    if (v := el.get(qn(a))) is not None:
                        return v
                if not attrs:
                    return "1"
        return None

    def _on(self, layers: list[Any], tag: str) -> bool:
        for layer in layers:
            el = layer.find(qn(tag)) if layer is not None else None
            if el is not None:
                return el.get(qn("w:val")) not in ("0", "false", "none")
        return False

    def letters(self, layers: list[Any]) -> dict[str, Any]:
        """Face, size, colour, bold and italic, from the nearest layer that says."""
        face = ""
        for layer in layers:
            el = layer.find(qn("w:rFonts")) if layer is not None else None
            if el is None:
                continue
            if theme := el.get(qn("w:asciiTheme")):
                face = self.theme["major" if theme.startswith("major") else "minor"]
            else:
                face = el.get(qn("w:ascii")) or ""
            if face:
                break
        colour = self._first(layers, "w:color", "w:val") or ""
        return {
            "face": face,
            "size": _num(self._first(layers, "w:sz", "w:val"), 2.0) or 10.0,
            "colour": f"#{colour}" if re.fullmatch(r"[0-9A-Fa-f]{6}", colour) else "",
            "bold": self._on(layers, "w:b"),
            "italic": self._on(layers, "w:i"),
        }

    def paragraph(self, p: Any) -> dict[str, Any]:
        ppr = p.find(qn("w:pPr"))
        sid = self._first([ppr], "w:pStyle", "w:val")
        styles = self.chain(sid)
        layers = [ppr, *(s.find(qn("w:pPr")) for s in styles), self.base_p]
        look = self.letters([*(s.find(qn("w:rPr")) for s in styles), self.base_r])
        rule = self._first(layers, "w:spacing", "w:lineRule") or "auto"
        line = _num(self._first(layers, "w:spacing", "w:line"), 1.0) or 240.0
        natural = LINE.get(look["face"].lower(), 1.15) * look["size"]
        hanging = _num(self._first(layers, "w:ind", "w:hanging"))
        first = _num(self._first(layers, "w:ind", "w:firstLine")) or 0.0
        # A hanging indent set nearer than a first-line one wins, and the other way round.
        for layer in layers:
            el = layer.find(qn("w:ind")) if layer is not None else None
            if el is not None and (el.get(qn("w:hanging")) or el.get(qn("w:firstLine"))):
                hanging = _num(el.get(qn("w:hanging")))
                break
        look.update(
            align=_ALIGN.get(self._first(layers, "w:jc", "w:val") or "", 0),
            before=_num(self._first(layers, "w:spacing", "w:before")) or 0.0,
            after=_num(self._first(layers, "w:spacing", "w:after")) or 0.0,
            leading=natural * line / 240.0 if rule == "auto" else line / 20.0 if rule == "exact" else max(natural, line / 20.0),
            left=_num(self._first(layers, "w:ind", "w:left", "w:start")) or 0.0,
            right=_num(self._first(layers, "w:ind", "w:right", "w:end")) or 0.0,
            first=-hanging if hanging else first,
            new_page=self._on(layers, "w:pageBreakBefore"),
            keep=self._on(layers, "w:keepNext"),
            fill=self._fill(self._first(layers, "w:shd", "w:fill")),
            edges={},
        )
        for layer in layers:
            box = layer.find(qn("w:pBdr")) if layer is not None else None
            if box is None:
                continue
            for el in box:
                if el.get(qn("w:val")) not in (None, "nil", "none"):
                    look["edges"][el.tag.rsplit("}", 1)[-1]] = (
                        (_num(el.get(qn("w:sz")), 8.0) or 0.5),
                        self._fill(el.get(qn("w:color"))) or "#000000",
                        _num(el.get(qn("w:space")), 1.0) or 1.0,
                    )
            break
        return look

    @staticmethod
    def _fill(value: str | None) -> str:
        return f"#{value}" if value and re.fullmatch(r"[0-9A-Fa-f]{6}", value) else ""

    def run(self, r: Any, around: dict[str, Any], p: Any) -> dict[str, Any]:
        """The run's own letters, with what the paragraph gives it filled in."""
        rpr = r.find(qn("w:rPr"))
        if rpr is None:
            return around
        ppr = p.find(qn("w:pPr"))
        char = self._first([rpr], "w:rStyle", "w:val")
        styles = [*(self.chain(char) if char else []), *self.chain(self._first([ppr], "w:pStyle", "w:val"))]
        return self.letters([rpr, *(s.find(qn("w:rPr")) for s in styles), self.base_r])

    # ------------------------------------------------------------------ the page
    def page(self) -> dict[str, Any]:
        s = self.doc.sections[0]
        inch = 72.0

        def pts(v: Any, fallback: float) -> float:
            return float(v.pt) if v is not None else fallback

        size = (pts(s.page_width, 612.0), pts(s.page_height, 792.0))
        out: dict[str, Any] = {
            "size": size,
            "margins": tuple(
                min(max(pts(v, inch), 14.0), size[0] / 3)
                for v in (s.left_margin, s.right_margin, s.top_margin, s.bottom_margin)
            ),
            "head_at": pts(s.header_distance, 36.0),
            "foot_at": pts(s.footer_distance, 36.0),
            "first_differs": bool(s.different_first_page_header_footer),
            "header": self._strip(s.header), "footer": self._strip(s.footer),
            "first_header": self._strip(s.first_page_header), "first_footer": self._strip(s.first_page_footer),
        }  # fmt: skip
        return out

    def _strip(self, part: Any) -> list[tuple[str, dict[str, Any]]]:
        """A header's or footer's lines, with {PAGE} and {NUMPAGES} where those go."""
        if part.is_linked_to_previous:
            return []
        out = []
        for p in part._element.iter(qn("w:p")):
            text, field = "", ""
            for el in p.iter():
                tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
                if tag == "fldSimple":
                    field = "simple"
                    text += self._field(el.get(qn("w:instr")) or "")
                elif tag == "fldChar":
                    kind = el.get(qn("w:fldCharType"))
                    field = {"begin": "code", "separate": "result", "end": ""}.get(kind or "", field)
                elif tag == "instrText" and field == "code":
                    text += self._field(el.text or "")
                elif tag == "t":
                    in_simple = any(a.tag == qn("w:fldSimple") for a in el.iterancestors())
                    if not in_simple and field != "result":
                        text += el.text or ""
                elif tag == "tab" and el.getparent().tag == qn("w:r"):
                    text += "\t"
            if text.strip():
                look = self.paragraph(p)
                if (r := next(p.iter(qn("w:r")), None)) is not None:
                    look = {**look, **self.run(r, look, p)}
                out.append((text, {**look, "stops": self._stops(p)}))
        return out

    def _stops(self, p: Any) -> list[int]:
        """How each tab stop of a paragraph lines words up, from the left: 0 left, 1 middle, 2 right."""
        ppr = p.find(qn("w:pPr"))
        at: dict[float, str] = {}
        for layer in reversed([ppr, *(s.find(qn("w:pPr")) for s in self.chain(self._first([ppr], "w:pStyle", "w:val")))]):
            for tab in layer.iterfind(f"{qn('w:tabs')}/{qn('w:tab')}") if layer is not None else ():
                at[_num(tab.get(qn("w:pos"))) or 0.0] = tab.get(qn("w:val")) or "left"
        return [_ALIGN.get(kind, 0) for _, kind in sorted(at.items()) if kind != "clear"]

    def marker(self, p: Any, look: dict[str, Any]) -> dict[str, Any]:
        """The colour of a list paragraph's bullet or number, and the indent the list gives it
        when neither the paragraph nor its style has one."""
        ppr = p.find(qn("w:pPr"))
        layers = [ppr, *(s.find(qn("w:pPr")) for s in self.chain(self._first([ppr], "w:pStyle", "w:val")))]
        num = level = None
        for layer in layers:
            el = layer.find(qn("w:numPr")) if layer is not None else None
            if el is not None:
                num = num or self._first([el], "w:numId", "w:val")
                level = level or self._first([el], "w:ilvl", "w:val")
        try:
            lists = self.doc.part.numbering_part.element
        except Exception:
            return {}
        if not (num or "").isdigit():
            return {}
        kind = lists.xpath(f"string(./w:num[@w:numId='{num}']/w:abstractNumId/@w:val)")
        found = lists.xpath(f"./w:abstractNum[@w:abstractNumId='{kind}']/w:lvl[@w:ilvl='{level or 0}']") if kind else []
        if not found:
            return {}
        out: dict[str, Any] = {"marker": self._fill(self._first([found[0].find(qn("w:rPr"))], "w:color", "w:val"))}
        if look["first"] >= 0 and not look["left"]:
            own = [found[0].find(qn("w:pPr"))]
            left, hanging = _num(self._first(own, "w:ind", "w:left", "w:start")), _num(self._first(own, "w:ind", "w:hanging"))
            if left and hanging:
                out.update(left=left, first=-hanging)
        return out

    @staticmethod
    def _field(code: str) -> str:
        word = code.strip().split(" ")[0].upper()
        return "{" + word + "}" if word in ("PAGE", "NUMPAGES") else ""
