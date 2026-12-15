import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { coveredOn, EXCLUSIVE_FULL_SCREEN, type Front, FrontWindow, parseFront, titleOf } from "./frontWindow";

const here = dirname(fileURLToPath(import.meta.url));
const b64 = (text: string) => Buffer.from(text, "utf8").toString("base64");
const line = (state: number, pid: number, box: [number, number, number, number], title: string) => [state, pid, ...box, b64(title)].join("\t");

describe("what the helper says about the window in front", () => {
  it("reads the state, the owner, the box and the title", () => {
    expect(parseFront(line(5, 4321, [0, 0, 1920, 1080], "Q3 budget.xlsx - Excel"))).toEqual({
      state: 5,
      pid: 4321,
      rect: { x: 0, y: 0, width: 1920, height: 1080 },
      title: "Q3 budget.xlsx - Excel",
    });
  });
  it("keeps a title with tabs, quotes and other alphabets whole", () => {
    const title = 'নোট "one"\ttwo - Notepad';
    expect(parseFront(line(5, 7, [10, 10, 500, 400], title))?.title).toBe(title);
  });
  it("has no box when nothing is in front", () => {
    expect(parseFront(line(5, 0, [0, 0, 0, 0], ""))).toEqual({ state: 5, pid: 0, rect: null, title: "" });
  });
  it("takes nothing from a line it does not understand", () => {
    expect(parseFront("")).toBeNull();
    expect(parseFront("ready")).toBeNull();
    expect(parseFront("a\tb\tc\td\te\tf\tg")).toBeNull();
  });
  it("cuts a title of absurd length", () => {
    expect(parseFront(line(5, 7, [0, 0, 10, 10], "x".repeat(5000)))?.title.length).toBe(400);
  });
});

describe("the title handed to the tour", () => {
  const front = (over: Partial<Front>): Front => ({ state: 5, pid: 4321, rect: { x: 0, y: 0, width: 800, height: 600 }, title: "Inbox - Outlook", ...over });
  it("is the front window's own title", () => {
    expect(titleOf(front({}), [99])).toBe("Inbox - Outlook");
  });
  it("is nothing when Windows could not be asked, nothing is in front, or the title is empty", () => {
    expect(titleOf(null, [99])).toBeNull();
    expect(titleOf(front({ pid: 0 }), [99])).toBeNull();
    expect(titleOf(front({ title: "   " }), [99])).toBeNull();
  });
  it("is never one of Pyxi's own windows", () => {
    expect(titleOf(front({ pid: 99, title: "Pyxi" }), [99])).toBeNull();
  });
});

describe("is the tour's screen covered by something Pyxi can't draw over?", () => {
  // Two screens side by side: 1 on the left, 2 on the right.
  const displayAt = (x: number) => (x < 1920 ? 1 : 2);
  const game = (x: number, state = EXCLUSIVE_FULL_SCREEN): Front => ({ state, pid: 500, rect: { x, y: 0, width: 1920, height: 1080 }, title: "A game" });
  it("is, when a full-screen app owns that screen", () => {
    expect(coveredOn(game(0), 1, displayAt)).toBe(true);
  });
  it("is not on the other screen", () => {
    expect(coveredOn(game(0), 2, displayAt)).toBe(false);
    expect(coveredOn(game(1920), 2, displayAt)).toBe(true);
  });
  it("is not for a window Pyxi draws over as usual: a video or a slideshow filling the screen, an ordinary window", () => {
    for (const state of [1, 2, 4, 5, 6, 7]) expect(coveredOn(game(0, state), 1, displayAt)).toBe(false);
  });
  it("is not when Windows could not be asked, or nothing is in front", () => {
    expect(coveredOn(null, 1, displayAt)).toBe(false);
    expect(coveredOn({ state: EXCLUSIVE_FULL_SCREEN, pid: 0, rect: null, title: "" }, 1, displayAt)).toBe(false);
    expect(coveredOn(game(0), 1, () => null)).toBe(false);
  });
});

describe("asking Windows", () => {
  it("answers nothing, and starts nothing, anywhere but Windows", async () => {
    const front = new FrontWindow(join(here, "never-made"), "linux");
    front.warm();
    expect(await front.ask()).toBeNull();
    front.stop();
  });
});

describe("the title stays on this PC", () => {
  const helper = readFileSync(join(here, "frontWindow.ts"), "utf8");
  const main = readFileSync(join(here, "index.ts"), "utf8");
  it("is never printed by the helper's own code", () => {
    expect(helper).not.toMatch(/console\.(log|info|warn|error|debug)/);
  });
  it("is handed only to Pyxi's own overlay page that asked, and to nothing else", () => {
    const handler = main.slice(main.indexOf('ipcMain.handle("foreground-title"'), main.indexOf('ipcMain.handle("screen-covered"'));
    expect(handler).toContain("ownPage(");
    expect(handler).toContain("overlayDisplay(e.sender) === null");
    expect(handler).not.toMatch(/console\.|fetch\(|broadcast\(|writeFile|\.send\(/);
    // The one place the title is read out of what the helper said.
    expect(main.match(/titleOf\(/g)?.length).toBe(1);
    expect(main).not.toMatch(/\.title\b[^\n]*console\./);
  });
  it("is offered to the pages by the names the tour asks for", () => {
    const preload = readFileSync(join(here, "../preload/index.ts"), "utf8");
    for (const name of ["foregroundTitle:", "screenCovered:", "onScreenCovered:", "tourRoom:", "onTourRoom:"]) expect(preload).toContain(name);
    const tour = readFileSync(join(here, "../renderer/src/overlay/onboarding/Onboarding.tsx"), "utf8");
    for (const name of ["extras.foregroundTitle()", "extras.screenCovered?.()", "extras.onScreenCovered?.(", "extras.tourRoom?.(", "extras.onTourRoom?.("]) expect(tour).toContain(name);
  });
  it("streams every left click to every overlay, so a click under the tour brings the lights up", () => {
    expect(main).toContain('click: (x, y) => broadcast("global-click", { x, y })');
    const hook = readFileSync(join(here, "holdToTalk.ts"), "utf8");
    expect(hook).toMatch(/uIOhook\.on\("mousedown", safe\(\(e\) => \{\s*if \(e\.button === 1\) events\.click\?\.\(e\.x, e\.y\);/);
  });
});
