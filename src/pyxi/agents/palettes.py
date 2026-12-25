"""Colours that suit what a file is about: honey is amber, the sea is blue, a war is brick red.
Slides, documents, sheets and charts all take theirs from here, so what Pyxi makes about one
subject looks like one piece of work, and two subjects never look the same."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    key: str
    accent: str  # headings, the first series, the big shapes: reads on white
    accent2: str  # the second voice: never small text
    ink: str  # the darkest: heading rows, titles, a dark slide
    words: str  # stems of what it suits

    @property
    def soft(self) -> str:
        """The accent as a breath of colour: a band, a tile, a card."""
        return mix(self.accent, "FFFFFF", 0.92)

    @property
    def rule(self) -> str:
        return mix(self.accent, "FFFFFF", 0.8)

    @property
    def muted(self) -> str:
        return mix(self.ink, "FFFFFF", 0.32)

    @property
    def series(self) -> tuple[str, ...]:
        """Colours for a chart's lines, bars or slices, in order."""
        a, b, i = self.accent, self.accent2, self.ink
        return (a, b, mix(i, "FFFFFF", 0.3), mix(a, "FFFFFF", 0.42), mix(b, i, 0.35), mix(i, "FFFFFF", 0.58), mix(b, "FFFFFF", 0.45), mix(a, i, 0.45))


PALETTES = {
    p.key: p
    for p in (
        Palette("indigo", "2C62D6", "F0A202", "1F2A44", "study school class lesson exam project plan homework education maths math"),
        Palette("ocean", "1273B8", "14A89B", "0C2A43", "water ocean sea river rain cloud weather fish whale lake flood ice glacier swim marine boat"),
        Palette("honey", "9E5F00", "4F7A3A", "3A2506", "honey bee bread bak food cook recipe coffee chocolate autumn harvest cheese beer wheat dog"),
        Palette("leaf", "2A7A4B", "E0A021", "12301F", "plant grow garden tree forest nature leaf photosynth farm soil recycl environment climate sustainab ecosystem insect frog"),
        Palette("coral", "C23F48", "2B7C9E", "3A1419", "heart blood body health medic biolog disease nurs hospital cell virus immun diet fitness exercise anatom"),
        Palette("violet", "6A48CF", "E8668F", "231944", "art music creativ design sleep dream psycholog mind brain film theatre poet teen social magic mental"),
        Palette("space", "4353CF", "F2A33A", "0D1133", "space planet star solar moon mars galaxy universe rocket astronom nasa physics gravity"),
        Palette("brick", "A3432C", "2F6B70", "2C1B16", "history war roman greek ancient empire revolution medieval egypt king queen battle century politic law government treaty"),
        Palette("teal", "0F766E", "E09F3E", "0D2B2F", "money financ budget business sale revenue market econom invest account profit price cost bank tax invoice expens salar"),
        Palette("ember", "C4451C", "F2A33A", "2D130F", "volcan fire heat energy sun desert earthquake lava electric fuel chemi reaction temperature burn engine car spice"),
        Palette("slate", "3557D6", "12A594", "101C36", "computer software technolog ai robot code data internet cyber program app digital machine network phone startup product"),
        Palette("rose", "BE3A70", "E09A3D", "3A1026", "love wedding fashion beaut flower birthday party valentine makeup dance romance"),
        Palette("lagoon", "0B7A99", "EE8133", "0B2B38", "travel holiday trip city island beach tour flight hotel country geograph japan italy france canada spain sport football soccer basketball game"),
    )
}


def mix(a: str, b: str, share: float) -> str:
    """Colour ``a`` with ``share`` of ``b`` in it."""
    pairs = ((int(a[k : k + 2], 16), int(b[k : k + 2], 16)) for k in (0, 2, 4))
    return "".join(f"{round(x + (y - x) * share):02X}" for x, y in pairs)


def light(colour: str) -> float:
    def part(k: int) -> float:
        c = int(colour[k : k + 2], 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * part(0) + 0.7152 * part(2) + 0.0722 * part(4)


def contrast(a: str, b: str) -> float:
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def suits(*about: str, default: str = "indigo") -> Palette:
    """The palette for these words, the first ones (the title) counting most."""
    score = dict.fromkeys(PALETTES, 0.0)
    for n, text in enumerate(about):
        low = (text or "").casefold()[:4000]
        for key, p in PALETTES.items():
            for stem in p.words.split():
                # A short stem is a word of its own ("art", "sea", "car"), not the start of "search".
                end = r"(?:s|es|ing)?\b" if len(stem) <= 4 else ""
                hits = len(re.findall(rf"\b{stem}{end}", low))
                score[key] += min(hits, 4) / (1 + 3 * n)
    best = max(score, key=lambda k: score[k])
    return PALETTES[best if score[best] else default]
