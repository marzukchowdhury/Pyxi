// window.pyxiBridge comes from the Electron preload. In a plain browser (vite.web.config.ts)
// a mock stands in, so every page can be previewed and tested without Electron.
import { type MoodChoice, moodChoice } from "./moodChoice";

export interface DisplayInfo {
  id: number;
  primary: boolean;
  bounds: { x: number; y: number; width: number; height: number };
  scaleFactor: number;
  physOrigin: { x: number; y: number };
  physSize: { width: number; height: number };
}

export interface MadeFile {
  path: string;
  name: string;
  folder: string;
  folderName: string;
  size: number;
  modified: number;
}

export interface FileInfo {
  name: string;
  size: number;
  folder: string;
  folderName: string;
  /** Windows' thumbnail (a PDF's first page, the photo), as a data URL; null when there's none. */
  thumb: string | null;
  icon: string | null;
}

/** Dictation's settings (desktop/src/main/dictationPrefs.ts keeps and checks them). */
export interface DictationPrefs {
  enabled: boolean;
  keys: "ctrl+win" | "alt+win" | "shift+win";
  /** "hold": speak while the keys are down. "toggle": press once to start, again to stop. */
  mode: "hold" | "toggle";
  /** One quick model call tidies dictations of 30 words or more. */
  polish: boolean;
  /** Written down by the cloud listener instead of on this PC. */
  cloud: boolean;
}

/** How a dictation was started: sent with the key press. */
export interface DictationStart {
  mode: "hold" | "toggle";
  polish: boolean;
  /** Written down on this PC (not by the cloud listener). */
  here: boolean;
  /** The keys, as the hotkeys are written ("Control+Win"). */
  keys: string;
}

/** What the firefly shows: its mood, the voice level (0-1), and hidden while Pyxi takes its own
 * screenshot. */
export interface FireflyState {
  mode: "idle" | "listening" | "thinking" | "acting" | "paused" | "driving";
  level: number;
  hidden: boolean;
}

