/**
 * A sketchboard: a diagram that inks itself in while Pyxi explains it. Each step's strokes draw
 * as its sentence is spoken; the board waits for both the words and the ink before moving on,
 * then leaves on its own (resting the pointer on it keeps it). A thread ties it to the real
 * thing on screen it's about. Labels can be clicked to ask about them; the cube makes it 3D.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { rectToLocal } from "../shared/bridge";
import { Close, Cube, Replay } from "../shared/icons";
import type { SketchShape, Sketchboard } from "../shared/protocol";
import { brain } from "../shared/socket";
import { H_MAX, diagramTimeline, layoutDiagram } from "../scene/diagramLayout";
import { GRID, drawShape, fitView, placeText, smooth, timeline } from "../scene/sketchPaths";
import { type Seated, seatLabels } from "../scene/sketchSeat";
import { CardTab } from "./cardKit";
import { boardBox } from "./cardPlace";
import { DiagramArt, HAND } from "./DiagramArt";
import { Interactive } from "./Interactive";
import { useLinger } from "./linger";
import { useOverlay, voice } from "./store";

const AUDIO_WAIT_MS = 9000; // Pyxi's own voice for this step; after that the words show silently
const CHROME = 170; // first guess at the title and caption around the drawing; then measured
const WEIGHT = { thin: 1.3, normal: 2.1, bold: 3.1 };


export function SketchBoard() {
  const sketch = useOverlay((s) => s.sketch);
  const audio = useOverlay((s) => (sketch ? s.sceneAudio[sketch.audioKey] : undefined));
  const close = useOverlay((s) => s.closeSketch);
  const [step, setStep] = useState(0);
  const [done, setDone] = useState(false);
  // Replays of *this* board (a new board always starts at 0, so it's never silently skipped).
  const [replay, setReplay] = useState({ of: "", n: 0 });
  const take = sketch && replay.of === sketch.audioKey ? replay.n : 0;
  const setTake = (n: number) => sketch && setReplay({ of: sketch.audioKey, n });
  const [stalled, setStalled] = useState(false); // interrupted: waits a while, then goes
  const clipGen = useRef(0);
  const spoken = useRef(new Set<number>());
  const inkedAt = useRef<number[]>([]);
  const started = useRef("");
  const board = sketch?.board;
  const key = sketch ? `${sketch.audioKey}#${take}` : "";
  // A typed diagram arrives as content only: its layout is worked out here, and the board takes
  // the height that layout needs instead of the freehand grid's 64.
  const layout = useMemo(() => {
    if (!board?.diagram) return null;
    const last = Math.max(0, board.steps.length - 1);
    return layoutDiagram({ ...board.diagram, items: board.diagram.items.map((it) => ({ ...it, step: Math.min(it.step, last) })) });
  }, [board]);
  const gridH = layout ? Math.min(layout.h, H_MAX) : GRID.h;

  // A new board (or a replay) starts from the top.
  useEffect(() => {
    spoken.current = new Set();
    inkedAt.current = [];
    started.current = "";
    clipGen.current++;
    voice.stop("sketch"); // the previous board's lines, not Pyxi's reply
    setStep(0);
    setDone(false);
    setStalled(false);
  }, [key]);

  // Size and place: fill the brain's empty spot, keep the drawing's 100 x 64 shape, and make
  // sure all of it is on screen. The title and caption can wrap, so their height is measured
  // (not guessed) and the drawing shrinks to make room.
  const inner = useRef<HTMLDivElement>(null);
  const [chrome, setChrome] = useState(CHROME);
  const place = sketch?.place ? rectToLocal(sketch.place) : null;
  // Readable first: large enough to read from a chair, never narrower than 480 (it may cover a
  // little more of the page instead), and never on the thing it is about (cardPlace.ts).
  const about = board?.anchor?.rect ? rectToLocal(board.anchor.rect) : null;
  const { left, top, width, height } = boardBox({ view: { w: innerWidth, h: innerHeight }, place, gridH, chrome, anchor: about });
  const scale = width / GRID.w;
  const total = height + chrome;
  useLayoutEffect(() => {
    const el = inner.current;
    if (!el) return;
    const measure = () => {
      const c = el.offsetHeight - height;
      if (c > 0 && Math.abs(c - chrome) > 2) setChrome(c);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [height, chrome, key]);

  // A freehand sketch's names are seated in their boxes first (scene/sketchSeat.ts).
  const shapes = useMemo(() => (board && !layout ? seatLabels(board.shapes) : []), [board, layout]);
  // Zoom to what was drawn, so a drawing in one corner still fills the board.
  // (A typed diagram already fills its frame, so it is shown whole.)
  const view = useMemo(
    () => (layout ? `0 0 ${width} ${(layout.h * scale).toFixed(1)}` : board ? fitView(shapes, scale, width, height) : `0 0 ${width} ${height}`),
    [board, shapes, layout, scale, width, height],
  );
  const timing = useMemo(
    () => (board && !layout ? board.steps.map((_, i) => timeline(shapes, i, scale)) : []),
    [board, shapes, layout, scale],
  );
  const inking = useMemo(() => (board && layout ? board.steps.map((_, i) => diagramTimeline(layout, i)) : null), [board, layout]);

  // When a step starts, note when its ink will be dry.
  useEffect(() => {
    const dry = (inking ?? timing)[step];
    if (!board || !dry) return;
    inkedAt.current[step] = performance.now() + dry.total * 1000;
  }, [board, step, timing, inking, key]);

  // Say the step's sentence once its audio arrives (or fall back to the OS voice).
  useEffect(() => {
    if (!sketch || !board) return;
    const s = board.steps[step];
    const k = `${key}:${step}`;
    if (!s || started.current === k) return;
    const speak = (clip?: { audio: string | null; text: string }) => {
      if (started.current === k) return;
      started.current = k;
      const g = clipGen.current;
      voice.enqueue({
        b64: clip?.audio ?? null,
        text: clip?.text ?? s.narration,
        owner: "sketch",
        onEnd: () => spoken.current.add(step),
        onCancel: () => g === clipGen.current && setStalled(true),
      });
    };
    const clip = take === 0 ? audio?.[step] : undefined; // a replay is quiet: the ink tells it
    if (take > 0) {
      spoken.current.add(step);
      started.current = k;
      return;
    }
    if (clip) return speak(clip);
    const t = setTimeout(() => speak(), AUDIO_WAIT_MS);
    return () => clearTimeout(t);
  }, [sketch, board, step, audio, key, take]);

  // Move on once the words are said and the ink is dry; after the last step, we're done.
  useEffect(() => {
    if (!board) return;
    const id = window.setInterval(() => {
      const dry = inkedAt.current[step];
      if (!spoken.current.has(step) || dry == null || performance.now() < dry) return;
      if (step < board.steps.length - 1) setStep(step + 1);
      else setDone(true);
    }, 120);
    return () => window.clearInterval(id);
  }, [board, step, key]);

  const linger = useLinger(done || stalled, close, done ? 2500 : 15000);
  if (!sketch || !board) return null;

  const ask = (shape: SketchShape) => {
    const what = shape.ask ?? shape.text ?? "";
    brain.send({ type: "text", text: `In the "${board.title}" drawing, tell me more about ${what}.` });
  };
  const askItem = (item: number) => {
    const label = layout?.texts.find((t) => t.role === "label" && t.item === item)?.lines.join(" ") ?? "";
    brain.send({ type: "text", text: `In the "${board.title}" diagram, tell me more about ${label}.` });
  };
  const to3d = () => brain.send({ type: "text", text: `Build ${board.title} as a 3D model and explain it.` });
  const current = board.steps[Math.min(step, board.steps.length - 1)];

  return (
    <>
      <Thread board={board} box={{ x: left, y: top, w: width, h: total }} />
      <Interactive className="pc-card pc-board sketch-board" style={{ left, top, width }} onEnter={linger.onEnter} onLeave={linger.onLeave}>
        <div ref={inner}>
        <CardTab label={board.steps.length > 1 ? `${done ? board.steps.length : step + 1} of ${board.steps.length}` : undefined} live={!done && !stalled && take === 0} />
        <div className="sketch-head">
          <div className="sketch-title">{board.title}</div>
          {board.subtitle && <div className="sketch-sub">{board.subtitle}</div>}
          <div className="sketch-tools">
            {!layout && <button className="icon" onClick={to3d} title="See it in 3D" aria-label="See it in 3D"><Cube /></button>}
            <button className="icon" onClick={() => setTake(take + 1)} title="Draw it again" aria-label="Draw it again"><Replay /></button>
            <button className="icon" onClick={close} title="Close" aria-label="Close"><Close /></button>
          </div>
        </div>
        <svg className="sketch-art" width={width} height={height} viewBox={view} key={key}>
          {layout && <DiagramArt layout={layout} scale={scale} step={step} delays={inking?.[step]?.delays} onAsk={askItem} icons={board.diagram?.items.map((it) => it.icon)} />}
          {/* What has not been said yet is there in pencil; each stroke is inked as it is spoken. */}
          {!layout && (
            <g className="sk-ghost" aria-hidden="true">
              {shapes.map((shape, i) => (shape.step > step ? <Stroke key={`g${i}`} shape={shape} index={i} scale={scale} delay={-1} onAsk={ask} /> : null))}
            </g>
          )}
          {!layout && shapes.map((shape, i) =>
            shape.step <= step ? (
              <Stroke key={i} shape={shape} index={i} scale={scale} delay={shape.step === step ? timing[step]?.delays.get(i) ?? 0 : -1} onAsk={ask} />
            ) : null,
          )}
        </svg>
        <div className="sketch-foot">
          <div className="sketch-dots">
            {board.steps.map((_, i) => <i key={i} className={i < step || done ? "done" : i === step ? "on" : ""} />)}
          </div>
          <div className="sketch-caption" key={`${key}-${step}`}>{current.narration}</div>
          {board.takeaway && (done || step === board.steps.length - 1) && <div className="sketch-sticky" key={`${key}-note`}>{board.takeaway}</div>}
        </div>
        </div>
      </Interactive>
    </>
  );
}

