// The PC check card (PcCheck.tsx), the parts that are words: which findings to show in full,
// the name of the settings page beside each, and how the little computer looks about it.
import type { PcCheckup, PcFinding, PcStep, RepairPlan } from "../shared/protocol";

const PAGES: Record<string, string> = {
  sound: "Sound settings", mixer: "Volume mixer", microphone: "Microphone settings", camera: "Camera settings",
  storage: "Storage settings", cleanup: "Clear them in Settings", apps: "Installed apps", startup: "Startup apps",
  update: "Windows Update", network: "Network settings", wifi: "Wi-Fi settings", vpn: "VPN settings", proxy: "Proxy settings",
  power: "Power settings", battery: "Battery settings", printers: "Printers", display: "Display settings",
  bluetooth: "Bluetooth settings", security: "Windows Security", about: "About this PC", clock: "Date and time settings", work: "Work account settings",
};

export interface Finding extends PcFinding {
  /** What its button says, "" for none. */
  opens: string;
}

/** The findings that can be shown, each page's button once: on the first finding it would mend. */
export function tidyFindings(check: PcCheckup): Finding[] {
  const seen = new Set<string>();
  return (Array.isArray(check.rows) ? check.rows : []).filter((r) => r && r.label?.trim() && r.value?.trim()).map((r) => {
    const name = r.state !== "good" && r.page && !seen.has(r.page) && Object.hasOwn(PAGES, r.page) ? PAGES[r.page]! : "";
    if (name) seen.add(r.page!);
    return { ...r, opens: name };
  });
}

/** Is there a card in it at all: findings, steps to take, or a write-up. */
export function hasCheck(check: PcCheckup | undefined): check is PcCheckup {
  return !!check && (!!check.rows?.length || !!check.todo?.length || !!check.ticket);
}

/** How far a trouble is, for under the findings (pc_case.dressed leaves out what the card shows itself). */
export function soFar(check: PcCheckup): PcStep[] {
  const steps = (Array.isArray(check.steps) ? check.steps : []).filter((s) => s && s.text?.trim() && s.says?.trim());
  return steps.slice(-5);
}

/** The last line of the card: what Pyxi did and didn't do, true for that card. */
export function footer(check: PcCheckup, rows: PcFinding[]): string {
  if (check.kind === "aid") return check.lang === "bn" ? "এই ক্রমে করুন। কোনো ধাপ না বুঝলে Pyxi-কে জিজ্ঞেস করুন।" : "In this order. Ask Pyxi about any step.";
  if (check.kind === "ticket") return "Your Windows name, addresses and keys were taken out. Read it over: nothing was sent to anyone.";
  if (check.back) return "Put back because you asked. Pyxi looked again afterwards.";
  if (check.kind === "fix") return mood(rows.slice(-1)) === "good" ? "Pyxi looked again afterwards, the same way as before." : "Pyxi looked again afterwards: it isn't mended yet.";
  return `${check.more ? `${check.more} more checked. ` : ""}Pyxi only looked. Nothing was changed.`;
}

/** A repair's card before it is allowed, line by line. */
export function planLines(plan: RepairPlan): [string, string][] {
  const all: [string, string][] = [["Now", plan.now], ["What it does", plan.does], ["Can cost", plan.costs], ["The way back", plan.back]];
  return all.filter(([, words]) => typeof words === "string" && words.trim());
}

/** How it feels: something is likely wrong, something is worth a look, or all is well. */
export function mood(rows: PcFinding[]): "bad" | "look" | "good" {
  return rows.some((r) => r.state === "bad") ? "bad" : rows.some((r) => r.state === "look") ? "look" : "good";
}

export function share(fill: number | null | undefined): number | null {
  return typeof fill === "number" && Number.isFinite(fill) ? Math.max(0, Math.min(100, fill)) : null;
}
