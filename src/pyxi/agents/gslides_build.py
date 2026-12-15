"""A designed deck, drawn into Google Slides.

Asked for "a presentation on X" in Google Slides, Ledger used to write it as a handful of
edits on the deck in front. Live, 5 December: "create a presentation of how AI is beneficial
to corporate" on an empty deck came out as one title slide with the points crammed into its
subtitle. A PowerPoint deck has had a real build for a while (deck_build.py: a plan, every
slide written to it, text measured to fit, speaker notes, one of five themes). This draws that
same build into Google Slides, as native shapes and text the user can edit:

1. deck_build plans, writes and checks the deck, in fonts Google has (deck_design.for_google),
   and saves it as a .pptx in a scratch folder.
2. :func:`read_pptx` reads every slide of it back: the background, each box, each piece of
   text with its font, size, colour and alignment, the charts' figures, the notes.
3. :func:`requests_for` turns that into Slides API requests, scaled to the deck's page. A
   slide's title is the slide's real title placeholder, so the outline and later edits
   ("make the title of slide 3 shorter") find it. A chart is drawn as columns or bars.
4. :func:`draw` sends them: the slides first, then (once Google has said how big each title
   placeholder is) the titles' places and the speaker notes. The deck's own empty slides, the
   blank title slide of a new deck, go once the new ones are in.

Nothing here calls a model.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PAD = 0.1  # inches: the inside margin Google gives every text box, which the API can't change
_EMU = 914400.0
_GEOMETRY = {"RECTANGLE": "RECTANGLE", "ROUNDED_RECTANGLE": "ROUND_RECTANGLE", "OVAL": "ELLIPSE"}


@dataclass
class Text:
    paras: list[str]
    font: str
    size: float
    bold: bool
    colour: str
    align: str = "left"  # left, center, right
    anchor: str = "top"  # top, middle, bottom
    bullets: bool = False
    indent: float = 0.0  # inches from the bullet to the words
    after: float = 0.0  # points between paragraphs


@dataclass
class Element:
    kind: str  # "shape", "text", "title", "chart", "picture"
    x: float
    y: float
    w: float
    h: float
    geometry: str = "RECTANGLE"
    fill: str = ""
    alpha: float | None = None
    text: Text | None = None
    chart: dict[str, Any] = field(default_factory=dict)
    url: str = ""  # a picture's address on the web, when it has one


@dataclass
class SlideSpec:
    background: str
    elements: list[Element]
    notes: str = ""
    page: tuple[float, float] = (13.333, 7.5)

    @property
    def title(self) -> Element | None:
        return next((e for e in self.elements if e.kind == "title"), None)


# ---------------------------------------------------------------------------- reading the .pptx
def read_pptx(path: Path) -> list[SlideSpec]:
    """Every slide of a deck deck_build drew, as what is on it. Blocking."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.oxml.ns import qn

    prs = Presentation(str(path))
    page = (prs.slide_width / _EMU, prs.slide_height / _EMU)
    out: list[SlideSpec] = []
    for slide in prs.slides:
        bg = "FFFFFF"
        try:
            bg = str(slide.background.fill.fore_color.rgb)
        except Exception:
            pass
        title_id = slide.shapes.title.shape_id if slide.shapes.title is not None else None
        elements: list[Element] = []
        for shape in slide.shapes:
            box = tuple((v or 0) / _EMU for v in (shape.left, shape.top, shape.width, shape.height))
            if getattr(shape, "has_chart", False) and shape.has_chart:
                elements.append(Element("chart", *box, chart=_chart_data(shape.chart)))
                continue
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                # A found photo's web address rides in the picture's description (deck_design).
                url = str(shape._element.nvPicPr.cNvPr.get("descr") or "")
                elements.append(Element("picture", *box, url=url if url.startswith("https://") else ""))
                continue
            text = _text_of(shape) if shape.has_text_frame else None
            if shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                fill, alpha = "", None
                try:
                    if shape.fill.type is not None:
                        fill = str(shape.fill.fore_color.rgb)
                        solid = shape.fill._xPr.find(qn("a:solidFill"))
                        a = solid[0].find(qn("a:alpha")) if solid is not None and len(solid) else None
                        if a is not None:
                            alpha = int(a.get("val")) / 100000
                except Exception:
                    pass
                name = getattr(shape.auto_shape_type, "name", "RECTANGLE") or "RECTANGLE"
                elements.append(
                    Element("shape", *box, geometry=_GEOMETRY.get(name, "RECTANGLE"), fill=fill, alpha=alpha, text=text)
                )
                continue
            if text is None or not any(p.strip() for p in text.paras):
                continue
            kind = "title" if shape.shape_id == title_id else "text"
            elements.append(Element(kind, *box, text=text))
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        out.append(SlideSpec(bg, elements, notes, page))
    return out


