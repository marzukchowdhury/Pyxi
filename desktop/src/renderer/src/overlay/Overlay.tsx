import { stopChime } from "../shared/chime";
import { useCallback, useEffect, useRef } from "react";
import { Recorder } from "../shared/audio";
import { bridge } from "../shared/bridge";
import type { DictationOutcome } from "../shared/protocol";
import { brain } from "../shared/socket";
import { Annotations } from "./Annotations";
import { AnswerCard } from "./AnswerCard";
import { DictationSign } from "./DictationSign";
import { FOLLOW_UP_WAIT_MS, HANDS_FREE_WAIT_MS, listenAgain, worthSending } from "./followUp";
import { DICTATION_MAX_MS, type DictationView, micBlockedCard, micProblem, OWN_NOTES, tooQuiet } from "./dictationText";
import { guideClick } from "./guideMarks";
import { Hearing } from "./Hearing";
import { NotesCard } from "./NotesCard";
import { Notch } from "./Notch";
import { ObjectPanel } from "./ObjectPanel";
import { OfferCard } from "./OfferCard";
import { Onboarding } from "./onboarding/Onboarding";
import { SketchBoard } from "./SketchBoard";
import { Presence } from "./Presence";
import { PriceTag } from "./PriceTag";
import { Requests } from "./Requests";
import { Safe } from "./Safe";
import { ScenePanel } from "./ScenePanel";
import { isPrimary, useOverlay, voice } from "./store";
import { Team } from "./Team";
import { Walkthrough } from "./Walkthrough";
import { ClearChip } from "./ClearChip";
import { PairCodeCard } from "./PairCodeCard";
import { PlacesCard } from "./PlacesCard";
import { BookingCard } from "./BookingCard";
import { DiningCard } from "./DiningCard";
import { ProductsCard } from "./ProductsCard";
import { QuizCard } from "./QuizCard";
import { ResultSheet } from "./ResultSheet";
import { useMood } from "../shared/mood";
// Last, so the cards' own look wins over the older rules it replaces (overlay.css, notesCard.css).
import "./cards.css";

const backdrop = new URLSearchParams(location.search).get("backdrop");

/** A microphone that Windows blocked: the notice's words on a card, with the button that opens
 * the Windows microphone page. Any other microphone problem keeps its notice and no card. */
function showMicCard(reason: string): void {
  const card = micBlockedCard(reason);
  if (card) useOverlay.setState((s) => ({ toasts: [card, ...s.toasts.filter((t) => t.job_id !== card.job_id)].slice(0, 3) }));
}

