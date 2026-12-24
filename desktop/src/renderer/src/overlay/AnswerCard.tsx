/**
 * The answer card: the cue card's sibling for an answer that isn't about pixels on screen.
 * A pick with its price, up to three facts, where they came from, a picture when the brain found
 * a real one, and one button that opens the shop's search results for it. The same card carries
 * a teammate's finished result, every line of it. It isn't tied to a window, so it stays up when
 * the page changes, then fades once it has been up a while with nobody talking.
 */
import { useEffect, useRef, useState } from "react";
import { bridge } from "../shared/bridge";
import { Close } from "../shared/icons";
import { trusted } from "../shared/trusted";
import { cardButton, cardImage, cardKicker, cardSources, lingerMs } from "./answerCardText";
import { CardTab, Facts } from "./cardKit";
import { SIDE_WIDTHS, type SideCard, sideSpot, TOP_STRIP } from "./cardPlace";
import { Interactive } from "./Interactive";
import "./notesCard.css";
import { useOverlay, voice } from "./store";

export function AnswerCard() {
  const card = useOverlay((s) => s.answerCard);
  const close = useOverlay((s) => s.closeAnswer);
  const others = useOverlay((s) => [s.places ? "places" : null, s.products ? "products" : null, s.dining ? "dining" : null, s.booking ? "booking" : null].filter(Boolean).join(","));
  const [reading, setReading] = useState(false); // the pointer is on the card
  const [leaving, setLeaving] = useState(false);
  const idleSince = useRef(0);

  useEffect(() => {
    if (!card) return;
    setLeaving(false);
    idleSince.current = 0;
    const linger = lingerMs(card);
    const id = window.setInterval(() => {
      const s = useOverlay.getState();
      if (reading || s.state !== "idle" || voice.busy) {
        idleSince.current = 0;
        setLeaving(false);
        return;
      }
      if (!idleSince.current) idleSince.current = performance.now();
      const idle = performance.now() - idleSince.current;
      if (idle > linger) close();
      else if (idle > linger - 700) setLeaving(true);
    }, 250);
    return () => window.clearInterval(id);
  }, [card?.id, reading, close]);

  if (!card) return null;
  const image = cardImage(card.image);
  // A card with only its title so far is not drawn: no large empty box while the rest arrives.
  if (!image && !card.figure && !card.note && !card.facts.length && !card.button) return null;
  // Under the app's own top strip (live, it covered a shop's header and basket), and beside
  // the places card when both are up.
  const view = { w: innerWidth, h: innerHeight };
  const sources = cardSources(card);
  const button = cardButton(card);
  const open = button && (
    <button className="pc-btn primary answer-open" title={button.url} onClick={trusted(() => bridge.openExternal(button.url))}>
      {button.name}
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M11 4h5v5M16 4l-7 7M14 12v3a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h3" /></svg>
    </button>
  );
  return (
    <Interactive
      className={`pc-card pc-answer answer-card kind-${card.kind} ${card.ok ? "" : "failed"} ${image ? "has-picture" : ""} ${leaving ? "leaving" : ""}`}
      style={{ left: sideSpot("answer", others.split(",").filter(Boolean) as SideCard[], view), top: TOP_STRIP, width: SIDE_WIDTHS.answer(view), maxHeight: innerHeight - TOP_STRIP - 24 }}
      onEnter={() => setReading(true)}
      onLeave={() => setReading(false)}
    >
      <CardTab label={cardKicker(card)} />
      <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
      {/* The picture, with the one thing to do about it fixed to its corner. */}
      {image && (
        <div className="answer-picture">
          <img src={image} alt="" draggable={false} />
          {open}
        </div>
      )}
      <div className="pc-title">{card.title}</div>
      {card.figure && <div className="answer-figure"><span>{card.figure}</span></div>}
      {card.note && <div className="answer-note">{card.note}</div>}
      <Facts id={card.id} facts={card.facts} title={card.title} />
      {sources.length > 0 && (
        <div className="answer-sources">
          <span>{card.kind === "answer" ? "Sources" : "Links"}</span>
          {sources.map((s) => (
            <button key={s.url} className="pc-chip" title={s.url} onClick={trusted(() => bridge.openExternal(s.url))}>
              {s.name}
              <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2h6v6M10 2 3 9" /></svg>
            </button>
          ))}
        </div>
      )}
      {!image && open}
    </Interactive>
  );
}