/** One shape. delay < 0 means it was drawn in an earlier step: show it finished. */
function Stroke({ shape, index, scale, delay, onAsk }: { shape: SketchShape; index: number; scale: number; delay: number; onAsk: (s: SketchShape) => void }) {
  const ink = `var(--sk-${shape.color})`;
  const late = delay < 0;
  const t = (extra = 0) => ({ animationDelay: late ? "0s" : `${(delay + extra).toFixed(2)}s`, animationDuration: late ? "0s" : undefined });
  const w = WEIGHT[shape.weight] * Math.max(0.8, scale / 5.6);

  if (shape.kind === "text" || shape.kind === "equation") {
    const p = placeText(shape, scale);
    if (!p) return null;
    const eq = shape.kind === "equation";
    // The accent is butter under the words (the way the website marks a word), so it reads on
    // paper as well as with the lights off: the takeaway line, and any label set in amber.
    const marked = eq || shape.color === "amber";
    const small = ((shape as Seated).textSize ?? 3.2) / 3.2; // a name set smaller to fit its box
    const seat = (shape as Seated).seat; // the middle of the box it was seated in
    return (
      <g className={`sk-text ${eq ? "eq" : "ask"} c-${shape.color} ${marked ? "marked" : ""}`} onClick={eq ? undefined : () => onAsk(shape)}>
        {marked && <path className="sk-swash" d={smooth([[p.x + 2, p.y - p.size * 0.3], [p.x + p.width * 0.5, p.y - p.size * 0.36], [p.x + p.width * small - 2, p.y - p.size * 0.32]])} style={{ ...t(0.2), strokeWidth: p.size * small * 1.02 }} pathLength={1} />}
        <text x={seat != null ? seat * scale : p.x} y={p.y} textAnchor={seat != null ? "middle" : undefined} style={{ ...t(), fontSize: p.size * small * (eq ? 1 : HAND), fill: marked ? "var(--sk-amber-text)" : ink }}>{shape.text}</text>
      </g>
    );
  }
  const drawn = drawShape(shape, scale, index * 7919 + 17);
  if (!drawn) return null;
  const dur = late ? undefined : `${Math.min(1.3, 0.45 + drawn.length / scale / 110).toFixed(2)}s`;
  return (
    <g className={`sk-shape c-${shape.color}`}>
      {shape.fill && drawn.closed && <path className="sk-fill" d={drawn.d} style={{ ...t(0.5), fill: ink }} />}
      <path className={`sk-line ${shape.dashed ? "dashed" : ""}`} d={drawn.d} pathLength={1} style={{ ...t(), animationDuration: dur, stroke: ink, strokeWidth: w }} />
      {drawn.head && <path className="sk-line" d={drawn.head} pathLength={1} style={{ ...t(0.45), stroke: ink, strokeWidth: w }} />}
      {shape.flow && <path className="sk-flow" d={drawn.d} style={{ ...t(0.6), animationDuration: undefined, stroke: ink, color: ink, strokeWidth: w * 1.4, strokeDasharray: `${(scale * 1.2).toFixed(1)} ${(scale * 3.2).toFixed(1)}`, ["--period" as string]: `${(scale * 4.4).toFixed(1)}px` }} />}
    </g>
  );
}

