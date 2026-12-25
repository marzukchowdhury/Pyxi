"""How a deck Pyxi builds looks: its themes, its grid, its layouts, and text that fits.

A deck made by dropping text into PowerPoint's default template looks like one. This file is
the small design system the deck builder (deck_build.py) draws with instead: five themes (a
palette of six colours and two fonts each), one grid for every slide (the same margins, the
title always in the same place, a footer line), and ten layouts drawn as real, editable
PowerPoint objects: text boxes, shapes and native charts, never pictures of them.

Nothing here calls a model. Text is measured with the real font files before it is placed
(:func:`measure`), so a box is given the largest size at which its words fit, and what will
not fit at the smallest size is cut and reported, never left to run off the slide. The same
measuring is what the builder's last check uses.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from pyxi.agents import vector
from pyxi.agents.deck_layouts import MoreLayouts
from pyxi.agents.palettes import Palette, contrast, mix

log = logging.getLogger(__name__)

W, H = 13.333, 7.5  # inches: a 16:9 slide
MX = 0.75  # left and right margin
CW = W - 2 * MX  # the width everything sits in
TITLE_Y, TITLE_H = 0.55, 1.05
BODY_Y, BODY_B = 1.9, 6.5  # where a slide's body starts and ends
FOOT_Y = 6.92
LINE = 1.0  # line spacing, in lines of the font
LAYOUTS = (
    "title", "section", "statement", "bullets", "two_columns", "picture", "comparison",
    "timeline", "cycle", "big_number", "chart", "gallery", "table", "closing",
)  # fmt: skip


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    suits: str  # for the planner: what it is for
    bg: str
    surface: str  # cards and panels
    text: str
    muted: str
    accent: str
    accent2: str
    on_accent: str  # text on an accent block
    head: str  # heading font
    body: str  # body font
    dark: bool = False
    words: tuple[str, ...] = ()  # words in a request that pick it
    head_bold: bool = False  # headings set in the bold of ``head`` (a Google theme's)
    ink: str = ""  # the darkest colour, for the slides that are dark: the palette's
    icon: str = ""  # the subject's own picture (a droplet, a crown), for the cover
    split: bool = False  # the cover is half words and half photo, not words over a photo

    @property
    def deep(self) -> str:
        return self.ink or (self.bg if self.dark else mix(self.text, self.accent, 0.12))

    @property
    def card(self) -> str:
        return self.surface if self.dark else "FFFFFF"

    @property
    def glow(self) -> str:
        """The accent as it reads on the dark slides."""
        return next(c for n in range(11) if contrast(c := mix(self.accent, "FFFFFF", n / 10), self.deep) >= 4.5)

    @property
    def pale(self) -> str:
        """Quiet words on the dark slides."""
        return mix(self.glow, "FFFFFF", 0.62)

    @property
    def colours(self) -> set[str]:
        return {
            c.upper()
            for c in (
                self.bg, self.surface, self.text, self.muted, self.accent, self.accent2, self.on_accent,
                self.deep, self.glow, self.pale, "FFFFFF",
            )
        }  # fmt: skip

    @property
    def fonts(self) -> set[str]:
        return {self.head, self.body}

    @property
    def series(self) -> list[str]:
        return [self.accent, self.accent2, self.muted, self.text]


THEMES: dict[str, Theme] = {
    t.key: t
    for t in (
        Theme(
            "slate", "Slate", "business, finance, technology, reports to a board",
            "0F1B2D", "1B2B44", "F4F6FA", "9FB0C8", "4DA3FF", "FFB454", "0F1B2D",
            "Segoe UI Semibold", "Segoe UI", True,
            ("dark", "navy", "corporate", "board", "finance", "investor", "quarter", "revenue", "software", "security"),
        ),
        Theme(
            "paper", "Paper", "reports, research, history, books, anything to be read closely",
            "FAF7F2", "F0EAE0", "22201C", "6F6A62", "B4532A", "2F5D62", "FFFFFF",
            "Georgia", "Segoe UI", False,
            ("report", "research", "study", "history", "essay", "thesis", "literature", "editorial", "classic", "warm"),
            head_bold=True,
        ),
        Theme(
            "signal", "Signal", "pitches, launches, marketing, sales",
            "FFFFFF", "F3F3F3", "111111", "666666", "E5383B", "1F1F1F", "FFFFFF",
            "Segoe UI Black", "Segoe UI", False,
            ("pitch", "startup", "launch", "marketing", "sales", "bold", "campaign", "brand", "product"),
        ),
        Theme(
            "forest", "Forest", "health, nature, education, community, food",
            "F3F7F2", "E2ECDF", "17301F", "5C7263", "2E7D4F", "C98A1B", "FFFFFF",
            "Trebuchet MS", "Segoe UI", False,
            ("health", "nature", "environment", "climate", "school", "class", "lesson", "garden", "food", "wellbeing", "green"),
            head_bold=True,
        ),
        Theme(
            "dusk", "Dusk", "creative work, design, events, a talk on a stage",
            "1B1530", "2A2146", "F3EEFF", "A99CC9", "B58CFF", "FF7AA8", "1B1530",
            "Segoe UI Light", "Segoe UI", True,
            ("creative", "design", "event", "talk", "conference", "keynote", "music", "film", "game", "purple", "night"),
        ),
    )
}
DEFAULT_THEME = "paper"


def tinted(theme: Theme, palette: Palette, icon: str = "") -> Theme:
    """The theme's fonts and manner in the colours of what the deck is about."""
    from dataclasses import replace

    if theme.dark:
        bg = mix(palette.ink, "000000", 0.18)
        accent = next(c for n in range(11) if contrast(c := mix(palette.accent, "FFFFFF", n / 10), bg) >= 4.6)
        return replace(
            theme, bg=bg, surface=mix(palette.ink, "FFFFFF", 0.1), text="F7F9FD", muted=mix(palette.ink, "FFFFFF", 0.7),
            accent=accent, accent2=mix(palette.accent2, "FFFFFF", 0.2), on_accent=bg, ink=bg, icon=icon,
        )  # fmt: skip
    return replace(
        theme, bg=mix(palette.accent, "FFFFFF", 0.955), surface=mix(palette.accent, "FFFFFF", 0.88), text=palette.ink,
        muted=mix(palette.ink, "FFFFFF", 0.28), accent=palette.accent, accent2=palette.accent2, on_accent="FFFFFF",
        ink=palette.ink, icon=icon, split=theme.key in ("forest", "signal"),
    )  # fmt: skip


def names_theme(task: str) -> bool:
    """Did they ask for a look themselves? Then its own colours are kept."""
    t = task.lower()
    keys = "|".join(THEMES)
    return bool(re.search(rf"\b(?:{keys})\b\s+(?:theme|style|look)|\b(?:theme|style|look)\W+(?:{keys})\b", t))


@dataclass(frozen=True)
class Point:
    head: str = ""
    text: str = ""
    icon: str = ""

    @property
    def whole(self) -> str:
        return f"{self.head}: {self.text}" if self.head and self.text else self.head or self.text


def _icon(name: Any) -> str:
    """One of the pictures there are, or nothing."""
    from pyxi.scenes.diagram import icon_named

    return (icon_named(name) or "") if name else ""


def as_point(value: Any) -> Point:
    """A point as the model writes one: a line, or {"head", "text", "icon"}."""
    if isinstance(value, dict):
        head = _clean(value.get("head") or value.get("heading") or value.get("label"))
        text = _clean(value.get("text") or value.get("body"))
        if not head and not text:  # {"figure": "$18,200", "what": "sales"}: its words, under names of its own
            text = _clean(" ".join(str(v) for k, v in value.items() if k != "icon" and isinstance(v, (str, int, float)) and not isinstance(v, bool)))
        return Point(head, text, _icon(value.get("icon")))
    return Point("", _clean(value))


def iconed(points: list[Point]) -> list[Point]:
    """Where most points have a picture, the one without gets the picture its own words name,
    or a tick: a lone number among pictures looks like a mistake."""
    used = {p.icon for p in points if p.icon}
    if len(used) * 2 < len(points) or len(used) == len(points):
        return points
    out = []
    for p in points:
        if not p.icon:
            named = (_icon(w) for w in re.findall(r"[a-z]{3,}", p.whole.lower()))
            p = Point(p.head, p.text, next((i for i in named if i and i not in used), "check"))
            used.add(p.icon)
        out.append(p)
    return out


