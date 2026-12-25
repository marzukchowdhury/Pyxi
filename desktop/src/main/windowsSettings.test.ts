import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { WINDOWS_PAGES, windowsPageUrl } from "./windowsSettings";

const here = dirname(fileURLToPath(import.meta.url));

describe("the Windows settings pages Pyxi may open", () => {
  it("opens the microphone privacy page by name", () => {
    expect(windowsPageUrl("microphone", "win32")).toBe("ms-settings:privacy-microphone");
  });

  it("is a list of Windows settings pages and nothing else", () => {
    for (const [name, url] of Object.entries(WINDOWS_PAGES)) {
      expect(name).toMatch(/^[a-z]+$/);
      expect(url).toMatch(/^ms-settings:[a-z-]+$/);
    }
    expect(windowsPageUrl("camera", "win32")).toBe("ms-settings:privacy-webcam");
  });

  it("has every page the PC check can name", () => {
    const python = readFileSync(join(here, "../../../src/pyxi/companion/pc_check.py"), "utf8");
    const probes = python.slice(python.indexOf("# ------------------------------------------------------------------------------ the judging"), python.indexOf("AREAS: dict"));
    for (const name of ["storage", "startup", "update", "wifi", "network", "battery", "power", "sound", "mixer", "microphone", "camera", "vpn", "proxy", "printers", "display", "bluetooth", "security", "apps", "cleanup", "about"]) {
      expect(probes).toContain(`"${name}"`);
      expect(windowsPageUrl(name, "win32")).not.toBeNull();
    }
  });

  it("opens nothing else, whatever a window sends", () => {
    for (const sent of [
      "ms-settings:privacy-microphone", // an address, even the right one: only names are taken
      "ms-settings:privacy-webcam",
      "ms-settings:",
      "file:///C:/Windows/System32/cmd.exe",
      "https://example.com",
      "calculator:",
      "Microphone",
      "microphone ",
      "regedit",
      "constructor",
      "__proto__",
      "toString",
      "",
      null,
      undefined,
      1,
      {},
      ["microphone"],
      { toString: () => "microphone" },
    ]) {
      expect(windowsPageUrl(sent, "win32")).toBeNull();
    }
  });

  it("does nothing on a system that is not Windows", () => {
    expect(windowsPageUrl("microphone", "darwin")).toBeNull();
    expect(windowsPageUrl("microphone", "linux")).toBeNull();
  });

  it("leaves the link opener at http and https only, and takes names only from Pyxi's own pages", () => {
    const main = readFileSync(join(here, "index.ts"), "utf8");
    const opener = main.slice(main.indexOf("function openExternalSafe"), main.indexOf("function openWindowsPage"));
    expect(opener).toContain('parsed.protocol === "http:" || parsed.protocol === "https:"');
    expect(opener).not.toContain("ms-settings");
    const page = main.slice(main.indexOf("function openWindowsPage"));
    const body = page.slice(0, page.indexOf("\n}\n"));
    expect(body).toContain("ownPage(sender)");
    expect(body).toContain("windowsPageUrl(page)");
    // The only address it can open is the one the list gave back.
    expect(body.match(/shell\.openExternal\(([^)]*)\)/)?.[1]).toBe("url");
    // And nothing else in the app opens a settings address.
    expect(main.match(/ms-settings/g) ?? []).toHaveLength(1); // the comment on openExternalSafe
  });
});