/** A thread from the board to what it explains, and a soft ring around that thing. */
function Thread({ board, box }: { board: Sketchboard; box: { x: number; y: number; w: number; h: number } }) {
  const r = board.anchor?.rect ? rectToLocal(board.anchor.rect) : null;
  if (!r) return null;
  const [ax, ay] = [r.x + r.w / 2, r.y + r.h / 2];
  const bx = ax < box.x ? box.x : ax > box.x + box.w ? box.x + box.w : ax;
  const by = ay < box.y ? box.y : ay > box.y + box.h ? box.y + box.h : Math.max(box.y + 30, Math.min(ay, box.y + box.h - 30));
  // Leave from the board's nearest edge and arrive at the thing's nearest edge.
  const ex = Math.max(r.x, Math.min(bx, r.x + r.w));
  const ey = Math.max(r.y, Math.min(by, r.y + r.h));
  const mid: [number, number] = [(bx + ex) / 2, (by + ey) / 2 - Math.min(60, Math.abs(bx - ex) * 0.18)];
  return (
    <svg className="sketch-thread" width="100%" height="100%">
      <rect className="sk-anchor" x={r.x - 5} y={r.y - 5} width={r.w + 10} height={r.h + 10} rx={14} />
      <path className="sk-thread-line" d={smooth([[bx, by], mid, [ex, ey]])} pathLength={1} />
    </svg>
  );
}