export interface Bridge {
  electron: boolean;
  /** The brain's launch key: every request to the brain must carry it (see pyxi/brainkey.py). */
  brainKey: string;
  onCursor(fn: (p: { x: number; y: number }) => void): () => void;
  onPtt(fn: () => void): () => void;
  onPttDown(fn: () => void): () => void;
  onPttUp(fn: () => void): () => void;
  onPttCancel(fn: () => void): () => void;
  /** Hold Ctrl + Windows: dictation (the words are typed where the cursor is). */
  onDictateDown(fn: (how: DictationStart) => void): () => void;
  onDictateUp(fn: () => void): () => void;
  onDictateCancel(fn: () => void): () => void;
  /** Dictation's settings (kept by the app, with its other interface settings). */
  dictationPrefs(): Promise<DictationPrefs>;
  setDictationPrefs(change: Partial<DictationPrefs>): void;
  onDictationPrefs(fn: (prefs: DictationPrefs) => void): () => void;
  /** The main screen's overlay says where a dictation is, so Esc can cancel it. */
  dictationState(state: "idle" | "recording" | "working"): void;
  onQuickType(fn: () => void): () => void;
  /** A new version finished downloading in the background (installed app only). */
  onUpdateReady(fn: (info: { version: string; early?: boolean }) => void): () => void;
  installUpdate(): void;
  /** "Get early builds": updates also take builds still being tested (kept in ui.json). */
  earlyBuilds(): Promise<boolean>;
  setEarlyBuilds(value: boolean): void;
  onEarlyBuilds(fn: (value: boolean) => void): () => void;
  /** Mouse clicks anywhere on the desktop, in physical screen px (only used for guides). */
  onGlobalClick(fn: (p: { x: number; y: number }) => void): () => void;
  /** Quick actions from the brain: open a URL, copy text, or paste a draft into the focused field. */
  runAction(kind: "open_url" | "copy" | "insert" | "insert_table" | "dictate" | "dictate_keep", value: string): void;
  /** Open a file Pyxi made, or show it in Explorer (only files in Pyxi's own folders). */
  /** False when the file isn't there any more (and the person has been told). */
  openFile(path: string): Promise<boolean>;
  showInFolder(path: string): Promise<boolean>;
  /** Name, size, folder and Windows' own thumbnail of a file Pyxi made (null for any other file). */
  fileInfo(path: string): Promise<FileInfo | null>;
  /** Every document Pyxi made that is still on the PC, newest first (the Files tab). */
  madeFiles(): Promise<MadeFile[]>;
  /** Start dragging a file Pyxi made out of the overlay (into an email, a chat, a folder). */
  dragFile(path: string): void;
  /** A quiet Windows notification; clicking it opens the file. */
  notify(title: string, body: string, file?: string): void;
  focusOverlay(): void;
  onDismiss(fn: () => void): () => void;
  onPrivacyToggle(fn: () => void): () => void;
  onMuteToggle(fn: (muted: boolean) => void): () => void;
  /** Ctrl+Alt+W or the tray icon: unfold or fold the full notch. */
  onNotchToggle(fn: () => void): () => void;
  /** The tray's "Open Settings": unfold the notch on that tab. */
  onNotchOpen(fn: (tab: string) => void): () => void;
  /** Whether screen sharing (Discord, OBS, Meet) shows Pyxi's overlay. */
  shareVisible(): Promise<boolean>;
  setShareVisible(value: boolean): void;
  onShareVisible(fn: (value: boolean) => void): () => void;
  /** The opened panel's mood: light, lights off, or whatever Windows is set to (kept in ui.json). */
  mood(): Promise<MoodChoice>;
  setMood(value: MoodChoice): void;
  onMood(fn: (value: MoodChoice) => void): () => void;
  setInteractive(interactive: boolean): void;
  togglePanel(): void;
  ptt(): void;
  openExternal(url: string): void;
  /** Open a Windows settings page from the app's short list, by name (main/windowsSettings.ts).
   * It shows the page and changes nothing; links still go through openExternal (http, https). */
  openWindowsPage(page: "microphone"): void;
  displays(): Promise<DisplayInfo[]>;
  /** One voice across monitors: other overlays send clips to the main screen's player. */
  voicePlay(clip: { id: string; b64: string | null; text: string }): void;
  onVoicePlay(fn: (clip: { id: string; from: number; b64: string | null; text: string }) => void): () => void;
  voiceEvent(msg: { id: string; from: number; kind: "start" | "end" | "cancel" }): void;
  onVoiceEvent(fn: (msg: { id: string; kind: "start" | "end" | "cancel" }) => void): () => void;
  /** No ids: stop everything. With ids: only those clips from this window. */
  voiceStop(ids?: string[]): void;
  onVoiceStop(fn: (msg: { from: number; ids?: string[] }) => void): () => void;
  /** The main screen started saying a line: other monitors reveal its cue-card points now. */
  sayStarted(key: string): void;
  onSayStarted(fn: (key: string) => void): () => void;
  /** The first-run tour's lights: the screen it plays on says how dark its room is (0 to 1),
   * and the overlays on the other screens hear it. */
  tourRoom(level: number): void;
  onTourRoom(fn: (level: number) => void): () => void;
  /** The title of the window in front, read on this PC by the app itself (null: none, or it
   * could not be read in time). For the tour's first line only; overlay/onboarding/title.ts
   * decides what is safe to name. It is never logged or sent anywhere. */
  foregroundTitle(): Promise<string | null>;
  /** The tour is about to start: get ready to answer `foregroundTitle` quickly. */
  warmForegroundTitle(): void;
  /** Is a full-screen app that Pyxi can't draw over (a game that owns the screen) in front on
   * this window's screen? `onScreenCovered` says so again whenever it changes, while listened to. */
  screenCovered(): Promise<boolean>;
  onScreenCovered(fn: (covered: boolean) => void): () => void;
  /** Hand the keyboard back to the app the user was in. */
  releaseFocus(): void;
  /** The firefly window moves itself (top-left, screen DIP); only the firefly page may. */
  fireflyMove(x: number, y: number): void;
  /** The main screen's overlay tells the firefly Pyxi's mood and voice level. */
  fireflyState(s: FireflyState): void;
  onFireflyState(fn: (s: FireflyState) => void): () => void;
  hotkeys(): Promise<Record<"talk" | "panel" | "dismiss" | "privacy" | "stop" | "hold" | "dictate", string | null>>;
}

declare global {
  interface Window {
    pyxiBridge?: Bridge;
  }
}

