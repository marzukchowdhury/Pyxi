import { describe, expect, it } from "vitest";
import { accessOf, FEATURES, hoursLeft, IN_EVERY_PLAN, lamps, mayStartAnother, planNote, PRO_ADDS, readAccess, shareLeft, standingOf, tasteLine, tasting } from "./features";
import type { Features } from "./protocol";

// The server's own example (cloud/README.md, "What a plan may use"): a trial on its first day.
const FRESH: Features = {
  cloud_voice: { access: "taste", left: 15, of: 15, unit: "lines" },
  models_3d: { access: "taste", left: 1, of: 1, unit: "builds" },
  routines: { access: "taste", left: 3, of: 3, unit: "runs", bound: false },
  integrations: { access: "taste", left: 48, of: 48, unit: "hours", bound: false, ends_at: null },
};
const SPENT: Features = {
  cloud_voice: { access: "no", why: "taste_used", message: "You've heard your 15 lines in Google's voices. They come with Pro and Max. Pyxi is using the voice on this PC for now." },
  models_3d: { access: "no", why: "taste_used", message: "You've built your free 3D model. More come with Pro and Max." },
  routines: { access: "no", why: "taste_used", message: "Your routine has had its three free runs. Routines come with Pro and Max." },
  integrations: { access: "no", why: "taste_used", message: "Your 48 hours with this connection are up. Connections beyond Google come with Pro and Max." },
};
const ALL_YES = Object.fromEntries(FEATURES.map((f) => [f, { access: "yes" }])) as Features;
const NO_PLAN = Object.fromEntries(FEATURES.map((f) => [f, { access: "no", why: "no_plan", message: "Choose a plan to carry on." }])) as Features;

const trial = (features: unknown = FRESH) => ({ signed_in: true, plan: "trial", status: "trial", features });
const starter = (features: unknown = FRESH) => ({ signed_in: true, plan: "starter", status: "active", features });
const pro = { signed_in: true, plan: "pro", status: "active", features: ALL_YES };
const max = { signed_in: true, plan: "max", status: "active", features: ALL_YES };

describe("reading what the plan may use", () => {
  it("takes the server's three shapes as they are", () => {
    expect(accessOf(trial(), "cloud_voice")).toEqual({ access: "taste", left: 15, of: 15, unit: "lines" });
    expect(accessOf(trial(), "integrations")).toEqual({ access: "taste", left: 48, of: 48, unit: "hours", bound: false, ends_at: null });
    expect(accessOf(pro, "routines")).toEqual({ access: "yes" });
    expect(accessOf(trial(SPENT), "models_3d")).toEqual({ access: "no", why: "taste_used", message: "You've built your free 3D model. More come with Pro and Max." });
  });

  it("allows everything when there is no account, no features, or nothing it understands", () => {
    const yes = { access: "yes" };
    expect(accessOf(null, "cloud_voice")).toEqual(yes); // an invite-code tester
    expect(accessOf(undefined, "models_3d")).toEqual(yes);
    expect(accessOf({ signed_in: false, features: SPENT }, "models_3d")).toEqual(yes); // nobody signed in
    expect(accessOf({ signed_in: true, plan: "trial", status: "trial" }, "routines")).toEqual(yes); // an older server
    expect(accessOf(trial(null), "routines")).toEqual(yes);
    expect(accessOf(trial("soon"), "routines")).toEqual(yes);
    expect(accessOf(trial({ cloud_voice: FRESH.cloud_voice }), "integrations")).toEqual(yes); // one entry missing
    for (const junk of [null, 7, "taste", [], {}, { access: "maybe" }, { access: "taste" }, { access: "taste", left: "3", of: 3, unit: "runs" }, { access: "taste", left: 1, of: 0, unit: "runs" }, { access: "taste", left: 1, of: 3, unit: "parsecs" }])
      expect(readAccess(junk)).toEqual(yes);
  });

  it("keeps a taste inside its own size, and a refusal's words", () => {
    expect(readAccess({ access: "taste", left: 99, of: 15, unit: "lines" })).toMatchObject({ left: 15 });
    expect(readAccess({ access: "taste", left: -2, of: 15, unit: "lines" })).toMatchObject({ left: 0 });
    expect(readAccess({ access: "no" })).toEqual({ access: "no", why: "no_plan", message: "" });
    expect(readAccess({ access: "no", why: "taste_used", message: 5 })).toEqual({ access: "no", why: "taste_used", message: "" });
  });

  it("ignores a feature it has never heard of", () => {
    const later = { ...FRESH, hologram_calls: { access: "taste", left: 2, of: 2, unit: "calls" } };
    expect(tasting(trial(later))).toBe(true);
    expect(lamps(trial(later)).map((l) => l.feature)).toEqual([...FEATURES]);
    expect(tasting(trial({ hologram_calls: { access: "taste", left: 2, of: 2, unit: "runs" } }))).toBe(false);
  });
});

