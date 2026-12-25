/**
 * Hold-to-talk: hold Ctrl + (left) Alt to talk, release to send. Electron's globalShortcut
 * can't see modifier-only chords or key releases, so this uses a low-level keyboard hook.
 *
 * Rules that keep it from firing by accident:
 * - Only the LEFT Alt counts. AltGr (right Alt) sends Ctrl+Alt on many keyboards and would
 *   otherwise trigger while people type accented characters.
 * - The chord must be held ~200 ms before listening starts, so quick shortcuts don't trigger.
 * - Pressing any other key while holding cancels (Ctrl+Alt+Del, Ctrl+Alt+T, etc.).
 *
 * Double-tapping Ctrl (two quick taps, nothing else pressed) opens the notch's text box.
 *
 * Holding Ctrl + (left) Windows the same way dictates: the words are typed where the cursor is.
 * Settings can change the keys (Alt + Windows, Shift + Windows), turn dictation off, or make it
 * "press once to start, press again to stop". In that mode the first press must still be held
 * ~200 ms, any press of the keys stops it, and Esc cancels it. Esc also cancels a dictation
 * that is being written down (the overlay says when one is, see dictationState).
 */
import { UiohookKey, uIOhook } from "uiohook-napi";
import { DEFAULT_DICTATION, type DictationPrefs } from "./dictationPrefs";

export interface HoldToTalkEvents {
  down(): void;
  up(): void;
  cancel(): void;
  doubleTap(): void;
  /** The dictation keys: start, stop (type what was said), cancel (type nothing). */
  dictateDown?(): void;
  dictateUp?(): void;
  dictateCancel?(): void;
  /** Left clicks, physical screen px. Only forwarded while a guide is waiting for one. */
  click?(x: number, y: number): void;
  /** The mouse moved (or dragged). Called very often while it moves: keep it cheap. */
  move?(): void;
}

/** libuiohook's mouse moved and mouse dragged events (uiohook-napi names only the first). */
const MOUSE_MOVES = new Set<number>([9, 10]);

const CTRL = new Set<number>([UiohookKey.Ctrl, UiohookKey.CtrlRight]);
const LEFT_ALT = UiohookKey.Alt;
const LEFT_WIN = UiohookKey.Meta;
const LEFT_SHIFT = UiohookKey.Shift;
const ESCAPE = UiohookKey.Escape;
// Tapped once when dictation starts: Windows opens Start when the Windows key goes up with
// nothing pressed in between, and F24 is a key no app uses. The hook ignores it.
const QUIET_KEY = UiohookKey.F24;
const HOLD_MS = 200;
const TAP_MS = 220; // a tap is a press shorter than this
const TAP_GAP_MS = 360; // ...and the second tap must start within this of the first

type Chord = "talk" | "dictate";

// A dictation started by a press ("toggle") is running, or one is being written down: what the
// overlay last reported, and what Esc acts on.
let toggled = false;
let working = false;

/** The overlay says where a dictation is: recording, being written down, or over. Recording
 * that ended by itself (five minutes, no microphone, a password box) ends the press-to-start
 * state too, so the next press starts a new one. */
export function dictationState(state: "idle" | "recording" | "working"): void {
  if (state !== "recording") toggled = false;
  working = state === "working";
}

