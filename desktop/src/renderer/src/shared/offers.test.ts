import { describe, expect, it } from "vitest";
import { afterDeclined, afterShown, dayKey, mayOffer, nextOffer, NO_MEMORY, OFFER_KINDS, OFFER_WORDS, offerable, type OfferMemory, PRICE_LINE, QUIET_MS, quiet, ranOut, readMemory, REST_DAYS, type Stillness, TRIAL_PRICE_LINE, trialEndLine, trialMoment, usedUp, weekRows } from "./offers";
import type { Features } from "./protocol";

const FRESH: Features = {
  cloud_voice: { access: "yes" }, // in every plan: never a taste, never offered
  models_3d: { access: "taste", left: 1, of: 1, unit: "builds" },
  routines: { access: "taste", left: 3, of: 3, unit: "runs", bound: false },
  integrations: { access: "taste", left: 48, of: 48, unit: "hours", bound: false, ends_at: null },
};
const gone = (message = "") => ({ access: "no" as const, why: "taste_used" as const, message });
const trial = (features: Features = FRESH) => ({ signed_in: true, plan: "trial", status: "trial", features });
const pro = { signed_in: true, plan: "pro", status: "active", features: { cloud_voice: { access: "yes" }, models_3d: { access: "yes" }, routines: { access: "yes" }, integrations: { access: "yes" } } as Features };
const modelGone = trial({ ...FRESH, models_3d: gone() });
// What a server from before sent once 15 lines were heard: the app must not make an offer of it.
const oldVoiceGone = trial({ ...FRESH, cloud_voice: gone("You've heard your 15 lines in Google's voices. They come with Pro and Max. Pyxi is using the voice on this PC for now.") });

const STILL: Stillness = { connected: true, state: "idle", speaking: false, listening: false, jobs: 0, asks: 0, guiding: false, touring: false };
const DAY = 86_400_000;
const NOON = new Date(2026, 11, 1, 12, 0, 0).getTime(); // 1 December 2026, midday on this PC
const memory = (m: Partial<OfferMemory> = {}): OfferMemory => ({ ...NO_MEMORY, who: "sam@example.com", ...m });
const ask = (a: Partial<Parameters<typeof nextOffer>[0]> = {}) =>
  nextOffer({ waiting: ["models_3d"], memory: memory(), account: modelGone, quietFor: QUIET_MS, finished: true, showing: false, now: NOON, ...a });

describe("an offer comes only after Pyxi has finished", () => {
  it("is quiet only when nothing at all is under way", () => {
    expect(quiet(STILL)).toBe(true);
    const busy: Partial<Stillness>[] = [
      { state: "speaking" }, { state: "listening" }, { state: "thinking" }, { state: "looking" }, { state: "transcribing" },
      { speaking: true }, // the voice still has lines to say, whatever the brain's state
      { listening: true }, // the microphone is open: a question, or dictation
      { jobs: 1 }, // a teammate at work: the middle of a task
      { asks: 1 }, // an Allow card is waiting on them
      { guiding: true }, // a walk-through, Pyxi's hands on the mouse, a model telling its story
      { touring: true },
      { connected: false },
    ];
    for (const b of busy) expect(quiet({ ...STILL, ...b }), JSON.stringify(b)).toBe(false);
  });

  it("waits for the quiet to have lasted, and for something to have finished", () => {
    expect(ask()).toBe("models_3d");
    expect(ask({ quietFor: QUIET_MS - 1 })).toBeNull();
    expect(ask({ quietFor: 0 })).toBeNull();
    expect(ask({ finished: false })).toBeNull(); // nothing has finished: a card never opens the conversation
    expect(ask({ showing: true })).toBeNull(); // one card at a time
    expect(ask({ waiting: [] })).toBeNull();
  });
});