describe("who is shown plans at all", () => {
  it("is the trial and Starter, while the server speaks of tastes", () => {
    expect(tasting(trial())).toBe(true);
    expect(tasting(starter())).toBe(true);
    expect(tasting(trial(SPENT))).toBe(true);
    expect(tasting(starter({ ...FRESH, models_3d: SPENT.models_3d }))).toBe(true);
  });

  it("is never Pro, Max, a tester, an older server, or a plan that is over", () => {
    expect(tasting(pro)).toBe(false);
    expect(tasting(max)).toBe(false);
    expect(tasting({ ...pro, features: FRESH })).toBe(false); // whatever the features say, Pro is Pro
    expect(tasting(null)).toBe(false);
    expect(tasting({ signed_in: false, plan: "trial", status: "trial", features: FRESH })).toBe(false);
    expect(tasting({ signed_in: true, plan: "trial", status: "trial" })).toBe(false);
    expect(tasting({ signed_in: true, plan: "none", status: "ended", features: NO_PLAN })).toBe(false);
    for (const who of [pro, max, null, { signed_in: true, plan: "starter", status: "active" }, { signed_in: true, plan: "none", status: "ended", features: NO_PLAN }]) {
      expect(lamps(who)).toEqual([]);
      for (const f of FEATURES) expect(planNote(who, f)).toBeNull();
      expect(mayStartAnother(who, "routines")).toBe(true);
      expect(mayStartAnother(who, "integrations")).toBe(true);
    }
  });
});

describe("the words for what is left", () => {
  it("counts the voice's lines down", () => {
    const at = (left: number) => tasteLine("cloud_voice", { access: "taste", left, of: 15, unit: "lines" });
    expect(at(15)).toBe("15 lines to try");
    expect(at(14)).toBe("14 lines to try");
    expect(at(1)).toBe("1 line to try");
    expect(at(0)).toBe("");
  });

  it("says each area's taste in its own terms", () => {
    expect(tasteLine("models_3d", accessOf(trial(), "models_3d"))).toBe("One build to try");
    expect(tasteLine("routines", accessOf(trial(), "routines"))).toBe("One routine to try, for three runs");
    expect(tasteLine("routines", { access: "taste", left: 3, of: 3, unit: "runs", bound: true })).toBe("3 of 3 runs left");
    expect(tasteLine("routines", { access: "taste", left: 2, of: 3, unit: "runs", bound: true })).toBe("2 of 3 runs left");
    expect(tasteLine("routines", { access: "taste", left: 1, of: 3, unit: "runs", bound: true })).toBe("1 of 3 runs left");
    expect(tasteLine("integrations", accessOf(trial(), "integrations"))).toBe("One connection to try, for 48 hours");
    expect(tasteLine("cloud_voice", { access: "yes" })).toBe("");
    expect(tasteLine("models_3d", accessOf(trial(SPENT), "models_3d"))).toBe("");
  });

  it("keeps the 48 hours by the server's own clock, counted up as the server counts", () => {
    const start = Date.parse("2026-12-01T10:00:00Z");
    const a = { access: "taste" as const, left: 48, of: 48, unit: "hours" as const, bound: true, ends_at: "2026-12-03T10:00:00.000Z" };
    const HOUR = 3_600_000;
    expect(hoursLeft(a, start)).toBe(48);
    expect(hoursLeft(a, start + 1)).toBe(48);
    expect(hoursLeft(a, start + 17 * HOUR)).toBe(31);
    expect(tasteLine("integrations", a, start + 17 * HOUR)).toBe("31 hours left");
    expect(tasteLine("integrations", a, start + 46.2 * HOUR)).toBe("2 hours left");
    expect(tasteLine("integrations", a, start + 47.5 * HOUR)).toBe("Less than an hour left");
    expect(hoursLeft(a, start + 60 * HOUR)).toBe(0); // past the end, before the server has said so
    expect(shareLeft(a, start + 24 * HOUR)).toBeCloseTo(0.5);
    // no end time: the server's own count is all there is
    expect(hoursLeft({ access: "taste", left: 20, of: 48, unit: "hours", bound: true }, start)).toBe(20);
    expect(hoursLeft({ access: "taste", left: 2, of: 3, unit: "runs" }, start)).toBeNull();
  });

  it("gives an area its note: what is left, or that the taste is gone, in the server's words", () => {
    expect(planNote(trial(), "cloud_voice")).toEqual({ standing: "taste", head: "Part of Pro and Max", line: "15 lines to try", share: 1 });
    expect(planNote(trial({ ...FRESH, cloud_voice: { access: "taste", left: 6, of: 15, unit: "lines" } }), "cloud_voice")).toMatchObject({ line: "6 lines to try", share: 0.4 });
    expect(planNote(starter(SPENT), "routines")).toEqual({ standing: "spent", head: "Part of Pro and Max", line: "Your routine has had its three free runs. Routines come with Pro and Max.", share: 0 });
    // a refusal that came without its sentence still says something true
    expect(planNote(trial({ ...FRESH, models_3d: { access: "no", why: "taste_used" } }), "models_3d")?.line).toBe("You've built your free 3D model. More come with Pro and Max.");
    // an included feature beside tasted ones has nothing to say
    expect(planNote(trial({ ...FRESH, routines: { access: "yes" } }), "routines")).toBeNull();
  });

  it("knows when one more routine or connection would be refused", () => {
    expect(mayStartAnother(trial(), "routines")).toBe(true); // none chosen yet
    expect(mayStartAnother(trial({ ...FRESH, routines: { access: "taste", left: 3, of: 3, unit: "runs", bound: true } }), "routines")).toBe(false);
    expect(mayStartAnother(trial(SPENT), "routines")).toBe(false);
    expect(mayStartAnother(trial(), "integrations")).toBe(true);
    expect(mayStartAnother(trial({ ...FRESH, integrations: { access: "taste", left: 40, of: 48, unit: "hours", bound: true, ends_at: "2026-12-03T10:00:00Z" } }), "integrations")).toBe(false);
    expect(mayStartAnother(trial(SPENT), "integrations")).toBe(false);
  });
});