export function startHoldToTalk(events: HoldToTalkEvents, dictation: () => DictationPrefs = () => DEFAULT_DICTATION): boolean {
  let ctrl = false;
  let alt = false;
  let win = false;
  let shift = false;
  let tainted = false; // another key was pressed during this chord
  let holding: Chord | null = null;
  let timer: NodeJS.Timeout | null = null;
  let ctrlDownAt = 0;
  let ctrlClean = false; // nothing else was pressed while Ctrl was down
  let lastTapAt = 0;
  toggled = false;
  working = false;

  const clearTimer = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };
  // Shift is one of the keys only when Settings made it so; otherwise it is "another key".
  const shiftCounts = () => dictation().keys === "shift+win";
  const chord = (): Chord | null => {
    if (ctrl && alt && !win && !shift) return "talk";
    const d = dictation();
    if (!d.enabled || !events.dictateDown) return null;
    const pressed =
      d.keys === "ctrl+win" ? ctrl && win && !alt && !shift
      : d.keys === "alt+win" ? alt && win && !ctrl && !shift
      : shift && win && !ctrl && !alt;
    return pressed ? "dictate" : null;
  };
  const fire = (fn: (() => void) | undefined, what: string) => {
    try {
      fn?.();
    } catch (err) {
      console.warn(`[pyxi] ${what} failed:`, err);
    }
  };
  const quietTap = () => {
    try {
      uIOhook.keyTap(QUIET_KEY);
    } catch {
      /* Start may open on release; dictation still works */
    }
  };
  const release = (how: "up" | "cancel") => {
    const was = holding;
    holding = null;
    if (was === "talk") fire(how === "up" ? events.up : events.cancel, "push-to-talk");
    else if (was === "dictate") fire(how === "up" ? events.dictateUp : events.dictateCancel, "dictation");
  };

  // An exception thrown inside a hook callback aborts the whole app (napi fatal error), so
  // every handler is guarded.
  const safe = <T,>(fn: (e: T) => void) => (e: T) => {
    try {
      fn(e);
    } catch (err) {
      console.warn("[pyxi] keyboard hook handler failed:", err);
    }
  };

  uIOhook.on("keydown", safe((e) => {
    if (e.keycode === QUIET_KEY) return; // our own, see above
    // Esc, alone: a dictation started by a press, or one being written down, is dropped.
    if (e.keycode === ESCAPE && (toggled || working) && !ctrl && !alt && !win) {
      toggled = false;
      working = false;
      fire(events.dictateCancel, "dictation cancel");
      return;
    }
    const isShift = e.keycode === LEFT_SHIFT && shiftCounts();
    const modifier = CTRL.has(e.keycode) || e.keycode === LEFT_ALT || e.keycode === LEFT_WIN || isShift;
    if (CTRL.has(e.keycode)) {
      if (!ctrl) {
        ctrlDownAt = Date.now();
        ctrlClean = !alt && !win;
      }
      ctrl = true;
    } else {
      if (e.keycode === LEFT_ALT) alt = true;
      if (e.keycode === LEFT_WIN) win = true;
      if (isShift) shift = true;
      ctrlClean = false;
      lastTapAt = 0;
    }
    if (!modifier && (ctrl || alt || win || shift)) {
      tainted = true;
      clearTimer();
      if (holding) release("cancel");
      return;
    }
    if (holding && holding !== chord()) {
      tainted = true; // Ctrl+Alt+Win, or the chord changed mid-way: neither
      release("cancel");
      return;
    }
    // Started by a press: the next press of the keys stops it at once and types the words.
    if (toggled && chord() === "dictate" && !tainted && !holding) {
      toggled = false;
      tainted = true; // still held: this press must not start another
      clearTimer();
      quietTap();
      fire(events.dictateUp, "dictation stop");
      return;
    }
    if (chord() && !tainted && !holding && !timer) {
      const wanted = chord();
      timer = setTimeout(() => {
        timer = null;
        if (chord() === wanted && !tainted) {
          if (wanted === "dictate") {
            quietTap();
            if (dictation().mode === "toggle") {
              toggled = true;
              tainted = true; // letting go is not the end of it; the next press is
            } else holding = wanted;
            fire(events.dictateDown, "dictation start");
          } else {
            holding = wanted;
            fire(events.down, "push-to-talk start");
          }
        }
      }, HOLD_MS);
    }
  }));

  uIOhook.on("keyup", safe((e) => {
    if (e.keycode === QUIET_KEY) return;
    if (CTRL.has(e.keycode)) {
      ctrl = false;
      const now = Date.now();
      if (ctrlClean && !alt && !win && now - ctrlDownAt < TAP_MS) {
        if (lastTapAt && ctrlDownAt - lastTapAt < TAP_GAP_MS) {
          lastTapAt = 0;
          events.doubleTap();
        } else lastTapAt = now;
      } else lastTapAt = 0;
    } else if (e.keycode === LEFT_ALT) alt = false;
    else if (e.keycode === LEFT_WIN) win = false;
    else if (e.keycode === LEFT_SHIFT && shift) shift = false;
    else return;
    clearTimer();
    if (holding) release("up");
    if (!ctrl && !alt && !win && !shift) tainted = false;
  }));

  uIOhook.on("mousedown", safe((e) => {
    if (e.button === 1) events.click?.(e.x, e.y);
  }));

  if (events.move) {
    const move = events.move;
    uIOhook.on("input", safe((e: { type: number }) => {
      if (MOUSE_MOVES.has(e.type)) move();
    }));
  }

  try {
    uIOhook.start();
    return true;
  } catch (err) {
    console.warn("[pyxi] keyboard hook unavailable, hold-to-talk disabled:", err);
    return false;
  }
}

/** Give a window of Pyxi's the keyboard. Windows leaves it with the app they were in when the last
 * key wasn't Pyxi's own, and the text box then opens with their typing going into that app. A press
 * of a key no app uses, sent by Pyxi, makes it Pyxi's turn. */
export function takeKeyboard(win: { focus(): void; isFocused(): boolean; isDestroyed(): boolean }, again = 3): void {
  win.focus();
  if (again <= 0 || process.platform !== "win32") return;
  setTimeout(() => {
    if (win.isDestroyed() || win.isFocused()) return;
    try {
      uIOhook.keyTap(QUIET_KEY);
    } catch {
      /* no key hook on this PC: a click in the box still works */
    }
    takeKeyboard(win, again - 1);
  }, 40);
}

/** Press Ctrl+V in whatever window has focus (used to drop a drafted message in). */
export function pasteText(): void {
  try {
    uIOhook.keyTap(UiohookKey.V, [UiohookKey.Ctrl]);
  } catch (err) {
    console.warn("[pyxi] couldn't paste:", err);
  }
}

export function stopHoldToTalk(): void {
  try {
    uIOhook.stop();
  } catch {
    /* not running */
  }
}
