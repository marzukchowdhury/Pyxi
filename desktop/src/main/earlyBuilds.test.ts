import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { HttpError } from "builder-util-runtime";
import { NsisUpdater } from "electron-updater/out/NsisUpdater";
// @ts-expect-error semver (what electron-updater compares versions with) ships no types
import semver from "semver";
import { describe, expect, it } from "vitest";
import { aim, compareVersions, earlyBuildsPref, guard, isEarlyBuild, lookForUpdate, mayTake, parseVersion, shownVersion } from "./earlyBuilds";

const cmp = (a: string, b: string) => Math.sign(compareVersions(parseVersion(a)!, parseVersion(b)!));

describe("version numbers", () => {
  it("are a public release or an early build of one", () => {
    expect(parseVersion("0.1.25")).toEqual({ major: 0, minor: 1, patch: 25, early: null });
    expect(parseVersion("v0.1.25-beta.3")).toEqual({ major: 0, minor: 1, patch: 25, early: 3 });
    for (const odd of ["", "dev", "0.1", "0.1.25-beta", "0.1.25-beta.x", "0.1.25-alpha.1", "0.1.25b1", "0.1.25-beta.1.2", "1.2.3.4"])
      expect(parseVersion(odd)).toBeNull();
  });

  it("put an early build after the last release and before its own public release", () => {
    const inOrder = ["0.1.24", "0.1.25-beta.1", "0.1.25-beta.2", "0.1.25-beta.10", "0.1.25", "0.1.26-beta.1", "0.1.26", "0.2.0", "1.0.0-beta.1", "1.0.0"];
    for (let i = 0; i < inOrder.length; i++)
      for (let j = 0; j < inOrder.length; j++) {
        expect(cmp(inOrder[i], inOrder[j])).toBe(Math.sign(i - j));
        // The same answer electron-updater's own comparison (semver) gives.
        expect(cmp(inOrder[i], inOrder[j])).toBe(semver.compare(inOrder[i], inOrder[j]));
      }
  });

  it("are said in words in the update prompt", () => {
    expect(shownVersion("0.1.25")).toBe("0.1.25");
    expect(shownVersion("0.1.25-beta.2")).toBe("0.1.25 early build 2");
    expect(shownVersion("something else")).toBe("something else");
  });
});

describe("what an app may take", () => {
  it("is never an early build with the switch off", () => {
    expect(mayTake("0.1.24", "0.1.25-beta.1", false)).toBe(false);
    expect(mayTake("0.1.25-beta.1", "0.1.25-beta.2", false)).toBe(false);
    expect(mayTake("0.1.24", "0.1.25-rc.1", false)).toBe(false);
    expect(mayTake("0.1.24", "9.9.9-anything", false)).toBe(false);
  });

  it("is a newer early build with the switch on, of the one kind Pyxi publishes", () => {
    expect(mayTake("0.1.24", "0.1.25-beta.1", true)).toBe(true);
    expect(mayTake("0.1.25-beta.1", "0.1.25-beta.2", true)).toBe(true);
    expect(mayTake("0.1.24", "0.1.25-alpha.1", true)).toBe(false);
    expect(mayTake("0.1.24", "0.1.25-rc.1", true)).toBe(false);
  });

  it("is the next public release, switch on or off, early build or not", () => {
    for (const early of [true, false]) {
      expect(mayTake("0.1.24", "0.1.25", early)).toBe(true);
      expect(mayTake("0.1.25-beta.2", "0.1.25", early)).toBe(true);
      expect(mayTake("0.1.25-beta.2", "0.1.26", early)).toBe(true);
    }
  });

  it("is never the same version or an older one", () => {
    for (const early of [true, false]) {
      expect(mayTake("0.1.25", "0.1.25", early)).toBe(false);
      expect(mayTake("0.1.25", "0.1.24", early)).toBe(false);
      expect(mayTake("0.1.25-beta.2", "0.1.24", early)).toBe(false);
      expect(mayTake("0.1.25", "0.1.25-beta.9", early)).toBe(false);
      expect(mayTake("0.1.25-beta.2", "0.1.25-beta.2", early)).toBe(false);
      expect(mayTake("0.1.25-beta.2", "0.1.25-beta.1", early)).toBe(false);
    }
  });

  it("tells an early build by its hyphen", () => {
    expect(isEarlyBuild("0.1.25")).toBe(false);
    expect(isEarlyBuild("0.1.25-beta.1")).toBe(true);
    expect(isEarlyBuild("0.1.25-whatever")).toBe(true);
  });
});

describe("the setting", () => {
  it("is off unless it was saved as on", () => {
    expect(earlyBuildsPref(true)).toBe(true);
    for (const raw of [undefined, null, false, "true", 1, {}, []]) expect(earlyBuildsPref(raw)).toBe(false);
  });
});