describe("a taste has fully worked before its offer", () => {
  it("offers only for a taste that is used up", () => {
    expect(ask({ account: trial() })).toBeNull(); // the build is still to try: nothing is offered
    expect(ask({ waiting: ["routines"], account: trial({ ...FRESH, routines: { access: "taste", left: 1, of: 3, unit: "runs", bound: true } }) })).toBeNull();
    expect(ask({ waiting: ["routines"], account: trial({ ...FRESH, routines: gone() }) })).toBe("routines");
    expect(usedUp(modelGone, "models_3d")).toBe(true);
    expect(usedUp(modelGone, "routines")).toBe(false);
    expect(usedUp(trial({ ...FRESH, routines: { access: "taste", left: 0, of: 3, unit: "runs", bound: true } }), "routines")).toBe(true);
  });

  it("sees a taste run out between two looks at the account, and nothing else", () => {
    expect(ranOut(trial(), modelGone)).toEqual(["models_3d"]);
    expect(ranOut(trial(), trial({ ...FRESH, models_3d: gone(), routines: gone() }))).toEqual(["models_3d", "routines"]);
    expect(ranOut(trial(), trial({ ...FRESH, routines: { access: "taste", left: 1, of: 3, unit: "runs", bound: true } }))).toEqual([]); // used, not used up
    expect(ranOut(modelGone, modelGone)).toEqual([]); // it was gone already: no card on every refresh
    expect(ranOut(null, modelGone)).toEqual([]); // the app has just started: nothing ran out in front of it
    expect(ranOut(trial(), pro)).toEqual([]); // they paid
    const over = { signed_in: true, plan: "none", status: "ended", features: Object.fromEntries(Object.keys(FRESH).map((f) => [f, { access: "no", why: "no_plan", message: "Choose a plan to carry on." }])) as Features };
    expect(ranOut(trial(), over)).toEqual([]); // the trial ending is not a taste running out
  });

  it("goes past a card whose taste is not used up to one whose is", () => {
    expect(ask({ waiting: ["routines", "models_3d"] })).toBe("models_3d");
  });
});

describe("Google's voices are in every plan: nothing is ever offered for them", () => {
  it("has no card, no words and no place in what is remembered", () => {
    expect(OFFER_KINDS).toEqual(["models_3d", "routines", "integrations", "trial"]);
    expect(Object.keys(OFFER_WORDS).sort()).toEqual(["integrations", "models_3d", "routines", "trial"]);
    expect(JSON.stringify(OFFER_WORDS)).not.toMatch(/Hear the difference|voice/i);
    // A memory kept by an app from before, with the voice's card in it: those entries are dropped.
    const before = { who: "sam@example.com", shown: { cloud_voice: "2026-11-30", routines: "2026-11-30" }, declined: { cloud_voice: 5 }, ran_out: ["cloud_voice", "routines"], trial: [] };
    expect(readMemory(before, "sam@example.com")).toEqual({ who: "sam@example.com", shown: { routines: "2026-11-30" }, declined: {}, ran_out: ["routines"], trial: [] });
  });

  it("makes no offer when an older server says the voice's lines are used", () => {
    expect(ranOut(trial(), oldVoiceGone)).toEqual([]);
    expect(ranOut(trial({ ...FRESH, cloud_voice: { access: "taste", left: 1, of: 15, unit: "lines" } }), oldVoiceGone)).toEqual([]);
    for (const kind of OFFER_KINDS) if (kind !== "trial") expect(usedUp(oldVoiceGone, kind)).toBe(false);
    expect(ask({ account: oldVoiceGone, waiting: [...OFFER_KINDS].filter((k) => k !== "trial") })).toBeNull();
    expect(weekRows({ since: 0, account: oldVoiceGone })).toEqual([]);
  });
});

describe("at most once a day for each feature", () => {
  it("does not show a card twice on one day, and may the day after", () => {
    const shown = afterShown(memory(), "models_3d", NOON);
    expect(mayOffer("models_3d", shown, NOON + 1)).toBe(false);
    expect(mayOffer("models_3d", shown, new Date(2026, 11, 1, 23, 59).getTime())).toBe(false);
    expect(mayOffer("models_3d", shown, new Date(2026, 11, 2, 0, 1).getTime())).toBe(true);
    expect(ask({ memory: shown })).toBeNull();
    // each feature has its own day
    expect(mayOffer("routines", shown, NOON + 1)).toBe(true);
    expect(ask({ memory: shown, waiting: ["models_3d", "routines"], account: trial({ ...FRESH, models_3d: gone(), routines: gone() }) })).toBe("routines");
  });

  it("counts a day as the day on this PC", () => {
    expect(dayKey(new Date(2026, 11, 1, 0, 0, 1).getTime())).toBe("2026-12-01");
    expect(dayKey(new Date(2026, 11, 1, 23, 59, 59).getTime())).toBe("2026-12-01");
    expect(dayKey(new Date(2027, 0, 9, 8).getTime())).toBe("2027-01-09");
  });
});

