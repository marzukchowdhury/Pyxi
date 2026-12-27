/**
 * Somewhere to eat, found in the background: two or three cards down the side of the screen, over
 * whatever page the person is on. The first is a big one: the food (or the place) across the top,
 * then the slip: what to order, what it costs, and the bar of it against their budget. Each place
 * opens its menu, or asks Pyxi for a table: how many and what time are chosen here, and Pyxi's own
 * booking asks again before anything is confirmed. A place with no menu online says so, and gives
 * its number and where diners' photos of the menu are.
 *
 * Nothing opens by itself and nothing is loaded from the web: the pictures come with the card.
 * diningText.ts holds the wording and the sums.
 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { bridge } from "../shared/bridge";
import { Close } from "../shared/icons";
import type { DiningCard as Card, DiningDish, DiningPlace } from "../shared/protocol";
import { brain } from "../shared/socket";
import { trusted } from "../shared/trusted";
import { webLink } from "./answerCardText";
import { useCardLife } from "./cardLife";
import { SIDE_WIDTHS, type SideCard, sideSpot, topEdge } from "./cardPlace";
import { type DishArt, dishArt, goneThrough, mealFit, tableAsk, tableTimes, tidyDining } from "./diningText";
import { Interactive } from "./Interactive";
import { phoneDigits } from "./placesText";
import { useOverlay } from "./store";

const LINGER_MS = 240_000; // choosing where to eat takes a minute, often with somebody else

export function DiningCard() {
  const card = useOverlay((s) => s.dining);
  const close = useOverlay((s) => s.closeDining);
  const stage = useOverlay((s) => s.stage);
  const others = useOverlay((s) => [s.places ? "places" : null, s.products ? "products" : null].filter(Boolean).join(","));
  const life = useCardLife(card?.id, LINGER_MS, close);
  const inner = useRef<HTMLDivElement>(null);
  const [tall, setTall] = useState(0);
  const [big, setBig] = useState<{ card: string; id: string } | null>(null);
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
  const items = tidyDining(card);
  if (!items.length) return null;
  const view = { w: innerWidth, h: innerHeight };
  const up = others.split(",").filter(Boolean) as SideCard[];
  const top = topEdge(tall + 12, view);
  const open = items.find((p) => big?.card === card.id && p.id === big.id) ?? items[0];
  const sources = (card.sources ?? []).map((s) => ({ name: (s?.name ?? "").trim(), url: webLink(s?.url) })).filter((s): s is { name: string; url: string } => !!s.name && !!s.url).slice(0, 3);
  return (
    <Interactive
      className={`pd-side dn-side ${view.h < 860 ? "short" : ""} ${life.leaving ? "leaving" : ""}`}
      style={{ left: sideSpot("dining", up, view, stage), top, width: SIDE_WIDTHS.dining(view), maxHeight: view.h - top - 8 }}
      onEnter={life.onEnter}
      onLeave={life.onLeave}
    >
      <div ref={inner} className="pd-stack">
        <div className="pc-card pd-head">
          <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
          <div className="pc-title">
            <i className={`pc-lamp ${life.talking ? "live" : ""}`} aria-hidden="true" />
            {card.title}
            {card.budget_text && <span className="pd-budget">{card.budget_text} each</span>}
          </div>
          <div className="pd-looked">{goneThrough(card)}</div>
          {card.holiday && <div className="dn-holiday">Holiday: check their hours before you go</div>}
        </div>
        {items.map((p, i) =>
          p === open ? <Big key={p.id} place={p} n={i} card={card} /> : <Small key={p.id} place={p} n={i} onOpen={() => setBig({ card: card.id, id: p.id })} />,
        )}
        <div className="pd-sources">
          {sources.length > 0 && <span>Also read</span>}
          {sources.map((s) => <button key={s.url} title={s.url} onClick={trusted(() => bridge.openExternal(s.url))}>{s.name.replace(/\.(com|ca|net|org|co\.uk)$/, "")}</button>)}
          <button title="https://www.openstreetmap.org/copyright" onClick={trusted(() => bridge.openExternal("https://www.openstreetmap.org/copyright"))}>© OpenStreetMap</button>
        </div>
      </div>
    </Interactive>
  );
}

/** What is known about the place, in one line. */
function Meta({ place: p }: { place: DiningPlace }) {
  const bits = [p.kind, p.distance, p.till ? `until ${p.till}` : ""].filter(Boolean);
  return bits.length ? <span className="dn-meta">{bits.map((b, i) => <span key={i}>{b}</span>)}</span> : null;
}

