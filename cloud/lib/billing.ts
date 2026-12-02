// Paying for a plan: a Stripe Checkout page to start, Stripe's own portal to change or cancel,
// and the webhook through which Stripe tells the server what a subscription's state is.
//
// The plan an account is on only ever comes from Stripe: on every webhook the server asks Stripe
// for the subscription as it is now and writes that down. So the order events arrive in doesn't
// matter, a replayed event changes nothing, and nothing in a request can raise a plan.

import { alert } from "./alert.js";
import { type AccountRecord, WORDS, accountOf, saveAccount, standing } from "./accounts.js";
import { type Config, PAID_PLANS, type PaidPlan, identify } from "./beta.js";
import type { Store } from "./store.js";
import { type Stripe, type Subscription, stripeFromKey, validStripeSignature } from "./stripe.js";
import { mark } from "./tastes.js";
import { fail, json, overLimit, tooMany } from "./util.js";

const EVENT_TTL = 7 * 86400; // Stripe retries an event for up to three days

/** Plans are open only when the server can both charge and hear back from Stripe. */
export const billingOn = (cfg: Config) => Boolean(cfg.stripeKey && cfg.stripeWebhookSecret);

export function stripeFromConfig(cfg: Config): Stripe | null {
  return billingOn(cfg) ? stripeFromKey(cfg.stripeKey, fetch, cfg.automaticTax) : null;
}

/** Which plan a Stripe price id is, monthly or yearly; null for a price that isn't Pyxi's. */
export function planOfPrice(cfg: Config, price: string): PaidPlan | null {
  for (const plan of PAID_PLANS) if (price && (cfg.prices[plan] === price || cfg.prices[`${plan}_yearly`] === price)) return plan;
  return null;
}

/** The signed-in account for a billing request, or the answer to send instead. */
async function payer(store: Store, cfg: Config, req: Request): Promise<AccountRecord | Response> {
  const wait = await overLimit(store, "bill", req, cfg.billingPerIpPerHour);
  if (wait) return tooMany(wait);
  const who = await identify(store, req, cfg);
  if (!who) return fail(401, "not_signed_in", WORDS.not_signed_in);
  if (!who.account) return fail(403, "sign_in_needed", "Sign in with Google to choose a plan.");
  return who.account;
}

/** POST /api/billing/checkout (Bearer) {"plan", "yearly"} -> {"url"}: a Stripe Checkout page for
 * the caller's own account. The request picks only which of the six prices; where Stripe sends
 * the person afterwards is always the site (SITE_URL), never an address from the request. */
export async function checkout(store: Store, cfg: Config, req: Request, stripe: Stripe | null): Promise<Response> {
  const acct = await payer(store, cfg, req);
  if (acct instanceof Response) return acct;
  const body = (await req.json().catch(() => null)) as { plan?: unknown; yearly?: unknown } | null;
  const plan = PAID_PLANS.find((p) => p === body?.plan);
  if (!plan) return fail(400, "bad_plan", "Choose Starter, Pro or Max.");
  const price = cfg.prices[body?.yearly === true ? `${plan}_yearly` : plan];
  if (!stripe || !billingOn(cfg) || !price) return fail(503, "billing_off", WORDS.billing_off);
  if (["active", "past_due"].includes(standing(acct, cfg).status))
    return fail(409, "already_subscribed", "You already have a Pyxi plan. Open your plan page to change it.");
  try {
    let customer = acct.customer;
    if (!customer) {
      customer = await stripe.createCustomer(acct.email);
      // Written before the checkout page exists, so Stripe's first event already finds the account.
      await store.set(`cus:${customer}`, acct.sub);
      const latest = (await accountOf(store, acct.sub)) ?? acct;
      await saveAccount(store, { ...latest, customer });
    }
    const url = await stripe.createCheckout({
      customer,
      price,
      successUrl: `${cfg.siteUrl}/welcome`,
      cancelUrl: `${cfg.siteUrl}/billing-cancelled`,
    });
    await mark(store, acct.sub, { checkout: true }); // the founder's funnel: a day stamp, once
    return json({ url });
  } catch {
    return fail(502, "billing_trouble", "The payment page didn't open. Try again in a moment.");
  }
}

