import { describe, expect, it, vi } from "vitest";
import type { AnswerCard, BrainEvent } from "../shared/protocol";

// The store talks to the brain, the Electron bridge and the speakers as it loads: stand-ins.
const wire = vi.hoisted(() => ({ handlers: [] as ((e: unknown) => void)[] }));
vi.mock("../shared/socket", () => ({
  brain: { on: (fn: (e: unknown) => void) => void wire.handlers.push(fn), onStatus: () => () => {}, send: () => {} },
}));
vi.mock("../shared/bridge", () => ({
  bridge: new Proxy({}, { get: () => () => () => {} }),
  currentDisplay: () => ({ id: 0, primary: true }),
  onThisDisplay: () => true,
  toLocal: (x: number, y: number) => [x, y],
}));
vi.mock("../shared/audio", () => {
  class Quiet {
    busy = false;
    muted = false;
    enqueue(): void {}
    stop(): void {}
  }
  return { AudioQueue: Quiet, RemoteVoice: Quiet };
});
vi.mock("../shared/chime", () => ({ startChime: () => {} }));

const { useOverlay } = await import("./store");
const fromBrain = (e: unknown) => wire.handlers.forEach((fn) => fn(e as BrainEvent));

const pick: AnswerCard = {
  id: "answer_a1",
  kind: "answer",
  title: "Anker Soundcore Space A40",
  figure: "$49.99",
  note: null,
  facts: [],
  sources: [],
  button: null,
  image: null,
  agent: null,
  ok: true,
};

describe("the answer card on screen", () => {
  it("takes its picture when it arrives, as the same card", () => {
    fromBrain({ type: "answer", card: pick });
    fromBrain({ type: "answer", card: { ...pick, image: "data:image/jpeg;base64,/9j/4AAQ" } });
    expect(useOverlay.getState().answerCard?.image).toBe("data:image/jpeg;base64,/9j/4AAQ");
  });

  it("stays closed when its picture arrives after they closed it", () => {
    fromBrain({ type: "answer", card: pick });
    useOverlay.getState().closeAnswer();
    fromBrain({ type: "answer", card: { ...pick, image: "data:image/jpeg;base64,/9j/4AAQ" } });
    expect(useOverlay.getState().answerCard).toBeNull();
    // and after "dismiss everything" too
    const other = { ...pick, id: "answer_b2" };
    fromBrain({ type: "answer", card: other });
    expect(useOverlay.getState().answerCard?.id).toBe("answer_b2"); // a new card still shows
    useOverlay.getState().dismissAll();
    fromBrain({ type: "answer", card: { ...other, image: "data:image/jpeg;base64,/9j/4AAQ" } });
    expect(useOverlay.getState().answerCard).toBeNull();
  });

  it("goes when the brain says they moved on, and its late picture doesn't bring it back", () => {
    const card = { ...pick, id: "answer_c3" };
    fromBrain({ type: "answer", card });
    fromBrain({ type: "answer_gone", id: "answer_other" });
    expect(useOverlay.getState().answerCard?.id).toBe("answer_c3"); // another card's word: it stays
    fromBrain({ type: "answer_gone", id: "answer_c3" });
    expect(useOverlay.getState().answerCard).toBeNull();
    fromBrain({ type: "answer", card: { ...card, image: "data:image/jpeg;base64,/9j/4AAQ" } });
    expect(useOverlay.getState().answerCard).toBeNull();
  });
});

describe("marks that follow the page", () => {
  const ring = { id: "ann_r1", kind: "circle", rect: [300, 400, 180, 24], at: null, to: null, label: "March 14", ttl_s: 9, guide: false };

  it("carries a mark by as far as the page scrolled, and hides one that left the view", () => {
    fromBrain({ type: "annotate", annotations: [ring] });
    fromBrain({ type: "shift", moves: [{ id: "ann_r1", dx: 0, dy: -120, hidden: false }] });
    const moved = useOverlay.getState().annotations.find((a) => a.id === "ann_r1");
    expect(moved?.off).toEqual([0, -120]);
    expect(moved?.rect).toEqual([300, 400, 180, 24]); // where it was drawn is kept: moves are from there
    fromBrain({ type: "shift", moves: [{ id: "ann_r1", dx: 0, dy: -120, hidden: true }] });
    expect(useOverlay.getState().annotations.find((a) => a.id === "ann_r1")?.hidden).toBe(true);
  });

  it("draws a mark that arrives after its page scrolled where the thing is now", () => {
    fromBrain({ type: "shift", moves: [{ id: "ann_r2", dx: 0, dy: 64, hidden: false }] });
    fromBrain({ type: "annotate", annotations: [{ ...ring, id: "ann_r2" }] });
    expect(useOverlay.getState().annotations.find((a) => a.id === "ann_r2")?.off).toEqual([0, 64]);
  });
});