function Small({ place: p, n, onOpen }: { place: DiningPlace; n: number; onOpen: () => void }) {
  const first = p.dishes?.[0];
  return (
    <button className="pc-card dn-small" style={{ ["--n" as string]: n }} aria-expanded={false} aria-label={`${p.name}. Show the dishes`} onClick={onOpen}>
      <Shot photo={first?.photo ?? p.photo} dish={first?.name ?? p.kind ?? p.name} n={n} className="dn-thumb" />
      <span className="dn-small-body">
        {p.label && <em className="pd-label">{p.label}</em>}
        <b className="pd-name">{p.name}</b>
        {first ? <span className="dn-one">{first.name}{(p.dishes?.length ?? 0) > 1 ? ` + ${(p.dishes?.length ?? 1) - 1}` : ""}</span> : <span className="dn-one quiet">No menu online</span>}
        <Meta place={p} />
      </span>
      {p.total && <span className="dn-total">{p.total}</span>}
    </button>
  );
}

function Big({ place: p, n, card }: { place: DiningPlace; n: number; card: Card }) {
  const [asking, setAsking] = useState(false);
  const [asked, setAsked] = useState(false);
  const [copied, setCopied] = useState(false);
  // Asked once is enough for a moment; after that it can be asked again (a detail was missing).
  useEffect(() => {
    if (!asked) return;
    const t = window.setTimeout(() => setAsked(false), 15_000);
    return () => window.clearTimeout(t);
  }, [asked]);
  const menu = webLink(p.menu_url), site = webLink(p.site_url), maps = webLink(p.maps_url), phone = phoneDigits(p.phone);
  const fit = mealFit(p, card.budget);
  const dishes = p.dishes ?? [];
  const lead = dishes.find((d) => d.photo);
  const call = () => {
    // Nothing on a PC can be trusted to dial: the number is put on the clipboard, and said so.
    void navigator.clipboard?.writeText(phone ?? "").then(() => setCopied(true), () => setCopied(false));
    window.setTimeout(() => setCopied(false), 2600);
  };
  return (
    <article className="pc-card dn-big" style={{ ["--n" as string]: n }} aria-label={p.name}>
      <div className="dn-hero">
        <Shot photo={lead?.photo ?? p.photo} dish={dishes[0]?.name ?? p.kind ?? p.name} n={n} className="dn-shot" />
        {p.label && <em className="dn-sticker">{p.label}</em>}
        {!lead && p.photo && <small className="dn-credit">From their website</small>}
      </div>
      <div className="dn-body">
        <b className="dn-name">{p.name}</b>
        <Meta place={p} />
        {p.why && <span className="dn-why">{p.why}</span>}
        {dishes.length > 0 ? (
          <div className="dn-slip">
            {dishes.map((d) => <Dish key={d.name} dish={d} />)}
            <div className="dn-sum">
              {fit && <span className="dn-bar" role="img" aria-label={`${p.total} of ${card.budget_text}`}>{fit.parts.map((w, i) => <i key={i} style={{ width: `${w}%` }} />)}</span>}
              <span><b>{p.total}</b> before tax and tip{fit ? `, ${fit.left}` : ""}</span>
            </div>
          </div>
        ) : (
          <div className="dn-slip none">
            <b>Their menu isn't online.</b> {phone ? "Call and ask what's good tonight, or look" : "Look"} at photos of it that diners put on the map.
          </div>
        )}
        {p.catch && <span className="pd-catch"><b>But</b> {p.catch}</span>}
        {!asking && (
          <div className="dn-actions">
            {menu ? <button className="pc-btn primary" title={menu} onClick={trusted(() => bridge.openExternal(menu))}>See the menu</button>
              : maps && <button className="pc-btn primary" title={maps} onClick={trusted(() => bridge.openExternal(maps))}>Menu photos</button>}
            {(p.book_url || site) && <button className="pc-btn" disabled={asked} onClick={() => setAsking(true)}>{asked ? "Asked Pyxi" : "Book a table"}</button>}
            {!(p.book_url || site) && phone && <button className="pc-btn" title={phone} onClick={call}>{copied ? "Number copied" : "Call to book"}</button>}
            {menu && maps && <button className="pc-btn dn-map" title={maps} onClick={trusted(() => bridge.openExternal(maps))}>Map</button>}
          </div>
        )}
        {asking && <Table place={p} card={card} onDone={(sent) => { setAsking(false); setAsked(sent); }} />}
      </div>
    </article>
  );
}

