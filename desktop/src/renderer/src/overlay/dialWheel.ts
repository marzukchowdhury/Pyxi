// The dial of the opened panel, as plain arithmetic so it can be tested without a screen: which
// way the wheel turns, where each word sits on the arc, what a key does, and how the arc is
// sized for the screen.
// (Nothing is imported here: the tests load it without the app around it.)

/** How many words show on each side of the lit one. */
export const SHOWN = 2;

export const wrap = (i: number, n: number): number => ((i % n) + n) % n;

/** How far word `i` is from the lit one, the short way round: negative is to its left. */
export function offsetOf(i: number, cur: number, n: number): number {
  const half = Math.floor(n / 2);
  return wrap(i - cur + half, n) - half;
}

/** How many words the wheel turns to bring `to` under the light, the short way round. */
export function turnBy(cur: number, to: number, n: number): number {
  return offsetOf(wrap(to, n), cur, n);
}

/** Clicks on a word in view needed to get from one area to another. */
export function clicksBetween(from: number, to: number, n: number, shown = SHOWN): number {
  return Math.ceil(Math.abs(turnBy(from, to, n)) / shown);
}

export interface WheelRoom {
  /** The width the words may use, in px. */
  band: number;
  /** Kept clear at each end of the band. */
  pad: number;
  /** The space between two words, and the least it may shrink to on a narrow band. */
  gap: number;
  minGap: number;
  /** How much larger the lit word is drawn. */
  lit: number;
}

// (A word's width includes its own padding, 7 px a side, so even a gap of 0 leaves air between
// two words: the gap only ever shrinks for the longest neighbours, "Integrations" and "Settings".)
export const ROOM: WheelRoom = { band: 476, pad: 10, gap: 14, minGap: 0, lit: 1.26 };

export interface WordSpot {
  /** The word's middle, in px from the middle of the band. */
  x: number;
  /** 0 is the lit word, 1 and 2 its neighbours, 3 anything out of view. */
  far: number;
  shown: boolean;
  /** Signed place on the wheel, relative to the lit word. */
  offset: number;
}

/**
 * Where every word sits for a given position. Words are packed by their real widths, not at
 * even angles: a long word ("Integrations") next to short ones still shows whole, and nothing
 * in view ever crosses the edge of the band. Words out of view wait just past the edge on their
 * own side, so they sweep in from where the wheel says they are.
 */
export function layoutWheel(widths: number[], cur: number, room: WheelRoom = ROOM): WordSpot[] {
  const n = widths.length;
  const offs = widths.map((_, i) => offsetOf(i, cur, n));
  const shown = Math.min(SHOWN, Math.floor((n - 1) / 2));
  const at = (d: number) => offs.indexOf(d);
  const width = (d: number) => widths[at(d)] * (d === 0 ? room.lit : 1);
  const limit = room.band / 2 - room.pad;

  // The reach of one side at a given gap: the far edge of its outermost word.
  const reach = (sign: number, gap: number) => {
    let edge = width(0) / 2;
    for (let k = 1; k <= shown; k++) edge += gap + width(sign * k);
    return edge;
  };
  const widest = (gap: number) => Math.max(reach(-1, gap), reach(1, gap));
  let gap = room.gap;
  if (widest(gap) > limit && shown > 0) {
    const words = Math.max(reach(-1, 0), reach(1, 0));
    gap = Math.max(room.minGap, (limit - words) / shown);
  }
  // Still too wide (a very narrow band): draw the row smaller rather than cut a word.
  const squeeze = Math.min(1, limit / widest(gap));

  const xs = new Map<number, number>([[0, 0]]);
  for (const sign of [-1, 1]) {
    let edge = width(0) / 2;
    for (let k = 1; k <= shown; k++) {
      const w = width(sign * k);
      xs.set(sign * k, sign * (edge + gap + w / 2) * squeeze);
      edge += gap + w;
    }
  }
  return offs.map((d, i) => {
    const far = Math.min(shown + 1, Math.abs(d));
    if (far <= shown) return { x: xs.get(d)!, far, shown: true, offset: d };
    // Out of view: parked past the edge, further out the further round it is.
    const parked = room.band / 2 + widths[i] / 2 + 30 + (Math.abs(d) - shown - 1) * 60;
    return { x: Math.sign(d) * parked, far, shown: false, offset: d };
  });
}