export function Overlay() {
  const recorder = useRef(new Recorder());
  const dictation = useRef(new Recorder()); // the same microphone path, kept apart from a question's
  const cancelDictation = useRef<() => void>(() => {});
  const discard = useRef(false);
  const askedByVoice = useRef(false); // the question now being answered was spoken (keep listening)
  const connected = useOverlay((s) => s.connected);
  // The cards and drawings wear the same mood as the opened panel: paper, or lights off.
  const mood = useMood();

  // Push-to-talk: the hotkey toggles recording; silence after speech also ends it.
  useEffect(() => {
    if (!isPrimary) return;
    return bridge.onPtt(async () => {
      const rec = recorder.current;
      if (rec.active) {
        rec.stop();
        return;
      }
      if (dictation.current.busy) return; // dictating: the microphone is taken, finish that first
      voice.stop();
      // No "interrupt" here: ptt_start quiets Pyxi's voice and has her hands wait for the
      // words. An interrupt sent first stopped the mouse for good, so every request spoken
      // while she worked ended that work with "Stopped, as you asked".
      brain.send({ type: "ptt_start" });
      useOverlay.setState({ listening: true, state: "listening" });
      try {
        await rec.start((data, mime) => {
          useOverlay.setState({ listening: false });
          askedByVoice.current = true;
          brain.send({ type: "audio", data, mime });
        });
      } catch (err) {
        console.warn("microphone unavailable", err);
        useOverlay.setState({ listening: false });
        brain.send({ type: "ptt_cancel" });
        const reason = err instanceof Error ? `${err.name}: ${err.message}` : String(err);
        // What to do about it, in the same words dictation uses: never the browser's own
        // error after it ("... (NotAllowedError: Permission denied)").
        brain.send({ type: "notice", message: micProblem(reason) });
        showMicCard(reason); // blocked by Windows: the card has Open microphone settings
      }
    });
  }, []);

  // Hold Ctrl + Alt: start on press, send on release, discard if another key interrupts.
  useEffect(() => {
    if (!isPrimary) return;
    const rec = recorder.current;
    const offDown = bridge.onPttDown(async () => {
      if (rec.active || dictation.current.busy) return; // (dictating: finish that first)
      stopChime(); // talking to Pyxi is "I'm up"
      voice.stop();
      brain.send({ type: "ptt_start" }); // (no "interrupt": see the toggle key above)
      useOverlay.setState({ listening: true, state: "listening" });
      try {
        await rec.start((data, mime) => {
          useOverlay.setState({ listening: false });
          if (discard.current) {
            discard.current = false;
            brain.send({ type: "ptt_cancel" });
          } else {
            askedByVoice.current = true;
            brain.send({ type: "audio", data, mime });
          }
        }, false);
      } catch (err) {
        useOverlay.setState({ listening: false });
        brain.send({ type: "ptt_cancel" });
        const reason = err instanceof Error ? `${err.name}: ${err.message}` : String(err);
        console.warn("microphone unavailable", err);
        brain.send({ type: "notice", message: micProblem(reason) }); // blocked, none, or in use: each says what to do
        showMicCard(reason);
      }
    });
    const offUp = bridge.onPttUp(() => {
      // "Got it" the instant the keys come up, at the notch and on the firefly: the brain says
      // the same a moment later, once the recording has been packed up and sent, and that
      // moment read as Pyxi not having heard. Whatever the brain says next replaces this (a
      // recording that turns out empty is cancelled there, which sets it back to idle).
      if (rec.active && !discard.current && useOverlay.getState().state === "listening") useOverlay.setState({ state: "transcribing" });
      rec.stop();
    });
    const offCancel = bridge.onPttCancel(() => {
      discard.current = true;
      rec.stop();
    });
    return () => {
      offDown();
      offUp();
      offCancel();
    };
  }, []);

  // Keep listening (Voice settings): once a spoken answer has finished, the microphone opens
  // again for a few seconds, so the next question needs no key. Nobody speaking closes it
  // without a sound and nothing is sent; speaking makes it an ordinary spoken question.
  useEffect(() => {
    if (!isPrimary) return;
    const rec = recorder.current;
    let aloud = false; // Pyxi answered out loud since the question
    let timer: number | undefined;
    let waited = 0;
    const open = async () => {
      askedByVoice.current = false; // one follow-up per answer: it is re-armed only by speech
      aloud = false;
      // Hands-free ("Pyxi, stay with me"): open for two minutes, and whatever is said goes to
      // the brain marked so, which starts a turn only on words for Pyxi.
      const handsFree = useOverlay.getState().handsFree;
      brain.send(handsFree ? { type: "ptt_start", hands_free: true } : { type: "ptt_start" }); // (a session's own opening holds nothing)
      useOverlay.setState({ listening: true, state: "listening" });
      try {
        await rec.start(
          (data, mime) => {
            useOverlay.setState({ listening: false });
            if (worthSending(rec.spoke, rec.ms)) {
              askedByVoice.current = true;
              brain.send(handsFree ? { type: "audio", data, mime, hands_free: true } : { type: "audio", data, mime });
            } else {
              brain.send({ type: "ptt_cancel" });
              if (handsFree && !rec.spoke && useOverlay.getState().handsFree) {
                // Two minutes and nobody spoke: the session ends, and the brain is told.
                useOverlay.setState({ handsFree: false });
                brain.send({ type: "hands_free", on: false });
              }
            }
          },
          true,
          60000,
          handsFree ? HANDS_FREE_WAIT_MS : FOLLOW_UP_WAIT_MS,
        );
      } catch (err) {
        console.warn("keep listening: microphone unavailable", err);
        useOverlay.setState({ listening: false });
        brain.send({ type: "ptt_cancel" });
      }
    };
    const check = () => {
      const s = useOverlay.getState();
      // Still finishing the last sentence: wait for it (up to a minute), then decide.
      if (s.state === "idle" && voice.busy && waited < 60_000) {
        waited += 300;
        timer = window.setTimeout(check, 300);
        return;
      }
      const go = listenAgain({
        keepListening: s.keepListening,
        askedByVoice: askedByVoice.current,
        answeredAloud: aloud,
        state: s.state,
        voiceBusy: voice.busy,
        micBusy: rec.busy || dictation.current.busy,
        connected: s.connected,
        paused: s.paused,
        handsFree: s.handsFree,
      });
      if (go) void open();
    };
    const off = useOverlay.subscribe((s, before) => {
      if (s.handsFree && !before.handsFree) {
        waited = 0;
        window.clearTimeout(timer);
        timer = window.setTimeout(check, 350); // the session began: open once Pyxi has said so
        return;
      }
      if (!s.handsFree && before.handsFree && rec.active) rec.stop(); // ended (Stop, "that's all")
      if (s.state === before.state) return;
      if (s.state === "listening" || s.state === "transcribing") aloud = false; // a new question
      if (s.state === "speaking") aloud = true;
      window.clearTimeout(timer);
      if (s.state === "idle" && (s.handsFree || (askedByVoice.current && s.keepListening))) {
        waited = 0;
        timer = window.setTimeout(check, 350); // a moment of quiet first: never on her last word
      }
    });
    return () => {
      off();
      window.clearTimeout(timer);
    };
  }, []);

  // Dictation (hold Ctrl + Windows, or a press to start and a press to stop): record, then the
  // brain types what was said where the cursor is. It never becomes a question for Pyxi, and
  // Pyxi's own state is left alone: the sign (DictationSign) is all that shows. The brain is
  // told while it runs, so a job that ends meanwhile is not announced over the dictation.
  useEffect(() => {
    if (!isPrimary) return;
    const rec = dictation.current;
    let drop = false; // this recording is not to be written down
    let late: number | undefined; // the brain never answered
    const show = (view: DictationView) => useOverlay.setState({ dictation: view });
    const ended = (how: DictationOutcome, note: string) => show({ phase: "done", how, text: "", note, at: performance.now() });
    const offDown = bridge.onDictateDown(async (how) => {
      if (rec.busy) return;
      // One thing at a time with the microphone: a question being asked is not cut off.
      if (recorder.current.busy) return ended("failed", OWN_NOTES.asking);
      if (!useOverlay.getState().connected) return ended("failed", OWN_NOTES.offline);
      voice.stop(); // Pyxi's own voice would be written down with theirs
      drop = false;
      brain.send({ type: "dictating", on: true, here: how.here });
      show({ phase: "listening", mode: how.mode, keys: how.keys, at: performance.now() });
      bridge.dictationState("recording");
      try {
        await rec.start((data, mime) => {
          if (drop) {
            // Cancelled, or refused (a password box): whoever dropped it has set the sign.
            drop = false;
            brain.send({ type: "dictating", on: false });
          } else if (tooQuiet(rec.peak, rec.ms)) {
            brain.send({ type: "dictating", on: false });
            ended("nothing", OWN_NOTES.nothing);
          } else {
            brain.send({ type: "dictate", data, mime, polish: how.polish, here: how.here }); // the brain takes it from here
            show({ phase: "working", at: performance.now() });
            bridge.dictationState("working");
            clearTimeout(late);
            late = window.setTimeout(() => {
              if (useOverlay.getState().dictation?.phase !== "working") return;
              brain.send({ type: "dictate_cancel" });
              ended("failed", OWN_NOTES.silent);
            }, 95_000);
          }
        }, false, DICTATION_MAX_MS);
      } catch (err) {
        console.warn("dictation: microphone unavailable", err);
        brain.send({ type: "dictating", on: false });
        const reason = err instanceof Error ? `${err.name}: ${err.message}` : String(err);
        ended("failed", micProblem(reason));
        showMicCard(reason);
      }
    });
    const offUp = bridge.onDictateUp(() => rec.stop());
    const cancel = () => {
      const now = useOverlay.getState().dictation;
      if (rec.busy || now?.phase === "listening") {
        // (Listening but no longer recording: they let go a moment ago and the sound is
        // still being packed up. It is dropped all the same.)
        drop = true;
        rec.stop();
        ended("cancelled", OWN_NOTES.cancelled);
      } else if (now?.phase === "working") {
        brain.send({ type: "dictate_cancel" });
        ended("cancelled", OWN_NOTES.cancelled);
      }
    };
    cancelDictation.current = cancel;
    const offCancel = bridge.onDictateCancel(cancel);
    // Whatever ended it (the brain's answer, a refusal, Esc, the microphone): a recording still
    // running is dropped, the keys are told it is over, and nothing waits for an answer.
    const offStore = useOverlay.subscribe((s, before) => {
      if (s.dictation === before.dictation || (s.dictation && s.dictation.phase !== "done")) return;
      clearTimeout(late);
      if (rec.busy || before.dictation?.phase === "listening") {
        drop = true;
        rec.stop();
      }
      bridge.dictationState("idle");
    });
    return () => {
      offDown();
      offUp();
      offCancel();
      offStore();
      clearTimeout(late);
    };
  }, []);

  // Guides: a click on the mark is the step done (for click steps); a click anywhere else may
  // be them going another way, so the brain checks whether the screen changed.
  useEffect(() => {
    let lastElsewhere = 0;
    return bridge.onGlobalClick(({ x, y }) => {
      // Every screen's overlay hears every click; only the one holding the mark answers.
      const what = guideClick(useOverlay.getState().annotations.find((a) => a.guide && a.rect), x, y);
      if (what === "clicked") {
        useOverlay.setState((s) => ({ annotations: s.annotations.filter((a) => !a.guide) }));
        brain.send({ type: "guide_clicked", how: "clicked" });
      } else if (what && performance.now() - lastElsewhere > 1500) {
        lastElsewhere = performance.now();
        brain.send({ type: "guide_clicked", how: what });
      }
    });
  }, []);

  useEffect(() => bridge.onDismiss(() => {
    stopChime();
    useOverlay.getState().dismissAll();
    brain.send({ type: "clear" });
  }), []);
  // Tell the brain whether the overlay is visible to captures, so it can blank it for its own.
  useEffect(() => {
    if (!isPrimary) return;
    const tell = (value: boolean) => brain.send({ type: "set", key: "overlay_in_capture", value });
    void bridge.shareVisible().then(tell);
    const offStatus = brain.onStatus((up) => up && void bridge.shareVisible().then(tell));
    const offChange = bridge.onShareVisible(tell);
    return () => {
      offStatus();
      offChange();
    };
  }, []);

  useEffect(() => bridge.onMuteToggle((muted) => {
    voice.muted = muted;
    if (muted) voice.stop();
  }), []);
  useEffect(() => bridge.onPrivacyToggle(() => brain.send({ type: "set", key: "privacy_paused", value: !useOverlay.getState().paused })), []);

  const micLevel = useCallback(() => (recorder.current.active ? recorder.current.level : 0), []);
  const dictationLevel = useCallback(() => (dictation.current.active ? dictation.current.level : 0), []);
  const stopDictation = useCallback(() => {
    cancelDictation.current();
    bridge.releaseFocus(); // the click took the keyboard: back to the app they were in
  }, []);

  // What a failed surface waits for before it tries again (Safe.tsx).
  const line = useOverlay((s) => s.chat.at(-1)?.id);
  const scene = useOverlay((s) => s.scene?.spec);
  const object = useOverlay((s) => s.object?.spec);
  const sketch = useOverlay((s) => s.sketch);

  return (
    <div className={`overlay ${backdrop ? "with-backdrop" : ""}`} data-cards={mood}>
      {backdrop && <FakeDesktop />}
      <Safe name="Annotations" again={line}><Annotations /></Safe>
      <Safe name="NotesCard" again={line}><NotesCard /></Safe>
      <Safe name="AnswerCard" again={line}><AnswerCard /></Safe>
      <Safe name="PlacesCard" again={line}><PlacesCard /></Safe>
      <Safe name="ProductsCard" again={line}><ProductsCard /></Safe>
      <Safe name="QuizCard" again={line}><QuizCard /></Safe>
      <Safe name="DiningCard" again={line}><DiningCard /></Safe>
      <Safe name="BookingCard" again={line}><BookingCard /></Safe>
      <Safe name="ResultSheet" again={line}><ResultSheet /></Safe>
      <Safe name="OfferCard" again={line}><OfferCard /></Safe>
      <Safe name="ClearChip" again={line}><ClearChip /></Safe>
      <Safe name="PairCodeCard" again={line}><PairCodeCard /></Safe>
      <Safe name="ScenePanel" again={scene} onError={() => useOverlay.setState({ scene: null })}><ScenePanel /></Safe>
      <Safe name="ObjectPanel" again={object} onError={() => useOverlay.setState({ object: null })}><ObjectPanel /></Safe>
      <Safe name="SketchBoard" again={sketch} onError={() => useOverlay.setState({ sketch: null })}><SketchBoard /></Safe>
      <Safe name="Walkthrough" again={line}><Walkthrough /></Safe>
      <Safe name="PriceTag" again={line}><PriceTag /></Safe>
      <Safe name="Team" again={line}><Team /></Safe>
      <Safe name="Requests" again={line}><Requests /></Safe>
      <Safe name="Hearing" again={line}><Hearing /></Safe>
      <Onboarding />
      <Safe name="Presence" again={line}><Presence micLevel={micLevel} /></Safe>
      {isPrimary && <Safe name="Notch" again={line}><Notch micLevel={micLevel} /></Safe>}
      {isPrimary && <DictationSign level={dictationLevel} onCancel={stopDictation} />}
      {/* The main screen shows connection and privacy state in the notch. */}
      {!isPrimary && !connected && <div className="notice">{import.meta.env.DEV ? <>Waiting for Pyxi's brain <code>pyxi serve</code></> : "Pyxi is waking up"}</div>}
    </div>
  );
}

/** Browser-preview only: a pretend desktop so the overlay has something to sit on. */
function FakeDesktop() {
  return (
    <div className="fake-desktop">
      <div className="fake-window">
        <div className="fake-bar">Settings - App</div>
        <div className="fake-body">
          <div className="fake-side">{["General", "Appearance", "Privacy", "Advanced"].map((t) => <div key={t}>{t}</div>)}</div>
          <div className="fake-main">
            <h3>Appearance</h3>
            <label><input type="checkbox" defaultChecked /> Dark mode</label>
            <label><input type="checkbox" /> Reduce motion</label>
            <button>Export</button>
          </div>
        </div>
      </div>
    </div>
  );
}