/** How many and what time, then Pyxi is asked. Its booking shows its own Allow card. */
function Table({ place, card, onDone }: { place: DiningPlace; card: Card; onDone: (sent: boolean) => void }) {
  const [people, setPeople] = useState(Math.min(20, Math.max(1, card.people ?? 2)));
  const [times] = useState(() => tableTimes(card.at ?? "", new Date()));
  const [time, setTime] = useState(times[Math.min(2, times.length - 1)] ?? "");
  const day = card.day ?? "today";
  const ask = trusted(() => {
    brain.send({ type: "text", text: tableAsk(place, card.near, people, day, time) });
    onDone(true);
  });
  if (!times.length) return <div className="dn-table"><span>It's too late for a table {day}.</span><button className="pc-btn" onClick={() => onDone(false)}>Back</button></div>;
  return (
    <div className="dn-table">
      <div className="dn-row">
        <span>Table for</span>
        <span className="dn-step">
          <button aria-label="One fewer" disabled={people <= 1} onClick={() => setPeople(people - 1)}>−</button>
          <b aria-live="polite">{people}</b>
          <button aria-label="One more" disabled={people >= 20} onClick={() => setPeople(people + 1)}>+</button>
        </span>
        <span>{day}</span>
      </div>
      <div className="dn-times" role="radiogroup" aria-label="Time">
        {times.map((t) => <button key={t} role="radio" aria-checked={t === time} className={t === time ? "on" : ""} onClick={() => setTime(t)}>{t.replace(/ [ap]m$/, "")}</button>)}
      </div>
      <div className="dn-actions">
        <button className="pc-btn primary" onClick={ask}>Ask for {time}</button>
        <button className="pc-btn" onClick={() => onDone(false)}>Back</button>
      </div>
      <small>Pyxi asks you before it confirms anything.</small>
    </div>
  );
}

function Dish({ dish: d }: { dish: DiningDish }) {
  return (
    <div className="dn-dish">
      <span className="dn-dish-top"><b>{d.name}</b><i aria-hidden="true" /><span>{d.price}</span></span>
      {d.why && <small>{d.why}</small>}
    </div>
  );
}

function Shot({ photo, dish, n, className }: { photo: string | undefined; dish: string; n: number; className: string }) {
  const ok = photo?.startsWith("data:image/") ? photo : "";
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [ok]);
  if (ok && !failed) return <span className={className}><img src={ok} alt="" draggable={false} onError={() => setFailed(true)} /></span>;
  return <span className={`${className} pl-tile tint-${(n + 1) % 4}`} aria-hidden="true"><Drawing kind={dishArt(dish)} /></span>;
}