/** How far a word at `x` is turned so it rides the arc (degrees), for a wheel of `radius` px. */
export function wordAngle(x: number, radius: number): number {
  const s = Math.max(-1, Math.min(1, x / radius));
  return (Math.asin(s) * 180) / Math.PI;
}

/** A word's width before the page has measured it: good enough to lay the first frame out. */
export function guessWidth(label: string, px = 15): number {
  return Math.round(label.length * px * 0.56 + 16);
}

export interface KeyFacts {
  key: string;
  /** The lit word's index, and how many there are. */
  cur: number;
  n: number;
  /** Ctrl, Alt or the Windows key is down: the key belongs to something else. */
  held?: boolean;
  /** The key was pressed in a text box, a select or anything else that takes typing. */
  typing?: boolean;
  /** Focus is on the dial itself (its words). */
  onDial?: boolean;
}

/** What a key does to the dial: where it turns to, and whether focus follows the lit word.
 * Null: the key is not the dial's (Escape folds the panel elsewhere; Tab is left alone). */
export function dialKey(k: KeyFacts): { to: number; focus: boolean } | null {
  if (k.held || k.typing) return null;
  const focus = !!k.onDial;
  if (k.key === "ArrowLeft") return { to: wrap(k.cur - 1, k.n), focus };
  if (k.key === "ArrowRight") return { to: wrap(k.cur + 1, k.n), focus };
  if (k.key === "Home" && k.onDial) return { to: 0, focus: true };
  if (k.key === "End" && k.onDial) return { to: k.n - 1, focus: true };
  if (/^[1-9]$/.test(k.key) && Number(k.key) <= k.n) return { to: Number(k.key) - 1, focus };
  return null;
}

/** How long the wheel ignores the mouse wheel after a step, so one flick is one word. */
export const WHEEL_REST_MS = 200;
/** How far the pointer drags the wheel for one word. */
export const DRAG_STEP = 76;

/** Words passed by a drag of `dx` px: dragging left brings the next word in (positive). */
export function dragSteps(dx: number, step = DRAG_STEP): number {
  return Math.trunc(-dx / step) || 0; // (never -0)
}

export interface DialSize {
  /** A short screen: a flatter, shallower arc, so the page keeps its height. */
  compact: boolean;
  /** The whole panel. */
  width: number;
  height: number;
  /** The band the words ride in, and where on it the lit word and the page's top edge sit. */
  band: number;
  wordY: number;
  lipY: number;
  /** The wheel's radius at the words: larger is flatter. */
  radius: number;
  /** How far the page's top edge has fallen by the panel's sides. */
  sag: number;
  /** Height left for the page, measured at the middle. */
  page: number;
}

/** Below this the arc is drawn compact (a 1366 x 768 laptop is). */
export const SHORT_SCREEN = 840;
/** Kept free at the bottom of the screen: the taskbar, and a little air. */
const FOOT = 56;

/** The panel's measurements for a screen `viewH` px tall. */
export function dialSize(viewH: number, width = 480): DialSize {
  const compact = viewH < SHORT_SCREEN;
  const height = Math.round(Math.max(360, Math.min(748, viewH - FOOT)));
  const wordY = compact ? 45 : 50;
  const lipY = compact ? 68 : 78;
  const radius = compact ? 1300 : 1000;
  const lipR = radius - (lipY - wordY);
  const sag = lipR - Math.sqrt(lipR * lipR - (width / 2) * (width / 2));
  const band = Math.ceil(lipY + sag) + 4;
  return { compact, width, height, band, wordY, lipY, radius, sag, page: height - lipY };
}