// Browser preview only: dictation's settings and whether one is running.
let mockDictation: DictationPrefs = {
  enabled: true,
  keys: "ctrl+win",
  mode: new URLSearchParams(location.search).get("dictate") === "toggle" ? "toggle" : "hold",
  polish: true,
  cloud: false,
};
let mockDictating = false;
let mockMood: MoodChoice = moodChoice(new URLSearchParams(location.search).get("mood"));
const mockMoodListeners = new Set<(value: MoodChoice) => void>();
const mockDictationListeners = new Set<(prefs: DictationPrefs) => void>();

function mockBridge(): Bridge {
  const pttListeners = new Set<() => void>();
  const noop = () => () => {};
  return {
    voicePlay: () => {},
    onVoicePlay: noop,
    voiceEvent: () => {},
    onVoiceEvent: noop,
    voiceStop: () => {},
    onVoiceStop: noop,
    sayStarted: () => {},
    onSayStarted: noop,
    tourRoom: () => {},
    onTourRoom: noop,
    // A browser preview has no window in front and nothing over it (the tour reads ?front= and
    // ?tourdim= there instead).
    foregroundTitle: async () => null,
    warmForegroundTitle: () => {},
    screenCovered: async () => false,
    onScreenCovered: noop,
    releaseFocus: () => {},
    fireflyMove: () => {},
    fireflyState: () => {},
    onFireflyState: noop,
    electron: false,
    // Browser preview: pass the key of a brain started by hand (.pyxi/brain.key) as ?key=.
    brainKey: new URLSearchParams(location.search).get("key") ?? "",
    onCursor(fn) {
      const h = (e: MouseEvent) => fn({ x: e.clientX, y: e.clientY });
      window.addEventListener("mousemove", h);
      return () => window.removeEventListener("mousemove", h);
    },
    onPtt(fn) {
      pttListeners.add(fn);
      const key = (e: KeyboardEvent) => e.ctrlKey && e.altKey && e.code === "Space" && fn();
      window.addEventListener("keydown", key);
      return () => {
        pttListeners.delete(fn);
        window.removeEventListener("keydown", key);
      };
    },
    // Browser preview: hold Ctrl + Alt works while the page has focus.
    onPttDown(fn) {
      const h = (e: KeyboardEvent) => e.ctrlKey && e.altKey && (e.key === "Control" || e.key === "Alt") && !e.repeat && fn();
      window.addEventListener("keydown", h);
      return () => window.removeEventListener("keydown", h);
    },
    onPttUp(fn) {
      const h = (e: KeyboardEvent) => (e.key === "Control" || e.key === "Alt") && fn();
      window.addEventListener("keyup", h);
      return () => window.removeEventListener("keyup", h);
    },
    onPttCancel: noop,
    // Browser preview: hold F9 to dictate while the page has focus (Esc cancels); add
    // ?dictate=toggle to the address for "press once to start, again to stop".
    onDictateDown(fn) {
      const h = (e: KeyboardEvent) => {
        if (e.key !== "F9" || e.repeat) return;
        if (mockDictation.mode === "toggle" && mockDictating) return;
        mockDictating = true;
        fn({ mode: mockDictation.mode, polish: mockDictation.polish, here: !mockDictation.cloud, keys: "F9" });
      };
      window.addEventListener("keydown", h);
      return () => window.removeEventListener("keydown", h);
    },
    onDictateUp(fn) {
      // Hold: letting go ends it. Toggle: the second press does.
      const up = (e: KeyboardEvent) => e.key === "F9" && mockDictation.mode === "hold" && ((mockDictating = false), fn());
      let armed = false; // toggle: the press that started it must come up before one can stop it
      const down = (e: KeyboardEvent) => {
        if (e.key !== "F9" || e.repeat || mockDictation.mode !== "toggle") return;
        if (mockDictating && armed) {
          armed = false;
          mockDictating = false;
          e.stopImmediatePropagation(); // this press stops it: it must not start another
          fn();
        }
      };
      const arm = (e: KeyboardEvent) => e.key === "F9" && mockDictating && (armed = true);
      window.addEventListener("keyup", up);
      window.addEventListener("keyup", arm);
      window.addEventListener("keydown", down, true);
      return () => {
        window.removeEventListener("keyup", up);
        window.removeEventListener("keyup", arm);
        window.removeEventListener("keydown", down, true);
      };
    },
    onDictateCancel(fn) {
      const h = (e: KeyboardEvent) => e.key === "Escape" && ((mockDictating = false), fn());
      window.addEventListener("keydown", h);
      return () => window.removeEventListener("keydown", h);
    },
    async dictationPrefs() {
      return mockDictation;
    },
    setDictationPrefs(change) {
      mockDictation = { ...mockDictation, ...change };
      mockDictationListeners.forEach((fn) => fn(mockDictation));
    },
    onDictationPrefs(fn) {
      mockDictationListeners.add(fn);
      return () => mockDictationListeners.delete(fn);
    },
    dictationState(state) {
      if (state !== "recording") mockDictating = false;
    },
    onGlobalClick(fn) {
      const h = (e: MouseEvent) => fn({ x: e.clientX, y: e.clientY });
      window.addEventListener("mousedown", h);
      return () => window.removeEventListener("mousedown", h);
    },
    // Browser preview: double-tap Ctrl while the page has focus.
    onUpdateReady: () => () => {},
    installUpdate: () => {},
    async earlyBuilds() {
      return false;
    },
    setEarlyBuilds() {},
    onEarlyBuilds: noop,
    onQuickType(fn) {
      let last = 0;
      const h = (e: KeyboardEvent) => {
        if (e.key !== "Control" || e.repeat) return;
        const now = performance.now();
        if (now - last < 360) {
          last = 0;
          fn();
        } else last = now;
      };
      window.addEventListener("keyup", h);
      return () => window.removeEventListener("keyup", h);
    },
    focusOverlay() {},
    async openFile(path) {
      console.info("open", path);
      return true;
    },
    async showInFolder(path) {
      console.info("show in folder", path);
      return true;
    },
    async fileInfo(path) {
      // Browser preview: a plausible file, no thumbnail (the card draws its badge).
      const parts = path.split(/[\\/]/);
      const name = parts.pop() || path;
      const folder = parts.join("\\");
      return { name, size: 248_000, folder, folderName: parts[parts.length - 1] || folder, thumb: null, icon: null };
    },
    async madeFiles() {
      // Browser preview: a few made-up files, so the Files tab can be seen.
      const day = 86_400_000;
      const now = Date.now();
      const at = (folder: string, name: string, size: number, ago: number) => ({
        path: `${folder}\\${name}`, name, folder, folderName: folder.split("\\").pop() || folder, size, modified: now - ago,
      });
      return [
        at("C:\\Users\\Sam\\Documents\\Pyxi", "Interview Prep Brief Northwind.docx", 41_000, 3_600_000),
        at("C:\\Users\\Sam\\Documents\\Pyxi", "Quarterly sales.xlsx", 18_500, day + 7_200_000),
        at("C:\\Users\\Sam\\Downloads", "Lease (signed).pdf", 412_000, 3 * day),
        at("C:\\Users\\Sam\\Documents\\Pyxi", "Team offsite deck.pptx", 2_300_000, 9 * day),
      ];
    },
    dragFile(path) {
      console.info("drag", path);
    },
    notify() {},
    runAction(kind, value) {
      if (kind === "open_url") window.open(value, "_blank");
      else void navigator.clipboard?.writeText(value);
    },
    onDismiss: noop,
    onPrivacyToggle: noop,
    onMuteToggle: noop,
    async shareVisible() {
      return true;
    },
    setShareVisible() {},
    onShareVisible: noop,
    // Browser preview: the mood is kept for the tab only (?mood=light or ?mood=dark starts it).
    async mood() {
      return mockMood;
    },
    setMood(value) {
      mockMood = moodChoice(value);
      mockMoodListeners.forEach((fn) => fn(mockMood));
    },
    onMood(fn) {
      mockMoodListeners.add(fn);
      return () => mockMoodListeners.delete(fn);
    },
    onNotchOpen: noop,
    onNotchToggle(fn) {
      const h = (e: KeyboardEvent) => e.ctrlKey && e.altKey && e.code === "KeyW" && fn();
      window.addEventListener("keydown", h);
      return () => window.removeEventListener("keydown", h);
    },
    setInteractive() {},
    togglePanel() {},
    ptt() {
      pttListeners.forEach((fn) => fn());
    },
    openExternal(url) {
      window.open(url, "_blank");
    },
    openWindowsPage() {}, // only the desktop app can open a Windows settings page
    async displays() {
      return [currentDisplay()];
    },
    async hotkeys() {
      return { talk: "Control+Alt+Space", panel: "Control+Alt+W", dismiss: "Control+Alt+Backspace", privacy: "Control+Alt+P", stop: "Control+Alt+Pause", hold: "Control+Alt", dictate: null };
    },
  };
}

