// Where a card or the drawing board sits, the parts that are plain arithmetic: never on the
// thing it explains, always whole on the screen, and large enough to read.
// (Nothing is imported here: the tests load it without the app around it.)

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface View {
  w: number;
  h: number;
}

const hits = (a: Box, b: Box, pad = 0) => a.x < b.x + b.w + pad && b.x < a.x + a.w + pad && a.y < b.y + b.h + pad && b.y < a.y + a.h + pad;
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(v, Math.max(lo, hi)));

/**
 * The card's spot, moved the least it takes to be clear of everything it marks. The brain picks
 * the spot from its own estimate of the card's size; the card as really drawn can be a little
 * taller or wider, and live a card has sat on the very row its first point framed. Each mark
 * is cleared in turn (left, right, above or below it, whichever is nearest and still on screen).
 * When no clear spot exists the card stays where it was put: the brain's choice hides the least.
 */
export function keepClear(card: Box, marks: Box[], view: View, gap = 14, edge = 12, top = edge): { x: number; y: number } {
  const at = { x: clamp(card.x, edge, view.w - card.w - edge), y: clamp(card.y, top, view.h - card.h - edge) };
  const blocked = (x: number, y: number) => marks.some((m) => hits({ x, y, w: card.w, h: card.h }, m, gap));
  if (!blocked(at.x, at.y)) return at;
  let best: { x: number; y: number } | null = null;
  let bestMove = Infinity;
  for (const m of marks) {
    const spots = [
      { x: m.x - gap - card.w, y: at.y },
      { x: m.x + m.w + gap, y: at.y },
      { x: at.x, y: m.y - gap - card.h },
      { x: at.x, y: m.y + m.h + gap },
    ];
    for (const s of spots) {
      if (s.x < edge || s.y < top || s.x + card.w > view.w - edge || s.y + card.h > view.h - edge) continue;
      if (blocked(s.x, s.y)) continue;
      const move = Math.abs(s.x - at.x) + Math.abs(s.y - at.y);
      if (move < bestMove) [best, bestMove] = [s, move];
    }
  }
  return best ?? at;
}

/** The top of a screen is the app's own: its title bar, tabs, toolbar and, on a web page, the
 * site's header with its search box and basket. Live, an answer card covered a shop's basket and
 * the task card covered the browser's tabs. A card keeps below this line whenever it can. */
export const TOP_STRIP = 150;

/** The top edge a card of this height keeps to: under the app's own strip when it fits there,
 * else as high as it must go to be whole on the screen. */
export function topEdge(cardH: number, view: View, edge = 12): number {
  return cardH <= view.h - TOP_STRIP - edge ? TOP_STRIP : edge;
}

/**
 * The column the marked things are in. A point marks a few words (a place's name in a list of
 * results); the row those words belong to, and its neighbours, run wider than the words. Live, a
 * card about a list of restaurants was put beside the first name it marked, which is on the
 * list: it covered the very rows it was talking about. So the marks' column is taken at least
 * COLUMN_MIN wide, starting a little left of the words.
 */
const COLUMN_MIN = 420;
const COLUMN_PAD = 44;
export function columnOf(marks: Box[]): { x0: number; x1: number } | null {
  if (!marks.length) return null;
  const x0 = Math.min(...marks.map((m) => m.x)) - COLUMN_PAD;
  const x1 = Math.max(...marks.map((m) => m.x + m.w)) + COLUMN_PAD;
  return { x0, x1: Math.max(x1, x0 + COLUMN_MIN) };
}

/**
 * Beside what it is about, never on it. A card that shares a column with its marks is moved
 * sideways out of that column: to the nearer side that has room for it; when neither side has
 * room, to whichever edge of the screen leaves the least of it on the column (the far side of
 * the screen rather than the list). A card already clear of the column is left where it is.
 */
export function besideColumn(card: Box, marks: Box[], view: View, edge = 12): number {
  const col = columnOf(marks);
  const x = clamp(card.x, edge, view.w - card.w - edge);
  if (!col) return x;
  const on = (at: number) => Math.max(0, Math.min(at + card.w, col.x1) - Math.max(at, col.x0));
  if (!on(x)) return x;
  const left = col.x0 - card.w;
  const right = col.x1;
  const fits = [left, right].filter((at) => at >= edge && at + card.w <= view.w - edge);
  if (fits.length) return fits.sort((a, b) => Math.abs(a - x) - Math.abs(b - x))[0];
  const ends = [x, edge, view.w - card.w - edge];
  return ends.sort((a, b) => on(a) - on(b))[0];
}

/** A card's final spot: out of its marks' column, under the app's own top strip, whole on the
 * screen, and clear of every mark. */
export function settleCard(card: Box, marks: Box[], view: View): { x: number; y: number } {
  const x = besideColumn(card, marks, view);
  return keepClear({ ...card, x }, marks, view, 14, 12, topEdge(card.h, view));
}

/** The cards that are tied to nothing on screen stand side by side at the right, never on each
 * other: the places card, then the products, then dinner, then the answer card, then the result sheet, then an offer. */
