/**
 * The window in front, asked of Windows on this PC: its title, and whether a full-screen game
 * (or anything else that owns the whole screen) is in front. The first-run tour uses both: the
 * title for its first line (overlay/onboarding/title.ts decides what is safe to name), and
 * "covered" to stop dimming a screen it can only half draw over.
 *
 * Electron has no way to ask, so one small PowerShell helper is kept running while it is in use
 * and answers a line at a time. It reads; it changes nothing. What it reads stays in this
 * process and goes only to Pyxi's own overlay page that asked: the title is never logged,
 * never written to a file and never sent anywhere.
 */
import { type ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

/** What the helper says about the window in front. */
export interface Front {
  /** Windows' own word for what the screen is doing (SHQueryUserNotificationState). */
  state: number;
  /** The process that owns the window in front (0: none). */
  pid: number;
  /** The window's box in physical screen px, or null when there is no window in front. */
  rect: { x: number; y: number; width: number; height: number } | null;
  title: string;
}

/** QUNS_RUNNING_D3D_FULL_SCREEN: an app has the screen to itself (a full-screen game). Nothing,
 * not even an always-on-top window, is drawn over it. A borderless full-screen window (a video,
 * a slideshow: QUNS_BUSY, QUNS_PRESENTATION_MODE) is drawn over as usual, so it does not count. */
export const EXCLUSIVE_FULL_SCREEN = 3;

const MAX_TITLE = 400;

/** One line from the helper: "state<TAB>pid<TAB>left<TAB>top<TAB>right<TAB>bottom<TAB>title in
 * base64". Null for anything else. */
export function parseFront(line: string): Front | null {
  const parts = line.trim().split("\t");
  if (parts.length < 6) return null;
  const [state, pid, left, top, right, bottom] = parts.slice(0, 6).map((p) => Number(p));
  if (![state, pid, left, top, right, bottom].every((n) => Number.isFinite(n))) return null;
  let title = "";
  try {
    title = Buffer.from(parts[6] ?? "", "base64").toString("utf8").slice(0, MAX_TITLE);
  } catch {
    title = "";
  }
  const rect = right > left && bottom > top ? { x: left, y: top, width: right - left, height: bottom - top } : null;
  return { state, pid, rect, title };
}

/** The title to hand to the page, or null: nothing in front, no title, or one of Pyxi's own
 * windows (its own name is not "what is under the firefly"). */
export function titleOf(front: Front | null, ownPids: readonly number[]): string | null {
  if (!front || !front.pid || ownPids.includes(front.pid)) return null;
  const title = front.title.trim();
  return title ? title : null;
}

/**
 * Is the asking screen covered by something Pyxi can't draw over? True only when Windows says a
 * full-screen app has the screen to itself and that app's window is on the asking display.
 * `displayAt` says which display a point (physical px) is on.
 */
export function coveredOn(front: Front | null, asking: number, displayAt: (x: number, y: number) => number | null): boolean {
  if (!front || front.state !== EXCLUSIVE_FULL_SCREEN || !front.rect) return false;
  const on = displayAt(front.rect.x + front.rect.width / 2, front.rect.y + front.rect.height / 2);
  return on === asking;
}

// The helper: PowerShell 5 (on every Windows 10 and 11) with a few lines of C# for the three
// things Windows only tells a native caller. One answer per line it is sent.
const SCRIPT = String.raw`$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class PyxiFront {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr v);
  [DllImport("shell32.dll")] static extern int SHQueryUserNotificationState(out int state);
  public static void Aware() {
    try { if (SetProcessDpiAwarenessContext(new IntPtr(-4))) return; } catch {}
    try { SetProcessDPIAware(); } catch {}
  }
  public static string Read() {
    int state = 0;
    try { SHQueryUserNotificationState(out state); } catch {}
    IntPtr h = GetForegroundWindow();
    uint pid = 0; RECT r = new RECT(); string title = "";
    if (h != IntPtr.Zero) {
      GetWindowThreadProcessId(h, out pid);
      GetWindowRect(h, out r);
      StringBuilder s = new StringBuilder(512);
      GetWindowTextW(h, s, 512);
      title = s.ToString();
    }
    return state + "\t" + pid + "\t" + r.L + "\t" + r.T + "\t" + r.R + "\t" + r.B + "\t" + Convert.ToBase64String(Encoding.UTF8.GetBytes(title));
  }
}
"@
[PyxiFront]::Aware()
[Console]::Out.WriteLine('ready')
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  [Console]::Out.WriteLine([PyxiFront]::Read())
}
`;

const ANSWER_MS = 1500; // an ask that takes longer than this gets no answer
const IDLE_MS = 60_000; // nobody has asked for this long: the helper goes away
const RETRY_MS = 60_000; // a helper that would not start is not tried again sooner

/** Asks Windows what is in front, through one helper that stays up while it is being used. */
export class FrontWindow {
  private child: ChildProcessWithoutNullStreams | null = null;
  private ready = false;
  private buffer = "";
  private waiting: ((front: Front | null) => void)[] = [];
  private idle: NodeJS.Timeout | null = null;
  private failedAt = 0;

  /** `dir`: a folder of Pyxi's own where the helper's script may be kept. */
  constructor(private readonly dir: string, private readonly platform: string = process.platform) {}

  /** What is in front now, or null when Windows could not be asked in time. Never throws. */
  ask(): Promise<Front | null> {
    if (this.platform !== "win32") return Promise.resolve(null);
    return new Promise((resolve) => {
      let done = false;
      const answer = (front: Front | null) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        resolve(front);
      };
      const timer = setTimeout(() => {
        this.waiting = this.waiting.filter((w) => w !== answer);
        answer(null);
      }, ANSWER_MS);
      if (!this.start()) {
        answer(null);
        return;
      }
      this.waiting.push(answer);
      this.rest();
      if (this.ready) this.poke();
    });
  }

  /** Start the helper ahead of the first question (it takes about a second to come up). */
  warm(): void {
    if (this.platform === "win32" && this.start()) this.rest();
  }

  stop(): void {
    if (this.idle) clearTimeout(this.idle);
    this.idle = null;
    const child = this.child;
    this.child = null;
    this.ready = false;
    this.buffer = "";
    for (const w of this.waiting.splice(0)) w(null);
    if (child) {
      try {
        child.stdin.end();
        child.kill();
      } catch {
        /* already gone */
      }
    }
  }

  private rest(): void {
    if (this.idle) clearTimeout(this.idle);
    this.idle = setTimeout(() => this.stop(), IDLE_MS);
    this.idle.unref?.();
  }

  private poke(): void {
    try {
      this.child?.stdin.write("\n");
    } catch {
      this.stop();
    }
  }

  private start(): boolean {
    if (this.child) return true;
    if (Date.now() - this.failedAt < RETRY_MS) return false;
    try {
      mkdirSync(this.dir, { recursive: true });
      const script = join(this.dir, "front-window.ps1");
      writeFileSync(script, SCRIPT, "utf8");
      const exe = join(process.env.SystemRoot ?? "C:\\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
      const child = spawn(exe, ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script], { windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
      this.child = child;
      child.stdout.setEncoding("utf8");
      child.stdout.on("data", (chunk: string) => this.heard(child, chunk));
      child.stderr.on("data", () => {}); // never printed: nothing of what it read may reach a log
      const gone = () => {
        if (this.child !== child) return;
        if (!this.ready) this.failedAt = Date.now();
        this.stop();
      };
      child.on("error", gone);
      child.on("exit", gone);
      child.stdin.on("error", gone);
      return true;
    } catch {
      this.failedAt = Date.now();
      this.child = null;
      return false;
    }
  }

  private heard(child: ChildProcessWithoutNullStreams, chunk: string): void {
    if (this.child !== child) return;
    this.buffer += chunk;
    let at = this.buffer.indexOf("\n");
    while (at >= 0) {
      const line = this.buffer.slice(0, at).trim();
      this.buffer = this.buffer.slice(at + 1);
      if (!this.ready) {
        if (line === "ready") {
          this.ready = true;
          if (this.waiting.length) this.poke();
        }
      } else if (line) {
        // One reading answers everyone who was waiting for one.
        const front = parseFront(line);
        for (const w of this.waiting.splice(0)) w(front);
      }
      at = this.buffer.indexOf("\n");
    }
  }
}