// ------------------------------------------------------------------------------------------
// The real electron-updater (its NSIS updater, its GitHub provider and its own "is this
// newer?"), with only the network replaced: a GitHub that has the releases each test names.

interface Release {
  tag: string;
  /** The version its update file names; left out, the tag's. */
  version?: string;
  prerelease?: boolean;
  /** The update files it carries. Left out: latest.yml, and beta.yml too on a pre-release. */
  files?: string[];
}

const yml = (version: string) =>
  `version: ${version}\nfiles:\n  - url: Pyxi-Setup.exe\n    sha512: abc\n    size: 1\npath: Pyxi-Setup.exe\nsha512: abc\nreleaseDate: '2026-12-01T00:00:00.000Z'\n`;

/** GitHub, newest release first, as the updater sees it. `asked` is every path it requested. */
function github(releases: Release[]) {
  const asked: string[] = [];
  const request = async (options: { path?: string | null }) => {
    const path = String(options.path ?? "");
    asked.push(path);
    if (path === "/o/r/releases.atom")
      return `<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">${releases
        .map((r) => `<entry><link rel="alternate" type="text/html" href="https://github.com/o/r/releases/tag/${r.tag}"/><title>${r.tag}</title><content>notes</content></entry>`)
        .join("")}</feed>`;
    if (path === "/o/r/releases/latest") {
      const latest = releases.find((r) => !r.prerelease); // GitHub's "latest" is never a pre-release
      if (!latest) throw new HttpError(404);
      return JSON.stringify({ tag_name: latest.tag });
    }
    const file = /^\/o\/r\/releases\/download\/([^/]+)\/([^/]+)$/.exec(path);
    const release = file && releases.find((r) => r.tag === file[1]);
    const files = release ? (release.files ?? (release.prerelease ? ["latest.yml", "beta.yml"] : ["latest.yml"])) : [];
    if (release && file && files.includes(file[2])) return yml(release.version ?? release.tag.replace(/^v/, ""));
    throw new HttpError(404);
  };
  return { asked, executor: { request } };
}

function app(version: string, releases: Release[], early: boolean) {
  const dir = mkdtempSync(join(tmpdir(), "pyxi-updates-"));
  const adapter = {
    version,
    name: "Pyxi",
    isPackaged: true,
    appUpdateConfigPath: join(dir, "app-update.yml"),
    userDataPath: dir,
    baseCachePath: dir,
    whenReady: async () => {},
    relaunch: () => {},
    quit: () => {},
    onQuit: () => {},
  };
  const hub = github(releases);
  const options = { provider: "github" as const, owner: "o", repo: "r" };
  const updater = new NsisUpdater(options, adapter);
  updater.logger = null;
  updater.autoDownload = false;
  (updater as unknown as { httpExecutor: unknown }).httpExecutor = hub.executor;
  // The Windows updater, on whatever machine runs the tests: on a Mac electron-updater would
  // otherwise ask for latest-mac.yml (Mac updates are a separate thing, and off for now).
  (updater as unknown as { _testOnlyOptions: unknown })._testOnlyOptions = { platform: "win32" };
  updater.setFeedURL(options); // again, now that it has the network above
  updater.on("error", () => {});
  const state = { early };
  guard(updater, version, () => state.early);
  const look = async () => {
    hub.asked.length = 0;
    const found = await lookForUpdate(updater, state.early).catch(() => null);
    return found?.isUpdateAvailable ? found.updateInfo.version : null;
  };
  return { updater, asked: hub.asked, state, look };
}

const OUT = [{ tag: "v0.1.24" }, { tag: "v0.1.23" }];
const PREVIEW = { tag: "v0.1.25-beta.1", prerelease: true };

