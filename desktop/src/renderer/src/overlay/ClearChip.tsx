/**
 * Clear: a small, quiet control beside the notch that takes away everything Pyxi has drawn on
 * the screen. It is only there while something is drawn (a mark, a cue card, a drawing, an
 * answer), so it never catches the mouse otherwise. It does exactly what the "clear" hotkey
 * does (Ctrl + Alt + Backspace). The notch itself is not touched: this sits to its left.
 */
import { useEffect, useState } from "react";
import { stopChime } from "../shared/chime";
import { brain } from "../shared/socket";
import { trusted } from "../shared/trusted";
import { Interactive } from "./Interactive";
import { useNotchEdges } from "./notchEdges";
import { somethingDrawn } from "./resultText";
import { useOverlay } from "./store";

export function ClearChip() {
  const drawn = useOverlay((s) => somethingDrawn(s, performance.now()));
  const touring = useOverlay((s) => s.touring);
  const edges = useNotchEdges();
  // A mark runs out by the clock, not by an event: looked at again every second, so the
  // control goes when the last mark does.
  const [, setTick] = useState(0);
  useEffect(() => {
    const t = window.setInterval(() => setTick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, []);
  if (!drawn || touring) return null;
  const clear = () => {
    stopChime();
    useOverlay.getState().dismissAll();
    brain.send({ type: "clear" });
  };
  return (
    <Interactive className="pc-clear-wrap" style={{ right: Math.max(8, innerWidth - edges.left + 10) }}>
      <button className="pc-clear" onClick={trusted(clear)} title="Clear what Pyxi has drawn (Ctrl + Alt + Backspace)">
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>
        Clear
      </button>
    </Interactive>
  );
}