def pick_theme(task: str, said: str = "") -> Theme:
    """The theme for a deck: the one the user named, else the one the planner chose, else the
    one whose words the request uses most."""
    t = task.lower()
    for theme in THEMES.values():
        if re.search(rf"\b{theme.key}\b\s+(theme|style|look)|\b(theme|style|look)\W+{theme.key}\b", t):
            return theme
    if re.search(r"\b(dark|black)\s+(theme|mode|background|look|style)", t):
        return THEMES["slate"]
    if re.search(r"\b(light|white|clean|minimal\w*)\s+(theme|background|look|style)", t):
        return THEMES["signal"]
    if said.strip().lower() in THEMES:
        return THEMES[said.strip().lower()]
    score = {k: sum(1 for w in th.words if re.search(rf"\b{w}", t)) for k, th in THEMES.items()}
    best = max(score, key=lambda k: score[k])
    return THEMES[best if score[best] else DEFAULT_THEME]


# Google Slides has none of the Segoe UI family: a deck drawn in Google is designed in fonts it
# has (and that this PC has, to measure with). Heading font, and whether headings are bold.
_GOOGLE_HEADS = {
    "slate": ("Trebuchet MS", True),
    "paper": ("Georgia", False),
    "signal": ("Verdana", True),
    "forest": ("Trebuchet MS", False),
    "dusk": ("Georgia", False),
}


def for_google(theme: Theme) -> Theme:
    """The theme in fonts Google Slides has: the same colours, Arial for the words."""
    from dataclasses import replace

    head, bold = _GOOGLE_HEADS.get(theme.key, ("Georgia", False))
    return replace(theme, head=head, body="Arial", head_bold=bold)


# ---------------------------------------------------------------------------- measuring text
_FONT_FILES = {
    "segoe ui": "segoeui.ttf",
    "segoe ui semibold": "seguisb.ttf",
    "segoe ui black": "seguibl.ttf",
    "segoe ui light": "segoeuil.ttf",
    "georgia": "georgia.ttf",
    "trebuchet ms": "trebuc.ttf",
    "arial": "arial.ttf",
    "calibri": "calibri.ttf",
    "verdana": "verdana.ttf",
}
_BOLD_FILES = {
    "segoe ui": "segoeuib.ttf", "georgia": "georgiab.ttf", "trebuchet ms": "trebucbd.ttf",
    "arial": "arialbd.ttf", "verdana": "verdanab.ttf",
}  # fmt: skip
_UNIT = 200  # the size fonts are loaded at; widths scale from it


@lru_cache(maxsize=32)
def _font(name: str, bold: bool) -> Any:
    try:
        from PIL import ImageFont

        folder = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        key = name.lower()
        file = (_BOLD_FILES.get(key) if bold else None) or _FONT_FILES.get(key)
        if file and (folder / file).is_file():
            return ImageFont.truetype(str(folder / file), _UNIT)
    except Exception:
        pass
    return None


def text_width(text: str, font: str, size: float, bold: bool = False) -> float:
    """How wide these words are, in inches, at ``size`` points."""
    f = _font(font, bold)
    if f is None:  # no font file to measure with: an average letter, on the safe side
        return len(text) * size * (0.6 if bold else 0.56) / 72
    return f.getlength(text) / _UNIT * size / 72 * (1.03 if bold and font.lower() not in _BOLD_FILES else 1.0)


def wrap(text: str, font: str, size: float, width: float, bold: bool = False) -> list[str]:
    """The lines these words break into in a box ``width`` inches wide."""
    out: list[str] = []
    for part in str(text).split("\n"):
        line = ""
        for word in part.split():
            trial = f"{line} {word}".strip()
            if line and text_width(trial, font, size, bold) > width:
                out.append(line)
                line = word
            else:
                line = trial
        out.append(line)
    return out or [""]


def measure(paras: list[str], font: str, size: float, width: float, *, bold: bool = False, gap: float = 0.0) -> float:
    """The height, in inches, of these paragraphs set at ``size`` in a box ``width`` wide, with
    ``gap`` (in lines) between paragraphs."""
    lines = sum(len(wrap(p, font, size, width, bold)) for p in paras)
    return (lines + max(0, len(paras) - 1) * gap) * LINE * line_height(font, bold) * size / 72


def line_height(font: str, bold: bool = False) -> float:
    """A line of this font, in ems: PowerPoint's "single" spacing is the font's own line (a
    third taller than the letters in Segoe UI), not the point size."""
    f = _font(font, bold)
    if f is None:
        return 1.3
    ascent, descent = f.getmetrics()
    return max(1.0, (ascent + descent) / _UNIT)


def widest_word(paras: list[str], font: str, size: float, bold: bool = False) -> float:
    return max((text_width(w, font, size, bold) for p in paras for w in p.split()), default=0.0)


# A word that breaks in two is the worst way for text not to fit, and whoever opens the deck may
# have a slightly wider font: no word comes closer to its box's edge than this.
_ROOM = 0.95


def fit(paras: list[str], font: str, width: float, height: float, big: float, small: float, *, bold: bool = False, gap: float = 0.0) -> float | None:
    """The largest size from ``big`` down to ``small`` at which the paragraphs fit the box, or
    None when they don't fit even at ``small``."""
    size = float(big)
    while size >= small - 0.01:
        if measure(paras, font, size, width, bold=bold, gap=gap) <= height and widest_word(paras, font, size, bold) <= width * _ROOM:
            return size
        size -= 1.0 if size > 20 else 0.5
    return None


def cut_to_fit(paras: list[str], font: str, size: float, width: float, height: float, *, bold: bool = False, gap: float = 0.0) -> list[str]:
    """The paragraphs with words taken off the end until they fit, the cut marked with dots."""
    paras = list(paras)
    while paras and measure(paras, font, size, width, bold=bold, gap=gap) > height:
        words = paras[-1].rstrip(" .…").split()
        if len(words) <= 3:
            if len(paras) == 1:
                break
            paras.pop()
            continue
        paras[-1] = " ".join(words[:-2]).rstrip(" ,;:") + "…"
    return paras


# ---------------------------------------------------------------------------- drawing
@dataclass
class Placed:
    """One piece of text as it was put on a slide: what the last check measures again."""

    slide: int
    what: str
    paras: list[str]
    font: str
    size: float
    width: float
    height: float
    bold: bool = False
    gap: float = 0.0
    cut: bool = False


def figures_as(s: dict[str, Any], values: list[float]) -> str:
    """How a chart's figures are written: 16,250 and never 16250, with the money sign when the
    slide's own words write one of them with it ("$16,250, the largest month")."""
    plain = "#,##0" if all(abs(v - round(v)) < 1e-9 for v in values) else "#,##0.0#"
    if values and all(1900 <= v <= 2100 and v == round(v) for v in values):
        return "0"  # years
    said = " ".join(str(x) for x in [s.get("title"), s.get("takeaway"), *(as_point(b).whole for b in (s.get("bullets") or []))] if x)
    for v in values:
        for written in dict.fromkeys((f"{v:,.2f}", f"{v:,.0f}")):
            if m := re.search(rf"([$£€])\s?{re.escape(written)}(?!\d|[.,]\d)", said):
                # Money with cents has both of them: $13,321.90, never 13321.9 (live, 25 December).
                return f'"{m.group(1)}"' + ("#,##0.00" if "." in plain else plain)
    return plain


def not_a_label(point: str) -> str:
    """A point beside a chart without the plan's own word for it: "Product chart: Rye loaf first" is
    "Rye loaf first", on a slide with no product chart (live, 25 December)."""
    said = re.sub(r"(?i)^\W*(?:[\w-]+ ){0,3}(?:chart|graph)\s*:\s*", "", point or "")
    return said[:1].upper() + said[1:] if said != point else point


def _rgb(hex6: str) -> Any:
    from pptx.dml.color import RGBColor

    return RGBColor.from_string(hex6.upper())