describe("Not now is remembered", () => {
  it("keeps a declined card away for a week, even on a new day", () => {
    const said = afterDeclined(afterShown(memory(), "models_3d", NOON), "models_3d", NOON + 5000);
    for (const days of [0, 1, 2, 6, REST_DAYS - 0.01]) expect(mayOffer("models_3d", said, NOON + 5000 + days * DAY), `${days} days on`).toBe(false);
    expect(mayOffer("models_3d", said, NOON + 5000 + REST_DAYS * DAY)).toBe(true);
    // declining one card says nothing about another
    expect(mayOffer("routines", said, NOON + DAY)).toBe(true);
  });

  it("never brings the week's card back once it was waved off", () => {
    const said = afterDeclined(afterShown(memory(), "trial", NOON, "day5"), "trial", NOON + 1);
    expect(said.trial).toEqual(["day5"]);
    expect(mayOffer("trial", said, NOON + 2 * DAY)).toBe(false); // the last day's card too
    expect(mayOffer("trial", said, NOON + 40 * DAY)).toBe(false);
  });

  it("survives being saved and read back, and belongs to one account", () => {
    const said = afterDeclined(afterShown(memory(), "routines", NOON), "routines", NOON);
    const back = readMemory(JSON.stringify(said), "sam@example.com");
    expect(back).toEqual(said);
    expect(mayOffer("routines", back, NOON + DAY)).toBe(false);
    expect(readMemory(JSON.stringify(said), "alex@example.com")).toEqual({ ...NO_MEMORY, who: "alex@example.com" });
    for (const junk of [null, "", "{", "[]", 7, { who: "sam@example.com", shown: "yesterday", declined: { routines: "never", hats: 3 }, ran_out: ["trial", "hats", 4], trial: "all" }])
      expect(readMemory(junk, "sam@example.com")).toEqual({ ...NO_MEMORY, who: "sam@example.com" });
  });

  it("remembers that a taste's own card has had its turn", () => {
    const shown = afterShown(memory(), "integrations", NOON);
    expect(shown.ran_out).toEqual(["integrations"]);
    expect(afterShown(shown, "integrations", NOON + DAY).ran_out).toEqual(["integrations"]);
    expect(afterShown(memory(), "trial", NOON, "last").ran_out).toEqual([]);
  });
});

describe("Pro, Max and invite-code testers never see any of it", () => {
  it("offers nothing, whatever is waiting", () => {
    const everything = [...OFFER_KINDS];
    expect(ask({ account: pro, waiting: everything })).toBeNull();
    expect(ask({ account: { ...pro, plan: "max" }, waiting: everything })).toBeNull();
    expect(ask({ account: null, waiting: everything })).toBeNull(); // an invite-code tester has no account
    expect(ask({ account: { signed_in: true, plan: "trial", status: "trial" }, waiting: everything })).toBeNull(); // an older server: no features
    expect(ask({ account: { signed_in: false, plan: "trial", status: "trial", features: FRESH }, waiting: everything })).toBeNull();
    // even if a server slipped and sent a Pro account spent tastes
    expect(ask({ account: { ...pro, features: { ...FRESH, models_3d: gone() } }, waiting: everything })).toBeNull();
    expect(offerable(pro)).toBe(false);
    expect(offerable(null)).toBe(false);
    expect(usedUp(pro, "models_3d")).toBe(false);
    expect(ranOut(trial(), { ...pro, features: { ...FRESH, models_3d: gone() } })).toEqual([]);
  });
});

describe("the trial's card", () => {
  it("comes on day 5 and on the last day, and on no other", () => {
    const moments = [7, 6, 5, 4, 3, 2, 1, 0].map((left) => trialMoment({ status: "trial" }, left));
    expect(moments).toEqual([null, null, null, null, "day5", null, "last", null]);
    expect(trialMoment({ status: "trial" }, null)).toBeNull();
    expect(trialMoment({ status: "active" }, 3)).toBeNull();
    expect(trialMoment(null, 3)).toBeNull();
  });

  it("is only for someone still on the trial, and follows the same rules as the rest", () => {
    expect(ask({ waiting: ["trial"], account: trial() })).toBe("trial");
    expect(ask({ waiting: ["trial"], account: { signed_in: true, plan: "starter", status: "active", features: FRESH } })).toBeNull();
    expect(ask({ waiting: ["trial"], account: trial(), finished: false })).toBeNull();
    expect(ask({ waiting: ["trial"], account: trial(), memory: afterShown(memory(), "trial", NOON, "day5") })).toBeNull();
  });

  it("says what stops, and when, without a countdown", () => {
    expect(trialEndLine("day5", "29 November")).toBe("Your trial runs until 29 November. After that I stop answering until you choose a plan.");
    expect(trialEndLine("day5", "")).toMatch(/^Three days of the trial to go\./);
    expect(trialEndLine("last", "29 November")).toMatch(/^This is the last day of your trial\./);
  });
});

