/**
 * The voice studio. Pick who Pyxi sounds like: every voice has a signature (a little waveform
 * drawn from its name, so no two look alike) and a personality, and tapping one plays a short
 * line in character. Engine, speed, language and captions apply from the next sentence.
 * Google's voices come first: they are what Pyxi speaks with for anyone signed in, on every
 * plan. The voice on this PC is the one that works offline, and takes over when they can't.
 */
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { AudioQueue } from "../shared/audio";
import { bridge } from "../shared/bridge";
import { Play, Stop } from "../shared/icons";
import type { VoiceInfo, VoicePublic } from "../shared/protocol";
import { brain } from "../shared/socket";
import "./plans.css";
import { usePanel } from "./store";
import { type Engine, ENGINES, INCLUDED_LINE, keySteps, looksLikeKey, OFFLINE_MARK, packButton, packLine, previewToPlay } from "./voiceText";

const player = new AudioQueue();

const SPEEDS = [0.8, 0.9, 1, 1.1, 1.25];

/** Pyxi's own voice: download it, or fetch a fresh copy, with how far along it is. */
function VoicePackBox({ installed }: { installed: boolean }) {
  const pack = usePanel((s) => s.voicePack);
  const button = packButton(pack, installed);
  const line = packLine(pack, installed);
  const fetch = () => {
    usePanel.setState({ voicePack: { state: "downloading", percent: 0, message: "" } });
    brain.send({ type: "voice_pack", repair: installed });
  };
  return (
    <div className={installed ? "studio-repair" : "studio-setup"}>
      {!installed && <b>Pyxi's own voice isn't on this PC yet</b>}
      <button className={installed ? "ghost" : "primary"} disabled={button.busy} onClick={fetch}>{button.label}</button>
      {pack?.state === "downloading" && <div className="studio-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pack.percent}><i style={{ width: `${pack.percent}%` }} /></div>}
      <p className={line.tone === "warn" ? "studio-warn" : line.tone === "good" ? "studio-good" : ""}>{line.text}</p>
    </div>
  );
}

/** A cloud voice's key: pasted here, kept encrypted on this PC by the brain, never shown again. */
function KeyBox({ engine, name, site }: { engine: Engine; name: string; site: string }) {
  const result = usePanel((s) => s.voiceKey);
  const [key, setKey] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => setSaving(false), [result]);
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (!looksLikeKey(key)) return;
    setSaving(true);
    usePanel.setState({ voiceKey: null });
    brain.send({ type: "voice_key", engine, key: key.trim() });
    setKey(""); // it is with the brain now: nothing of it stays in this window
  };
  const said = result && result.engine === engine ? result : null;
  return (
    <form className="studio-setup" onSubmit={save}>
      <b>Connect {name}</b>
      <ol>{keySteps(name).map((s) => <li key={s}>{s}</li>)}</ol>
      <button type="button" className="ghost" onClick={() => bridge.openExternal(site)}>Open {name}</button>
      <div className="beta-row studio-key">
        <input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder={`Paste your ${name} key`} autoComplete="off" spellCheck={false} aria-label={`${name} key`} />
        <button className="primary" type="submit" disabled={saving || !looksLikeKey(key)}>{saving ? "Checking" : "Save"}</button>
      </div>
      {said && <p className={said.ok ? "studio-good" : "studio-warn"}>{said.message}</p>}
    </form>
  );
}

