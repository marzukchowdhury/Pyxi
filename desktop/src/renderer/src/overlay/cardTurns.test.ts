import { beforeEach, describe, expect, it, vi } from "vitest";

// Live, 25 December: a question said in two breaths was answered twice. The second card was up
// while the first answer's third line was still being spoken, and it opened on its own point 3.
const wire = vi.hoisted(() => ({ handlers: [] as ((e: unknown) => void)[], lines: [] as { onStart?: () => void }[] }));
vi.mock("../shared/socket", () => ({ brain: { connected: true, on: (fn: (e: unknown) => void) => void wire.handlers.push(fn), onStatus: () => () => {}, send: () => {} } }));
vi.mock("../shared/bridge", () => ({
  bridge: new Proxy({}, { get: () => () => () => {} }),
  currentDisplay: () => ({ id: 0, primary: true }),
  onThisDisplay: () => true,
  toLocal: (x: number, y: number) => [x, y],
}));
vi.mock("../shared/audio", () => {
  class Kept {
    busy = false;
    muted = false;
    enqueue(line: { onStart?: () => void }): void {
      wire.lines.push(line);
    }
    stop(): void {}
  }
  return { AudioQueue: Kept, RemoteVoice: Kept };
});
vi.mock("../shared/chime", () => ({ startChime: () => {} }));

const { useOverlay } = await import("./store");
const send = (e: unknown) => wire.handlers.forEach((fn) => fn(e));
const card = (id: string) => ({ id, title: id, items: [1, 2, 3].map((n) => ({ n, text: `point ${n}` })), sketches: [], region: null, place: null, closing: null, style: "card", picture: null, diagram: null, moved: [0, 0] });
const say = (n: number, turn?: string) => {
  send({ type: "say", agent: "Pyxi", index: n, total: 3, text: `line ${n}`, audio: null, duration_s: 1, annotations: [], notes: [n], turn });
  return wire.lines[wire.lines.length - 1];
};
const lit = () => useOverlay.getState().notes?.revealed;

beforeEach(() => {
  wire.lines.length = 0;
  useOverlay.setState({ notes: null });
});

it("a store made again under a live socket knows it is up", () => {
  expect(useOverlay.getState().connected).toBe(true);
});

describe("a card's points light up for its own answer's lines", () => {
  it("not for the last lines of the answer before it", () => {
    send({ type: "notes", card: card("first"), turn: "t1" });
    const old = say(3, "t1");
    send({ type: "notes", card: card("second"), turn: "t2" });
    old.onStart?.();
    expect(lit()).toEqual([]);
    say(1, "t2").onStart?.();
    expect(lit()).toEqual([1]);
  });

  it("nor for old lines spoken while no card is up", () => {
    say(3, "t1").onStart?.();
    send({ type: "notes", card: card("second"), turn: "t2" });
    expect(lit()).toEqual([]);
  });

  it("still for a line spoken just before its own card arrives, and with a brain that names no answer", () => {
    say(1, "t2").onStart?.();
    send({ type: "notes", card: card("second"), turn: "t2" });
    expect(lit()).toEqual([1]);
    useOverlay.setState({ notes: null });
    send({ type: "notes", card: card("third") });
    say(2).onStart?.();
    expect(lit()).toEqual([2]);
  });
});
