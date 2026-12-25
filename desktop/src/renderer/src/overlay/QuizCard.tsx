/**
 * A quiz to play: one question on a card in the middle of the screen, its choices as four coloured
 * tiles. A press marks it at once; so does saying "B" or the answer. A question with no choices is
 * a flashcard: it turns over, and the person says whether they had it. At the end, the score,
 * another go at the ones they missed, and the quiz as slides or a Word sheet to keep.
 * Everything here is what the brain sent (companion/quizcard.py): nothing is marked on this side.
 */
import { bridge } from "../shared/bridge";
import { Close } from "../shared/icons";
import type { QuizCard as Quiz } from "../shared/protocol";
import { trusted } from "../shared/trusted";
import { brain } from "../shared/socket";
import { useCardLife } from "./cardLife";
import { Interactive } from "./Interactive";
import { dots, endLine, LETTERS, markLine, saveLabel, tileTone, wide } from "./quizText";
import { useOverlay } from "./store";

const LINGER_MS = 600_000; // they may be thinking, or have gone to look it up

export function QuizCard() {
  const card = useOverlay((s) => s.quiz);
  const close = useOverlay((s) => s.closeQuiz);
  const life = useCardLife(card ? `${card.id} ${card.n} ${card.state}` : undefined, LINGER_MS, close);
  if (!card) return null;
  const act = (action: "flip" | "next" | "again") => trusted(() => brain.send({ type: "quiz", id: card.id, action }));
  return (
    <Interactive className={`qz-wrap ${life.leaving ? "leaving" : ""}`} onEnter={life.onEnter} onLeave={life.onLeave}>
      <div className="pc-card qz-card">
        <button className="pc-close" onClick={close} aria-label="Close the quiz"><Close /></button>
        <div className="qz-top">
          <i className={`pc-lamp ${life.talking ? "live" : ""}`} aria-hidden="true" />
          <b>{card.title}</b>
        </div>
        <div className="qz-dots" role="img" aria-label={`Question ${card.n} of ${card.total}, ${card.right} right`}>
          {dots(card).map((d, i) => <i key={i} className={d} />)}
        </div>
        {card.state === "done" ? <Score card={card} again={act("again")} close={close} /> : card.choices?.length ? <Pick card={card} next={act("next")} /> : <Flip card={card} flip={act("flip")} />}
        <div className="qz-foot">
          <span>{card.state === "done" ? card.note : card.choices?.length ? "Press one, or say it" : "Say it, or turn it over"}</span>
          <Save card={card} form="slides" />
          <Save card={card} form="word" />
        </div>
      </div>
    </Interactive>
  );
}

function Pick({ card, next }: { card: Quiz; next: (e: { isTrusted: boolean }) => void }) {
  const marked = card.state === "marked";
  return (
    <div className="qz-ask" key={card.n}>
      <div className="qz-q">{card.q}</div>
      <div className={`qz-tiles ${wide(card.choices!) ? "wide" : ""}`}>
        {card.choices!.map((c, i) => (
          <button key={i} className={`qz-tile t${i % 4} ${tileTone(card, i)}`} style={{ ["--n" as string]: i }} disabled={marked} aria-label={`${LETTERS[i]}, ${c}`} onClick={trusted(() => brain.send({ type: "quiz", id: card.id, action: "pick", choice: i }))}>
            <i aria-hidden="true">{LETTERS[i]}</i>
            <span>{c}</span>
          </button>
        ))}
      </div>
      {marked && (
        <div className={`qz-mark ${card.marks.at(-1) ? "right" : "wrong"}`}>
          <p><b>{markLine(card)}</b> {card.why}</p>
          <button className="pc-btn primary" onClick={next}>{card.marks.length >= card.total ? "See the score" : "Next"}</button>
        </div>
      )}
    </div>
  );
}

function Flip({ card, flip }: { card: Quiz; flip: (e: { isTrusted: boolean }) => void }) {
  const knew = (right: boolean) => trusted(() => brain.send({ type: "quiz", id: card.id, action: "knew", right }));
  const turned = card.state !== "ask";
  return (
    <div className="qz-ask" key={card.n}>
      <div className={`qz-flip ${turned ? "turned" : ""}`}>
        <div className="qz-side front" aria-hidden={turned}>{card.q}</div>
        <div className="qz-side back" aria-hidden={!turned}>
          <span>{card.a}</span>
          {card.where && <small>{card.where}</small>}
        </div>
      </div>
      <div className="qz-knew">
        {card.state === "ask" && <button className="pc-btn primary" onClick={flip}>Turn it over</button>}
        {card.state === "flipped" && <>
          <button className="pc-btn" onClick={knew(false)}>I missed it</button>
          <button className="pc-btn primary" onClick={knew(true)}>I had it</button>
        </>}
        {card.state === "marked" && <b className={card.marks.at(-1) ? "right" : "wrong"}>{markLine(card)}</b>}
      </div>
    </div>
  );
}

function Score({ card, again, close }: { card: Quiz; again: (e: { isTrusted: boolean }) => void; close: () => void }) {
  return (
    <div className="qz-score">
      <div className="qz-ring" style={{ ["--share" as string]: card.total ? card.right / card.total : 0 }}>
        <b>{card.right}</b><small>of {card.total}</small>
      </div>
      <div>
        <p>{endLine(card)}</p>
        <div className="qz-knew">
          <button className="pc-btn primary" onClick={again}>{card.missed ? `Go again on ${card.missed}` : "Play it again"}</button>
          <button className="pc-btn" onClick={close}>Done</button>
        </div>
      </div>
    </div>
  );
}

function Save({ card, form }: { card: Quiz; form: "slides" | "word" }) {
  const path = card.files[form];
  return (
    <button className={`qz-save ${path ? "ready" : ""}`} disabled={!!card.saving} onClick={trusted(() => (path ? void bridge.openFile(path) : brain.send({ type: "quiz", id: card.id, action: "save", form })))}>
      {saveLabel(card, form)}
    </button>
  );
}