export function VoiceStudio() {
  const hello = usePanel((s) => s.hello);
  const catalog = usePanel((s) => s.voiceCatalog);
  const live = usePanel((s) => s.voice) ?? hello?.voice ?? null;
  const preview = usePanel((s) => s.voicePreview);
  const keyResult = usePanel((s) => s.voiceKey);
  const [playing, setPlaying] = useState<string | null>(null);
  const [engine, setEngine] = useState<VoicePublic["engine"]>(live?.engine ?? "gemini");

  useEffect(() => brain.send({ type: "voice_catalog" }), []);
  useEffect(() => {
    if (live) setEngine(live.engine);
  }, [live?.engine]);

  // Play a preview when it arrives, and only one asked for here: pressing a voice. Opening
  // the tab plays nothing (the last preview is still in the store), and leaving it stops one
  // that is playing.
  const opened = useRef(Date.now());
  const played = useRef(0);
  useEffect(() => {
    if (!preview || !previewToPlay(preview, opened.current, played.current)) return;
    played.current = preview.at;
    player.stop();
    if (preview.failed) {
      // That voice could not speak (the note above the voices says why). Another voice
      // saying its line made every voice sound the same (live, 4 December).
      setPlaying(null);
      return;
    }
    player.enqueue({ b64: preview.audio, text: preview.text, onEnd: () => setPlaying(null) });
  }, [preview]);
  useEffect(() => () => player.stop(), []);

  if (!live) return <p className="muted">Pyxi is waking up…</p>;
  const set = (key: string, value: unknown) => brain.send({ type: "set", key, value });
  const voices = catalog?.[engine] ?? [];
  const current = [...(catalog?.[live.engine] ?? [])].find((v) => v.id === live.voice);
  const ready = live.available[engine];
  const info = ENGINES.find((e) => e.id === engine)!;

  const listen = (v: VoiceInfo) => {
    if (playing === v.id) {
      player.stop();
      setPlaying(null);
      return;
    }
    setPlaying(v.id);
    brain.send({ type: "voice_preview", engine: v.engine, voice: v.id, speed: live.speed });
  };
  const choose = (v: VoiceInfo) => {
    if (live.engine !== v.engine) set("voice_engine", v.engine);
    set("voice", v.id);
    listen(v);
  };

  return (
    <div className="studio">
      <section className="now">
        <Signature id={live.voice} big active={playing === live.voice} />
        <div className="now-text">
          <div className="now-kicker">Pyxi sounds like</div>
          <div className="now-name">{current?.name ?? live.voice}<span>{current?.vibe}</span></div>
          <div className="now-engine">{ENGINES.find((e) => e.id === live.engine)?.name}{current?.accent ? ` · ${current.accent}` : ""}</div>
        </div>
        {current && (
          <button className={`round ${playing === current.id ? "on" : ""}`} onClick={() => listen(current)} aria-label="Hear it">
            {playing === current.id ? <Stop /> : <Play />}
          </button>
        )}
      </section>
      <div className="segmented">
        {ENGINES.map((e) => (
          <button key={e.id} className={engine === e.id ? "on" : ""} onClick={() => setEngine(e.id)}>
            {e.name}
            {e.id === "kokoro" && <em className="tn-mark free">{OFFLINE_MARK}</em>}
            {!live.available[e.id] && <i title="Needs a key" />}
          </button>
        ))}
      </div>
      <p className="studio-blurb">{info.blurb}</p>
      {/* Right above the voices pressed, not at the top of the tab, which is scrolled away. */}
      {live.error && <div className="studio-note warn">{live.error}</div>}

      {!ready && info.site ? (
        <KeyBox engine={engine} name={info.name} site={info.site} />
      ) : !ready ? (
        <VoicePackBox installed={false} />
      ) : (
        <div className="voice-grid">
          {voices.map((v) => (
            <button key={v.id} className={`voice-card ${live.engine === v.engine && live.voice === v.id ? "on" : ""} ${playing === v.id ? "playing" : ""}`} onClick={() => choose(v)} title={`Use ${v.name}`}>
              <Signature id={v.id} active={playing === v.id} />
              <b>{v.name}</b>
              <span>{v.vibe}{v.accent ? ` · ${v.accent}` : ""}</span>
            </button>
          ))}
          {!voices.length && <p className="muted">Loading voices…</p>}
        </div>
      )}
      {ready && engine === "kokoro" && <VoicePackBox installed />}
      {ready && engine !== "kokoro" && live.included?.[engine] && <p className="studio-blurb">{INCLUDED_LINE}</p>}
      {ready && engine !== "kokoro" && live.own_keys?.[engine] && (
        <div className="studio-repair">
          <button className="ghost" onClick={() => brain.send({ type: "voice_key", engine, forget: true })}>Remove my {info.name} key from this PC</button>
          {keyResult?.engine === engine && <p className={keyResult.ok ? "studio-good" : "studio-warn"}>{keyResult.message}</p>}
        </div>
      )}

      <h4>Speed</h4>
      <div className="chips-row">
        {SPEEDS.map((s) => (
          <button key={s} className={Math.abs(live.speed - s) < 0.01 ? "on" : ""} onClick={() => set("voice_speed", s)}>{s === 1 ? "1x" : `${s}x`}</button>
        ))}
      </div>

      <h4>Language</h4>
      <label className="select-row">
        <span>Speak to me in</span>
        <select value={live.language} onChange={(e) => set("voice_language", e.target.value)}>
          {Object.entries(live.languages).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </label>
      <p className="studio-blurb">
        {live.language === "auto"
          ? "Pyxi listens for the language you speak and answers in it. The first time, it downloads a multilingual listening model (about 480 MB). English is heard on this PC; Bengali is heard online and answered by Mitali, the Bengali voice."
          : live.language === "bn"
            ? `Pyxi listens in Bengali and answers in Bengali. Mitali, the Bengali voice, runs on this PC${live.available.bengali ? "" : " and downloads once (about 108 MB)"}${live.engine !== "kokoro" ? `, and takes over if ${ENGINES.find((e) => e.id === live.engine)?.name} can't speak` : ""}. Listening to Bengali needs the internet.`
            : "Pyxi listens and answers in this language."}
      </p>

      <h4>Listening</h4>
      <label className="toggle-row">
        <span>Turn my speech into text on this PC only</span>
        <input type="checkbox" className="switch" checked={!!live.listen_here} onChange={(e) => set("listen_here", e.target.checked)} />
      </label>
      <p className="muted">
        {live.listen_here
          ? "Your voice never leaves this PC. Names and unusual words are misheard more often."
          : "Pyxi hears you through its cloud model, which gets names and accents right. Your voice is sent to be written down, and Pyxi does not keep it. Offline, this PC listens instead."}
      </p>

      <label className="toggle-row">
        <span>Keep listening after Pyxi answers</span>
        <input type="checkbox" className="switch" checked={!!live.keep_listening} onChange={(e) => set("keep_listening", e.target.checked)} />
      </label>
      <p className="muted">
        {live.keep_listening
          ? "After a spoken answer the microphone stays on for a few seconds, so you can ask the next thing without a key. Say nothing and it closes."
          : "Press the talk key for each question."}
      </p>

      <h4>Captions</h4>
      <label className="toggle-row">
        <span>Show what Pyxi says in the notch while it talks</span>
        <input type="checkbox" className="switch" checked={live.captions} onChange={(e) => set("captions", e.target.checked)} />
      </label>
    </div>
  );
}

/** A voice's signature: a symmetric little waveform seeded by its id. Bars breathe while it plays. */
function Signature({ id, big = false, active = false }: { id: string; big?: boolean; active?: boolean }) {
  const bars = useMemo(() => {
    let h = 2166136261;
    for (const c of id) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
    const rand = () => ((h = Math.imul(h ^ (h >>> 15), 2246822507) >>> 0) % 1000) / 1000;
    const n = 9;
    const half = Array.from({ length: Math.ceil(n / 2) }, (_, i) => 0.25 + 0.75 * rand() * (0.55 + 0.45 * Math.sin(((i + 1) / (n / 2)) * Math.PI * 0.5)));
    return [...half.slice(1).reverse(), ...half];
  }, [id]);
  const hue = useMemo(() => {
    let s = 0;
    for (const c of id) s = (s * 31 + c.charCodeAt(0)) % 360;
    return 190 + (s % 70); // ice to violet, Pyxi's family of colours
  }, [id]);
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!active) return;
    let raf = 0;
    const tick = (t: number) => {
      const level = player.level();
      ref.current?.querySelectorAll("i").forEach((el, i) => {
        const wobble = 0.65 + 0.35 * Math.sin(t / 120 + i * 1.3);
        (el as HTMLElement).style.transform = `scaleY(${(0.35 + Math.min(1, level * 1.8) * wobble).toFixed(3)})`;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      ref.current?.querySelectorAll("i").forEach((el) => ((el as HTMLElement).style.transform = ""));
    };
  }, [active]);
  return (
    <span ref={ref} className={`signature ${big ? "big" : ""} ${active ? "active" : ""}`} style={{ ["--h" as string]: hue }}>
      {bars.map((b, i) => <i key={i} style={{ height: `${Math.round(b * 100)}%` }} />)}
    </span>
  );
}