describe("the lamps", () => {
  it("has one for each taste: lit while unused, dimmer as it is used, out when spent", () => {
    expect(lamps(trial()).map((l) => [l.feature, l.state, l.share])).toEqual([
      ["cloud_voice", "lit", 1], ["models_3d", "lit", 1], ["routines", "lit", 1], ["integrations", "lit", 1],
    ]);
    const part = trial({
      cloud_voice: { access: "taste", left: 3, of: 15, unit: "lines" },
      models_3d: SPENT.models_3d,
      routines: { access: "taste", left: 3, of: 3, unit: "runs", bound: true }, // chosen, not yet run
      integrations: FRESH.integrations,
    });
    expect(lamps(part).map((l) => [l.feature, l.state])).toEqual([["cloud_voice", "used"], ["models_3d", "out"], ["routines", "used"], ["integrations", "lit"]]);
    expect(lamps(part)[0].share).toBeCloseTo(0.2);
    expect(lamps(part)[1].words).toBe("3D models: tried. Part of Pro and Max.");
    expect(lamps(part)[0].words).toBe("Google's voices: 3 lines to try.");
    expect(lamps(trial(SPENT)).every((l) => l.state === "out" && l.share === 0)).toBe(true);
    expect(standingOf({ access: "taste", left: 0, of: 3, unit: "runs" })).toBe("spent");
  });
});

describe("the copy", () => {
  it("has no dashes for pauses and no emoji anywhere", () => {
    const all = [
      ...IN_EVERY_PLAN, ...PRO_ADDS.flatMap((p) => [p.name, p.about]),
      ...FEATURES.flatMap((f) => [planNote(trial(), f)!.line, planNote(trial(SPENT), f)!.line, planNote(trial({ [f]: { access: "no", why: "taste_used" } }), f)!.line]),
      ...lamps(trial()).map((l) => l.words), ...lamps(trial(SPENT)).map((l) => l.words),
    ];
    for (const line of all) {
      expect(line).not.toMatch(/[\u2014\u2013]/);
      expect(line).not.toMatch(/\p{Extended_Pictographic}/u);
      expect(line.trim()).toBe(line);
    }
  });
});
