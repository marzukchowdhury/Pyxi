import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AccountState, BrainEvent, Features, ObjectScene } from "./protocol";

// The store listens to the brain as it loads: a stand-in that keeps what was sent. And a
// stand-in for what this PC remembers.
const wire = vi.hoisted(() => ({ handlers: [] as ((e: unknown) => void)[], sent: [] as unknown[], kept: new Map<string, string>() }));
vi.mock("./socket", () => ({
  brain: { on: (fn: (e: unknown) => void) => void wire.handlers.push(fn), send: (m: unknown) => void wire.sent.push(m) },
}));
vi.stubGlobal("localStorage", {
  getItem: (k: string) => wire.kept.get(k) ?? null,
  setItem: (k: string, v: string) => void wire.kept.set(k, v),
  removeItem: (k: string) => void wire.kept.delete(k),
});

const { useAccount } = await import("./account");
const { QUIET_MS, REST_DAYS } = await import("./offers");
const { accepted, declined, leftAlone, pump, useTastes } = await import("./tastes");
const fromBrain = (e: unknown) => wire.handlers.forEach((fn) => fn(e as BrainEvent));

const FRESH: Features = {
  cloud_voice: { access: "yes" }, // in every plan
  models_3d: { access: "taste", left: 1, of: 1, unit: "builds" },
  routines: { access: "taste", left: 3, of: 3, unit: "runs", bound: false },
  integrations: { access: "taste", left: 48, of: 48, unit: "hours", bound: false, ends_at: null },
};
const gone = (message: string) => ({ access: "no" as const, why: "taste_used" as const, message });
const MODEL_GONE = gone("You've built your two free 3D models. More come with Pro and Max.");
// What a server and a brain from before said once 15 lines in Google's voices were heard.
const OLD_VOICE_GONE = gone("You've heard your 15 lines in Google's voices. They come with Pro and Max. Pyxi is using the voice on this PC for now.");
const DAY = 86_400_000;
const NOW = new Date(2026, 11, 1, 12).getTime();

const account = (changes: Partial<AccountState> = {}): AccountState => ({
  offered: true, invite_codes: false, signed_in: true, ask_sign_in: false, email: "sam@example.com", plan: "trial", status: "trial",
  trial_ends_at: new Date(NOW + 5.5 * DAY).toISOString(), days_left: 5, renews_at: null, cancels: false, allowance: { used_usd: 0.2, limit_usd: 1.5, resets_at: null }, busy: "", gate: null,
  features: FRESH, ...changes,
});
const see = (changes: Partial<AccountState> = {}) => useAccount.setState({ account: account(changes) });
const model = (id: string, title: string): ObjectScene => ({ id, title, subtitle: null, style: "studio", parts: [], motions: [], beats: [], cutaway: false, auto_play: true });

beforeEach(() => {
  wire.sent.length = 0;
  wire.kept.clear();
  useAccount.setState({ account: null });
  useTastes.setState({ waiting: [], showing: null, finished: false, model: null, routine: null, runs: [], integration: null, refused: {} });
  fromBrain({ type: "voice_catalog", catalog: {}, voice: { engine: "gemini" } });
});

describe("a taste running out", () => {
  it("puts its card in line, and the card comes up only once Pyxi has finished and is quiet", () => {
    see();
    see({ features: { ...FRESH, models_3d: MODEL_GONE } });
    expect(useTastes.getState().waiting).toEqual(["models_3d"]);
    pump(60_000, NOW); // quiet for a minute, but nothing has finished: no card
    expect(useTastes.getState().showing).toBeNull();
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(QUIET_MS - 100, NOW); // she has only just stopped talking
    expect(useTastes.getState().showing).toBeNull();
    pump(QUIET_MS, NOW);
    expect(useTastes.getState().showing).toMatchObject({ kind: "models_3d" });
    expect(useTastes.getState().waiting).toEqual([]);
  });

  it("is not announced at start-up for a taste that was already gone", () => {
    see({ features: { ...FRESH, routines: gone(""), models_3d: MODEL_GONE } });
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(60_000, NOW);
    expect(useTastes.getState().waiting).toEqual([]);
    expect(useTastes.getState().showing).toBeNull();
  });

  it("shows one card at a time, each after something of its own has finished", () => {
    see();
    see({ features: { ...FRESH, models_3d: MODEL_GONE, routines: gone("") } });
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(QUIET_MS, NOW);
    expect(useTastes.getState().showing?.kind).toBe("models_3d");
    pump(60_000, NOW);
    expect(useTastes.getState().showing?.kind).toBe("models_3d"); // the second waits its turn
    leftAlone();
    pump(60_000, NOW); // nothing has finished since the last card
    expect(useTastes.getState().showing).toBeNull();
    fromBrain({ type: "job_ready", job_id: "j1", agent: "Scout", ok: true, title: "Done", body: "", files: [], changes: [], notes: [], actions: [] });
    pump(QUIET_MS, NOW);
    expect(useTastes.getState().showing?.kind).toBe("routines");
  });
});

