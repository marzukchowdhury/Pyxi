// Early builds: fixes that are still being tested, for the people who turned on "Get early
// builds" in Settings. An early build is published as a GitHub pre-release with a version like
// 0.1.25-beta.1 (scripts/release.py --preview). Kept apart from updates.ts (Electron) so it's
// easy to test: earlyBuilds.test.ts runs this against the real electron-updater.
//
// How electron-updater's GitHub provider chooses (node_modules/electron-updater/out/providers/
// GitHubProvider.js, read at 6.8.11):
// - allowPrerelease false: it asks github.com/<repo>/releases/latest for the tag, which GitHub
//   never points at a pre-release, and reads latest.yml there. An early build is invisible.
// - allowPrerelease true with the channel "beta": it reads github.com/<repo>/releases.atom
//   (newest first, pre-releases included) and takes the first entry whose tag is a public
//   version or a -beta one. It asks that release for beta.yml, then for latest.yml.
// - Whatever it found is only taken when it is newer than this app (allowDowngrade false).
// The word must be "beta": with any other word in its own version, the provider would only
// ever look at releases carrying that same word, and never find the next public release.
import type { AppUpdater, UpdateCheckResult } from "electron-updater";

/** The part of electron-updater this needs. */
export type Updater = Pick<AppUpdater, "allowPrerelease" | "allowDowngrade" | "channel" | "isUpdateSupported" | "checkForUpdates">;

export interface Version {
  major: number;
  minor: number;
  patch: number;
  /** The early build's number (0.1.25-beta.2 is 2); null for a public release. */
  early: number | null;
}

/** "0.1.25" or "0.1.25-beta.2" (a leading v is fine). Anything else is null. */
export function parseVersion(raw: string): Version | null {
  const m = /^v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-beta\.(\d{1,6}))?$/.exec(String(raw ?? "").trim());
  if (!m) return null;
  return { major: +m[1], minor: +m[2], patch: +m[3], early: m[4] === undefined ? null : +m[4] };
}

/** Below zero when a is older than b, above when newer. An early build is older than the
 * public release of the same number: 0.1.24 < 0.1.25-beta.1 < 0.1.25-beta.2 < 0.1.25. */
export function compareVersions(a: Version, b: Version): number {
  return (
    a.major - b.major ||
    a.minor - b.minor ||
    a.patch - b.patch ||
    (a.early === null ? (b.early === null ? 0 : 1) : b.early === null ? -1 : a.early - b.early)
  );
}

/** Is this version anything but a plain public release? Told by the hyphen, so that an odd
 * version is treated as an early build (and refused with the switch off), never as public. */
export function isEarlyBuild(version: string): boolean {
  return String(version ?? "").includes("-");
}

/** May this app take the version it was offered? Never an early build with the switch off,
 * never an early build of a kind this app doesn't know, and never the same or an older one. */
export function mayTake(current: string, offered: string, early: boolean): boolean {
  const theirs = parseVersion(offered);
  if (isEarlyBuild(offered) && (!early || !theirs)) return false;
  const mine = parseVersion(current);
  if (mine && theirs && compareVersions(theirs, mine) <= 0) return false;
  return true;
}

/** The version in words, for the update prompt: "0.1.25", or "0.1.25 early build 2". */
export function shownVersion(version: string): string {
  const v = parseVersion(version);
  if (!v || v.early === null) return version;
  return `${v.major}.${v.minor}.${v.patch} early build ${v.early}`;
}

/** The saved setting (ui.json), made into one that can be trusted: on only when it says true. */
export function earlyBuildsPref(raw: unknown): boolean {
  return raw === true;
}

/** Point the updater at early builds too, or at public releases only. */
export function aim(updater: Updater, early: boolean): void {
  updater.allowPrerelease = early;
  // An app that never had the switch on keeps the channel it always had (none: latest.yml).
  if (early) updater.channel = "beta";
  else if (updater.channel != null) updater.channel = "latest";
  updater.allowDowngrade = false; // setting the channel turns it on: Pyxi never goes back a version
}

/** The last word on every update electron-updater finds, whatever it was pointed at. */
export function guard(updater: Updater, current: string, early: () => boolean): void {
  const before = updater.isUpdateSupported;
  updater.isUpdateSupported = async (info) => mayTake(current, info.version, early()) && (await before(info));
}

/** One look for an update. With the switch on: the early builds first, and when there is
 * nothing newer there (or that look failed), the public release, so that nobody on an early
 * build misses it. With it off: the public release only. */
export async function lookForUpdate(
  updater: Updater,
  early: boolean,
  said: (line: string) => void = () => {},
): Promise<UpdateCheckResult | null> {
  if (early) {
    aim(updater, true);
    try {
      const found = await updater.checkForUpdates();
      if (found?.isUpdateAvailable) return found;
    } catch (err) {
      said(`couldn't look at the early builds: ${(err as Error)?.message ?? err}`);
    }
  }
  aim(updater, false);
  return updater.checkForUpdates();
}