const realBridge: Bridge = window.pyxiBridge ?? mockBridge();

// The notch unfolds when the app asks it to (the tray's "Open Settings"). A card on the same
// screen can ask too (an offer's button opens the plans, shared/tastes.ts): it reaches the very
// listeners the notch gave to onNotchOpen and onNotchToggle, so the notch itself is unchanged.
const notchOpeners = new Set<(tab: string) => void>();
const notchTogglers = new Set<() => void>();
export const bridge: Bridge = {
  ...realBridge,
  onNotchOpen(fn) {
    notchOpeners.add(fn);
    const off = realBridge.onNotchOpen(fn);
    return () => {
      notchOpeners.delete(fn);
      off();
    };
  },
  onNotchToggle(fn) {
    notchTogglers.add(fn);
    const off = realBridge.onNotchToggle(fn);
    return () => {
      notchTogglers.delete(fn);
      off();
    };
  },
};

/** Unfold the panel on this screen at an area ("settings", "voice"). False when this window has
 * no notch (the old panel window, another monitor's overlay). */
export function openNotch(tab: string): boolean {
  notchOpeners.forEach((fn) => fn(tab));
  return notchOpeners.size > 0;
}

/** Fold the panel if it is open, open it if it is folded: what Ctrl+Alt+W does. */
export function toggleNotch(): boolean {
  notchTogglers.forEach((fn) => fn());
  return notchTogglers.size > 0;
}