describe("Google's voices are in every plan", () => {
  const spoken = () => fromBrain({ type: "say", agent: "Pyxi", index: 0, total: 1, text: "It renewed on 12 March.", audio: "UklGRg==", duration_s: 1, annotations: [] });
  const settle = (at: number) => {
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(60_000, at);
  };

  it("never puts a card up for the voice, however many lines are heard", () => {
    see();
    for (let i = 0; i < 40; i++) spoken();
    settle(NOW);
    expect(useTastes.getState()).toMatchObject({ waiting: [], showing: null });
    expect(useTastes.getState()).not.toHaveProperty("voiceClip"); // no line is kept to sell with
    expect(wire.sent.filter((m) => (m as { type: string }).type === "voice_preview")).toEqual([]); // nothing is asked of the brain for a comparison
  });

  it("makes no offer when an older server or brain still calls the voice a taste", () => {
    see({ features: { ...FRESH, cloud_voice: { access: "taste", left: 1, of: 15, unit: "lines" } } });
    spoken();
    // The server says the 15 are heard, and the brain says a line was refused.
    see({ features: { ...FRESH, cloud_voice: OLD_VOICE_GONE } });
    fromBrain({ type: "taste", feature: "cloud_voice", what: "refused", code: "voice_taste_used", message: OLD_VOICE_GONE.message, features: { ...FRESH, cloud_voice: OLD_VOICE_GONE } });
    expect(useTastes.getState().waiting).toEqual([]);
    expect(useTastes.getState().refused).toEqual({});
    settle(NOW);
    settle(NOW + 9 * DAY);
    expect(useTastes.getState()).toMatchObject({ waiting: [], showing: null });
    // A real taste beside it is still offered as before.
    see({ plan: "starter", status: "active", trial_ends_at: null, days_left: null, features: { ...FRESH, cloud_voice: OLD_VOICE_GONE, models_3d: MODEL_GONE } });
    settle(NOW + 10 * DAY);
    expect(useTastes.getState().showing?.kind).toBe("models_3d");
  });
});

describe("Not now", () => {
  it("is one press, is remembered on this PC, and the card stays away", () => {
    see({ trial_ends_at: new Date(NOW + 30 * DAY).toISOString() }); // (far from the trial's own card)
    see({ trial_ends_at: new Date(NOW + 30 * DAY).toISOString(), features: { ...FRESH, models_3d: MODEL_GONE } });
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(QUIET_MS, NOW);
    declined(NOW + 4000);
    expect(useTastes.getState().showing).toBeNull();
    expect(JSON.parse(wire.kept.get("pyxi.tastes.v1")!).memory.declined.models_3d).toBe(NOW + 4000);
    // A second build is refused the next day: the server's sentence is kept, the card is not shown.
    fromBrain({ type: "taste", feature: "models_3d", what: "refused", code: "taste_used", message: MODEL_GONE.message });
    expect(useTastes.getState().refused.models_3d).toBe(MODEL_GONE.message);
    pump(60_000, NOW + DAY);
    expect(useTastes.getState().showing).toBeNull();
    pump(60_000, NOW + (REST_DAYS + 1) * DAY);
    expect(useTastes.getState().showing?.kind).toBe("models_3d"); // a week on, after their own try
  });

  it("does not come back the same day after the button either", () => {
    see();
    see({ features: { ...FRESH, routines: gone("") } });
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(QUIET_MS, NOW);
    accepted(); // "Keep it running": the plans are open, the card has done its work
    fromBrain({ type: "taste", feature: "routines", what: "refused", code: "taste_used", message: "Your routine has had its three free runs. Routines come with Pro and Max." });
    pump(60_000, NOW + 3600_000);
    expect(useTastes.getState().showing).toBeNull();
    pump(60_000, NOW + DAY);
    expect(useTastes.getState().showing?.kind).toBe("routines");
  });
});

describe("people who are never offered anything", () => {
  const everything = () => {
    fromBrain({ type: "taste", feature: "routines", what: "refused", code: "taste_used", message: "x", features: { ...FRESH, routines: gone("x") } });
    fromBrain({ type: "taste", feature: "models_3d", what: "spent", features: { ...FRESH, models_3d: gone("") } });
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(60_000, NOW);
    pump(60_000, NOW + 2.6 * DAY); // day 5 of a trial, if there were one
  };

  it("Pro and Max", () => {
    const yes = { cloud_voice: { access: "yes" }, models_3d: { access: "yes" }, routines: { access: "yes" }, integrations: { access: "yes" } } as Features;
    for (const plan of ["pro", "max"] as const) {
      see({ plan, status: "active", trial_ends_at: null, days_left: null, features: yes });
      const before = useAccount.getState().account;
      everything();
      expect(useTastes.getState().waiting).toEqual([]);
      expect(useTastes.getState().showing).toBeNull();
      expect(useAccount.getState().account?.plan).toBe(before?.plan);
    }
  });

  it("an invite-code tester, who has no account", () => {
    useAccount.setState({ account: null });
    everything();
    expect(useTastes.getState()).toMatchObject({ waiting: [], showing: null });
    useAccount.setState({ account: account({ signed_in: false, email: "", plan: null, status: null, features: null }) });
    everything();
    expect(useTastes.getState()).toMatchObject({ waiting: [], showing: null });
  });

  it("an account whose server says nothing about features", () => {
    see({ features: undefined });
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(60_000, NOW + 2.6 * DAY);
    expect(useTastes.getState()).toMatchObject({ waiting: [], showing: null });
  });

  it("takes a card down the moment they are on Pro", () => {
    see();
    see({ features: { ...FRESH, models_3d: MODEL_GONE } });
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(QUIET_MS, NOW);
    expect(useTastes.getState().showing).not.toBeNull();
    see({ plan: "pro", status: "active", features: { cloud_voice: { access: "yes" }, models_3d: { access: "yes" }, routines: { access: "yes" }, integrations: { access: "yes" } } });
    expect(useTastes.getState()).toMatchObject({ waiting: [], showing: null });
  });
});

