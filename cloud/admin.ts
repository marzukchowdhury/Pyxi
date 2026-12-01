// The founder's admin command for the server: stop devices at once (an incident, a leaked
// token, a tester who left), and look after accounts. Needs ADMIN_TOKEN, the same secret set in
// Vercel.
//
//   ADMIN_TOKEN=... node admin.ts revoke-all              every device that has joined so far
//   ADMIN_TOKEN=... node admin.ts revoke-user 0123456789abcdef
//   ADMIN_TOKEN=... node admin.ts revoke-code FIREFLY-ANNA
//   ADMIN_TOKEN=... node admin.ts restore-all | restore-user <id> | restore-code <CODE>
//
//   ADMIN_TOKEN=... node admin.ts account anna@example.com          plan, status, spend
//   ADMIN_TOKEN=... node admin.ts extend-trial anna@example.com 7   seven more days of trial
//   ADMIN_TOKEN=... node admin.ts revoke-account anna@example.com   off on every device
//   ADMIN_TOKEN=... node admin.ts restore-account anna@example.com  back on
//   ADMIN_TOKEN=... node admin.ts erase-account anna@example.com    remove their details
//   ADMIN_TOKEN=... node admin.ts grant-mail anna@example.com       let them connect Gmail too
//   ADMIN_TOKEN=... node admin.ts revoke-mail anna@example.com      take that back
//   ADMIN_TOKEN=... node admin.ts set-allowance anna@example.com 5  let them spend up to $5 (0: back to the plan's)
//
//   ADMIN_TOKEN=... node admin.ts signups                  who has signed up: totals, the funnel for the last 30 days, and the fifty newest
//   ADMIN_TOKEN=... node admin.ts signups 2026-12-01 2026-12-31   the same, with the funnel for accounts made between those days
//
//   ADMIN_TOKEN=... node admin.ts switches                 what is paused or blocked now
//   ADMIN_TOKEN=... node admin.ts pause                    stop every reply (an incident); "pause <sentence>" says it your way
//   ADMIN_TOKEN=... node admin.ts resume                   start again
//   ADMIN_TOKEN=... node admin.ts block-version 0.1.23     a release gone wrong: refused, and it updates itself at once
//   ADMIN_TOKEN=... node admin.ts unblock-version 0.1.23
//
// PYXI_BETA_URL picks the server (default https://api.heypyxi.com). The secret is sent only
// in the Authorization header, never printed.
import { pathToFileURL } from "node:url";

export const USAGE =
  "usage: node admin.ts revoke-all | revoke-user <id> | revoke-code <CODE> | restore-all | restore-user <id> | restore-code <CODE>\n" +
  "       node admin.ts account <email> | extend-trial <email> <days> | revoke-account <email> | restore-account <email> | erase-account <email>\n" +
  "       node admin.ts grant-mail <email> | revoke-mail <email> | set-allowance <email> <usd>\n" +
  "       node admin.ts signups [from YYYY-MM-DD] [to YYYY-MM-DD]\n" +
  "       node admin.ts switches | pause [sentence] | resume | block-version <version> | unblock-version <version>";

/** The switch route's body for a command, or null if the command isn't one. */
export function switchBodyFor(command: string, arg = ""): Record<string, unknown> | null {
  const what = arg.trim();
  switch (command) {
    case "switches":
      return {};
    case "pause":
      return { pause: what || true };
    case "resume":
      return { pause: false };
    case "block-version":
    case "unblock-version":
      // A release ("0.1.23") or an early build of one ("0.1.23-beta.1"), as the server takes them.
      return /^v?\d{1,4}\.\d{1,4}\.\d{1,4}(-beta\.\d{1,4})?$/i.test(what) ? { [command.replace("-", "_")]: what } : null;
    default:
      return null;
  }
}

/** The revoke route's body for a command, or null if the command isn't one. */
export function bodyFor(command: string, arg = ""): Record<string, unknown> | null {
  const [verb, what] = command.split("-");
  if ((verb !== "revoke" && verb !== "restore") || !["all", "user", "code"].includes(what)) return null;
  if (what !== "all" && !arg.trim()) return null;
  const body: Record<string, unknown> = what === "all" ? { all: true } : { [what]: arg.trim() };
  if (verb === "restore") body.restore = true;
  return body;
}

/** The account route's body for a command, or null if the command isn't one. */
export function accountBodyFor(command: string, email = "", extra = ""): Record<string, unknown> | null {
  const who = email.trim();
  if (!who.includes("@")) return null;
  switch (command) {
    case "account":
      return { email: who };
    case "extend-trial": {
      const days = Number(extra);
      return Number.isInteger(days) && days >= 1 && days <= 365 ? { email: who, extend_trial_days: days } : null;
    }
    case "revoke-account":
      return { email: who, revoke: true };
    case "restore-account":
      return { email: who, restore: true };
    case "erase-account":
      return { email: who, erase: true };
    case "grant-mail":
      return { email: who, mail_access: true };
    case "revoke-mail":
      return { email: who, mail_access: false };
    case "set-allowance": {
      const usd = Number(extra);
      return extra.trim() !== "" && Number.isFinite(usd) && usd >= 0 && usd <= 50 ? { email: who, allowance_usd: usd } : null;
    }
    default:
      return null;
  }
}

/** The account route's body for "signups": on its own, or with the two days the funnel covers
 * (one day alone is where it starts; it then runs to today). Null if a day isn't a date. */
export function signupsBodyFor(from = "", to = ""): Record<string, unknown> | null {
  const day = (v: string) => /^\d{4}-\d\d-\d\d$/.test(v) && !Number.isNaN(Date.parse(v));
  if ((from && !day(from)) || (to && !day(to))) return null;
  return { signups: true, ...(from ? { from } : {}), ...(to ? { to } : {}) };
}

export async function run(
  argv: string[],
  env: Record<string, string | undefined>,
  fetchImpl: typeof fetch = fetch,
  out: (line: string) => void = console.log,
): Promise<number> {
  const [command = "", arg = "", extra = ""] = argv;
  const account = command === "signups" ? signupsBodyFor(arg, extra) : accountBodyFor(command, arg, extra);
  const flip = account ? null : switchBodyFor(command, command === "pause" ? argv.slice(1).join(" ") : arg);
  const body = account ?? flip ?? bodyFor(command, arg);
  if (!body) {
    out(USAGE);
    return 2;
  }
  const token = env.ADMIN_TOKEN ?? "";
  if (!token) {
    out("Set ADMIN_TOKEN first (the same secret as in Vercel).");
    return 2;
  }
  const url = (env.PYXI_BETA_URL ?? "https://api.heypyxi.com").replace(/\/$/, "");
  const res = await fetchImpl(`${url}/api/admin/${account ? "account" : flip ? "switch" : "revoke"}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  out(`${res.status} ${await res.text()}`);
  return res.ok ? 0 : 1;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  process.exit(await run(process.argv.slice(2), process.env));
}