/** A dish nobody photographed, drawn: never a stranger's photo of "the same thing". */
function Drawing({ kind }: { kind: DishArt }) {
  const bowl = <path d="M14 44h72c0 20-12 34-26 36H40C26 78 14 64 14 44Z" fill="#fff" />;
  const steam = <path d="M40 16c-5 6 5 9 0 15M52 12c-5 6 5 10 0 17M64 16c-5 6 5 9 0 15" />;
  const plate = <><ellipse cx="50" cy="62" rx="40" ry="17" fill="#fff" /><ellipse cx="50" cy="60" rx="27" ry="10" /></>;
  const art: Record<DishArt, React.ReactNode> = {
    noodles: <>{bowl}{steam}<path d="M22 44c4-7 10-7 14 0 4-7 10-7 14 0 4-7 10-7 14 0 4-7 10-7 14 0" fill="#ffd84d" /><path d="M62 42 88 14M69 43 94 20" /></>,
    bowl: <>{bowl}<path d="M20 44c4-16 56-16 60 0Z" fill="#fff" /><path d="M30 36c6-6 14-6 18 0M52 33c6-5 13-4 17 2" stroke="#e8705a" strokeWidth="5" /></>,
    soup: <>{bowl}{steam}<ellipse cx="50" cy="45" rx="35" ry="7" fill="#ffc7ad" /><circle cx="40" cy="45" r="2.5" /><circle cx="58" cy="46" r="2.5" /></>,
    sushi: <><rect x="10" y="66" width="80" height="8" rx="2" fill="#c98f5a" /><path d="M16 74v8M84 74v8" /><rect x="16" y="46" width="30" height="20" rx="9" fill="#fff" /><path d="M13 48c4-12 32-12 36 0-8 4-28 4-36 0Z" fill="#ff8f6b" /><path d="M22 42l3 8M31 40l3 9" stroke="#fff" /><circle cx="68" cy="53" r="13" fill="#26241f" /><circle cx="68" cy="53" r="9" fill="#fff" /><circle cx="68" cy="53" r="4" fill="#e8705a" /></>,
    skewer: <><path d="M14 78 86 20M22 88 94 30" /><circle cx="36" cy="60" r="9" fill="#c98f5a" /><circle cx="51" cy="48" r="9" fill="#e8705a" /><circle cx="66" cy="36" r="9" fill="#c98f5a" /><circle cx="46" cy="69" r="9" fill="#e8705a" /><circle cx="61" cy="57" r="9" fill="#c98f5a" /></>,
    cutlet: <>{plate}<path d="M28 54c2-16 40-20 46-4 2 8-8 12-22 12s-25 0-24-8Z" fill="#e0a050" /><path d="M40 43l-4 16M50 41l-4 19M60 41l-4 19" /></>,
    pizza: <><path d="M50 88 16 26c20-12 48-12 68 0Z" fill="#ffd84d" /><path d="M16 26c20-12 48-12 68 0l-4 8c-18-10-42-10-60 0Z" fill="#c98f5a" /><circle cx="42" cy="44" r="6" fill="#e8705a" /><circle cx="60" cy="46" r="6" fill="#e8705a" /><circle cx="50" cy="64" r="5" fill="#e8705a" /></>,
    burger: <><path d="M18 44c0-30 64-30 64 0Z" fill="#e0a050" /><path d="M14 50c8 8 14-3 22 4 8-7 14 5 22-1 8 6 14-3 28-3" stroke="#4fa36a" strokeWidth="5" /><rect x="18" y="58" width="64" height="9" rx="4.5" fill="#7a4a30" /><path d="M18 71h64c0 9-5 12-12 12H30c-7 0-12-3-12-12Z" fill="#e0a050" /></>,
    taco: <><path d="M10 72c0-46 80-46 80 0Z" fill="#ffd84d" /><path d="M16 56c2-10 8-8 10-15 7 2 9-7 16-6 6-5 11-4 17 0 7-1 9 6 15 6 2 7 8 6 10 15" stroke="#4fa36a" strokeWidth="5" /><path d="M10 72h80" /></>,
    greens: <>{bowl}<path d="M20 44c-4-14 12-20 18-10 2-14 22-14 24 0 8-9 22-3 18 10Z" fill="#8fcf9f" /><circle cx="42" cy="38" r="5" fill="#e8705a" /><circle cx="63" cy="39" r="4" fill="#e8705a" /></>,
    sweet: <><path d="M20 78V52c0-6 60-6 60 0v26Z" fill="#fff" /><path d="M20 54c6 9 12 9 15 0 5 11 13 11 16 0 5 9 11 9 15 0 4 7 9 8 14 0-2-14-58-14-60 0Z" fill="#ffc7ad" /><circle cx="50" cy="34" r="6" fill="#e8705a" /><path d="M50 28c1-6 4-8 8-9" /></>,
    plate: <><ellipse cx="50" cy="70" rx="40" ry="8" fill="#fff" /><path d="M18 66c0-42 64-42 64 0Z" fill="#fff" /><circle cx="50" cy="29" r="5" fill="#ffd84d" /><path d="M30 56c2-11 8-16 15-17" /></>,
  };
  return <svg className="dn-art" viewBox="0 0 100 100" fill="none" stroke="#26241f" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">{art[kind]}</svg>;
}