/** POST /api/billing/portal (Bearer) -> {"url"}: Stripe's own page for the caller's account. */
export async function portal(store: Store, cfg: Config, req: Request, stripe: Stripe | null): Promise<Response> {
  const acct = await payer(store, cfg, req);
  if (acct instanceof Response) return acct;
  if (!stripe || !billingOn(cfg)) return fail(503, "billing_off", WORDS.billing_off);
  if (!acct.customer || !acct.subscription) return fail(409, "no_subscription", "You don't have a plan yet. Choose one first.");
  try {
    return json({ url: await stripe.createPortal(acct.customer, `${cfg.siteUrl}/welcome`) });
  } catch {
    return fail(502, "billing_trouble", "Your plan page didn't open. Try again in a moment.");
  }
}

const idOf = (v: unknown): string =>
  typeof v === "string" ? v : v && typeof v === "object" && typeof (v as { id?: unknown }).id === "string" ? (v as { id: string }).id : "";

/** The subscription a Stripe event is about ("" if it isn't about one we follow). */
export function subscriptionOfEvent(event: { type?: unknown; data?: { object?: Record<string, unknown> } }): string {
  const obj = event.data?.object ?? {};
  switch (event.type) {
    case "checkout.session.completed":
      return obj.mode === "subscription" ? idOf(obj.subscription) : "";
    case "customer.subscription.created":
    case "customer.subscription.updated":
    case "customer.subscription.deleted":
      return idOf(obj.id);
    case "invoice.paid":
    case "invoice.payment_succeeded":
    case "invoice.payment_failed": {
      const parent = obj.parent as { subscription_details?: { subscription?: unknown } } | undefined;
      return idOf(obj.subscription) || idOf(parent?.subscription_details?.subscription);
    }
    default:
      return "";
  }
}

const LIVE = new Set(["active", "trialing", "past_due", "unpaid"]);
const DEAD = new Set(["canceled", "incomplete_expired", "paused"]);

/** Write Stripe's present state of a subscription onto the account. Returns the account to
 * save, null if nothing changes, or "unknown_price" if the subscription isn't for a Pyxi plan. */
export function applySubscription(cfg: Config, acct: AccountRecord, sub: Subscription, now = Date.now()): AccountRecord | null | "unknown_price" {
  if (LIVE.has(sub.status)) {
    const plan = planOfPrice(cfg, sub.price);
    if (!plan) return "unknown_price";
    const paid = sub.status === "active" || sub.status === "trialing";
    return {
      ...acct,
      subscription: sub.id,
      plan,
      status: paid ? "active" : "past_due",
      period_end: sub.periodEnd,
      cancels: sub.cancels,
      past_due_since: paid ? 0 : (acct.subscription === sub.id && acct.past_due_since) || now,
    };
  }
  // Ended: only if it is the subscription the account is on now. A late event about an older
  // subscription must not end a newer one, or a trial the founder has since extended.
  if (DEAD.has(sub.status) && acct.subscription === sub.id && (acct.status === "active" || acct.status === "past_due"))
    return { ...acct, plan: "none", status: "ended", cancels: false, past_due_since: 0 };
  return null; // "incomplete" (first payment not finished) grants nothing
}

/** For the founder's funnel: the day an account's first plan started, and which plan. */
async function markPaid(store: Store, acct: AccountRecord): Promise<void> {
  if (acct.status === "active" && acct.plan !== "trial" && acct.plan !== "none") await mark(store, acct.sub, { paid: acct.plan });
}

const RECONCILE_S = 300; // at most one look at Stripe per account in five minutes