def _text_of(shape: Any) -> Text | None:
    from pptx.oxml.ns import qn

    tf = shape.text_frame
    paras = [p for p in tf.paragraphs]
    texts = ["".join(r.text for r in p.runs) for p in paras]
    if not any(t.strip() for t in texts):
        return None
    first = next((p for p, t in zip(paras, texts, strict=False) if t.strip()), paras[0])
    run = first.runs[0] if first.runs else None
    font = (run.font.name if run is not None else None) or "Arial"
    size = float(run.font.size.pt) if run is not None and run.font.size is not None else 18.0
    bold = bool(run.font.bold) if run is not None else False
    colour = "000000"
    try:
        if run is not None and run.font.color and run.font.color.rgb is not None:
            colour = str(run.font.color.rgb)
    except Exception:
        pass
    align = {1: "left", 2: "center", 3: "right"}.get(int(first.alignment or 1), "left")
    anchor = {1: "top", 3: "middle", 4: "bottom"}.get(int(tf.vertical_anchor or 1), "top")
    pPr = first._p.pPr
    bullets = pPr is not None and pPr.find(qn("a:buChar")) is not None
    indent = int(pPr.get("marL", "0")) / _EMU if pPr is not None and bullets else 0.0
    after = float(first.space_after.pt) if first.space_after is not None else 0.0
    return Text([t for t in texts], font, size, bold, colour, align, anchor, bullets, indent, after)


def _chart_data(chart: Any) -> dict[str, Any]:
    try:
        plot = chart.plots[0]
        cats = [str(c) for c in plot.categories]
        series = [(str(s.name), [float(v or 0) for v in s.values]) for s in plot.series]
        kind = str(getattr(chart.chart_type, "name", "") or "")
    except Exception:
        return {}
    return {"categories": cats, "series": series, "horizontal": kind.startswith("BAR_")}


# ---------------------------------------------------------------------------- the requests
def _rgb(hex6: str) -> dict[str, float]:
    h = (hex6 or "000000").lstrip("#")[:6].ljust(6, "0")
    return {k: round(int(h[i : i + 2], 16) / 255, 4) for k, i in (("red", 0), ("green", 2), ("blue", 4))}