def _clean(text: Any) -> str:
    """Words for a slide: no markdown marks, no em dashes, one line."""
    t = " ".join(str(text if text is not None else "").split())
    t = re.sub(r"\*\*(.+?)\*\*|__(?![_\s])(.+?)(?<![_\s])__(?!_)", lambda m: m.group(1) or m.group(2), t)
    t = re.sub(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+", "", t)
    t = re.sub(r"\s*—\s*|\s+–\s+", ", ", t)
    return t.strip().strip("`")


class DeckWriter(MoreLayouts):
    """Draws slides into a new presentation. Every slide has a real title (PowerPoint's own
    title placeholder, so the outline and a screen reader have it), a background, a footer and
    speaker notes."""

    def __init__(self, theme: Theme, title: str, *, google: bool = False) -> None:
        from pptx import Presentation
        from pptx.util import Inches

        self.theme = theme
        self.google = google  # drawn again in Google Slides, which takes only the plain shapes
        self.title = _clean(title)
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self.prs.core_properties.title = self.title
        self.prs.core_properties.author = "Pyxi"
        self.placed: list[Placed] = []
        self.charts: dict[int, dict[str, Any]] = {}  # slide number: the data its chart was given
        self.problems: list[str] = []
        self.n = 0
        self.turn = 0  # slides of points drawn: each is arranged another way than the last
        self.quiet = False  # someone's own deck: a slide without notes stays without
        self._own_theme()

    # ------------------------------------------------------------------ pieces
    def _slide(self, bg: str | None = None) -> Any:
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[5])  # Title Only
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = _rgb(bg or self.theme.bg)
        self.n += 1
        return slide

    def _box(self, slide: Any, x: float, y: float, w: float, h: float, colour: str, *, shape: str = "rect", alpha: float | None = None, radius: float = 0.06) -> Any:
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.oxml.ns import qn
        from pptx.oxml.xmlchemy import OxmlElement
        from pptx.util import Inches

        kind = {"rect": MSO_SHAPE.RECTANGLE, "round": MSO_SHAPE.ROUNDED_RECTANGLE, "oval": MSO_SHAPE.OVAL}[shape]
        s = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
        s.fill.solid()
        s.fill.fore_color.rgb = _rgb(colour)
        s.line.fill.background()
        # Flat: the template's shape style brings a drop shadow with it.
        style = s._element.find(qn("p:style"))
        if style is not None:
            s._element.remove(style)
        if shape == "round":
            s.adjustments[0] = radius
        if alpha is not None:
            clr = s.fill._xPr.find(qn("a:solidFill"))[0]
            a = OxmlElement("a:alpha")
            a.set("val", str(int(alpha * 100000)))
            clr.append(a)
        return s

    def _text(
        self,
        slide: Any,
        what: str,
        paras: list[str],
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        big: float,
        small: float,
        colour: str | None = None,
        font: str | None = None,
        bold: bool = False,
        align: str = "left",
        anchor: str = "top",
        bullets: bool = False,
        gap: float = 0.0,
        frame: Any = None,
        mark: str = "",
    ) -> float:
        """Text in a box at the largest size that fits. Returns the size used."""
        from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
        from pptx.util import Inches, Pt

        font = font or self.theme.body
        bold = bold or (self.theme.head_bold and font == self.theme.head)
        paras = [p for p in (_clean(p) for p in paras) if p]
        if not paras:
            return 0.0
        inner = w - (0.3 if bullets else 0.0)
        size = fit(paras, font, inner, h, big, small, bold=bold, gap=gap)
        cut = False
        if size is None:
            size = small
            kept = cut_to_fit(paras, font, size, inner, h, bold=bold, gap=gap)
            cut = kept != paras
            paras = kept
            if cut:
                self.problems.append(f"Slide {self.n}: the {what} was too long for its box, so its end was cut.")
        if frame is None:
            shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        else:
            shape = frame
            # The title's place is made with the slide, so it lies under everything drawn since: a
            # photo or a panel would hide it.
            shape._element.getparent().append(shape._element)
            shape.left, shape.top, shape.width, shape.height = Inches(x), Inches(y), Inches(w), Inches(h)
        tf = shape.text_frame
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}[anchor]
        for i, text in enumerate(paras):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            for r in list(p.runs):
                r._r.getparent().remove(r._r)
            p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}[align]
            p.line_spacing = LINE
            p.space_before = Pt(0)
            p.space_after = Pt(size * LINE * line_height(font, bold) * gap) if i < len(paras) - 1 else Pt(0)
            if bullets:
                self._bullet(p, mark or self.theme.accent)
            else:
                self._no_bullet(p)
            run = p.add_run()
            run.text = text
            run.font.name = font
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.color.rgb = _rgb(colour or self.theme.text)
        self.placed.append(Placed(self.n, what, paras, font, size, inner, h, bold, gap, cut))
        return size

    def _bullet(self, p: Any, colour: str) -> None:
        from pptx.oxml.xmlchemy import OxmlElement
        from pptx.util import Inches

        pPr = p._p.get_or_add_pPr()
        pPr.set("marL", str(Inches(0.3)))
        pPr.set("indent", str(-Inches(0.3)))
        for tag, attrs in (
            ("a:buClr", None),
            ("a:buFont", {"typeface": "Arial"}),
            ("a:buChar", {"char": "•"}),
        ):
            el = OxmlElement(tag)
            if tag == "a:buClr":
                clr = OxmlElement("a:srgbClr")
                clr.set("val", colour)
                el.append(clr)
            for k, v in (attrs or {}).items():
                el.set(k, v)
            pPr.append(el)

    def _no_bullet(self, p: Any) -> None:
        from pptx.oxml.xmlchemy import OxmlElement

        pPr = p._p.get_or_add_pPr()
        pPr.set("marL", "0")
        pPr.set("indent", "0")
        pPr.append(OxmlElement("a:buNone"))

    def _title(self, slide: Any, text: str, *, x: float = MX, y: float = TITLE_Y, w: float = CW, h: float = TITLE_H, big: float = 34, small: float = 22, colour: str | None = None, anchor: str = "bottom", align: str = "left") -> float:
        return self._text(
            slide, "title", [text or self.title], x, y, w, h, big=big, small=small,
            colour=colour or self.theme.text, font=self.theme.head, anchor=anchor, align=align,
            frame=slide.shapes.title,
        )  # fmt: skip

    def _chrome(self, slide: Any, *, w: float = CW, x: float = MX) -> None:
        """What every content slide carries, small: the deck's name and the slide's number."""
        colour = self.theme.muted
        self._text(slide, "footer", [self.title], x, FOOT_Y, w - 1.2, 0.28, big=10, small=8, colour=colour)
        self._text(slide, "slide number", [str(self.n)], x + w - 1.0, FOOT_Y, 1.0, 0.28, big=10, small=8, colour=colour, align="right")

    def _notes(self, slide: Any, notes: str) -> None:
        if self.quiet and not _clean(notes):
            return
        slide.notes_slide.notes_text_frame.text = notes if self.quiet else _clean(notes) or "Notes for this slide."

    # ------------------------------------------------------------------ finer pieces
    def _soften(self, shape: Any, *, blur: float = 14, down: float = 4, strength: float = 0.13) -> None:
        """A soft shadow under a card, so it sits on the slide rather than in it."""
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls

        shape._element.spPr.append(
            parse_xml(
                f'<a:effectLst {nsdecls("a")}><a:outerShdw blurRad="{int(blur * 12700)}" dist="{int(down * 12700)}" dir="5400000" rotWithShape="0">'
                f'<a:srgbClr val="{self.theme.deep}"><a:alpha val="{int(strength * 100000)}"/></a:srgbClr></a:outerShdw></a:effectLst>'
            )
        )

    def _card(self, slide: Any, x: float, y: float, w: float, h: float, colour: str = "", *, radius: float = 0.16) -> Any:
        """A card with corners of the same roundness (in inches) whatever its size."""
        card = self._box(slide, x, y, w, h, colour or self.theme.card, shape="round", radius=min(0.5, radius / min(w, h)))
        if not self.theme.dark and not self.google:
            self._soften(card)
        return card

    def _ring(self, slide: Any, x: float, y: float, d: float, colour: str, *, weight: float = 1.5, alpha: float | None = None) -> Any:
        from pptx.oxml.ns import qn
        from pptx.oxml.xmlchemy import OxmlElement
        from pptx.util import Pt

        ring = self._box(slide, x, y, d, d, colour, shape="oval")
        ring.fill.background()
        ring.line.color.rgb = _rgb(colour)
        ring.line.width = Pt(weight)
        if alpha is not None:
            a = OxmlElement("a:alpha")
            a.set("val", str(int(alpha * 100000)))
            ring._element.spPr.find(qn("a:ln")).find(qn("a:solidFill"))[0].append(a)
        return ring

    def _badge(self, slide: Any, icon: str, number: int, x: float, y: float, d: float, *, fill: str = "", ink: str = "") -> None:
        """A disc with the point's own picture in it, or its number when it has none."""
        fill, ink = fill or self.theme.accent, ink or self.theme.on_accent
        self._box(slide, x, y, d, d, fill, shape="oval")
        if icon and not self.google:
            vector.shape(slide, icon, x + d * 0.23, y + d * 0.23, d * 0.54, ink, weight=1.4 + d * 0.9)
        else:
            self._text(slide, f"number {number}", [str(number)], x, y, d, d, big=round(d * 30), small=9, colour=ink, font=self.theme.head, align="center", anchor="middle")

    def _photo(self, slide: Any, raw: Any, x: float, y: float, w: float, h: float, url: str = "") -> Any:
        """A photo that fills its place, cropped to it (a tall one from nearer the top, where
        faces are) and no bigger than a screen needs."""
        import io

        from PIL import Image, ImageOps
        from pptx.util import Inches

        with Image.open(io.BytesIO(raw if isinstance(raw, bytes) else Path(str(raw)).read_bytes())) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            want = w / h
            if im.width / im.height > want:
                cut = im.height * want
                left = (im.width - cut) / 2
                im = im.crop((round(left), 0, round(left + cut), im.height))
            else:
                cut = im.width / want
                top = (im.height - cut) * 0.3
                im = im.crop((0, round(top), im.width, round(top + cut)))
            most = round(w * 150)
            if im.width > most:
                im = im.resize((most, round(most / want)), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            im.save(out, "JPEG", quality=88)
        out.seek(0)
        pic = slide.shapes.add_picture(out, Inches(x), Inches(y), Inches(w), Inches(h))
        pic._element.nvPicPr.cNvPr.set("descr", str(url or "Photo"))
        return pic

    def _shade_over(self, slide: Any, x: float, y: float, w: float, h: float, *, start: float, end: float, angle: int = 0) -> None:
        """The deck's darkest colour laid over a photo, from ``start`` to ``end`` strong, so that
        white words on it are easy to read. ``angle``: 0 runs left to right, 90 top to bottom."""
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn

        veil = self._box(slide, x, y, w, h, self.theme.deep)
        props = veil._element.spPr
        stops = "".join(
            f'<a:gs pos="{at}"><a:srgbClr val="{self.theme.deep}"><a:alpha val="{int(a * 100000)}"/></a:srgbClr></a:gs>'
            for at, a in ((0, start), (45000, start + (end - start) * 0.35), (100000, end))
        )
        props.replace(
            props.find(qn("a:solidFill")),
            parse_xml(f'<a:gradFill {nsdecls("a")} rotWithShape="1"><a:gsLst>{stops}</a:gsLst><a:lin ang="{angle * 60000}" scaled="0"/></a:gradFill>'),
        )

    def _credit(self, slide: Any, s: dict[str, Any], x: float, y: float, w: float, *, colour: str = "FFFFFF", align: str = "right") -> None:
        if s.get("credit"):  # a free photo's licence asks for its credit
            said = str(s["credit"])
            if not fit([said], self.theme.body, w, 0.15, 8, 6):  # a long list of makers: the first of them
                who, _, rest = said.removeprefix("Photo: ").rpartition(", Wikimedia Commons")[0].rpartition(", ")
                short = " ".join(re.split(r"[,;(]", who)[0].split()[:3])
                said = next((c for c in (f"Photo: {short}, {rest}, Wikimedia Commons", f"{short}, {rest}, Commons") if fit([c], self.theme.body, w, 0.15, 8, 6)), said)
            self._text(slide, "credit", [said], x, y, w, 0.22, big=8, small=6, colour=colour, align=align)

    def _emblem(self, slide: Any, icon: str, x: float, y: float, size: float, colour: str, *, alpha: float = 1.0) -> None:
        """The subject's own picture, very large, with rings round it: a cover without a photo."""
        for grow, faint in ((1.0, 0.5), (1.32, 0.28), (1.68, 0.14)):
            d = size * grow
            self._ring(slide, x - d / 2, y - d / 2, d, colour, alpha=faint * alpha)
        if icon and not self.google:
            inner = size * 0.56
            vector.shape(slide, icon, x - inner / 2, y - inner / 2, inner, colour, weight=5.5, alpha=alpha if alpha < 1 else None)

    # ------------------------------------------------------------------ layouts
    def add(self, s: dict[str, Any]) -> None:
        layout = str(s.get("layout") or "bullets")
        draw = getattr(self, f"_draw_{layout}", None) or self._draw_bullets
        before = len(self.prs.slides)
        try:
            slide = draw(s)
        except Exception as exc:  # one slide's trouble is that slide's: it is drawn plainly
            if len(self.prs.slides) > before:
                self._drop_last()
            log.warning("deck: the %s layout failed on slide %d: %s", layout, self.n + 1, exc)
            self.problems.append(f"Slide {self.n + 1}: the {layout.replace('_', ' ')} layout didn't fit what was on it, so it is a plain slide. Ask me to redo that slide if you want the layout.")
            slide = self._draw_bullets({**s, "layout": "bullets", "image": None, "bullets": s.get("bullets") or [s.get("point") or ""]})
        self._notes(slide, str(s.get("notes") or s.get("point") or s.get("title") or ""))
        self._fade(slide)

    def _fade(self, slide: Any) -> None:
        """Each slide fades in, gently, when it is presented."""
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn

        fade = parse_xml(f'<p:transition {nsdecls("p")} spd="med"><p:fade/></p:transition>')
        after = slide._element.find(qn("p:clrMapOvr"))
        if after is not None:
            after.addnext(fade)

    def _drop_last(self) -> None:
        ids = self.prs.slides._sldIdLst
        last = ids[-1]
        self.prs.part.drop_rel(last.rId)
        ids.remove(last)
        self.placed = [p for p in self.placed if p.slide != self.n]
        self.charts.pop(self.n, None)
        self.n -= 1

    def _draw_title(self, s: dict[str, Any]) -> Any:
        t = self.theme
        self.cover = s
        image = None if self.google else s.get("image")
        slide = self._slide(t.deep)
        if image and t.split:  # half words, half photo
            self._box(slide, 0, 0, W * 0.52, H, t.bg)
            self._photo(slide, image, W * 0.5, 0, W * 0.5, H, s.get("image_url") or "")
            self._box(slide, MX, 1.35, 0.62, 0.62, t.accent, shape="oval")
            if t.icon:
                vector.shape(slide, t.icon, MX + 0.14, 1.49, 0.34, t.on_accent, weight=2.0)
            w = W * 0.5 - MX - 0.6
            size = self._title(slide, s.get("title") or self.title, y=2.25, w=w, h=2.75, big=66, small=30, colour=t.text, anchor="top")
            if s.get("subtitle"):
                y = 2.5 + measure([_clean(s.get("title")) or self.title], t.head, size, w, bold=t.head_bold)
                self._text(slide, "subtitle", [s["subtitle"]], MX, min(5.25, y), w - 0.2, 1.3, big=24, small=14, colour=t.muted)
            self._shade_over(slide, W * 0.5, H - 0.9, W * 0.5, 0.9, start=0.0, end=0.7, angle=90)
            self._credit(slide, s, W * 0.5 + 0.3, H - 0.36, W * 0.5 - 0.6)
            return slide
        if image:
            self._photo(slide, image, 0, 0, W, H, s.get("image_url") or "")
            self._shade_over(slide, 0, 0, W, H, start=0.94, end=0.12)
        else:
            self._wash(slide)
            self._orbit(slide, t.icon, s.get("icons") or [], W - 3.05, H / 2, 3.3)
        wide = 8.3 if image else 6.1  # clear of what goes round the ring
        self._title(slide, s.get("title") or self.title, y=1.55, w=wide, h=3.1, big=60, small=30, colour="FFFFFF", anchor="bottom")
        if s.get("subtitle"):
            self._text(slide, "subtitle", [s["subtitle"]], MX, 4.95, wide - 0.6, 1.1, big=24, small=15, colour=t.pale)
        self._credit(slide, s, W - 6.6, H - 0.36, 6.2)
        return slide

    def _draw_section(self, s: dict[str, Any]) -> Any:
        t = self.theme
        slide = self._slide(t.accent)
        if not self.google:
            self._light(slide, W - 7.4, -0.8, 8.8, "FFFFFF", 0.26)
        self._emblem(slide, _icon(s.get("icon")) or t.icon, W - 2.7, H / 2, 3.6, t.on_accent, alpha=0.45)
        if s.get("number"):
            self._text(slide, "section number", [str(s["number"])], MX, 0.95, 3.0, 1.9, big=110, small=60, colour=t.on_accent, font=t.head)
        size = self._title(slide, s.get("title") or "", y=3.05, w=8.2, h=1.7, big=50, small=28, colour=t.on_accent, anchor="top")
        if s.get("subtitle") or s.get("point"):
            under = 3.3 + measure([_clean(s.get("title")) or self.title], t.head, size, 8.2, bold=t.head_bold)
            self._text(slide, "section line", [s.get("subtitle") or s.get("point")], MX, min(5.0, under), 7.6, 1.1, big=21, small=14, colour=t.on_accent)
        return slide

    def _draw_statement(self, s: dict[str, Any]) -> Any:
        t = self.theme
        slide = self._slide(t.deep)
        image = None if self.google else s.get("image")
        if image:
            self._photo(slide, image, 0, 0, W, H, s.get("image_url") or "")
            self._shade_over(slide, 0, 0, W, H, start=0.92, end=0.35)
        else:
            self._wash(slide)
            self._emblem(slide, _icon(s.get("icon")) or t.icon, W - 1.8, H - 1.8, 3.4, t.glow, alpha=0.4)
        wide = 9.6
        self._title(slide, s.get("statement") or s.get("title") or "", x=MX, y=1.0, w=wide, h=3.7, big=50, small=26, colour="FFFFFF", anchor="bottom")
        if s.get("support"):
            self._text(slide, "supporting line", [s["support"]], MX, 5.0, wide - 1.2, 1.1, big=22, small=15, colour=t.pale)
        self._credit(slide, s, W - 6.6, H - 0.36, 6.2)
        return slide

    def _draw_bullets(self, s: dict[str, Any]) -> Any:
        points = iconed([p for p in map(as_point, s.get("bullets") or []) if p.text or p.head][:6]) or [Point("", _clean(s.get("point")))]
        image = None if self.google else s.get("image")
        slide = self._slide()
        self.turn += 1
        if image:
            left = 7.75
            wide = W - left - 0.45
            # The photo down one side, and on the next such slide down the other.
            px, x = (left + 0.45, MX) if self.turn % 2 else (0.0, wide + 0.55)
            self._photo(slide, image, px, 0, wide, H, s.get("image_url") or "")
            self._shade_over(slide, px, H - 0.8, wide, 0.8, start=0.0, end=0.7, angle=90)
            self._title(slide, s.get("title") or "", x=x, w=left - MX, h=1.35)
            self._rows(slide, points, x, 2.2, left - MX, 4.35)
            self._chrome(slide, w=left - MX, x=x)
            self._credit(slide, s, px + 0.25, H - 0.34, wide - 0.5)
            return slide
        # Never the same arrangement on two slides of points in a row. Google's keep the plain one.
        turn = 0 if self.google else self.turn % 3
        if turn == 2 and 2 <= len(points) <= 5:
            self._panel_points(slide, s, points)
            return slide
        self._title(slide, s.get("title") or "")
        if turn == 0 and not self.google and len(points) == 3:
            self._stairs(slide, points)
        elif turn == 0 and not self.google and (len(points) == 4 or (len(points) == 5 and all(p.head and p.text for p in points))):
            self._bento(slide, points)
        elif len(points) == 1:
            self._rows(slide, points, MX, BODY_Y + 0.5, CW - 2, 2.6)
        elif len(points) <= 3:
            self._tall_cards(slide, points)
        else:
            self._grid(slide, points)
        self._chrome(slide)
        return slide

    def _rows(self, slide: Any, points: list[Point], x: float, y: float, w: float, h: float, *, on_dark: bool = False) -> None:
        """Points one under another, each with its picture."""
        t = self.theme
        row = min(1.45, h / len(points))
        d = min(0.72, row * 0.62)
        words, tall = w - d - 0.35, row - 0.16
        one = all(not p.head for p in points)
        # The heading and the words under it keep to one size down the list.
        big = min((fit([p.text or p.head], t.body, words, tall if one else tall * 0.62, 25 if one else 20, 13) or 13) for p in points)
        head = min((fit([p.head], t.head, words, tall * 0.42, 25, 14, bold=t.head_bold) or 14) for p in points if p.head) if not one else 0
        for i, p in enumerate(points):
            top = y + i * row
            self._badge(slide, p.icon, i + 1, x, top + (tall - d) / 2, d, fill=t.glow if on_dark else "", ink=t.deep if on_dark else "")
            tx = x + d + 0.35
            if p.head and p.text:
                need = measure([p.head], t.head, head, words, bold=t.head_bold) + 0.04
                rest = measure([p.text], t.body, big, words)
                start = top + max(0.0, (tall - need - rest) / 2)
                self._text(slide, f"heading of point {i + 1}", [p.head], tx, start, words, need, big=head, small=14, colour="FFFFFF" if on_dark else t.text, font=t.head)
                self._text(slide, f"point {i + 1}", [p.text], tx, start + need, words, max(0.3, top + tall - start - need), big=big, small=13, colour=t.pale if on_dark else t.muted)
            else:
                self._text(slide, f"point {i + 1}", [p.text or p.head], tx, top, words, tall, big=big if one else head, small=13, anchor="middle", colour="FFFFFF" if on_dark else t.text)

    def _in_card(self, slide: Any, p: Point, i: int, x: float, y: float, w: float, h: float, *, head: float, text: float, ink: str = "", soft: str = "") -> None:
        t = self.theme
        if p.head and p.text:
            need = measure([p.head], t.head, head, w, bold=t.head_bold) + 0.1
            self._text(slide, f"heading of point {i}", [p.head], x, y, w, need, big=head, small=13, font=t.head, colour=ink or t.text)
            self._text(slide, f"point {i}", [p.text], x, y + need, w, h - need, big=text, small=12, colour=soft or ink or t.muted)
        else:
            self._text(slide, f"point {i}", [p.text or p.head], x, y, w, h, big=text, small=12, colour=ink or t.text)

    def _sizes(self, points: list[Point], w: float, h: float, big_head: float, big_text: float) -> tuple[float, float]:
        """One size of heading and one of words for all the cards of a slide."""
        t = self.theme
        heads = [p.head for p in points if p.head and p.text]
        head = min((fit([x], t.head, w, h * 0.45, big_head, 14, bold=t.head_bold) or 14) for x in heads) if heads else 14
        text = min(
            (fit([p.text or p.head], t.body, w, h - (measure([p.head], t.head, head, w, bold=t.head_bold) + 0.1 if p.head and p.text else 0), big_text + (0 if p.head and p.text else 5), 12) or 12)
            for p in points
        )
        return head, text

    def _needs(self, points: list[Point], w: float, head: float, text: float) -> float:
        """The height the fullest of these cards takes at these sizes."""
        t = self.theme

        def one(p: Point) -> float:
            if p.head and p.text:
                return measure([p.head], t.head, head, w, bold=t.head_bold) + 0.12 + measure([p.text], t.body, text, w)
            return measure([p.text or p.head], t.body, text, w)

        return max(map(one, points)) + 0.06

    def _tall_cards(self, slide: Any, points: list[Point]) -> None:
        gap, top, tall = 0.35, BODY_Y + 0.15, 4.45
        w = (CW - gap * (len(points) - 1)) / len(points)
        d, inner = 0.95, w - 0.8
        head, text = self._sizes(points, inner, tall - d - 1.15, 30, 24)
        # No taller than its words need, and then in the middle of the space there is.
        need = min(tall, max(3.3, self._needs(points, inner, head, text) + d + 1.2))
        top, tall = top + (tall - need) * 0.4, need
        for i, p in enumerate(points):
            x = MX + i * (w + gap)
            self._card(slide, x, top, w, tall)
            self._badge(slide, p.icon, i + 1, x + 0.4, top + 0.42, d)
            self._in_card(slide, p, i + 1, x + 0.4, top + 0.42 + d + 0.35, inner, tall - d - 1.15, head=head, text=text)

    def _grid(self, slide: Any, points: list[Point]) -> None:
        cols = 2 if len(points) == 4 else 3
        gap, top = 0.3, BODY_Y + 0.1
        w, h = (CW - gap * (cols - 1)) / cols, (4.55 - gap) / 2
        beside = cols == 2  # room for the picture beside the words
        d = 0.85 if beside else 0.62
        inner, tall = (w - d - 0.95, h - 0.5) if beside else (w - 0.7, h - d - 0.62)
        if not beside and all(p.head and p.text for p in points):
            self._small_cards(slide, points, w, h, gap, top)
            return
        head, text = self._sizes(points, inner, tall, 26 if beside else 21, 20 if beside else 17)
        for i, p in enumerate(points):
            line, place = divmod(i, cols)
            x, y = MX + place * (w + gap), top + line * (h + gap)
            if len(points) == 5 and line == 1:  # five: the two under the three, in the middle
                x += (w + gap) / 2
            self._card(slide, x, y, w, h)
            if beside:
                self._badge(slide, p.icon, i + 1, x + 0.35, y + 0.35, d)
                self._in_card(slide, p, i + 1, x + d + 0.65, y + 0.3, inner, tall, head=head, text=text)
            else:
                self._badge(slide, p.icon, i + 1, x + 0.35, y + 0.28, d)
                self._in_card(slide, p, i + 1, x + 0.35, y + d + 0.4, inner, tall, head=head, text=text)

    def _small_cards(self, slide: Any, points: list[Point], w: float, h: float, gap: float, top: float, *, left: float = MX, cols: int = 3, start: int = 1) -> None:
        """Five or six cards: the picture and the heading side by side, the words under both."""
        t, d = self.theme, 0.66
        beside, inner, words = w - d - 0.8, w - 0.6, h - d - 0.62
        head = min((fit([p.head], t.head, beside, d, 22, 13, bold=t.head_bold) or 13) for p in points)
        text = min((fit([p.text], t.body, inner, words, 19, 12) or 12) for p in points)
        for i, p in enumerate(points):
            line, place = divmod(i, cols)
            x = left + place * (w + gap) + ((w + gap) / 2 if len(points) == 5 and line == 1 else 0)
            y = top + line * (h + gap)
            self._card(slide, x, y, w, h)
            self._badge(slide, p.icon, i + start, x + 0.3, y + 0.28, d)
            self._text(slide, f"heading of point {i + 1}", [p.head], x + d + 0.48, y + 0.28, beside, d, big=head, small=13, font=t.head, anchor="middle")
            self._text(slide, f"point {i + 1}", [p.text], x + 0.3, y + d + 0.44, inner, words, big=text, small=12, colour=t.muted)

    def _sides(self, s: dict[str, Any]) -> list[tuple[str, str, list[str], str]]:
        out = []
        for side in ("left", "right"):
            col = s.get(side) or {}
            items = [q for q in (as_point(b).whole for b in (col.get("points") or col.get("bullets") or [])) if q][:5]
            out.append((side, _clean(col.get("heading")) or side.title(), items, _icon(col.get("icon"))))
        return out

    def _draw_two_columns(self, s: dict[str, Any]) -> Any:
        return self._draw_comparison(s, versus=False)

    def _draw_comparison(self, s: dict[str, Any], versus: bool = True) -> Any:
        """Two panels: the first in the deck's colour, the second light, so they read as two."""
        t = self.theme
        slide = self._slide()
        self._title(slide, s.get("title") or "")
        verdict = _clean(s.get("verdict"))
        gap, top = 0.4, BODY_Y + 0.1
        w, h = (CW - gap) / 2, 3.65 if verdict else 4.5
        sides = self._sides(s)
        size = min((fit(items, t.body, w - 1.2, h - 1.65, 22, 13, gap=0.45) or 13) for _, _, items, _ in sides if items)
        figures = [_figure_of(items) for _, _, items, _ in sides] if versus else []
        told = bool(figures) and all(figures)  # two figures set against each other: they are the slide
        for i, (side, heading, items, icon) in enumerate(sides):
            x = MX + i * (w + gap)
            strong = i == 0
            self._card(slide, x, top, w, h, t.accent if strong else "")
            ink = t.on_accent if strong else t.text
            left = x + (0.4 if strong or not versus else 0.62)
            if icon and not self.google:
                self._badge(slide, icon, i + 1, left, top + 0.32, 0.7, fill=t.on_accent if strong else t.accent, ink=t.accent if strong else t.on_accent)
                left += 0.95
            self._text(slide, f"{side} heading", [heading], left, top + 0.32, x + w - left - (0.7 if versus and strong else 0.35), 0.7, big=26, small=15, colour=ink, font=t.head, anchor="middle")
            if told:
                figure, rest = figures[i]
                self._text(slide, f"{side} figure", [figure], x + 0.4, top + 1.15, w - 0.8, 1.35, big=72, small=36, colour=ink if strong else t.accent, font=t.head, bold=t.head_bold, align="center", anchor="middle")
                if rest:
                    self._text(slide, f"{side} points", rest, x + 0.4, top + 2.55, w - 0.8, h - 2.75, big=20, small=13, colour=ink, align="center")
                continue
            self._text(slide, f"{side} points", items, x + 0.4, top + 1.3, w - 0.9, h - 1.65, big=size, small=13, bullets=True, gap=0.45, colour=ink, mark=ink if strong else "")
        if versus:
            d = 0.86
            self._box(slide, W / 2 - d / 2, top + 0.24, d, d, t.deep, shape="oval")
            self._text(slide, "versus", ["vs"], W / 2 - d / 2, top + 0.24, d, d, big=18, small=12, colour="FFFFFF", font=t.head, align="center", anchor="middle")
        if verdict:
            self._box(slide, MX, top + h + 0.25, CW, 0.7, t.surface if t.dark else t.deep, shape="round", radius=0.5)
            self._text(slide, "verdict", [verdict], MX + 0.5, top + h + 0.25, CW - 1.0, 0.7, big=20, small=13, anchor="middle", align="center", colour="FFFFFF", bold=True)
        self._chrome(slide)
        return slide

    def _steps(self, s: dict[str, Any], least: int) -> list[Point]:
        steps = [
            Point(_clean(st.get("label")), _clean(st.get("text")), _icon(st.get("icon")))
            for st in (s.get("steps") or []) if isinstance(st, dict) and (_clean(st.get("label")) or _clean(st.get("text")))
        ][:6]  # fmt: skip
        if len(steps) < least:
            raise ValueError(f"it needs {least} steps or more")
        return steps

    def _draw_timeline(self, s: dict[str, Any]) -> Any:
        """Steps or dates along a line, each a picture on the line and a card under it."""
        t = self.theme
        slide = self._slide()
        self._title(slide, s.get("title") or "")
        steps = self._steps(s, 2)
        n = len(steps)
        gap = 0.28 if n <= 4 else 0.2
        w = (CW - gap * (n - 1)) / n
        d = 1.0 if n <= 4 else 0.86
        line, top = BODY_Y + 0.1 + d / 2, BODY_Y + d + 0.42
        tall = 6.5 - top
        inner = w - (0.5 if n <= 4 else 0.36)
        head, text = self._sizes(steps, inner, tall - 0.55, 28 if n <= 4 else 21, 22 if n <= 4 else 17)
        need = min(tall, max(1.7, self._needs(steps, inner, head, text) + 0.6))
        down = (tall - need) * 0.4
        line, top, tall = line + down, top + down, need
        self._box(slide, MX + w / 2, line - 0.025, CW - w, 0.05, t.accent, alpha=0.35)
        for i, p in enumerate(steps):
            x = MX + i * (w + gap)
            self._badge(slide, p.icon, i + 1, x + (w - d) / 2, line - d / 2, d)
            self._card(slide, x, top, w, tall)
            self._centred(slide, p, i + 1, x + (w - inner) / 2, top + 0.28, inner, tall - 0.55, head, text)
        self._chrome(slide)
        return slide

    def _centred(self, slide: Any, p: Point, i: int, x: float, y: float, w: float, h: float, head: float, text: float) -> None:
        t = self.theme
        need = 0.0
        if p.head:
            need = min(h, measure([p.head], t.head, head, w, bold=t.head_bold) + 0.12)
            self._text(slide, f"step {i} label", [p.head], x, y, w, need, big=head, small=12, colour=t.accent, font=t.head, align="center")
        if p.text:
            self._text(slide, f"step {i}", [p.text], x, y + need, w, h - need, big=text, small=12, align="center")

    def _draw_cycle(self, s: dict[str, Any]) -> Any:
        """Something that goes round and starts again: its steps on a ring, with arrows, and what
        each one is beside it."""
        import math

        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches

        t = self.theme
        slide = self._slide()
        steps = self._steps(s, 3)
        self._title(slide, s.get("title") or "")
        n, cx, cy, r = len(steps), 3.35, 4.25, 1.72
        self._ring(slide, cx - r, cy - r, 2 * r, t.accent, weight=5, alpha=0.35)
        d = 1.16 if n <= 4 else 0.98
        for i, p in enumerate(steps):
            a = math.radians(-90 + 360 * i / n)
            self._badge(slide, p.icon, i + 1, cx + r * math.cos(a) - d / 2, cy + r * math.sin(a) - d / 2, d)
            m = math.radians(-90 + 360 * (i + 0.5) / n)
            size = 0.34
            arrow = slide.shapes.add_shape(MSO_SHAPE.ISOSCELES_TRIANGLE, Inches(cx + r * math.cos(m) - size / 2), Inches(cy + r * math.sin(m) - size / 2), Inches(size), Inches(size))
            arrow.rotation = (math.degrees(m) + 180) % 360
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = _rgb(t.accent2)
            arrow.line.fill.background()
            if (style := arrow._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}style")) is not None:
                arrow._element.remove(style)
        self._rows(slide, steps, 6.35, BODY_Y + 0.1, W - MX - 6.35, 4.6)
        self._chrome(slide)
        return slide

    def _draw_big_number(self, s: dict[str, Any]) -> Any:
        t = self.theme
        number = _clean(s.get("number"))
        if not number:
            raise ValueError("no number given")
        slide = self._slide()
        half = 6.35
        image = None if self.google else s.get("image")
        self._box(slide, 0, 0, half, H, t.deep)
        if image:  # the figure over a photo of what it counts
            self._photo(slide, image, 0, 0, half, H, s.get("image_url") or "")
            self._shade_over(slide, 0, 0, half, H, start=0.72, end=0.72)
            self._credit(slide, s, 0.3, H - 0.34, half - 0.6)
        elif not self.google:
            self._light(slide, half / 2 - 3.1, H / 2 - 3.1, 6.2, t.glow, 0.42)
        for grow, faint in ((4.4, 0.45), (5.2, 0.25), (6.0, 0.12)):
            self._ring(slide, half / 2 - grow / 2, H / 2 - grow / 2, grow, t.glow, alpha=faint)
        # Inside the ring when it can be read there ("$12,400" ran past it and broke in two, live,
        # 24 December); a longer one gets the whole panel.
        inside = 3.9 if fit([number], t.head, 3.9, 2.6, 120, 48, bold=t.head_bold) else half - 1.0
        self._text(slide, "big number", [number], half / 2 - inside / 2, 2.0, inside, 3.5, big=120, small=44, colour="FFFFFF", font=t.head, align="center", anchor="middle")
        x = half + 0.75
        w = W - MX - x
        self._title(slide, s.get("title") or "", x=x, y=0.95, w=w, h=1.75, big=36, small=22)
        size = self._text(slide, "what the number is", [s.get("label") or ""], x, 3.05, w, 1.5, big=28, small=17, font=t.head, colour=t.accent)
        if s.get("context"):
            y = 3.05 + (measure([_clean(s.get("label"))], t.head, size, w, bold=t.head_bold) + 0.25 if size else 0)
            self._text(slide, "context", [s["context"]], x, y, w, 6.4 - y, big=22, small=14, colour=t.muted)
        self._text(slide, "slide number", [str(self.n)], W - MX - 1.0, FOOT_Y, 1.0, 0.28, big=10, small=8, colour=t.muted, align="right")
        return slide

    def _draw_chart(self, s: dict[str, Any]) -> Any:
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
        from pptx.util import Inches, Pt

        t = self.theme
        data = s.get("data") or {}
        cats = [str(c) for c in data.get("categories") or []]
        series = [(str(n), [float(v) for v in vs]) for n, vs in (data.get("series") or [])]
        if not cats or not series or any(len(vs) != len(cats) for _, vs in series):
            raise ValueError("no figures to chart")
        slide = self._slide()
        self._title(slide, s.get("title") or "")
        side = [q for q in (not_a_label(as_point(b).whole) for b in (s.get("bullets") or [])) if q][:3]
        takeaway = _clean(s.get("takeaway"))
        wide = not (side or takeaway)
        cw = CW if wide else 7.6
        kind = str(s.get("chart_type") or "column").lower()
        if kind == "pie" and (len(series) > 1 or len(cats) > 7 or any(v < 0 for v in series[0][1])):
            kind = "column"
        xl = {
            "bar": XL_CHART_TYPE.BAR_CLUSTERED,
            "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
            "line": XL_CHART_TYPE.LINE_MARKERS,
            "pie": XL_CHART_TYPE.PIE,
        }.get(kind, XL_CHART_TYPE.COLUMN_CLUSTERED)
        written = s.get("number_format") or figures_as(s, [v for _, vs in series for v in vs])
        # On the figures themselves too: some apps read it there and not on the labels.
        cd = CategoryChartData(number_format=written)
        cd.categories = cats
        for name, values in series:
            cd.add_series(name, values)
        self._card(slide, MX, BODY_Y + 0.1, cw, 4.35)
        frame = slide.shapes.add_chart(xl, Inches(MX + 0.15), Inches(BODY_Y + 0.2), Inches(cw - 0.3), Inches(4.15), cd)
        chart = frame.chart
        chart.font.size = Pt(12)
        chart.font.name = t.body
        chart.font.color.rgb = _rgb(t.text)
        chart.has_title = False
        chart.has_legend = kind == "pie" or len(series) > 1
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        plot = chart.plots[0]
        if kind == "pie":
            plot.vary_by_categories = True
            for i, point in enumerate(plot.series[0].points):
                point.format.fill.solid()
                point.format.fill.fore_color.rgb = _rgb(_shade(t, i))
        else:
            for i, ser in enumerate(plot.series):
                colour = _rgb(t.series[i % len(t.series)])
                if kind == "line":
                    ser.format.line.color.rgb = colour
                    ser.format.line.width = Pt(3)
                    ser.smooth = False
                    ser.marker.format.fill.solid()
                    ser.marker.format.fill.fore_color.rgb = colour
                else:
                    ser.format.fill.solid()
                    ser.format.fill.fore_color.rgb = colour
            if kind in ("bar", "column"):
                plot.gap_width = 55
            va, ca = chart.value_axis, chart.category_axis
            va.has_major_gridlines = True
            va.major_gridlines.format.line.color.rgb = _rgb(mix(t.muted, t.card, 0.78))
            va.major_gridlines.format.line.width = Pt(0.75)
            va.format.line.fill.background()
            ca.format.line.color.rgb = _rgb(mix(t.muted, t.card, 0.5))
            va.tick_labels.font.size, ca.tick_labels.font.size = Pt(11), Pt(14)
            va.tick_labels.font.color.rgb = _rgb(t.muted)
            for axis, name in ((ca, s.get("x_name")), (va, s.get("y_name"))):
                if name := _clean(name):
                    axis.has_title = True
                    axis.axis_title.text_frame.text = name
                    font = axis.axis_title.text_frame.paragraphs[0].runs[0].font
                    font.size, font.bold, font.name = Pt(13), False, t.body
                    font.color.rgb = _rgb(t.muted)
        if len(cats) * len(series) <= 12:
            plot.has_data_labels = True
            plot.data_labels.font.size, plot.data_labels.font.bold = Pt(14), True
            plot.data_labels.font.color.rgb = _rgb(t.text)
            plot.data_labels.number_format = written
            plot.data_labels.number_format_is_linked = False
            if kind == "bar" and t.dark and all(v >= 0.16 * max(vs) for _, vs in series for v in vs):
                # GenOffice draws the figures of a sideways bar in dark grey whatever colour the
                # file gives them (24 December: they could not be read on a dark deck). At the
                # end of a light bar they are dark on light there and in PowerPoint alike.
                plot.data_labels.position = XL_LABEL_POSITION.INSIDE_END
                plot.data_labels.font.color.rgb = _rgb(mix(t.card, "000000", 0.45))
        self.charts[self.n] = {"categories": cats, "series": series, "source": s.get("data_source") or ""}
        if not wide:
            x = MX + cw + 0.45
            w = CW - cw - 0.45
            y = BODY_Y + 0.2
            if takeaway and not side:
                # The one line the chart is there to prove, large, beside it.
                self._text(slide, "takeaway", [takeaway], x, BODY_Y + 0.3, w, 3.95, big=30, small=15, font=t.head, colour=t.accent, anchor="middle")
            elif takeaway:
                size = self._text(slide, "takeaway", [takeaway], x, y, w, 1.95, big=24, small=14, font=t.head, colour=t.accent)
                y += measure([takeaway], t.head, size, w, bold=t.head_bold) + 0.3
            if side:
                self._text(slide, "chart points", side, x, y, w, BODY_Y + 4.4 - y, big=18, small=12, bullets=True, gap=0.4, colour=t.muted)
        self._chrome(slide)
        return slide

    def _draw_picture(self, s: dict[str, Any]) -> Any:
        import io

        from PIL import Image

        t = self.theme
        image = s.get("image")
        if not image:
            raise ValueError("no picture to place")
        raw = image if isinstance(image, bytes) else Path(str(image)).read_bytes()
        with Image.open(io.BytesIO(raw)) as im:
            ratio = im.width / max(1, im.height)
        slide = self._slide()
        words = s.get("caption") or s.get("point") or ""
        if s.get("whole") or self.google or not 0.6 <= ratio <= 2.4:
            # A chart or a diagram out of their own file, or a very long shape: shown whole.
            return self._framed(slide, s, raw, ratio, words)
        x = 5.35
        self._photo(slide, raw, x, 0, W - x, H, s.get("image_url") or "")
        self._shade_over(slide, x, H - 0.8, W - x, 0.8, start=0.0, end=0.7, angle=90)
        self._title(slide, s.get("title") or "", y=0.95, w=x - MX - 0.55, h=2.55, big=38, small=22, anchor="bottom")
        self._text(slide, "caption", [words], MX, 3.8, x - MX - 0.55, 2.7, big=21, small=13, colour=t.muted)
        self._credit(slide, s, x + 0.4, H - 0.34, W - x - 0.7)
        self._text(slide, "slide number", [str(self.n)], MX, FOOT_Y, 1.0, 0.28, big=10, small=8, colour=t.muted)
        return slide

    def _framed(self, slide: Any, s: dict[str, Any], raw: bytes, ratio: float, words: str) -> Any:
        import io

        from pptx.util import Inches

        t = self.theme
        self._title(slide, s.get("title") or "")
        box_w, box_h = 7.4, 4.35
        w, h = (box_w, box_w / ratio) if box_w / ratio <= box_h else (box_h * ratio, box_h)
        self._card(slide, MX, BODY_Y + 0.1, box_w, box_h, t.surface)
        pic = slide.shapes.add_picture(io.BytesIO(raw), Inches(MX + (box_w - w) / 2), Inches(BODY_Y + 0.1 + (box_h - h) / 2), Inches(w), Inches(h))
        if s.get("image_url"):  # where a found photo is on the web: Google places it from there
            pic._element.nvPicPr.cNvPr.set("descr", str(s["image_url"]))
        self._credit(slide, s, MX, BODY_Y + 0.1 + box_h + 0.08, box_w, colour=t.muted, align="left")
        self._text(slide, "caption", [words], MX + box_w + 0.45, BODY_Y + 0.4, CW - box_w - 0.45, 3.8, big=22, small=13)
        self._chrome(slide)
        return slide

    def _draw_closing(self, s: dict[str, Any]) -> Any:
        t = self.theme
        slide = self._slide(t.deep)
        cover = getattr(self, "cover", None) or {}
        wide = CW
        if cover.get("image") and not self.google:  # the photo it opened with, to close the circle
            x = W - 4.3
            self._photo(slide, cover["image"], x, 0, 4.3, H, cover.get("image_url") or "")
            self._shade_over(slide, x, 0, 4.3, H, start=0.75, end=0.05)
            self._credit(slide, cover, x + 0.2, H - 0.34, 3.9)
            wide = x - MX - 0.5
        else:
            self._wash(slide)
            self._emblem(slide, t.icon, W - 1.5, 1.7, 3.0, t.glow, alpha=0.4)
            wide = CW - 2.4
        points = [p for p in map(as_point, s.get("takeaways") or s.get("bullets") or []) if p.whole][:4]
        if not points and not s.get("next"):  # one line to end on: in the middle, and large
            self._title(slide, s.get("title") or "Thank you", y=1.9, w=min(wide, 8.6), h=3.4, big=60, small=34, colour="FFFFFF", anchor="middle")
            return slide
        self._title(slide, s.get("title") or "Thank you", y=0.7, w=wide, h=1.35, big=44, small=26, colour="FFFFFF", anchor="bottom")
        points = [Point("", p.whole, p.icon or "check") for p in points]
        if points:
            self._rows(slide, points, MX, 2.45, wide, min(3.4, 1.15 * len(points)), on_dark=True)
        if s.get("next"):
            tall = 0.78 if measure([_clean(s["next"])], t.body, 16, wide - 0.9) < 0.4 else 1.0  # two lines need the room
            self._box(slide, MX, 6.05, wide, tall, t.accent, shape="round", radius=0.5)
            self._text(slide, "closing line", [s["next"]], MX + 0.45, 6.05, wide - 0.9, tall, big=20, small=13, colour=t.on_accent, anchor="middle")
        return slide

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(str(path))
        return path


_ONE_FIGURE = re.compile(r"(?<![\w.,])((?:[A-Z]{2,3})?[$\u20ac\u00a3]?\s?\d[\d,]*(?:\.\d+)?(?:\s?%|[kKmM]\b|\s?bn\b)?)(?![\w%]|[.,]\d)")
_LINK_WORDS = re.compile(r"(?i)\s*\b(?:was|is|were|are|of|at|came to|reached|stood at|now)\b\s*$|\s*[:=\u2013-]\s*$")


def _figure_of(items: list[str]) -> tuple[str, list[str]] | None:
    """The one figure a side is about, and what is said with it: "Revenue was 10800" is 10,800
    and "Revenue". None when its first point has no figure, or several, or there is more to say."""
    if items and ", " in items[0]:  # "$18,200 in sales, up about 14.5%": the figure, then more on it
        items = [*items[0].split(", ", 1), *items[1:]]
        items[1] = items[1][:1].upper() + items[1][1:]
    if not 1 <= len(items) <= 2:
        return None
    found = _ONE_FIGURE.findall(items[0])
    if len(found) != 1 or len(items[0]) > 48:
        return None
    before, _, after = items[0].partition(found[0])
    if re.search(r"(?i)\b(?:in|on|since|by|from|until|step|week|day|version|q)\s*$", before) or re.fullmatch(r"(?:19|20)\d\d", found[0].strip()):
        return None  # a date
    figure = re.sub(r"\d{5,}", lambda m: f"{int(m[0]):,}", found[0].strip())
    if per := re.match(r"/\w+", after):  # $99/month stays one figure
        figure, after = figure + per[0], after[per.end() :]
    words = " ".join(p for p in (_LINK_WORDS.sub("", before).strip(), after.strip(" .,;:")) if p)
    return figure, [w for w in (words[:1].upper() + words[1:], *items[1:]) if w]


def _shade(theme: Theme, i: int) -> str:
    """Colours for the slices of a pie: the theme's, then lighter and darker turns of them."""
    base = [theme.accent, theme.accent2, theme.muted]
    hex6 = base[i % len(base)]
    turn = i // len(base)
    if not turn:
        return hex6
    r, g, b = (int(hex6[k : k + 2], 16) for k in (0, 2, 4))
    f = 0.55 if turn % 2 else -0.3
    mix = [(c + (255 - c) * f) if f > 0 else c * (1 + f) for c in (r, g, b)]
    return "".join(f"{int(max(0, min(255, c))):02X}" for c in mix)


# ---------------------------------------------------------------------------- the last check
@dataclass
class Audit:
    problems: list[str] = field(default_factory=list)
    slides: int = 0
    texts: int = 0
    charts: int = 0


def audit(path: Path, theme: Theme, placed: list[Placed], charts: dict[int, dict[str, Any]]) -> Audit:
    """The saved file, opened again and gone over: every text fits its box, no placeholder is
    empty, nothing sits off the slide, only the theme's fonts and colours are used, every slide
    has notes, and every chart holds the figures it was given."""
    from pptx import Presentation
    from pptx.util import Inches

    out = Audit()
    prs = Presentation(str(path))
    out.slides = len(prs.slides)
    wide, tall = prs.slide_width, prs.slide_height
    by_slide: dict[int, list[Placed]] = {}
    for p in placed:
        by_slide.setdefault(p.slide, []).append(p)
    for n, slide in enumerate(prs.slides, 1):
        title = slide.shapes.title
        if title is None or not title.text_frame.text.strip():
            out.problems.append(f"Slide {n} has no title.")
        for shape in slide.shapes:
            if shape.left < -Inches(1.5) or shape.top < -Inches(1.5) or shape.left + shape.width > wide + Inches(1.5) or shape.top + shape.height > tall + Inches(1.5):
                out.problems.append(f"Slide {n}: something sits off the slide.")
            if shape.is_placeholder and shape.has_text_frame and not shape.text_frame.text.strip():
                out.problems.append(f"Slide {n} has an empty placeholder.")
            if shape.has_text_frame and shape.text_frame.text.strip():
                if shape.left < 0 or shape.top < 0 or shape.left + shape.width > wide or shape.top + shape.height > tall:
                    out.problems.append(f"Slide {n}: text runs off the slide.")
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        if run.font.name and run.font.name not in theme.fonts:
                            out.problems.append(f"Slide {n}: a font that is not the theme's ({run.font.name}).")
                        try:
                            colour = str(run.font.color.rgb) if run.font.color and run.font.color.type is not None else ""
                        except AttributeError:
                            colour = ""
                        if colour and colour.upper() not in theme.colours:
                            out.problems.append(f"Slide {n}: a colour that is not the theme's (#{colour}).")
            if getattr(shape, "has_chart", False) and shape.has_chart:
                out.charts += 1
                want = charts.get(n)
                plot = shape.chart.plots[0]
                got_cats = [str(c) for c in plot.categories]
                got = [(s.name, [float(v) for v in s.values]) for s in plot.series]
                if want is None:
                    out.problems.append(f"Slide {n}: a chart nobody asked for.")
                elif got_cats != want["categories"] or len(got) != len(want["series"]) or any(
                    abs(a - b) > 1e-9 * max(1.0, abs(b)) for (_, gv), (_, wv) in zip(got, want["series"], strict=False) for a, b in zip(gv, wv, strict=False)
                ):
                    out.problems.append(f"Slide {n}: the chart's figures are not the ones from the source.")
        try:
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
        except Exception:
            notes = ""
        if not notes:
            out.problems.append(f"Slide {n} has no speaker notes.")
        for p in by_slide.get(n, []):
            out.texts += 1
            if measure(p.paras, p.font, p.size, p.width, bold=p.bold, gap=p.gap) > p.height + 0.02 or widest_word(p.paras, p.font, p.size, p.bold) > p.width + 0.02:
                out.problems.append(f"Slide {n}: the {p.what} does not fit its box.")
    for n in charts:
        if n > out.slides:
            out.problems.append(f"Slide {n}: its chart is missing.")
    out.problems = list(dict.fromkeys(out.problems))
    return out