/** Ask Stripe where an account's subscription stands, when what the server has written down
 * may be out of date: the paid period has run out with no word of a renewal, a payment was
 * failing, or there is a Stripe customer and no plan (they may have just paid, and the event
 * that says so is late or lost). The webhook is how the server normally hears; this is for
 * when it didn't, so that someone who has paid is never refused over a missed event.
 *
 * Only ever reads Stripe's own record for the account's own customer, and writes what it finds
 * the same way the webhook does. Stripe out of reach changes nothing. Returns the account as
 * it now is. */
export async function reconcile(store: Store, cfg: Config, acct: AccountRecord, stripe: Stripe | null, now = Date.now()): Promise<AccountRecord> {
  if (!stripe || !billingOn(cfg) || acct.erased || !acct.customer) return acct;
  const onPlan = acct.status === "active" || acct.status === "past_due";
  const due = acct.status === "past_due" || (acct.status === "active" && acct.period_end > 0 && now > acct.period_end) || !onPlan;
  if (!due) return acct;
  const key = `recon:${acct.sub}`;
  if ((await store.get(key)) !== null) return acct;
  await store.set(key, "1", RECONCILE_S);
  try {
    let found: Subscription | null | undefined;
    if (onPlan && acct.subscription) {
      found = (await stripe.getSubscription(acct.subscription)) ?? { id: acct.subscription, customer: acct.customer, status: "canceled", price: "", periodEnd: 0, cancels: false };
    } else {
      const theirs = (await stripe.listSubscriptions(acct.customer)).filter((s) => s.customer === acct.customer);
      found = theirs.find((s) => LIVE.has(s.status)); // a running one, if there is one
    }
    if (!found || found.customer !== acct.customer) return acct;
    const next = applySubscription(cfg, acct, found, now);
    if (next && next !== "unknown_price") {
      await saveAccount(store, next);
      await markPaid(store, next);
      return next;
    }
  } catch {
    // Stripe couldn't be reached: the account stays as it was, and the next look tries again.
  }
  return acct;
}

const DAY_MS = 86_400_000;

/** Money that came back out: a charge refunded in full, or one the cardholder disputed with
 * their bank. The plan that charge paid for ends now, and the subscription is cancelled at
 * Stripe so it is never charged again. (Before this, a refund left the plan running until the
 * founder remembered to cancel it by hand, and a chargeback left it running for the month.)
 *
 * A part refund changes nothing: that is the founder giving something back, not ending a plan.
 * Nor does a charge from before the period now being paid for: a late refund of an old
 * payment must not end a plan bought since.
 *
 * Returns "retry" when Stripe couldn't be asked (Stripe then sends the event again), the Stripe
 * customer whose plan ended, or "" when there was nothing to do. */
export async function moneyBack(
  store: Store,
  event: { type?: unknown; data?: { object?: Record<string, unknown> } },
  stripe: Stripe,
): Promise<string> {
  const obj = event.data?.object ?? {};
  let customer = "";
  let created = 0;
  try {
    if (event.type === "charge.refunded") {
      if (obj.refunded !== true) return ""; // only part of it went back
      customer = idOf(obj.customer);
      created = Number(obj.created ?? 0) * 1000;
    } else if (event.type === "charge.dispute.created") {
      const charge = await stripe.getCharge(idOf(obj.charge));
      if (!charge) return "";
      ({ customer, created } = charge);
    } else return "";
    const owner = customer ? await store.get(`cus:${customer}`) : null;
    const acct = owner ? await accountOf(store, owner) : null;
    if (!acct || acct.erased || !acct.subscription || acct.customer !== customer) return "";
    if (acct.status !== "active" && acct.status !== "past_due") return "";
    const sub = await stripe.getSubscription(acct.subscription);
    if (sub) {
      if (sub.customer !== customer) return "";
      if (sub.periodStart && created && created < sub.periodStart - DAY_MS) return ""; // an older payment
      if (!DEAD.has(sub.status)) await stripe.cancelSubscription(sub.id);
    }
    const latest = (await accountOf(store, acct.sub)) ?? acct;
    await saveAccount(store, { ...latest, plan: "none", status: "ended", cancels: false, past_due_since: 0 });
    return customer;
  } catch {
    return "retry";
  }
}

