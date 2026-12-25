// The PC check card (PcCheck.tsx), the parts that are words: which findings to show in full,
// the name of the settings page beside each, and how the little computer looks about it.
import type { PcCheckup, PcFinding } from "../shared/protocol";

const PAGES: Record<string, string> = {
  sound: "Sound settings", mixer: "Volume mixer", microphone: "Microphone settings", camera: "Camera settings",
  storage: "Storage settings", cleanup: "Clear them in Settings", apps: "Installed apps", startup: "Startup apps",
  update: "Windows Update", network: "Network settings", wifi: "Wi-Fi settings", vpn: "VPN settings", proxy: "Proxy settings",
  power: "Power settings", battery: "Battery settings", printers: "Printers", display: "Display settings",
  bluetooth: "Bluetooth settings", security: "Windows Security", about: "About this PC",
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

/** How it feels: something is likely wrong, something is worth a look, or all is well. */
export function mood(rows: PcFinding[]): "bad" | "look" | "good" {
  return rows.some((r) => r.state === "bad") ? "bad" : rows.some((r) => r.state === "look") ? "look" : "good";
}

export function share(fill: number | null | undefined): number | null {
  return typeof fill === "number" && Number.isFinite(fill) ? Math.max(0, Math.min(100, fill)) : null;
}
