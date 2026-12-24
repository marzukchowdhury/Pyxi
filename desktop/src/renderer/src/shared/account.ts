/**
 * The Pyxi account as the windows know it: what the brain last said (one `account` event,
 * pyxi/account.py), how the last thing they tried went, and whether the plan picker is open.
 * Settings draws it (panel/Account.tsx); the notch's cards and the tour read it too.
 *
 * The words here are plain functions, so they can be tested without a screen (account.test.ts).
 */
import { create } from "zustand";
import type { AccountEvent, AccountState, ClientMessage, PaidPlan } from "./protocol";
import { brain } from "./socket";

export interface AccountNote {
  ok: boolean;
  text: string;
  /** What to send again when "Try again" is pressed. */
  retry: ClientMessage | null;
}

interface AccountStore {
  account: AccountState | null;
  note: AccountNote | null;
  /** The plan picker is open (Settings; "Choose a plan" on a card opens it too). */
  picking: boolean;
}

export const useAccount = create<AccountStore>(() => ({ account: null, note: null, picking: false }));

/** What they last asked for, so "Try again" can ask for exactly that. */
let last: ClientMessage | null = null;
export function ask(msg: ClientMessage): void {
  last = msg;
  useAccount.setState({ note: null });
  brain.send(msg);
}

/** Open the plans (from a card's "Choose a plan" or "See plans", or from Settings). */
export function showPlans(open = true): void {
  useAccount.setState({ picking: open, note: null });
}

/** What an `account` event changes in the store. */
export function taken(e: AccountEvent, before: Pick<AccountStore, "account" | "note"> = useAccount.getState()): Partial<AccountStore> {
  const next: Partial<AccountStore> = { account: e.account };
  if (e.what === "config") return next; // only what the server offers: nothing to say
  if (e.message) next.note = { ok: !!e.ok, text: e.message, retry: e.retry ? last : null };
  else if (e.what && e.cancelled) next.note = null;
  // Good news about a plan that has since changed is no longer true. Live: a cancelled plan
  // read "Your plan has ended" with "You're on the Starter plan now" still under it.
  else if (before.note?.ok && before.account && (before.account.plan !== e.account?.plan || before.account.status !== e.account?.status)) next.note = null;
  if (e.pick) next.picking = true;
  // The plan is theirs now (they paid in the browser): the picker has done its work.
  if (e.what === "plan" && e.ok) next.picking = false;
  if (e.what === "checkout" && e.ok) next.picking = false;
  return next;
}

brain.on((e) => {
  if (e.type === "hello" && e.account) {
    useAccount.setState({ account: e.account });
    brain.send({ type: "account", action: "get" }); // the plan and the allowance, from the server
  } else if (e.type === "account") useAccount.setState(taken(e));
  // A turn or a job just spent some of the allowance (the brain asks the server at most twice a minute).
  else if ((e.type === "turn_done" || e.type === "job_ready") && useAccount.getState().account?.signed_in) brain.send({ type: "account", action: "refresh" });
});

// Back from paying in the browser: ask at once, so the plan unlocks without waiting.
if (typeof window !== "undefined")
  window.addEventListener("focus", () => {
    if (useAccount.getState().account?.signed_in) brain.send({ type: "account", action: "refresh" });
  });

// ---------------------------------------------------------------------------- the words
/** The plans and prices, as on the website's pricing page. `includes` says what each has, in
 * the same words the website's plan cards use. */
export interface Plan {
  id: PaidPlan;
  name: string;
  for: string;
  month: number;
  year: number;
  includes: string[];
}
export const PLANS: Plan[] = [
  { id: "starter", name: "Starter", for: "For the odd question and a few errands.", month: 9, year: 90,
    includes: ["The smallest monthly allowance", "Answers about your screen, shown where to click", "Spoken answers in Google's voices, with cards", "Teammates doing jobs in the background", "A taste of each Pro feature, once"] },
  { id: "pro", name: "Pro", for: "Everything Pyxi does, through the working day.", month: 19, year: 180,
    includes: ["A monthly allowance a little over twice Starter's", "Everything in Starter", "3D models built for you", "Routines, and integrations beyond Google"] },
  { id: "max", name: "Max", for: "For handing Pyxi real work, all day.", month: 49, year: 468,
    includes: ["The biggest monthly allowance, about five times Starter's", "Everything in Pro"] },
];

/** "$7.50", "$15": cents only when there are some. */
export function dollars(amount: number): string {
  return `$${Number.isInteger(amount) ? amount : amount.toFixed(2)}`;
}

/** What a month comes to: the monthly price, or a twelfth of the yearly one. */
export function perMonth(plan: Plan, yearly: boolean): number {
  return yearly ? plan.year / 12 : plan.month;
}

/** "$19 a month"; by the year it reads as a monthly figure too: "$15 a month, billed yearly". */
export function price(plan: Plan, yearly: boolean): string {
  return yearly ? `${dollars(perMonth(plan, true))} a month, billed yearly` : `${dollars(plan.month)} a month`;
}

/** Does the plan picker open on yearly prices? Yes, as the website's pricing page does, unless
 * they pressed a plan on the website with monthly showing: then it opens as they left it. */
export function opensYearly(account: { picked?: { yearly: boolean } | null } | null | undefined): boolean {
  return account?.picked ? account.picked.yearly !== false : true;
}

