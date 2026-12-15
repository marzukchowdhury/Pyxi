/**
 * The pairing code, on a small card of Pyxi's own under the notch's left side, while the
 * browser add-on is being added (pairCode.ts). The brain has already copied the code, so the
 * card mostly says so; Copy is there for when they have copied something else since. It goes
 * by itself when the browser connects or the code runs out, and Close takes it away sooner.
 */
import { useEffect, useState } from "react";
import { bridge } from "../shared/bridge";
import { trusted } from "../shared/trusted";
import { Interactive } from "./Interactive";
import { useNotchEdges } from "./notchEdges";
import { timeLeft } from "./pairCode";
import { useOverlay } from "./store";

export function PairCodeCard() {
  const pair = useOverlay((s) => s.pairCode);
  const touring = useOverlay((s) => s.touring);
  const edges = useNotchEdges();
  const [copied, setCopied] = useState(false);
  // The code runs out by the clock, not by an event.
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!pair) return;
    setCopied(false);
    const t = window.setInterval(() => setTick((n) => n + 1), 5000);
    return () => window.clearInterval(t);
  }, [pair?.code]);
  const now = performance.now();
  if (!pair || touring || now >= pair.until) return null;
  const copy = () => {
    bridge.runAction("copy", pair.code);
    setCopied(true);
    bridge.releaseFocus(); // the click took the keyboard: back to the browser they were in
  };
  const close = () => {
    useOverlay.setState({ pairCode: null });
    bridge.releaseFocus();
  };
  return (
    <Interactive className="pc-pair-wrap" style={{ right: Math.max(8, innerWidth - edges.left + 10) }}>
      <div className="pc-pair-code" role="status">
        <span className="pc-pair-what">Your code for the Pyxi box in your browser</span>
        <b>{pair.code}</b>
        <span className="pc-pair-note">{copied ? "Copied again." : "Already copied."} Paste it and press Connect. It works for {timeLeft(pair, now)}.</span>
        <span className="pc-pair-buttons">
          <button onClick={trusted(copy)}>Copy</button>
          <button className="quiet" onClick={trusted(close)}>Close</button>
        </span>
      </div>
    </Interactive>
  );
}
