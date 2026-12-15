// Updates without reinstalling: the installed app checks Pyxi's GitHub releases and downloads a
// new version quietly in the background (only the changed parts, thanks to the blockmap). The
// notch then offers "Update app", and Pyxi also installs it by itself once the PC has been idle
// for a few minutes and Pyxi isn't busy (talking, thinking, or running a job). Either way a small
// "Updating Pyxi" window shows the progress, and Pyxi opens again on its own.
// With "Get early builds" on in Settings, builds that are still being tested come the same way
// (earlyBuilds.ts says how they are chosen); with it off, only public releases ever do.
// Nothing happens in development, or without a release.
// What happened is written to .pyxi/updates.log in Pyxi's data folder, for support.
import { appendFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { app, ipcMain, powerMonitor } from "electron";
import electronUpdater, { type UpdateCheckResult } from "electron-updater";
import { guard, isEarlyBuild, lookForUpdate, shownVersion } from "./earlyBuilds";
import { scrubLine } from "./scrub";
import { goodMomentToUpdate } from "./updateTiming";
import { ASK_EVERY_MS, askWithdrawn } from "./withdrawn";

const { autoUpdater } = electronUpdater;
const EVERY = 4 * 60 * 60 * 1000; // check again every four hours while Pyxi is open
const LOOK_EVERY = 30 * 1000;
// A Mac only installs an update signed by the same Developer ID as the app (Squirrel.Mac), and
// the releases carry no latest-mac.yml yet. Turn on once Mac builds are signed and published.
const MAC_UPDATES = false;

function note(line: string): void {
  try {
    const dir = join(app.getPath("userData"), ".pyxi");
    mkdirSync(dir, { recursive: true });
    appendFileSync(join(dir, "updates.log"), `${new Date().toISOString()} ${scrubLine(line)}\n`);
  } catch {
    /* logging must never break updating */
  }
}

// "Get early builds" (Settings, kept in ui.json by index.ts).
let early = false;
// One look at a time: each one points the updater at early builds or away from them first.
let looking: Promise<unknown> = Promise.resolve();
function look(): Promise<UpdateCheckResult | null> {
  const next = looking.then(
    () => lookForUpdate(autoUpdater, early, note),
    () => lookForUpdate(autoUpdater, early, note),
  );
  looking = next.catch(() => undefined);
  return next;
}
/** Set by startUpdates: what to do when the switch is turned. */
let switched: () => void = () => {};

/** Settings turned "Get early builds" on or off. */
export function setEarlyBuilds(value: boolean): void {
  if (early === value) return;
  early = value;
  switched();
}

export function startUpdates(
  tell: (channel: string, ...args: unknown[]) => void,
  busy: () => Promise<boolean> = async () => false,
  earlyBuilds = false,
): void {
  early = earlyBuilds;
  if (!app.isPackaged) return;
  if (process.platform === "darwin" && !MAC_UPDATES) {
    note("automatic updates are off in this Mac build: it isn't signed yet (docs/MAC-PORT.md)");
    return;
  }
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true; // quitting Pyxi normally also applies a waiting update
  guard(autoUpdater, app.getVersion(), () => early);
  let installing = false;
  let watcher: NodeJS.Timeout | undefined;
  // This version was withdrawn by the founder (withdrawn.ts): the newest release is installed
  // as soon as it has downloaded, not at the next idle moment.
  let withdrawn = false;
  // The version that has downloaded and waits to be installed, if any.
  let ready: string | null = null;
  const install = (why: string) => {
    if (installing || ready === null) return;
    installing = true;
    clearInterval(watcher);
    note(`installing (${why})`);
    // Not silent: the installer shows its "Updating Pyxi" progress window, then opens Pyxi again
    // (resources/installer.nsh). The brain is stopped by before-quit.
    autoUpdater.quitAndInstall(false, true);
  };
  autoUpdater.on("checking-for-update", () =>
    note(`checking (this is ${app.getVersion()}${autoUpdater.allowPrerelease ? ", early builds too" : ""})`),
  );
  autoUpdater.on("update-not-available", () => note("up to date"));
  autoUpdater.on("update-available", (info) => note(`downloading ${info.version}`));
  autoUpdater.on("update-downloaded", (info) => {
    clearInterval(watcher);
    if (isEarlyBuild(info.version) && !early) {
      // The switch was turned off while it was downloading.
      note(`not taking ${info.version}: early builds are off`);
      ready = null;
      autoUpdater.autoInstallOnAppQuit = false;
      return;
    }
    note(`ready: ${info.version}`);
    ready = info.version;
    autoUpdater.autoInstallOnAppQuit = true;
    // The prompt says "Pyxi <version> is ready": an early build is named as one there.
    tell("update-ready", { version: shownVersion(info.version), early: isEarlyBuild(info.version) });
    if (withdrawn) {
      install("this version was withdrawn");
      return;
    }
    watcher = setInterval(async () => {
      if (await goodMomentToUpdate(powerMonitor.getSystemIdleTime(), busy)) install("idle");
    }, LOOK_EVERY);
  });
  autoUpdater.on("error", (err) => note(`error: ${err?.message ?? err}`));
  const check = () => void look().catch(() => undefined);
  setTimeout(check, 20_000); // after startup settles, not during it
  setInterval(check, EVERY);
  switched = () => {
    note(`early builds turned ${early ? "on" : "off"}`);
    if (!early && ready !== null && isEarlyBuild(ready)) {
      // An early build was waiting to be installed: it is let go, at idle and at quit alike.
      note(`not installing ${ready}: early builds are off`);
      clearInterval(watcher);
      ready = null;
      autoUpdater.autoInstallOnAppQuit = false;
    }
    if (!installing) check(); // on: fetch the early build now. Off: back to the public release.
  };
  const ask = async () => {
    if (withdrawn || !(await askWithdrawn(app.getVersion(), process.env.PYXI_CLOUD_URL))) return;
    withdrawn = true;
    note(`this version (${app.getVersion()}) was withdrawn: fetching the newest now`);
    if (ready !== null) install("this version was withdrawn");
    else check();
  };
  setTimeout(() => void ask(), 45_000);
  setInterval(() => void ask(), ASK_EVERY_MS);
  ipcMain.on("install-update", () => install("Update app"));
}

/** "Check for Updates…" from the tray: check now and say what came of it, in plain words. */
export async function checkNow(): Promise<string> {
  if (!app.isPackaged) return "Updates come with the installed app (this is the developer version).";
  try {
    const result = await look();
    if (!result?.isUpdateAvailable) return `You're up to date (Pyxi ${shownVersion(app.getVersion())}).`;
    return `Pyxi ${shownVersion(result.updateInfo.version)} is downloading. It installs by itself when you're away for a few minutes, or press Update app in the notch.`;
  } catch (err) {
    note(`check from the tray failed: ${(err as Error)?.message ?? err}`);
    return "Couldn't check for updates right now. Is the internet connection up?";
  }
}
