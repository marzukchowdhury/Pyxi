/**
 * Where the folded notch's sides are right now, so small things of Pyxi's can sit beside it
 * (the job strip on its right, Clear on its left) without ever touching it or being covered
 * when it grows. The notch is only looked at, never changed. On a screen that has no notch,
 * both sides are the middle of the screen.
 */
import { useEffect, useState } from "react";

export function useNotchEdges(): { left: number; right: number } {
  const [edges, setEdges] = useState({ left: innerWidth / 2 - 70, right: innerWidth / 2 + 70 });
  useEffect(() => {
    let frame = 0;
    const read = () => {
      const el = document.querySelector<HTMLElement>(".notch-zone .notch");
      // The opened panel is not the notch: things beside the notch step aside for it.
      const r = el && !el.classList.contains("mode-full") ? el.getBoundingClientRect() : null;
      const wide = document.querySelector<HTMLElement>(".dial-wrap")?.getBoundingClientRect();
      const box = wide ?? r;
      const next = box && box.width > 0 ? { left: Math.round(box.left), right: Math.round(box.right) } : { left: innerWidth / 2 - 70, right: innerWidth / 2 + 70 };
      setEdges((was) => (was.left === next.left && was.right === next.right ? was : next));
    };
    // The notch changes size as it changes mode, with a spring: it is read a few times a
    // second, which costs nothing next to drawing it.
    const tick = () => {
      read();
      frame = window.setTimeout(tick, 160);
    };
    tick();
    return () => window.clearTimeout(frame);
  }, []);
  return edges;
}