describe("which release an app takes (the real electron-updater against a pretend GitHub)", () => {
  it("with the switch off, a public app never even looks at an early build", async () => {
    const a = app("0.1.24", [PREVIEW, ...OUT], false);
    expect(await a.look()).toBeNull();
    expect(a.asked).toContain("/o/r/releases/latest");
    expect(a.asked).toContain("/o/r/releases/download/v0.1.24/latest.yml");
    expect(a.asked.filter((p) => p.includes("beta"))).toEqual([]);
    const behind = app("0.1.23", [PREVIEW, ...OUT], false);
    expect(await behind.look()).toBe("0.1.24");
    expect(behind.asked.filter((p) => p.includes("beta"))).toEqual([]);
  });

  it("with the switch on, it takes the early build, from that release's beta.yml", async () => {
    const a = app("0.1.24", [PREVIEW, ...OUT], true);
    expect(await a.look()).toBe("0.1.25-beta.1");
    expect(a.asked).toEqual(["/o/r/releases.atom", "/o/r/releases/download/v0.1.25-beta.1/beta.yml"]);
  });

  it("an early build that only carries latest.yml is still found", async () => {
    const a = app("0.1.24", [{ ...PREVIEW, files: ["latest.yml"] }, ...OUT], true);
    expect(await a.look()).toBe("0.1.25-beta.1");
    expect(a.asked.at(-1)).toBe("/o/r/releases/download/v0.1.25-beta.1/latest.yml");
  });

  it("with the switch on and no early build out, it takes the public release as before", async () => {
    const a = app("0.1.23", OUT, true);
    expect(await a.look()).toBe("0.1.24");
    const upToDate = app("0.1.24", OUT, true);
    expect(await upToDate.look()).toBeNull();
  });

  it("someone on an early build gets the next early build", async () => {
    const a = app("0.1.25-beta.1", [{ tag: "v0.1.25-beta.2", prerelease: true }, PREVIEW, ...OUT], true);
    expect(await a.look()).toBe("0.1.25-beta.2");
  });

  it("someone on an early build gets the public release of the same number", async () => {
    const a = app("0.1.25-beta.2", [{ tag: "v0.1.25" }, { tag: "v0.1.25-beta.2", prerelease: true }, PREVIEW, ...OUT], true);
    expect(await a.look()).toBe("0.1.25");
    expect(a.asked.at(-1)).toBe("/o/r/releases/download/v0.1.25/latest.yml");
  });

  it("and still gets it when GitHub lists the early build first", async () => {
    const a = app("0.1.25-beta.2", [{ tag: "v0.1.25-beta.2", prerelease: true }, { tag: "v0.1.25" }, ...OUT], true);
    expect(await a.look()).toBe("0.1.25");
    expect(a.asked).toContain("/o/r/releases/latest");
  });

  it("someone on an early build who turned the switch off waits for the public release", async () => {
    const waiting = app("0.1.25-beta.1", [{ tag: "v0.1.25-beta.2", prerelease: true }, PREVIEW, ...OUT], false);
    expect(await waiting.look()).toBeNull(); // not the next early build, and not back to 0.1.24
    expect(waiting.asked.filter((p) => p.includes("beta"))).toEqual([]);
    const out = app("0.1.25-beta.1", [{ tag: "v0.1.25" }, PREVIEW, ...OUT], false);
    expect(await out.look()).toBe("0.1.25");
  });

  it("nobody is ever taken back a version", async () => {
    const ahead = app("0.1.26-beta.1", [{ tag: "v0.1.25" }, { tag: "v0.1.25-beta.1", prerelease: true }], true);
    expect(await ahead.look()).toBeNull();
    ahead.state.early = false;
    expect(await ahead.look()).toBeNull();
    expect(ahead.updater.allowDowngrade).toBe(false);
  });

  it("a release that isn't a version, or is another kind of early build, is passed over", async () => {
    const a = app("0.1.24", [{ tag: "library-v2", prerelease: true }, { tag: "v0.1.25-alpha.1", prerelease: true }, PREVIEW, ...OUT], true);
    expect(await a.look()).toBe("0.1.25-beta.1");
    const none = app("0.1.24", [{ tag: "v0.1.25-rc.1", prerelease: true }, ...OUT], true);
    expect(await none.look()).toBeNull();
  });

  it("turning the switch on and off changes the very next look", async () => {
    const a = app("0.1.24", [PREVIEW, ...OUT], false);
    expect(await a.look()).toBeNull();
    a.state.early = true;
    expect(await a.look()).toBe("0.1.25-beta.1");
    a.state.early = false;
    expect(await a.look()).toBeNull();
    // Back on the public road: the list (for the notes), GitHub's "latest", and its latest.yml.
    expect(a.asked).toEqual(["/o/r/releases.atom", "/o/r/releases/latest", "/o/r/releases/download/v0.1.24/latest.yml"]);
  });

  it("the last word: an early build is refused with the switch off, even if the updater was left pointing at them", async () => {
    const a = app("0.1.24", [PREVIEW, ...OUT], false);
    aim(a.updater, true);
    const found = await a.updater.checkForUpdates();
    expect(found?.updateInfo.version).toBe("0.1.25-beta.1"); // it saw it
    expect(found?.isUpdateAvailable).toBe(false); // and did not take it
  });

  it("why the switch is always applied: left alone, an app on an early build takes pre-releases", () => {
    const a = app("0.1.25-beta.1", OUT, false);
    const untouched = new NsisUpdater({ provider: "github", owner: "o", repo: "r" }, { ...(a.updater as unknown as { app: object }).app } as never);
    expect(untouched.allowPrerelease).toBe(true);
    aim(untouched, false);
    expect(untouched.allowPrerelease).toBe(false);
  });
});
