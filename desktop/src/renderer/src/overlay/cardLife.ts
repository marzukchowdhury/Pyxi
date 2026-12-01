/**
 * A card's life on screen, shared by the cards that are not tied to a window (the places card,
 * the result sheet): whether Pyxi is talking it through, whether she has finished, and when it
 * leaves. It stays while Pyxi is busy or the pointer rests on it; once both are over it lingers
 * `lingerMs`, fades for a moment, and closes itself.
 */
import { useEffect, useRef, useState } from "react";
import { useOverlay, voice } from "./store";

const SETTLE_MS = 1200; // quiet this long, and Pyxi has finished talking

export function useCardLife(id: string | undefined, lingerMs: number, close: () => void) {
  const [reading, setReading] = useState(false); // the pointer is on the card
  const [leaving, setLeaving] = useState(false);
  const [talking, setTalking] = useState(false);
  const [settled, setSettled] = useState(false);
  const idleSince = useRef(0);
  const shownAt = useRef(0);
  const readingRef = useRef(false);
  readingRef.current = reading;
  const closeRef = useRef(close);
  closeRef.current = close;

  useEffect(() => {
    if (!id) return;
    setLeaving(false);
    setSettled(false);
    setTalking(false);
    idleSince.current = 0;
    shownAt.current = performance.now();
    const tick = () => {
      const s = useOverlay.getState();
      const now = s.state === "speaking" || voice.busy;
      setTalking(now);
      if (now || s.state !== "idle") {
        idleSince.current = 0;
        setSettled(false);
        setLeaving(false);
        return;
      }
      if (!idleSince.current) idleSince.current = performance.now();
      const idle = performance.now() - idleSince.current;
      // (A card that has only just arrived is not "finished": Pyxi has yet to start on it.)
      if (idle > SETTLE_MS && performance.now() - shownAt.current > 2500) setSettled(true);
      if (readingRef.current) {
        idleSince.current = performance.now();
        setLeaving(false);
      } else if (idle > lingerMs) closeRef.current();
      else if (idle > lingerMs - 700) setLeaving(true);
    };
    tick();
    const timer = window.setInterval(tick, 200);
    return () => window.clearInterval(timer);
  }, [id, lingerMs]);

  return { leaving, talking, settled, onEnter: () => setReading(true), onLeave: () => setReading(false) };
}
