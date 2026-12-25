import { afterEach, beforeEach, expect, it, vi } from "vitest";

const taps: number[] = [];
vi.mock("uiohook-napi", () => ({ UiohookKey: { F24: 99 }, uIOhook: { keyTap: (k: number) => taps.push(k) } }));

import { takeKeyboard } from "./holdToTalk";

beforeEach(() => {
  taps.length = 0;
  vi.useFakeTimers();
  vi.stubGlobal("process", { ...process, platform: "win32" });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const win = (gets: number) => {
  let asked = 0;
  return { focus: () => { asked += 1; }, isFocused: () => asked >= gets, isDestroyed: () => false, asked: () => asked };
};

it("leaves it at one ask when Windows gave the keyboard", () => {
  const w = win(1);
  takeKeyboard(w);
  vi.runAllTimers();
  expect([w.asked(), taps.length]).toEqual([1, 0]);
});

it("presses a key no app uses and asks again when Windows didn't, a few times at most", () => {
  const w = win(2);
  takeKeyboard(w);
  vi.runAllTimers();
  expect([w.asked(), taps]).toEqual([2, [99]]);
  const never = win(100);
  takeKeyboard(never);
  vi.runAllTimers();
  expect(never.asked()).toBe(4);
});