/** What a year costs less than twelve months, in dollars: 48. */
export function yearlySaving(plan: Plan): number {
  return plan.month * 12 - plan.year;
}

/** The price as the plan picker draws it, the way the website's pricing page does: the monthly
 * figure large, what paying by the year saves a month beside it, and the other way to pay
 * under it. Every figure is worked out from the two real prices. */
export function priceParts(plan: Plan, yearly: boolean): { figure: string; per: string; save: string; under: string } {
  const byYear = dollars(perMonth(plan, true));
  if (!yearly) return { figure: dollars(plan.month), per: "a month", save: "", under: `or ${byYear} a month, billed yearly` };
  return { figure: byYear, per: "a month", save: `save ${dollars(plan.month - plan.year / 12)} a month`, under: `${dollars(plan.year)} billed yearly. By the month it is ${dollars(plan.month)}` };
}

/** The small label beside a plan in the picker: the one they pressed on the website; else Pro
 * says what it is, the plan with all of Pyxi in it (the website's own badge for it). */
export function planTag(id: PaidPlan, a: Pick<AccountState, "picked"> | null): string {
  if (a?.picked?.plan === id) return "Your pick";
  return id === "pro" ? "All of Pyxi" : "";
}

/** The row the eye should land on: their pick when there is one, else Pro. */
export function planLit(id: PaidPlan, a: Pick<AccountState, "picked"> | null): boolean {
  return a?.picked ? a.picked.plan === id : id === "pro";
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** "2026-12-01T00:00:00Z" as "1 December", the way the server writes dates ("" for none). In UTC, as it counts. */
export function friendlyDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

const NAMES: Record<string, string> = { starter: "Starter", pro: "Pro", max: "Max" };

const DAY_MS = 86_400_000;

/** The days of the trial still to go, counted the way people count them: any part of a day is
 * a day, so a 7-day trial has 7 left on day one and 1 on its last day. Worked out from when
 * the trial ends. (The server's own count is of whole days still to come, one fewer: 6 on day
 * one and 0 on the last day. It is used only when the end time is missing.) */
export function trialDaysLeft(a: { trial_ends_at?: string | null; days_left: number | null }, now: number = Date.now()): number | null {
  const ends = a.trial_ends_at ? new Date(a.trial_ends_at).getTime() : Number.NaN;
  if (!Number.isNaN(ends)) return Math.max(0, Math.ceil((ends - now) / DAY_MS));
  return a.days_left === null ? null : Math.max(0, a.days_left) + 1;
}

/** "7-day trial, 7 days left" on day one, "7-day trial, ends today" on the last day (Settings). */
export function trialLine(a: Pick<AccountState, "status" | "days_left"> & { trial_ends_at?: string | null }, now: number = Date.now()): string {
  if (a.status !== "trial") return "";
  const days = trialDaysLeft(a, now);
  if (days === null) return "7-day trial";
  if (days > 7) return `Trial, ${days} days left`; // made longer for them: not "7-day trial, 342 days left"
  return days <= 1 ? "7-day trial, ends today" : `7-day trial, ${days} days left`;
}

/** The plan in one line: the trial and its days, the plan and when it renews or ends. */
export function planLine(a: AccountState, now: number = Date.now()): string {
  if (a.status === "trial") return trialLine(a, now);
  const name = a.plan ? NAMES[a.plan] : undefined;
  const when = friendlyDate(a.renews_at);
  if (a.status === "ended" || !name) return a.trial_ends_at ? "Your trial has ended" : "Your plan has ended"; // the server drops the trial date once they have paid
  if (a.status === "past_due") return `${name} plan. Your last payment didn't go through`;
  if (a.cancels) return `${name} plan${when ? `, ends on ${when}` : ""}`;
  return `${name} plan${when ? `, renews on ${when}` : ""}`;
}

/** How much of the month's allowance is used, 0 to 100 (null: nothing to show). */
export function allowanceShare(a: AccountState): number | null {
  const al = a.allowance;
  if (!al || !(al.limit_usd > 0)) return null;
  return Math.max(0, Math.min(100, Math.round((al.used_usd / al.limit_usd) * 100)));
}

/** "42 percent used. Resets on 1 December." */
export function allowanceLine(a: AccountState): string {
  const share = allowanceShare(a);
  if (share === null) return "";
  const resets = friendlyDate(a.allowance?.resets_at);
  // The trial's allowance is for the whole trial: there is no month to wait for.
  return `${share} percent used${a.status !== "trial" && resets ? `. Resets on ${resets}` : ""}.`;
}

/** Do they have a paid plan to change or manage (on Stripe's own page)? */
export function hasPlan(a: AccountState): boolean {
  return (a.status === "active" || a.status === "past_due") && !!a.plan && a.plan in NAMES;
}

/** The buttons a card's actions stand for (overlay/Notch.tsx): the label, and what it does. */
export type CardButton = { label: string; does: "plans" | "portal" | "sign_in" };
export const CARD_BUTTONS: Record<string, CardButton> = {
  choose_plan: { label: "Choose a plan", does: "plans" },
  see_plans: { label: "See plans", does: "plans" },
  update_card: { label: "Update card", does: "portal" },
  pyxi_sign_in: { label: "Sign in", does: "sign_in" },
};
export function cardButton(actions: string[]): CardButton | null {
  const found = actions.find((a) => a in CARD_BUTTONS);
  return found ? CARD_BUTTONS[found] : null;
}