describe("the week, in real numbers only", () => {
  const since = NOON - 5 * DAY;
  const secs = (daysAgo: number) => (NOON - daysAgo * DAY) / 1000;
  it("counts what happened since the trial began", () => {
    const rows = weekRows({
      turns: [{ ts: secs(0.1) }, { ts: secs(1) }, { ts: secs(4.9) }, { ts: secs(9) }, { ts: secs(2), error: "carried into the next turn" }],
      audit: [{ ts: secs(1), kind: "sent" }, { ts: secs(2), kind: "wrote", undone: true }, { ts: secs(2), kind: "undid" }, { ts: secs(3), kind: "booked" }, { ts: secs(20), kind: "sent" }],
      since,
      account: trial({ ...FRESH, models_3d: gone(), routines: { access: "taste", left: 1, of: 3, unit: "runs", bound: true } }),
    });
    expect(rows).toEqual([
      { figure: "3", label: "questions answered" },
      { figure: "2", label: "things done for you" },
      { figure: "1", label: "3D model built" },
      { figure: "2", label: "routine runs" },
    ]);
  });

  it("leaves out what it does not know, and anything that is nought", () => {
    expect(weekRows({ since, account: trial() })).toEqual([]); // nothing could be fetched, nothing used
    expect(weekRows({ turns: null, audit: "soon", since, account: trial() })).toEqual([]);
    expect(weekRows({ turns: [{ ts: secs(30) }], audit: [], since, account: trial() })).toEqual([]);
    expect(weekRows({ turns: [{ ts: secs(1) }], since })).toEqual([{ figure: "1", label: "question answered" }]);
    expect(weekRows({ turns: [{ when: "yesterday" }, 5, null], since, account: null })).toEqual([]);
  });

  it("says at least when the brain's list was cut short", () => {
    const turns = Array.from({ length: 4 }, (_, i) => ({ ts: secs(i * 0.5) }));
    expect(weekRows({ turns, since }, 4)[0]).toEqual({ figure: "at least 4", label: "questions answered" });
    expect(weekRows({ turns, since }, 400)[0]).toEqual({ figure: "4", label: "questions answered" });
    // cut short, but the list reaches back past the start of the trial: the count is whole
    expect(weekRows({ turns: [...turns.slice(0, 3), { ts: secs(9) }], since }, 4)[0]).toEqual({ figure: "3", label: "questions answered" });
  });

  it("takes times in seconds or in milliseconds", () => {
    expect(weekRows({ turns: [{ ts: NOON - DAY }], since })).toEqual([{ figure: "1", label: "question answered" }]);
  });
});

describe("the words", () => {
  it("gives each card one way in and one way out, and the founder's titles", () => {
    expect(OFFER_WORDS.models_3d).toMatchObject({ title: "Yours to keep.", yes: "Build the next one" });
    expect(OFFER_WORDS.routines.yes).toBe("Keep it running");
    expect(OFFER_WORDS.trial.title).toBe("Your week with Pyxi.");
    for (const kind of OFFER_KINDS) {
      const w = OFFER_WORDS[kind];
      expect(w.yes && w.no && w.title && w.tab).toBeTruthy();
      expect(w.yes).not.toBe(w.no);
    }
  });

  it("has the real prices, no dashes for pauses, no emoji, and nothing that hurries", () => {
    expect(PRICE_LINE).toContain("$19 a month");
    expect(PRICE_LINE).toContain("$15 a month billed yearly");
    expect(TRIAL_PRICE_LINE).toContain("$9 a month");
    const all = [PRICE_LINE, TRIAL_PRICE_LINE, trialEndLine("day5", "29 November"), trialEndLine("day5", ""), trialEndLine("last", ""), ...OFFER_KINDS.flatMap((k) => Object.values(OFFER_WORDS[k]))];
    for (const line of all) {
      expect(line).not.toMatch(/[\u2014\u2013]/);
      expect(line).not.toMatch(/\p{Extended_Pictographic}/u);
      expect(line).not.toMatch(/only today|last chance|hurry|limited time|don't miss|act now|\d+% off|!/i);
    }
  });
});
