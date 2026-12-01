// A release gone wrong: the founder puts its version on the server's list (cloud/admin.ts
// "block-version"), and an app that finds its own version there fetches the newest release and
// installs it without waiting to be asked. The server refuses that version's model calls in
// the meantime, so there is nothing to interrupt.

export const SERVER = "https://api.heypyxi.com";
export const ASK_EVERY_MS = 30 * 60 * 1000;

/** Where to ask. Only an https address is ever used; anything else falls back to Pyxi's own. */
export function serverUrl(env: string | undefined): string {
  try {
    const url = new URL((env ?? "").trim() || SERVER);
    return url.protocol === "https:" && !url.username && !url.password ? url.origin : SERVER;
  } catch {
    return SERVER;
  }
}

/** Is `version` on the list in the server's /api/config answer? Anything unexpected is "no":
 * a broken or odd answer must never make the app reinstall itself. */
export function isWithdrawn(body: unknown, version: string): boolean {
  if (!body || typeof body !== "object") return false;
  const list = (body as { blocked_versions?: unknown }).blocked_versions;
  if (!Array.isArray(list) || list.length > 100) return false;
  const mine = version.trim().replace(/^v/i, "");
  // A public version, or an early build (0.1.25-beta.1). The whole string must be on the list:
  // withdrawing 0.1.25 does not withdraw its early builds, nor the other way round.
  if (!/^\d+\.\d+\.\d+(-beta\.\d+)?$/.test(mine)) return false;
  return list.some((v) => typeof v === "string" && v.trim().replace(/^v/i, "") === mine);
}

/** Ask the server once. False when it can't be reached or answers anything but the list. */
export async function askWithdrawn(version: string, env: string | undefined, fetchImpl: typeof fetch = fetch): Promise<boolean> {
  try {
    const res = await fetchImpl(`${serverUrl(env)}/api/config`, { signal: AbortSignal.timeout(8000) });
    if (!res.ok) return false;
    return isWithdrawn(await res.json(), version);
  } catch {
    return false;
  }
}
