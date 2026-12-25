"""More ways to draw a slide, for the deck writer (deck_design.DeckWriter): dark slides with depth,
points as a panel, steps or a bento, a photo gallery, a real table, pictures shown whole, and
long text set to be read. Each fits its words by measuring them, like the first ones."""

from __future__ import annotations

import io
import math
import re
from pathlib import Path
from typing import Any

from pyxi.agents import vector
from pyxi.agents.palettes import contrast, mix


def _raw(image: Any) -> bytes:
    return image if isinstance(image, bytes) else Path(str(image)).read_bytes()


def ratio_of(image: Any) -> float:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(_raw(image))) as im:
        im = ImageOps.exif_transpose(im)
        return im.width / max(1, im.height)


class MoreLayouts:
    """Mixed into DeckWriter: ``self`` has its pieces (_box, _text, _title, _card, _badge...)."""

    # ------------------------------------------------------------------ depth
    def _wash(self, slide: Any) -> None:
        """A dark slide that isn't flat: the darkest colour turning towards the subject's, and two
        soft lights in it. (Google's slides keep the flat colour.)"""
        if self.google:
            return
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn

        from pyxi.agents.deck_design import H, W

        t = self.theme
        far = next(c for n in range(9) if contrast("FFFFFF", c := mix(t.deep, t.accent, 0.42 - n * 0.05)) >= 7.5 or n == 8)
        back = self._box(slide, 0, 0, W, H, t.deep)
        props = back._element.spPr
        props.replace(
            props.find(qn("a:solidFill")),
            parse_xml(
                f'<a:gradFill {nsdecls("a")} rotWithShape="1"><a:gsLst><a:gs pos="0"><a:srgbClr val="{t.deep}"/></a:gs>'
                f'<a:gs pos="55000"><a:srgbClr val="{t.deep}"/></a:gs><a:gs pos="100000"><a:srgbClr val="{far}"/></a:gs></a:gsLst>'
                '<a:lin ang="2700000" scaled="0"/></a:gradFill>'
            ),
        )
        self._light(slide, W - 6.6, -1.45, 8.0, t.glow, 0.34)
        self._light(slide, -1.45, H - 4.6, 6.0, t.accent2, 0.2)

    def _light(self, slide: Any, x: float, y: float, d: float, colour: str, strength: float) -> None:
        """A soft round light that fades to nothing at its edge."""
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn

        lamp = self._box(slide, x, y, d, d, colour, shape="oval")
        # The fade is counted out to the corner of the square round it: seven tenths is its rim.
        stops = "".join(f'<a:gs pos="{p}"><a:srgbClr val="{colour}"><a:alpha val="{int(a * 100000)}"/></a:srgbClr></a:gs>' for p, a in ((0, strength), (25000, strength * 0.6), (48000, strength * 0.18), (68000, 0), (100000, 0)))
        props = lamp._element.spPr
        props.replace(
            props.find(qn("a:solidFill")),
            parse_xml(f'<a:gradFill {nsdecls("a")} rotWithShape="1"><a:gsLst>{stops}</a:gsLst><a:path path="circle"><a:fillToRect l="50000" t="50000" r="50000" b="50000"/></a:path></a:gradFill>'),
        )

    def _orbit(self, slide: Any, icon: str, friends: list[str], x: float, y: float, size: float) -> None:
        """A cover without a photo: the subject's picture, and the deck's other pictures going
        round it."""
        t = self.theme
        self._emblem(slide, icon, x, y, size, t.glow)
        others = [i for i in dict.fromkeys(friends) if i and i != icon][:5]
        if self.google or len(others) < 3:
            return
        r, d = size * 0.8, 0.78
        for i, name in enumerate(others):
            a = math.radians(-115 + 360 * i / len(others))
            cx, cy = x + r * math.cos(a), y + r * math.sin(a)
            self._box(slide, cx - d / 2, cy - d / 2, d, d, t.accent2 if i % 2 else t.glow, shape="oval")
            vector.shape(slide, name, cx - d * 0.27, cy - d * 0.27, d * 0.54, t.deep, weight=1.9)

    def _own_theme(self) -> None:
        """The file's own theme in the deck's colours and fonts: what they add later, a shape or a
        chart, comes out matching."""
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT

        t = self.theme
        try:
            part = self.prs.slide_master.part.part_related_by(RT.THEME)
            xml = part.blob.decode("utf-8")
            slots = {"dk2": t.deep, "lt2": t.surface, "accent1": t.accent, "accent2": t.accent2, "accent3": mix(t.accent, "FFFFFF", 0.4), "accent4": mix(t.accent, t.deep, 0.5), "accent5": mix(t.accent2, "FFFFFF", 0.35), "accent6": t.muted, "hlink": t.accent, "folHlink": t.muted}  # fmt: skip
            for slot, colour in slots.items():
                xml = re.sub(rf"(<a:{slot}>).*?(</a:{slot}>)", rf'\g<1><a:srgbClr val="{colour}"/>\g<2>', xml, count=1, flags=re.S)
            for which, face in (("major", t.head), ("minor", t.body)):
                xml = re.sub(rf'(<a:{which}Font>\s*<a:latin typeface=")[^"]*', rf"\g<1>{face}", xml, count=1)
            part._blob = xml.encode("utf-8")
        except Exception:  # a nicety: the slides say their own colours anyway
            return

    # ------------------------------------------------------------------ points, other ways
    def _panel_points(self, slide: Any, s: dict[str, Any], points: list[Any]) -> None:
        """A dark panel with the title, the points beside it, each with a large number."""
        from pyxi.agents.deck_design import MX, H, W

        t = self.theme
        w = 4.75
        self._box(slide, 0, 0, w, H, t.deep)
        if not self.google:
            self._light(slide, -1.45, H - 4.4, 5.8, t.glow, 0.36)
        icon = t.icon or next((p.icon for p in points if p.icon), "")
        self._emblem(slide, icon, w - 0.75, H - 1.15, 2.5, t.glow, alpha=0.4)
        self._title(slide, s.get("title") or "", x=MX, y=0.95, w=w - MX - 0.45, h=3.6, big=36, small=20, colour="FFFFFF", anchor="top")
        x, right = w + 0.7, W - MX
        tall = min(1.45, 5.9 / len(points))
        top = 0.75 + (6.0 - tall * len(points)) / 2
        for i in range(1, len(points)):
            self._box(slide, x, top + i * tall - 0.09, right - x, 0.015, t.accent, alpha=0.3)
        self._rows(slide, points, x, top, right - x, tall * len(points))
        self._text(slide, "slide number", [str(self.n)], right - 1.0, 6.92, 1.0, 0.28, big=10, small=8, colour=t.muted, align="right")

    def _stairs(self, slide: Any, points: list[Any]) -> None:
        """Three or four cards that climb, each with its number large and faint behind the words."""
        from pyxi.agents.deck_design import CW, MX

        t = self.theme
        n, gap, step = len(points), 0.3, 0.36
        w = (CW - gap * (n - 1)) / n
        top, tall = 2.0, 4.5 - step * (n - 1)
        inner, d = w - 0.7, 0.82
        head, text = self._sizes(points, inner, tall - d - 0.95, 27, 21)
        for i, p in enumerate(points):
            x, y = MX + i * (w + gap), top + step * (n - 1 - i)
            strong = i == n - 1
            self._card(slide, x, y, w, tall, t.accent if strong else "")
            ink = t.on_accent if strong else t.text
            self._text(slide, f"large number {i + 1}", [str(i + 1)], x + w - 1.45, y + 0.2, 1.15, 1.1, big=60, small=30, colour=t.on_accent if strong else t.accent, font=t.head, align="right")
            self._badge(slide, p.icon, i + 1, x + 0.35, y + 0.35, d, fill=t.on_accent if strong else "", ink=t.accent if strong else "")
            self._in_card(slide, p, i + 1, x + 0.35, y + d + 0.62, inner, tall - d - 0.95, head=head, text=text, ink=ink)

    def _bento(self, slide: Any, points: list[Any]) -> None:
        """The first point in a tall dark card, the others in light ones beside it."""
        from pyxi.agents.deck_design import BODY_Y, CW, MX

        t = self.theme
        first, rest = points[0], points[1:]
        top, tall, gap, w = BODY_Y + 0.1, 4.6, 0.28, 4.5
        self._card(slide, MX, top, w, tall, t.deep)
        if first.icon and not self.google:
            vector.shape(slide, first.icon, MX + w - 1.55, top + 0.4, 1.15, t.glow, weight=2.6, alpha=0.28)
        self._badge(slide, first.icon, 1, MX + 0.45, top + 0.45, 1.0, fill=t.glow, ink=t.deep)
        head, text = self._sizes([first], w - 0.9, tall - 2.2, 34, 23)
        self._in_card(slide, first, 1, MX + 0.45, top + 1.75, w - 0.9, tall - 2.1, head=head, text=text, ink="FFFFFF", soft=t.pale)
        cols = 2 if len(rest) >= 4 else 1
        lines = math.ceil(len(rest) / cols)
        cw, ch = (CW - w - gap * cols) / cols, (tall - gap * (lines - 1)) / lines
        d = min(0.8, ch * 0.55)
        if cols == 2:
            self._small_cards(slide, rest, cw, ch, gap, top, left=MX + w + gap, cols=2, start=2)
            return
        inner, room = cw - d - 0.95, ch - 0.4
        head, text = self._sizes(rest, inner, room, 24, 19)
        for i, p in enumerate(rest):
            line, place = divmod(i, cols)
            x, y = MX + w + gap + place * (cw + gap), top + line * (ch + gap)
            self._card(slide, x, y, cw, ch)
            self._badge(slide, p.icon, i + 2, x + 0.32, y + (ch - d) / 2, d)
            used = self._needs([p], inner, head, text)
            down = max(0.2, (ch - used) / 2)
            self._in_card(slide, p, i + 2, x + d + 0.62, y + down, inner, min(room, ch - 0.2 - down), head=head, text=text)

    # ------------------------------------------------------------------ photos
    def _rounded(self, pic: Any, w: float, h: float, inches: float = 0.16) -> None:
        """A picture with a card's round corners."""
        from pptx.enum.shapes import MSO_SHAPE

        if self.google:
            return
        pic.auto_shape_type = MSO_SHAPE.ROUNDED_RECTANGLE
        geometry = pic._element.spPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}prstGeom")
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn

        for old in geometry.findall(qn("a:avLst")):
            geometry.remove(old)
        geometry.append(parse_xml(f'<a:avLst {nsdecls("a")}><a:gd name="adj" fmla="val {int(min(0.5, inches / min(w, h)) * 100000)}"/></a:avLst>'))

    def _draw_gallery(self, s: dict[str, Any]) -> Any:
        """Two to four photos side by side, each with its name and a line on it."""
        from pyxi.agents.deck_design import CW, MX, _clean

        t = self.theme
        items = [i for i in s.get("items") or [] if i.get("image")][:4]
        if len(items) < 2 or self.google:
            raise ValueError("a gallery needs two photos")
        slide = self._slide()
        self._title(slide, s.get("title") or "")
        n, gap, top, tall = len(items), 0.28, 1.95, 4.75
        w = (CW - gap * (n - 1)) / n
        inner = w - 0.7
        heads = [_clean(i.get("head")) for i in items]
        texts = [_clean(i.get("text")) for i in items]
        from pyxi.agents.deck_design import fit, measure

        head = min((fit([h], t.head, inner, 0.95, 28, 14, bold=t.head_bold) or 14) for h in heads if h) if any(heads) else 14
        text = min((fit([x], t.body, inner, 1.25, 18, 11) or 11) for x in texts if x) if any(texts) else 12
        for i, item in enumerate(items):
            x = MX + i * (w + gap)
            pic = self._photo(slide, item["image"], x, top, w, tall, item.get("image_url") or "")
            self._rounded(pic, w, tall, 0.2)
            self._veil(slide, x, top, w, tall, 0.2)
            need = measure([texts[i]], t.body, text, inner) if texts[i] else 0.0
            up = measure([heads[i]], t.head, head, inner, bold=t.head_bold) if heads[i] else 0.0
            y = top + tall - 0.38 - need - up - (0.08 if need and up else 0)
            if heads[i]:
                self._text(slide, f"name of photo {i + 1}", [heads[i]], x + 0.35, y, inner, up + 0.03, big=head, small=13, colour="FFFFFF", font=t.head)
            if texts[i]:
                self._text(slide, f"line of photo {i + 1}", [texts[i]], x + 0.35, top + tall - 0.38 - need, inner, need + 0.05, big=text, small=11, colour="FFFFFF")
            self._credit(slide, item, x + 0.1, top + tall + 0.05, w - 0.2, colour=t.muted, align="left")
        self._chrome(slide)
        return slide

    def _veil(self, slide: Any, x: float, y: float, w: float, h: float, corner: float) -> None:
        """The dark lower half of a photo card, for the words on it."""
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn

        t = self.theme
        veil = self._box(slide, x, y, w, h, t.deep, shape="round", radius=min(0.5, corner / min(w, h)))
        stops = "".join(f'<a:gs pos="{at}"><a:srgbClr val="{t.deep}"><a:alpha val="{a}"/></a:srgbClr></a:gs>' for at, a in ((0, 0), (38000, 6000), (68000, 72000), (100000, 94000)))
        props = veil._element.spPr
        props.replace(props.find(qn("a:solidFill")), parse_xml(f'<a:gradFill {nsdecls("a")} rotWithShape="1"><a:gsLst>{stops}</a:gsLst><a:lin ang="5400000" scaled="0"/></a:gradFill>'))

    def _whole(self, slide: Any, image: Any, x: float, y: float, w: float, h: float, *, card: bool = True) -> None:
        """A picture shown whole, as large as its place lets it be, on a card."""
        from pptx.util import Inches

        raw, ratio = _raw(image), ratio_of(image)
        pad = 0.16 if card else 0.0
        iw, ih = w - 2 * pad, h - 2 * pad
        pw, ph = (iw, iw / ratio) if iw / ratio <= ih else (ih * ratio, ih)
        px, py = x + (w - pw) / 2, y + (h - ph) / 2
        if card:
            self._card(slide, px - pad, py - pad, pw + 2 * pad, ph + 2 * pad, "FFFFFF")
        pic = slide.shapes.add_picture(io.BytesIO(raw), Inches(px), Inches(py), Inches(pw), Inches(ph))
        self._rounded(pic, pw, ph, 0.1)

    def _draw_own_pictures(self, s: dict[str, Any]) -> Any:
        """Their own pictures, whole: one beside the words (or over the slide when it is all
        there is), or several in a row."""
        from pyxi.agents.deck_design import CW, MX, H, W, as_point

        t = self.theme
        images = list(s.get("images") or [])
        points = [p for p in map(as_point, s.get("bullets") or []) if p.whole]
        if not images or len(images) > 6 or len(points) > 6:
            raise ValueError("no pictures to show, or too much beside them")
        ratios = [ratio_of(i) for i in images]
        if len(images) == 1 and not points and s.get("photo") and 1.4 <= ratios[0] <= 2.1:
            slide = self._slide(t.deep)  # the photo is the slide
            self._photo(slide, images[0], 0, 0, W, H)
            self._shade_over(slide, 0, H - 3.4, W, 3.4, start=0.0, end=0.92, angle=90)
            self._title(slide, s.get("title") or "", y=H - 1.95, w=CW, h=1.3, big=46, small=26, colour="FFFFFF")
            return slide
        slide = self._slide()
        if len(images) == 1 and points:
            wide = min(6.6, max(4.4, 4.7 * ratios[0]))
            self._title(slide, s.get("title") or "")
            left = CW - wide - 0.55
            rows = min(4.6, 1.45 * len(points))
            self._rows(slide, points, MX, 2.0 + (4.6 - rows) * 0.4, left, rows)
            self._whole(slide, images[0], MX + left + 0.55, 1.95, wide, 4.7)
        else:
            self._title(slide, s.get("title") or "")
            under = 1.05 if points else 0.0
            gap, tall = 0.3, 4.7 - under
            lines = 2 if len(images) > 3 else 1
            each = math.ceil(len(images) / lines)
            h = (tall - gap * (lines - 1)) / lines
            for line in range(lines):
                row, sizes = images[line * each : (line + 1) * each], ratios[line * each : (line + 1) * each]
                share = (CW - gap * (len(row) - 1)) / sum(sizes)
                x = MX
                for image, r in zip(row, sizes, strict=True):
                    self._whole(slide, image, x, 1.95 + line * (h + gap), share * r, h)
                    x += share * r + gap
            if points:
                self._text(slide, "words under the pictures", [p.whole for p in points], MX, 5.8, CW, 0.95, big=20, small=12, align="center", anchor="middle", gap=0.15)
        self._chrome(slide)
        return slide

    # ------------------------------------------------------------------ a table, and long text
    def _draw_table(self, s: dict[str, Any]) -> Any:
        """A real table, dressed: a dark heading row, soft lines, figures on the right."""
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn
        from pptx.util import Emu, Inches, Pt

        from pyxi.agents.deck_design import BODY_Y, CW, MX, _clean, _rgb, line_height, measure

        t = self.theme
        rows = [[_clean(c) for c in r] for r in s.get("rows") or []]
        cols = max(map(len, rows), default=0)
        if len(rows) < 2 or not 2 <= cols <= 9 or len(rows) > 16:
            raise ValueError("not a table that fits a slide")
        rows = [r + [""] * (cols - len(r)) for r in rows]
        under = [q for q in (_clean(b) for b in s.get("lines") or []) if q]
        slide = self._slide()
        self._title(slide, s.get("title") or "")
        room = 4.7 - (0.75 if under else 0.0)
        longest = [max(4, *(min(60, len(r[c])) for r in rows)) ** 0.75 for c in range(cols)]
        total = CW if sum(max(len(r[c]) for r in rows) for c in range(cols)) > 45 or cols > 3 else CW * 0.78
        widths = [total * v / sum(longest) for v in longest]
        pad = 0.18

        def heights(size: float) -> list[float]:
            space = 0.26 if len(rows) <= 9 else 0.13
            return [max(measure([c or " "], t.body, size, widths[i] - 2 * pad, bold=k == 0) for i, c in enumerate(r)) + space for k, r in enumerate(rows)]

        size = next((v for v in (20, 18, 17, 16, 15, 14, 13, 12, 11, 10) if sum(heights(v)) <= room), None)
        if size is None:
            raise ValueError("the table is too long for a slide")
        high = heights(size)
        spare = min(0.22, max(0.0, room - sum(high)) / len(rows))
        high = [v + spare for v in high]
        x, y = MX + (CW - total) / 2, BODY_Y + 0.1 + max(0.0, room - sum(high)) * 0.3
        self._card(slide, x - 0.06, y - 0.06, total + 0.12, sum(high) + 0.12)
        frame = slide.shapes.add_table(len(rows), cols, Inches(x), Inches(y), Inches(total), Inches(sum(high)))
        table = frame.table
        style = table._tbl.tblPr
        for flag in ("bandRow", "firstRow"):
            style.set(flag, "0")
        figures = [all(re.fullmatch(r"[\s$€£+\-\d.,%]*\d[\s\d.,%]*", r[c]) or not r[c] for r in rows[1:]) for c in range(cols)]
        for c, w in enumerate(widths):
            table.columns[c].width = Inches(w)
        for i, r in enumerate(rows):
            table.rows[i].height = Emu(int(Inches(high[i])))
            for c, words in enumerate(r):
                cell = table.cell(i, c)
                cell.margin_left = cell.margin_right = Inches(pad)
                cell.margin_top = cell.margin_bottom = Inches(0.04)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                cell.fill.fore_color.rgb = _rgb(t.deep if i == 0 else mix(t.accent, t.card, 0.93) if i % 2 == 0 else t.card)
                par = cell.text_frame.paragraphs[0]
                par.alignment = PP_ALIGN.RIGHT if figures[c] and i else PP_ALIGN.LEFT
                if figures[c] and i == 0:
                    par.alignment = PP_ALIGN.RIGHT
                run = par.add_run()
                run.text = words
                run.font.name, run.font.size, run.font.bold = t.body, Pt(size), i == 0 or c == 0
                run.font.color.rgb = _rgb("FFFFFF" if i == 0 else t.text if c == 0 or t.dark else mix(t.text, "FFFFFF", 0.18))
                tcPr = cell._tc.get_or_add_tcPr()
                fill = tcPr.find(qn("a:solidFill"))
                for side in ("lnL", "lnR", "lnT", "lnB"):
                    line = f'<a:solidFill><a:srgbClr val="{mix(t.accent, t.card, 0.72)}"/></a:solidFill>' if side == "lnB" and 0 < i < len(rows) - 1 else "<a:noFill/>"
                    fill.addprevious(parse_xml(f'<a:{side} {nsdecls("a")} w="9525">{line}</a:{side}>'))
        assert line_height(t.body) > 0
        if under:
            self._text(slide, "words under the table", under, MX, 5.95, CW, 0.8, big=19, small=11, anchor="middle", align="center", colour=t.muted, gap=0.1)
        self._chrome(slide)
        return slide

    def _draw_reading(self, s: dict[str, Any]) -> Any:
        """More words than cards can hold: the title on a dark panel, the text beside it set to be
        read, in one column or two."""
        from pyxi.agents.deck_design import MX, H, W, _clean, fit

        t = self.theme
        lines = [q for q in (_clean(b) for b in s.get("lines") or []) if q]
        if not lines:
            raise ValueError("no text to set")
        slide = self._slide()
        w = 3.9
        self._box(slide, 0, 0, w, H, t.deep)
        if not self.google:
            self._light(slide, -1.45, H - 4.4, 5.2, t.glow, 0.36)
        self._emblem(slide, t.icon, w - 0.6, H - 1.0, 2.2, t.glow, alpha=0.4)
        self._title(slide, s.get("title") or "", x=0.6, y=0.85, w=w - 1.0, h=3.4, big=32, small=17, colour="FFFFFF", anchor="top")
        x, right, top, tall = w + 0.6, W - MX, 0.8, 5.95
        many = len(lines) > 1
        size = fit(lines, t.body, right - x - (0.3 if many else 0), tall, 24, 14, gap=0.55)
        if size is None and len(lines) >= 4:  # two columns
            half = math.ceil(len(lines) / 2)
            cw = (right - x - 0.5) / 2
            both = [lines[:half], lines[half:]]
            size = min((fit(c, t.body, cw - 0.3, tall, 18, 11, gap=0.5) or 0) for c in both)
            if not size:
                raise ValueError("too much text for one slide")
            for i, c in enumerate(both):
                self._text(slide, f"text column {i + 1}", c, x + i * (cw + 0.5), top, cw, tall, big=size, small=11, bullets=True, gap=0.5)
        else:
            if fit(lines, t.body, right - x - (0.3 if many else 0), tall, 24, 11, gap=0.4) is None:
                raise ValueError("too much text for one slide")
            self._text(slide, "text", lines, x, top, right - x, tall, big=24, small=11, bullets=many, gap=0.55 if size else 0.4, anchor="middle")
        self._text(slide, "slide number", [str(self.n)], right - 1.0, 6.92, 1.0, 0.28, big=10, small=8, colour=t.muted, align="right")
        return slide

    def _draw_kept(self, s: dict[str, Any]) -> Any:
        """Something only its own program can draw (SmartArt, a video, a flowchart): the slide in
        the deck's look, and on it, on white, their own shapes as they were."""
        from pyxi.agents.deck_design import CW, MX

        slide = self._slide()
        self._title(slide, s.get("title") or "", h=0.95)
        self._card(slide, MX - 0.2, 1.65, CW + 0.4, 5.15, "FFFFFF")
        s["place"](slide, (MX, 1.8, CW, 4.85))
        self._chrome(slide)
        return slide