def _utf16(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


class Plan:
    """Slides API requests for a deck's slides, scaled from the designed page to Google's."""

    def __init__(self, specs: list[SlideSpec], page: tuple[float, float], *, start: int, theme: Any, placeholders: bool = True) -> None:
        self.specs = specs
        self.page = page
        self.start = start
        self.theme = theme
        self.placeholders = placeholders
        tag = uuid.uuid4().hex[:8]
        self.slide_ids = [f"pyxi_{tag}_s{i}" for i in range(len(specs))]
        self.title_ids = [f"pyxi_{tag}_t{i}" for i in range(len(specs))]
        self._n = 0
        self._tag = tag
        self.skipped: list[str] = []
        self.images: list[tuple[int, dict[str, Any]]] = []  # slide number, its createImage
        src_w, src_h = specs[0].page if specs else (13.333, 7.5)
        self.scale = min(page[0] / src_w, page[1] / src_h)
        self.ox = (page[0] - src_w * self.scale) / 2
        self.oy = (page[1] - src_h * self.scale) / 2

    def _id(self) -> str:
        self._n += 1
        return f"pyxi_{self._tag}_e{self._n}"

    def where(self, x: float, y: float, w: float, h: float, *, pad: float = 0.0) -> tuple[float, float, float, float]:
        """Points on Google's page for a box in the designed page's inches."""
        s = self.scale
        return (
            round((self.ox + x * s - pad) * 72, 2),
            round((self.oy + y * s - pad) * 72, 2),
            round(max(0.01, w * s + 2 * pad) * 72, 2),
            round(max(0.01, h * s + 2 * pad) * 72, 2),
        )

    def _props(self, slide_id: str, x: float, y: float, w: float, h: float, *, pad: float = 0.0) -> dict[str, Any]:
        px, py, pw, ph = self.where(x, y, w, h, pad=pad)
        return {
            "pageObjectId": slide_id,
            "size": {"width": {"magnitude": pw, "unit": "PT"}, "height": {"magnitude": ph, "unit": "PT"}},
            "transform": {"scaleX": 1, "scaleY": 1, "translateX": px, "translateY": py, "unit": "PT"},
        }

    # ------------------------------------------------------------------ the first batch
    def first(self) -> list[dict[str, Any]]:
        """Every slide and everything on it, but the titles' places and the notes."""
        reqs: list[dict[str, Any]] = []
        for i, spec in enumerate(self.specs):
            sid = self.slide_ids[i]
            create: dict[str, Any] = {"objectId": sid, "insertionIndex": self.start + i}
            if self.placeholders and spec.title is not None:
                create["slideLayoutReference"] = {"predefinedLayout": "TITLE_ONLY"}
                create["placeholderIdMappings"] = [
                    {"layoutPlaceholder": {"type": "TITLE", "index": 0}, "objectId": self.title_ids[i]}
                ]
            else:
                create["slideLayoutReference"] = {"predefinedLayout": "BLANK"}
            reqs.append({"createSlide": create})
            reqs.append(
                {
                    "updatePageProperties": {
                        "objectId": sid,
                        "pageProperties": {"pageBackgroundFill": {"solidFill": {"color": {"rgbColor": _rgb(spec.background)}}}},
                        "fields": "pageBackgroundFill.solidFill.color",
                    }
                }
            )
            for el in spec.elements:
                if el.kind == "title" and self.placeholders and el.text is not None:
                    reqs += self._words(self.title_ids[i], el.text)
                elif el.kind in ("text", "title") and el.text is not None:
                    reqs += self._text_box(sid, el)
                elif el.kind == "shape":
                    reqs += self._shape(sid, el)
                elif el.kind == "chart":
                    reqs += self._chart(sid, el)
                elif el.kind == "picture" and el.url:
                    # Placed after the rest, each on its own: Google fetches it then, and one it
                    # can't fetch must not sink the whole deck (pictures()).
                    self.images.append((self.start + i + 1, {"createImage": {"objectId": self._id(), "url": el.url, "elementProperties": self._props(sid, el.x, el.y, el.w, el.h)}}))
                elif el.kind == "picture":
                    self.skipped.append(f"slide {self.start + i + 1}")
        return reqs

    def _text_box(self, sid: str, el: Element) -> list[dict[str, Any]]:
        oid = self._id()
        return [
            {
                "createShape": {
                    "objectId": oid,
                    "shapeType": "TEXT_BOX",
                    "elementProperties": self._props(sid, el.x, el.y, el.w, el.h, pad=PAD),
                }
            },
            *self._words(oid, el.text),
        ]

    def _words(self, oid: str, t: Text | None) -> list[dict[str, Any]]:
        """Say these words in this box, in their font, size, colour and alignment."""
        if t is None:
            return []
        text = "\n".join(p.strip() for p in t.paras)
        if not text.strip():
            return []
        s = self.scale
        reqs: list[dict[str, Any]] = [  # (every box this is used on is new, and empty)
            {"insertText": {"objectId": oid, "insertionIndex": 0, "text": text}},
            {
                "updateTextStyle": {
                    "objectId": oid,
                    "textRange": {"type": "ALL"},
                    "style": {
                        "fontFamily": t.font,
                        "fontSize": {"magnitude": round(t.size * s, 1), "unit": "PT"},
                        "bold": bool(t.bold),
                        "italic": False,
                        "foregroundColor": {"opaqueColor": {"rgbColor": _rgb(t.colour)}},
                    },
                    "fields": "fontFamily,fontSize,bold,italic,foregroundColor",
                }
            },
        ]
        if t.bullets:
            reqs.append(
                {
                    "createParagraphBullets": {
                        "objectId": oid,
                        "textRange": {"type": "ALL"},
                        "bulletPreset": "BULLET_DISC_CIRCLE_SQUARE",
                    }
                }
            )
        para: dict[str, Any] = {
            "alignment": {"left": "START", "center": "CENTER", "right": "END"}[t.align],
            "lineSpacing": 100,
            "spaceAbove": {"magnitude": 0, "unit": "PT"},
            "spaceBelow": {"magnitude": round(t.after * s, 1), "unit": "PT"},
        }
        fields = "alignment,lineSpacing,spaceAbove,spaceBelow"
        if t.bullets:
            para["indentStart"] = {"magnitude": round(t.indent * s * 72, 1), "unit": "PT"}
            para["indentFirstLine"] = {"magnitude": 0, "unit": "PT"}
            # Google drops the space between the points of a list unless told not to.
            para["spacingMode"] = "NEVER_COLLAPSE"
            fields += ",indentStart,indentFirstLine,spacingMode"
        reqs.append(
            {"updateParagraphStyle": {"objectId": oid, "textRange": {"type": "ALL"}, "style": para, "fields": fields}}
        )
        reqs.append(
            {
                "updateShapeProperties": {
                    "objectId": oid,
                    "shapeProperties": {"contentAlignment": {"top": "TOP", "middle": "MIDDLE", "bottom": "BOTTOM"}[t.anchor]},
                    "fields": "contentAlignment",
                }
            }
        )
        return reqs

    def _shape(self, sid: str, el: Element) -> list[dict[str, Any]]:
        oid = self._id()
        fill: dict[str, Any] = {"color": {"rgbColor": _rgb(el.fill or "FFFFFF")}}
        fields = "shapeBackgroundFill.solidFill.color,outline.propertyState"
        if el.alpha is not None:
            fill["alpha"] = round(max(0.0, min(1.0, el.alpha)), 3)
            fields += ",shapeBackgroundFill.solidFill.alpha"
        reqs = [
            {
                "createShape": {
                    "objectId": oid,
                    "shapeType": el.geometry,
                    "elementProperties": self._props(sid, el.x, el.y, el.w, el.h),
                }
            },
            {
                "updateShapeProperties": {
                    "objectId": oid,
                    "shapeProperties": {
                        "shapeBackgroundFill": {"solidFill": fill},
                        "outline": {"propertyState": "NOT_RENDERED"},
                    },
                    "fields": fields,
                }
            },
        ]
        if el.text is not None and any(p.strip() for p in el.text.paras):
            reqs += self._words(oid, el.text)
        return reqs

    def _chart(self, sid: str, el: Element) -> list[dict[str, Any]]:
        """A chart as shapes: Google Slides makes a real chart only from a Google Sheet."""
        data = el.chart or {}
        cats: list[str] = data.get("categories") or []
        series: list[tuple[str, list[float]]] = data.get("series") or []
        if not cats or not series:
            return []
        values = [v for _, vs in series for v in vs]
        top = max([0.0, *values]) or 1.0
        if min(values, default=0) < 0:
            return self._chart_table(sid, el, cats, series)
        colours = list(getattr(self.theme, "series", None) or ["4DA3FF", "FFB454", "9FB0C8", "333333"])
        text_colour = getattr(self.theme, "text", "222222")
        muted = getattr(self.theme, "muted", "777777")
        font = getattr(self.theme, "body", "Arial")
        reqs: list[dict[str, Any]] = []
        x, y, w, h = el.x + 0.15, el.y + 0.1, el.w - 0.3, el.h - 0.2
        if len(series) > 1:  # a key along the top
            for k, (name, _) in enumerate(series):
                kx = x + k * min(2.6, w / len(series))
                reqs += self._shape(sid, Element("shape", kx, y, 0.22, 0.22, fill=colours[k % len(colours)]))
                reqs += self._text_box(sid, Element("text", kx + 0.32, y - 0.04, 2.2, 0.32, text=Text([name], font, 12, False, text_colour)))
            y, h = y + 0.45, h - 0.45
        fmt = _fmt(values)
        n, m = len(cats), len(series)
        if data.get("horizontal"):
            label_w = min(3.2, w * 0.3)
            row = h / n
            bar_h = row * 0.62 / m
            span = w - label_w - 1.1
            for i, cat in enumerate(cats):
                ry = y + i * row + row * 0.19
                reqs += self._text_box(sid, Element("text", x, y + i * row, label_w - 0.2, row, text=Text([cat], font, 13, False, text_colour, "right", "middle")))
                for k, (_, vs) in enumerate(series):
                    v = vs[i] if i < len(vs) else 0.0
                    bw = max(0.02, span * v / top)
                    by = ry + k * bar_h
                    reqs += self._shape(sid, Element("shape", x + label_w, by, bw, bar_h * 0.9, fill=colours[k % len(colours)]))
                    reqs += self._text_box(sid, Element("text", x + label_w + bw + 0.1, by, 1.0, bar_h * 0.9, text=Text([fmt(v)], font, 11, False, muted, "left", "middle")))
            return reqs
        label_h, value_h = 0.5, 0.32
        plot_h = h - label_h - value_h
        base = y + value_h + plot_h
        col = w / n
        bar_w = col * 0.66 / m
        for i, cat in enumerate(cats):
            cx = x + i * col + col * 0.17
            for k, (_, vs) in enumerate(series):
                v = vs[i] if i < len(vs) else 0.0
                bh = max(0.02, plot_h * v / top)
                bx = cx + k * bar_w
                reqs += self._shape(sid, Element("shape", bx, base - bh, bar_w * 0.92, bh, fill=colours[k % len(colours)]))
                reqs += self._text_box(sid, Element("text", bx - 0.3, base - bh - value_h, bar_w * 0.92 + 0.6, value_h, text=Text([fmt(v)], font, 11 if m > 1 else 13, False, muted, "center", "bottom")))
            reqs += self._text_box(sid, Element("text", x + i * col, base + 0.08, col, label_h - 0.08, text=Text([cat], font, 12, False, text_colour, "center", "top")))
        reqs += self._shape(sid, Element("shape", x, base, w, 0.02, fill=muted))
        return reqs

    def _chart_table(self, sid: str, el: Element, cats: list[str], series: list[tuple[str, list[float]]]) -> list[dict[str, Any]]:
        oid = self._id()
        fmt = _fmt([v for _, vs in series for v in vs])
        rows = [["", *[n for n, _ in series]]] + [
            [c, *[fmt(vs[i]) if i < len(vs) else "" for _, vs in series]] for i, c in enumerate(cats)
        ]
        reqs: list[dict[str, Any]] = [
            {
                "createTable": {
                    "objectId": oid,
                    "elementProperties": self._props(sid, el.x, el.y, el.w, el.h),
                    "rows": len(rows),
                    "columns": len(rows[0]),
                }
            }
        ]
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                if value:
                    reqs.append(
                        {"insertText": {"objectId": oid, "cellLocation": {"rowIndex": r, "columnIndex": c}, "insertionIndex": 0, "text": value}}
                    )
        return reqs

    # ------------------------------------------------------------------ the second batch
    def second(self, deck: dict[str, Any]) -> list[dict[str, Any]]:
        """Once the slides are in: each title where it was designed to be, and the notes."""
        reqs: list[dict[str, Any]] = []
        by_id = {s.get("objectId"): s for s in deck.get("slides") or []}
        for i, spec in enumerate(self.specs):
            slide = by_id.get(self.slide_ids[i])
            if slide is None:
                continue
            title = spec.title
            if title is not None and self.placeholders:
                el = next((e for e in slide.get("pageElements") or [] if e.get("objectId") == self.title_ids[i]), None)
                size = (el or {}).get("size") or {}
                w0 = _pt_of(size.get("width"))
                h0 = _pt_of(size.get("height"))
                if el is not None and w0 and h0:
                    px, py, pw, ph = self.where(title.x, title.y, title.w, title.h, pad=PAD)
                    reqs.append(
                        {
                            "updatePageElementTransform": {
                                "objectId": self.title_ids[i],
                                "applyMode": "ABSOLUTE",
                                "transform": {
                                    "scaleX": round(pw / w0, 6),
                                    "scaleY": round(ph / h0, 6),
                                    "translateX": px,
                                    "translateY": py,
                                    "unit": "PT",
                                },
                            }
                        }
                    )
            note_id = (((slide.get("slideProperties") or {}).get("notesPage") or {}).get("notesProperties") or {}).get(
                "speakerNotesObjectId"
            )
            if spec.notes and note_id:
                reqs.append({"insertText": {"objectId": note_id, "insertionIndex": 0, "text": spec.notes}})
        return reqs


def _pt_of(dim: dict[str, Any] | None) -> float:
    if not dim:
        return 0.0
    mag = float(dim.get("magnitude", 0) or 0)
    return mag / 12700 if dim.get("unit", "EMU") == "EMU" else mag


def _fmt(values: list[float]):
    whole = all(float(v).is_integer() for v in values)

    def show(v: float) -> str:
        if whole:
            return f"{int(v):,}"
        return f"{v:,.2f}".rstrip("0").rstrip(".")

    return show


def empty(slides: list[dict[str, Any]]) -> bool:
    """A deck with nothing in it yet: no words, pictures, tables or charts on any slide (a new
    deck's blank title slide)."""
    from pyxi.agents.ledger_google import _shape_text

    for slide in slides:
        for el in slide.get("pageElements") or []:
            if "shape" in el:
                if _shape_text(el).strip():
                    return False
                continue
            return False
    return True


# ---------------------------------------------------------------------------- the request
_MAKE = re.compile(
    r"(?i)\b(make|making|create|creating|build|building|write|writing|prepare|put together|design|"
    r"draft|generate|do|turn)\b.{0,80}?\b(presentation|deck|slides|slide ?show|pitch)\b"
)
_ONE_SLIDE = re.compile(r"(?i)\b(slide\s+(?:\d+|one|two|three)|this slide|that slide|the title|first slide|last slide)\b")


def wants_deck(text: str) -> bool:
    """Is this a whole presentation to make, not an edit of one slide?"""
    from pyxi.agents.deck_build import has_topic, slides_asked

    words = re.sub(r"(?i)\b(google|called|named|titled|blank|empty)\b", " ", text or "")
    if not has_topic(words):
        return False
    n = slides_asked(text) or 0
    if n >= 2:
        return True
    return bool(_MAKE.search(text or "")) and not _ONE_SLIDE.search(text or "")


async def draw(slides: Any, specs: list[SlideSpec], theme: Any) -> list[str]:
    """Draw the designed slides into this Google deck (a ledger_google.GoogleSlides, loaded).
    The deck's own slides stay, after them; if none of them had anything on it they go.
    Returns notes for the user (what couldn't be drawn)."""
    old = [s.get("objectId") for s in slides.slides]
    clear = empty(slides.slides)
    start = 0 if clear else len(old)
    plan = Plan(specs, slides._page(), start=start, theme=theme)
    try:
        await slides.google.slides_batch(slides.id, plan.first())
    except Exception as exc:
        if "TITLE_ONLY" not in str(exc) and "layout" not in str(exc).lower():
            raise
        # A theme of their own without a "Title only" layout: every title is a text box.
        log.info("gslides: no Title only layout in this deck's theme, drawing titles as text boxes")
        plan = Plan(specs, slides._page(), start=start, theme=theme, placeholders=False)
        await slides.google.slides_batch(slides.id, plan.first())
    deck = await slides.google.slides_get(slides.id)
    then = plan.second(deck)
    if clear:
        then += [{"deleteObject": {"objectId": oid}} for oid in old if oid]
    if then:
        await slides.google.slides_batch(slides.id, then)
    notes: list[str] = []
    missed: list[str] = []
    for n, req in plan.images:
        try:
            await slides.google.slides_batch(slides.id, [req])
        except Exception as exc:
            log.info("gslides: Google couldn't place the picture on slide %d: %s", n, str(exc)[:200])
            missed.append(f"slide {n}")
    if missed:
        notes.append(f"Google couldn't fetch the photo for {', '.join(missed)}, so it was left out.")
    await slides.load()
    if plan.skipped:
        notes.append(f"Pictures were left out ({', '.join(plan.skipped)}): Google Slides takes a picture only from a web address.")
    return notes
