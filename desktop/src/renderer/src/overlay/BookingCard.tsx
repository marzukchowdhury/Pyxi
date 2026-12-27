/**
 * Where to book it: up to four places down the side of the screen, each a ticket with its picture
 * and where it is, and a stub with its own buttons that tears off when it is used. Book here hands that place to Pyxi's booking, which asks again
 * before anything is confirmed; Website and Map open it in their browser. A card that left before
 * they saw it opens again from Chat's Recent list, or when they ask for it.
 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { bridge } from "../shared/bridge";
import { Close } from "../shared/icons";
import type { BookingCard as Card, BookingPlace } from "../shared/protocol";
import { brain } from "../shared/socket";
import { trusted } from "../shared/trusted";
import { webLink } from "./answerCardText";
import { calendarLeaf, type Drawing, drawingFor, tidyBooking, whenLine } from "./bookingText";
import { useCardLife } from "./cardLife";
import { SIDE_WIDTHS, type SideCard, sideSpot, topEdge } from "./cardPlace";
import { Interactive } from "./Interactive";
import { useOverlay } from "./store";

const LINGER_MS = 600_000; // Pyxi is waiting for their choice: it does not leave while they think

export function BookingCard() {
  const stage = useOverlay((s) => s.stage);
  const card = useOverlay((s) => s.booking);
  const close = useOverlay((s) => s.closeBooking);
  const others = useOverlay((s) => [s.places ? "places" : null, s.products ? "products" : null, s.dining ? "dining" : null].filter(Boolean).join(","));
  const life = useCardLife(card?.id, LINGER_MS, close);
  const inner = useRef<HTMLDivElement>(null);
  const [tall, setTall] = useState(0);
  useLayoutEffect(() => {
    const el = inner.current;
    if (!el) return;
    const measure = () => setTall(el.offsetHeight);
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    measure();
    return () => ro.disconnect();
  }, [card?.id]);
  if (!card) return null;
  const items = tidyBooking(card);
  if (!items.length) return null;
  const view = { w: innerWidth, h: innerHeight };
  const leaf = calendarLeaf(card.when, new Date());
  const top = topEdge(tall + 12, view);
  return (
    <Interactive
      className={`pd-side dn-side bk-side ${view.h < 860 ? "short" : ""} ${life.leaving ? "leaving" : ""}`}
      style={{ left: sideSpot("booking", others.split(",").filter(Boolean) as SideCard[], view, stage), top, width: SIDE_WIDTHS.booking(view), maxHeight: view.h - top - 8 }}
      onEnter={life.onEnter}
      onLeave={life.onLeave}
    >
      <div ref={inner} className="pd-stack">
        <div className={`pc-card pd-head ${leaf ? "bk-head" : ""}`}>
          <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
          {leaf && <span className="bk-leaf" aria-hidden="true"><i>{leaf.day}</i><b>{leaf.date}</b></span>}
          <div>
            <div className="pc-title"><i className={`pc-lamp ${life.talking ? "live" : ""}`} aria-hidden="true" />{card.title}</div>
            <div className="pd-looked">{[whenLine(card.when), card.near ? `around ${card.near}` : ""].filter(Boolean).join(", ")}</div>
          </div>
        </div>
        {items.map((p, i) => <PlaceRow key={`${card.id}${p.id}`} place={p} n={i} card={card} />)}
        <div className="pd-sources">
          <span>Pyxi asks before it confirms.</span>
          <button title="https://www.openstreetmap.org/copyright" onClick={trusted(() => bridge.openExternal("https://www.openstreetmap.org/copyright"))}>© OpenStreetMap</button>
        </div>
      </div>
    </Interactive>
  );
}

function PlaceRow({ place: p, n, card }: { place: BookingPlace; n: number; card: Card }) {
  const [asked, setAsked] = useState(false);
  const [bad, setBad] = useState(false);
  useEffect(() => {
    if (!asked) return;
    const t = window.setTimeout(() => setAsked(false), 15_000); // a detail was missing: ask again
    return () => window.clearTimeout(t);
  }, [asked]);
  useEffect(() => setBad(false), [p.photo]);
  const site = webLink(p.site_url) ?? webLink(p.book_url), maps = webLink(p.maps_url);
  const photo = !bad && p.photo?.startsWith("data:image/") ? p.photo : "";
  const book = trusted(() => {
    brain.send({ type: "text", text: p.ask ?? "" }); // bookcards.pressed knows it word for word
    setAsked(true);
  });
  return (
    <article className={`bk-ticket ${asked ? "torn" : ""}`} style={{ ["--n" as string]: n }} aria-label={p.name}>
      <div className="bk-top">
        <span className={`bk-shot tint-${(n + 1) % 4}`} title={photo ? "From their website" : undefined}>
          {photo ? <img src={photo} alt="" draggable={false} onError={() => setBad(true)} /> : <Drawn what={drawingFor(card.what)} />}
        </span>
        <div className="bk-body">
          <b className="bk-name">{p.name}</b>
          {p.address && <span className="bk-where">{p.address}</span>}
          <span className="bk-tags">
            {p.distance && <span>{p.distance}</span>}
            {p.how && <span className={/online/i.test(p.how) ? "ok" : ""}>{p.how}</span>}
          </span>
        </div>
        {asked && <em className="bk-stamp" aria-hidden="true">Asked</em>}
      </div>
      <div className="bk-stub">
        <button className="pc-btn primary" disabled={asked} onClick={book}>{asked ? "Pyxi is on it" : "Book here"}</button>
        {site && <button className="pc-btn" title={site} onClick={trusted(() => bridge.openExternal(site))}>Website</button>}
        {maps && <button className="pc-btn" title={maps} onClick={trusted(() => bridge.openExternal(maps))}>Map</button>}
      </div>
    </article>
  );
}

/** A quick ink drawing of what is being booked, for a place with no picture. */
const INK: Record<Drawing, string> = {
  scissors: "M14 15 38 42M34 15 10 42M14 48a5 5 0 1 1-7-7 5 5 0 0 1 7 7ZM41 48a5 5 0 1 1 0-7 5 5 0 0 1 0 7Z",
  tooth: "M24 14c-5-4-14-3-14 7 0 7 3 9 4 17 1 7 5 7 6 1 1-5 1-8 4-8s3 3 4 8c1 6 5 6 6-1 1-8 4-10 4-17 0-10-9-11-14-7Zm0 0c2 1 4 2 7 2",
  wrench: "M36 10a10 10 0 0 0-13 13L9 37a4.500 4.500 0 0 0 6 6l14-14a10 10 0 0 0 13-13l-6 6-6-6 6-6Z",
  eye: "M5 27c10-15 28-15 38 0-10 15-28 15-38 0ZM24 34a7 7 0 1 1 0-14 7 7 0 0 1 0 14ZM12 15 9 11M24 11V6M36 15l3-4",
  paw: "M24 27c-6 0-11 7-11 12 0 6 6 4 11 4s11 2 11-4c0-5-5-12-11-12ZM11 27a3 5 0 1 0 0-9 3 5 0 0 0 0 9ZM19 19a3 5 0 1 0 0-10 3 5 0 0 0 0 10ZM29 19a3 5 0 1 0 0-10 3 5 0 0 0 0 10ZM37 27a3 5 0 1 0 0-9 3 5 0 0 0 0 9Z",
  ticket: "M6 17h36v7a4 4 0 0 0 0 8v7H6v-7a4 4 0 0 0 0-8v-7ZM30 18v3M30 26v4M30 35v3M13 25h10M13 31h7",
  leaf: "M10 42c-4-18 8-30 30-30 1 22-12 33-27 25M10 42c4-10 11-17 20-21M19 31l-1-8M24 26l8 1",
  cross: "M19 10h10v11h11v10H29v11H19V31H8V21h11V10Z",
  plate: "M26 42a14 14 0 1 1 0-28 14 14 0 0 1 0 28ZM26 35a7 7 0 1 1 0-14 7 7 0 0 1 0 14ZM6 12v9c0 3 4 3 4 0v-9M8 23v20M46 12c-3 4-3 12 0 14v17",
  calendar: "M8 14h32v28H8V14ZM8 22h32M16 9v8M32 9v8M17 32l5 5 9-10",
};
function Drawn({ what }: { what: Drawing }) {
  return <svg viewBox="0 0 48 54" aria-hidden="true"><path d={INK[what]} /></svg>;
}