const params = new URLSearchParams(location.search);

export function currentDisplay(): DisplayInfo {
  const raw = params.get("display");
  if (raw) return JSON.parse(raw) as DisplayInfo;
  // Browser preview: pretend the viewport is a primary display at the origin.
  return {
    id: 0,
    primary: true,
    bounds: { x: 0, y: 0, width: innerWidth, height: innerHeight },
    scaleFactor: Number(params.get("scale") ?? 1),
    physOrigin: { x: 0, y: 0 },
    physSize: { width: innerWidth, height: innerHeight },
  };
}

export const backendUrl = params.get("backend") ?? "http://127.0.0.1:8766";

/** A brain URL that carries the launch key (WebSocket, <img>, textures and fetches alike). */
export function brainUrl(path: string, base: string = backendUrl): string {
  const url = new URL(path, base);
  url.searchParams.set("key", bridge.brainKey ?? "");
  return url.toString();
}

/** "Control+Alt+Space" -> ["Ctrl", "Alt", "Space"] for display. */
export function keysOf(accelerator: string | null | undefined): string[] {
  return accelerator ? accelerator.split("+").map((k) => (k === "Control" ? "Ctrl" : k)) : [];
}

/** Physical screen px (what the brain sends) -> CSS px inside this overlay window. */
export function toLocal(x: number, y: number, d: DisplayInfo = currentDisplay()): [number, number] {
  return [(x - d.physOrigin.x) / d.scaleFactor, (y - d.physOrigin.y) / d.scaleFactor];
}

/** A distance in physical px, in this overlay's own px. */
export function spanToLocal(dx: number, dy: number, d: DisplayInfo = currentDisplay()): [number, number] {
  return [dx / d.scaleFactor, dy / d.scaleFactor];
}

export function rectToLocal(r: [number, number, number, number], d: DisplayInfo = currentDisplay()) {
  const [x, y] = toLocal(r[0], r[1], d);
  return { x, y, w: r[2] / d.scaleFactor, h: r[3] / d.scaleFactor };
}

/** Is a physical-px point on this overlay's display? */
export function onThisDisplay(x: number, y: number, d: DisplayInfo = currentDisplay()): boolean {
  return x >= d.physOrigin.x && y >= d.physOrigin.y && x < d.physOrigin.x + d.physSize.width && y < d.physOrigin.y + d.physSize.height;
}

/** Cursor points from Electron are global DIP; convert to this window's CSS px. */
export function cursorToLocal(p: { x: number; y: number }, d: DisplayInfo = currentDisplay()): [number, number] | null {
  if (!bridge.electron) return [p.x, p.y];
  const { x, y, width, height } = d.bounds;
  if (p.x < x || p.y < y || p.x >= x + width || p.y >= y + height) return null;
  return [p.x - x, p.y - y];
}
