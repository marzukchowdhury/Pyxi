import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { OpenOnce, SAME_ASK_MS } from "./openOnce";

const here = dirname(fileURLToPath(import.meta.url));
const SHOP = "https://shop.example.com/search?q=desk+lamp";

describe("one press on a card's button opens one tab", () => {
  it("opens an address the first time it is asked for", () => {
    expect(new OpenOnce().allow(SHOP, 1000)).toBe(true);
  });
  it("drops the same address asked for again at once, however many times", () => {
    const once = new OpenOnce();
    const opened = [0, 5, 40, 300, 1200].filter((ms) => once.allow(SHOP, 1000 + ms));
    expect(opened).toEqual([0]);
  });
  it("opens it again once the moment has passed: a second press later is a second ask", () => {
    const once = new OpenOnce();
    expect(once.allow(SHOP, 1000)).toBe(true);
    expect(once.allow(SHOP, 1000 + SAME_ASK_MS - 1)).toBe(false);
    expect(once.allow(SHOP, 1000 + SAME_ASK_MS)).toBe(true);
  });
  it("does not let refused asks push the moment out", () => {
    const once = new OpenOnce(1000);
    expect(once.allow(SHOP, 0)).toBe(true);
    expect(once.allow(SHOP, 900)).toBe(false);
    expect(once.allow(SHOP, 1100)).toBe(true); // counted from the tab that opened, not from the refused press
  });
  it("never holds back a different address", () => {
    const once = new OpenOnce();
    expect(once.allow(SHOP, 1000)).toBe(true);
    expect(once.allow("https://shop.example.com/search?q=desk+lamps", 1001)).toBe(true);
    expect(once.allow("https://www.example.com/", 1002)).toBe(true);
  });
  it("forgets old addresses instead of growing for ever", () => {
    const once = new OpenOnce();
    for (let i = 0; i < 500; i++) once.allow(`https://www.example.com/${i}`, i);
    expect((once as unknown as { last: Map<string, number> }).last.size).toBeLessThanOrEqual(50);
  });
  it("is asked by every way the app opens a link", () => {
    const main = readFileSync(join(here, "index.ts"), "utf8");
    const safe = main.slice(main.indexOf("function openExternalSafe"), main.indexOf("function openWindowsPage"));
    expect(safe).toContain("opened.allow(");
    // A card's button, the brain's own "open this address", and a link a page asks to open.
    expect(main).toContain('ipcMain.on("open-external", (_e, url: unknown) => openExternalSafe(url))');
    expect(main).toContain('if (kind === "open_url") openExternalSafe(value)');
    expect(main).toMatch(/setWindowOpenHandler\(\(\{ url \}\) => \{\s*openExternalSafe\(url\)/);
  });
});