export const SIDE_WIDTHS = { places: (view: View) => Math.min(view.w >= 1500 ? 560 : 500, view.w - 32), products: (view: View) => Math.min(392, view.w - 48), dining: (view: View) => Math.min(392, view.w - 48), booking: (view: View) => Math.min(400, view.w - 48), answer: (view: View) => Math.min(400, view.w - 48), worked: (view: View) => Math.min(460, view.w - 48), offer: (view: View) => Math.min(420, view.w - 48) };
export type SideCard = keyof typeof SIDE_WIDTHS;
const SIDE_ORDER: SideCard[] = ["places", "products", "dining", "booking", "answer", "worked", "offer"];

/** The left edge of `card` when the cards in `up` are on screen: the first stands 24 px from the
 * right edge, each next one to its left with a gap; one that would leave the screen stays on it.
 * `stage` is where a 3D model or scene is playing: a card steps to the left of it when there is
 * room there. Live, a teammate's result came up on the model it was running beside, and neither
 * could be made out. */
export function sideSpot(card: SideCard, up: SideCard[], view: View, stage: { x: number; w: number } | null = null, gap = 18): number {
  let right = view.w - 24;
  for (const c of SIDE_ORDER) {
    if (!up.includes(c) && c !== card) continue;
    const w = SIDE_WIDTHS[c](view);
    const on = stage && right - w < stage.x + stage.w + gap && right > stage.x - gap;
    if (on && stage.x - gap - w >= 12) right = stage.x - gap;
    if (c === card) return Math.max(12, right - w);
    right -= w + gap;
  }
  return 12;
}

export const BOARD_MIN_W = 480; // below this the drawing and its labels stop being readable
export const BOARD_MAX_W = 760; // the widest spot the brain ever offers
const BOARD_EDGE = 10; // the board never comes closer than this to a screen edge

/** The width the board would like on this screen: wide enough to read from a chair (560 on a
 * small laptop, about 690 on a 1080p screen, never more than 720 unasked). */
export function boardWish(view: View): number {
  return Math.round(clamp(view.w * 0.36, 560, 720));
}

export interface BoardAsk {
  view: View;
  /** The spot the brain chose (this screen's px), or null: the top right. */
  place: Box | null;
  /** The drawing's height on a frame 100 wide. */
  gridH: number;
  /** The title and narration around the drawing, px. */
  chrome: number;
  /** What the board is about, if it is tied to something on screen. */
  anchor: Box | null;
}

/**
 * The board's size and spot. It is as wide as it wishes (boardWish) or as the brain's spot
 * allows, whichever is more, as long as all of it fits on the screen; centred on the brain's
 * spot; and moved off the thing it explains if growing put it there. If it cannot be both
 * large and clear of that thing, it goes back to the size the brain's spot gives it.
 */
export function boardBox(ask: BoardAsk): { left: number; top: number; width: number; height: number } {
  const { view, place, gridH, chrome, anchor } = ask;
  const maxW = view.w - 2 * BOARD_EDGE;
  const room = { w: Math.min(place ? place.w : 560, maxW), h: Math.min(place ? place.h : view.h * 0.7, view.h - 2 * BOARD_EDGE) };
  const fits = Math.round(Math.min(room.w, ((room.h - chrome) * 100) / gridH)); // what the spot allows
  const tallest = Math.floor(((view.h - 2 * BOARD_EDGE - chrome) * 100) / gridH); // what the screen allows
  const small = Math.min(maxW, Math.max(BOARD_MIN_W, fits));
  const large = Math.min(maxW, BOARD_MAX_W, Math.max(small, Math.min(Math.max(boardWish(view), fits), Math.max(tallest, BOARD_MIN_W))));
  const put = (width: number) => {
    const height = Math.round((gridH * width) / 100);
    const total = height + chrome;
    const left = Math.round(clamp(place ? place.x + (place.w - width) / 2 : view.w - width - 40, BOARD_EDGE, view.w - width - BOARD_EDGE));
    const top = Math.round(clamp(place ? place.y + Math.max(0, (place.h - total) / 2) : 90, BOARD_EDGE, view.h - total - BOARD_EDGE));
    return { left, top, width, height, total };
  };
  const first = put(large);
  if (!anchor || large === small) return strip(first);
  const pad = 16;
  const mark = { x: anchor.x - pad, y: anchor.y - pad, w: anchor.w + 2 * pad, h: anchor.h + 2 * pad };
  const moved = keepClear({ x: first.left, y: first.top, w: first.width, h: first.total }, [mark], view, 0, BOARD_EDGE);
  if (!hits({ x: moved.x, y: moved.y, w: first.width, h: first.total }, mark)) return strip({ ...first, left: Math.round(moved.x), top: Math.round(moved.y) });
  return strip(put(small));
}

function strip(b: { left: number; top: number; width: number; height: number }): { left: number; top: number; width: number; height: number } {
  return { left: b.left, top: b.top, width: b.width, height: b.height };
}