describe("what the brain's own word adds", () => {
  it("moves the count at once", () => {
    see();
    fromBrain({ type: "taste", feature: "routines", what: "spent", features: { ...FRESH, routines: { access: "taste", left: 2, of: 3, unit: "runs", bound: true } }, item: { id: "r-morning-mail", name: "Check my email for anything from my professor" }, did: "Nothing new from your professor", next_run: 1_800_000_000 });
    expect(useAccount.getState().account?.features?.routines).toMatchObject({ left: 2 });
    expect(useTastes.getState().routine).toEqual({ id: "r-morning-mail", task: "Check my email for anything from my professor", next_run: 1_800_000_000 });
    expect(useTastes.getState().runs).toHaveLength(1); // the event and the count going down are one run
    expect(useTastes.getState().runs[0].did).toBe("Nothing new from your professor");
  });

  it("offers nothing for a second routine while the first still has runs", () => {
    see({ features: { ...FRESH, routines: { access: "taste", left: 2, of: 3, unit: "runs", bound: true } } });
    fromBrain({ type: "taste", feature: "routines", what: "refused", code: "taste_other", message: "Your plan includes one routine to try. More come with Pro and Max." });
    expect(useTastes.getState().waiting).toEqual([]);
    pump(60_000, NOW);
    expect(useTastes.getState().showing).toBeNull();
  });
});

describe("what each card has to show", () => {
  it("counts the routine's runs as they come off the taste", () => {
    see();
    fromBrain({ type: "routines", routines: [{ id: "r1", task: "Tell me what's on my calendar today", when: "Every day at 09:00", next_run: 1_800_000_000, last_run: null, enabled: true }] });
    see({ features: { ...FRESH, routines: { access: "taste", left: 3, of: 3, unit: "runs", bound: true } } });
    expect(useTastes.getState().runs).toHaveLength(0); // chosen, not yet run
    see({ features: { ...FRESH, routines: { access: "taste", left: 2, of: 3, unit: "runs", bound: true } } });
    expect(useTastes.getState().runs).toHaveLength(1);
    expect(useTastes.getState().routine).toMatchObject({ id: "r1", task: "Tell me what's on my calendar today" });
  });

  it("keeps the model that was built with the taste", () => {
    see();
    fromBrain({ type: "object", scene: model("m1", "A heat pump"), audio_key: "a", restart: true });
    see({ features: { ...FRESH, models_3d: gone("") } });
    expect(useTastes.getState().model?.spec.title).toBe("A heat pump");
    expect(JSON.parse(wire.kept.get("pyxi.tastes.model.v1")!).spec.id).toBe("m1");
    // an edit of the same model replaces it; another model does not
    fromBrain({ type: "object", scene: model("m1", "A heat pump, cut open"), audio_key: "b", restart: false });
    fromBrain({ type: "object", scene: model("m2", "Something else"), audio_key: "c", restart: true });
    expect(useTastes.getState().model?.spec.title).toBe("A heat pump, cut open");
  });
});

describe("the trial's card", () => {
  it("joins the line on day 5, once", () => {
    see({ trial_ends_at: new Date(NOW + 2.5 * DAY).toISOString() }); // three days left, as people count
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(QUIET_MS, NOW);
    expect(useTastes.getState().showing).toMatchObject({ kind: "trial", moment: "day5" });
    declined(NOW + 1000);
    fromBrain({ type: "turn_done", turn_id: "t2", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(60_000, NOW + 2000);
    pump(60_000, NOW + 2 * DAY); // the last day: waved off already, so it stays away
    expect(useTastes.getState().showing).toBeNull();
  });

  it("does not come on an ordinary day", () => {
    see(); // five and a half days left
    fromBrain({ type: "turn_done", turn_id: "t1", cost_usd: 0, tokens: 0, spent_today: 0, daily_budget: 1 });
    pump(60_000, NOW);
    expect(useTastes.getState().showing).toBeNull();
  });
});