/** POST /api/billing/webhook: Stripe's events. The signature is checked over the raw bytes of
 * the body before anything is read from it. An event seen before answers at once. */
export async function webhook(store: Store, cfg: Config, req: Request, stripe: Stripe | null, fetchImpl: typeof fetch = fetch): Promise<Response> {
  if (!stripe || !billingOn(cfg)) return fail(503, "billing_off", WORDS.billing_off);
  const raw = new Uint8Array(await req.arrayBuffer());
  if (!(await validStripeSignature(raw, req.headers.get("stripe-signature"), cfg.stripeWebhookSecret)))
    return fail(400, "bad_signature", "The signature didn't match.");
  let event: { id?: unknown; type?: unknown; data?: { object?: Record<string, unknown> } };
  try {
    event = JSON.parse(new TextDecoder().decode(raw));
  } catch {
    return fail(400, "bad_event", "The event couldn't be read.");
  }
  const id = typeof event?.id === "string" && /^[\w-]{1,255}$/.test(event.id) ? event.id : "";
  if (!id) return fail(400, "bad_event", "The event couldn't be read.");
  if ((await store.get(`evt:${id}`)) !== null) return json({ received: true }); // a replay

  const subId = subscriptionOfEvent(event);
  if (subId) {
    let sub: Subscription | null;
    try {
      sub = await stripe.getSubscription(subId);
    } catch {
      return fail(500, "try_again", "Stripe couldn't be reached."); // Stripe sends the event again
    }
    // Gone from Stripe altogether counts as ended. The customer then comes from the (signed) event.
    const customer = sub?.customer || idOf(event.data?.object?.customer);
    sub ??= { id: subId, customer, status: "canceled", price: "", periodEnd: 0, cancels: false };
    const owner = customer ? await store.get(`cus:${customer}`) : null;
    const acct = owner ? await accountOf(store, owner) : null;
    if (acct && !acct.erased) {
      const next = applySubscription(cfg, acct, sub);
      if (next === "unknown_price") {
        await alert(store, cfg.alertUrl, "unknown_price", "a subscription has a price that isn't one of the six set for Pyxi. Whoever paid has no plan until the STRIPE_PRICE settings are put right.", 3600, fetchImpl);
        return fail(500, "unknown_price", "This subscription's price isn't one of the six set for Pyxi.");
      }
      if (next) {
        await saveAccount(store, next);
        await markPaid(store, next);
      }
    }
  } else if (event.type === "charge.refunded" || event.type === "charge.dispute.created") {
    const ended = await moneyBack(store, event, stripe);
    if (ended === "retry") return fail(500, "try_again", "Stripe couldn't be reached.");
    const disputed = event.type === "charge.dispute.created";
    if (ended)
      await alert(
        store,
        cfg.alertUrl,
        `back:${id}`,
        disputed
          ? `a payment was disputed with the bank (a chargeback). The plan of Stripe customer ${ended} has ended and its subscription is cancelled. Answer the dispute in Stripe.`
          : `a payment was refunded in full. The plan of Stripe customer ${ended} has ended and its subscription is cancelled.`,
        EVENT_TTL,
        fetchImpl,
      );
    else if (disputed)
      await alert(store, cfg.alertUrl, `back:${id}`, "a payment was disputed with the bank (a chargeback). No running plan was found for it. Look in Stripe.", EVENT_TTL, fetchImpl);
  }
  await store.set(`evt:${id}`, "1", EVENT_TTL);
  return json({ received: true });
}
