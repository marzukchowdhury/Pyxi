/**
 * The places card: where to go, and what to get there. Each place is a small ticket: its
 * picture, name and kind, stars with how many reviews, how far it is, and a little clock that
 * shows it is open and for how long. The ticket's stub is what to get: each pick with its
 * picture, its price and one line of why, said honestly as on the menu or praised in reviews,
 * and a bar of its price plus an allowance for tax and tip against the budget, so what fits
 * is plain at a glance. What can be done about a place is on its ticket: Open in Maps, See the
 * menu, Call.
 *
 * Like the cue card, it is whole from the start and builds with the voice: a place lights as
 * Pyxi comes to it, the rest wait, quiet. When the places are on screen (a map's list of
 * results), the card sits beside that list, never on it, and each ticket is tied to its row.
 *
 * It carries no logic of its own: placesText.ts holds the arithmetic and the wording.
 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { backendUrl, bridge, rectToLocal, toLocal } from "../shared/bridge";
import { Close } from "../shared/icons";
import type { Place, PlacePick, PlacesCard as Card } from "../shared/protocol";
import { trusted } from "../shared/trusted";
import { webLink } from "./answerCardText";
import { CardTab, Stamp, VoiceBars } from "./cardKit";
import { useCardLife } from "./cardLife";
import { settleCard, SIDE_WIDTHS, TOP_STRIP, topEdge } from "./cardPlace";
import { Interactive } from "./Interactive";
import { budgetFit, budgetLine, dayHours, fitLine, hoursOf, initials, openTicket, phoneDigits, photoSrc, pickSource, placeTones, type PlaceTone, reviewCount, saidCount, TAX_TIP, tidyPlaces } from "./placesText";
import { useOverlay } from "./store";

const LINGER_MS = 60_000; // long enough to reach for a button
type Pt = [number, number];

export function PlacesCard() {
  const held = useOverlay((s) => s.places);
  const close = useOverlay((s) => s.closePlaces);
  const life = useCardLife(held?.card.id, LINGER_MS, close);
  const cardEl = useRef<HTMLDivElement>(null);
  const tickets = useRef(new Map<string, HTMLElement>());
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [anchors, setAnchors] = useState<Record<string, Pt>>({});
  const [minute, setMinute] = useState(() => minutesNow());
  const [chosen, setChosen] = useState<{ card: string; id: string } | null>(null);

  useEffect(() => {
    const t = window.setInterval(() => setMinute(minutesNow()), 30_000);
    return () => window.clearInterval(t);
  }, []);

  // Measure the real card, so it is placed whole and clear of what it points at.
  useLayoutEffect(() => {
    const el = cardEl.current?.parentElement;
    if (!el) return;
    // (Its whole height, not what a small screen lets it show: the top strip is given up for
    // a card that would otherwise have to scroll.)
    const measure = () => {
      const h = el.scrollHeight + 4;
      setSize((was) => (was.w === el.offsetWidth && was.h === h ? was : { w: el.offsetWidth, h }));
    };
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    if (cardEl.current) ro.observe(cardEl.current);
    measure();
    return () => ro.disconnect();
  }, [held?.card.id]);

  // Where each ticket's edge is, so its thread can start there.
  useLayoutEffect(() => {
    const next: Record<string, Pt> = {};
    for (const [id, el] of tickets.current) {
      if (!el.isConnected) continue;
      const r = el.getBoundingClientRect();
      next[id] = [Math.round(r.left), Math.round(r.top + Math.min(34, r.height / 2))];
    }
    setAnchors((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next));
  });

  if (!held) return null;
  const card = held.card;
  const places = tidyPlaces(card);
  if (!places.length) return null; // nothing to show yet: no empty box
  const tones = placeTones(places, held.said, life.talking, life.settled);
  const view = { w: innerWidth, h: innerHeight };
  const width = SIDE_WIDTHS.places(view);
  // The places on screen (when the brain says where they are), in this screen's px.
  const tied = held.tied ? places.map((p) => (p.rect ? rectToLocal(p.rect) : null)) : places.map(() => null);
  const marks = tied.filter((r): r is NonNullable<typeof r> => !!r);
  const asked = card.place ? toLocal(card.place[0], card.place[1]) : null;
  const first = asked ? { x: asked[0], y: asked[1] } : { x: view.w - width - 24, y: TOP_STRIP };
  const tall = Math.min(size.h, view.h - 24);
  const spot = size.h ? settleCard({ x: first.x, y: first.y, w: width, h: tall }, marks, view) : { x: Math.min(first.x, view.w - width - 12), y: first.y };
  const top = size.h ? spot.y : Math.max(first.y, topEdge(0, view));
  const maxHeight = view.h - top - 12;
  const live = tones.includes("live");
  // One ticket is open at a time, so the whole card is in view without scrolling: the one they
  // chose, else the one Pyxi is on, else the top pick (placesText.ts).
  const opened = openTicket(places, tones, chosen?.card === card.id ? chosen.id : null);
  const sources = (card.sources ?? []).map((s) => ({ name: (s?.name ?? "").trim(), url: webLink(s?.url) })).filter((s): s is { name: string; url: string } => !!s.url).slice(0, 4);
  const anyBudget = !!card.budget && places.some((p) => p.picks?.some((k) => budgetFit(k.amount, card.budget)));

  return (
    <>
      <svg className={`notes-ink pc-ink ${life.leaving ? "leaving" : ""}`} width="100%" height="100%">
        {places.map((p, i) => {
          const r = tied[i];
          if (!r || tones[i] === "waiting") return null;
          return <Tie key={`${card.id}-${p.id}`} n={i + 1} rect={r} from={anchors[p.id]} cardLeft={spot.x} cardRight={spot.x + width} />;
        })}
      </svg>
      <Interactive
        className={`pc-card pc-places ${view.h < 860 ? "short" : ""} ${life.leaving ? "leaving" : ""}`}
        style={{ left: spot.x, top, width, maxHeight }}
        onEnter={life.onEnter}
        onLeave={life.onLeave}
      >
        <div ref={cardEl}>
          {/* "2 of 3" once Pyxi is naming them; before that, how many there are ("0 of 3" read as none). */}
          <CardTab label={places.length > 1 ? (saidCount(tones) > 0 ? `${saidCount(tones)} of ${places.length}` : `${places.length} places`) : undefined} live={live} />
          <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
          <div className="pc-title">{card.title}</div>
          {card.subtitle && <div className="pl-sub">{card.subtitle}</div>}
          {card.budget && card.budget.amount > 0 && (
            <div className="pl-budget-head">
              <span className="pl-budget-tag">Budget <b>{budgetLine(card.budget)}</b></span>
              {anyBudget && (
                <span className="pl-legend">
                  <i className="p" /> price <i className="x" /> tax and tip, about {Math.round(TAX_TIP * 100)}% (estimate)
                </span>
              )}
            </div>
          )}
          <div className="pl-tickets">
            {places.map((p, i) => (
              <Ticket
                key={p.id}
                place={p}
                n={i + 1}
                tone={tones[i]}
                budget={card.budget}
                minute={minute}
                open={places.length <= 2 || i === opened}
                onOpen={() => setChosen({ card: card.id, id: p.id })}
                hook={(el) => { if (el) tickets.current.set(p.id, el); else tickets.current.delete(p.id); }}
              />
            ))}
          </div>
          {sources.length > 0 && (
            <div className="answer-sources">
              <span>Sources</span>
              {sources.map((s) => (
                <button key={s.url} className="pc-chip" title={s.url} onClick={trusted(() => bridge.openExternal(s.url))}>
                  {s.name || new URL(s.url).hostname.replace(/^www\./, "")}
                  <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2h6v6M10 2 3 9" /></svg>
                </button>
              ))}
            </div>
          )}
        </div>
      </Interactive>
    </>
  );
}

function minutesNow(): number {
  const d = new Date();
  return d.getHours() * 60 + d.getMinutes();
}

function Ticket({ place, n, tone, budget, minute, open, onOpen, hook }: { place: Place; n: number; tone: PlaceTone; budget: Card["budget"]; minute: number; open: boolean; onOpen: () => void; hook: (el: HTMLElement | null) => void }) {
  const hours = dayHours(place.day) ?? hoursOf(place.open, minute);
  const meta = [place.kind, place.price, place.distance].map((x) => (x ?? "").trim()).filter(Boolean);
  const maps = webLink(place.maps_url);
  const menu = webLink(place.menu_url);
  const site = webLink(place.site_url);
  const phone = phoneDigits(place.phone);
  const [copied, setCopied] = useState(false);
  const call = () => {
    // Nothing on a PC can be trusted to dial: the number is put on the clipboard, and said so.
    void navigator.clipboard?.writeText(phone ?? "").then(() => setCopied(true), () => setCopied(false));
    window.setTimeout(() => setCopied(false), 2600);
  };
  const picks = place.picks ?? [];
  if (!open) {
    // Folded: still the place at a glance (its picture, stars, hours, and its one action), with
    // what to get a click away.
    return (
      <article ref={hook} className={`pl-ticket folded tone-${tone} ${place.focus ? "focus" : ""}`} aria-label={place.name}>
        <div className="pl-main">
          <button className="pl-fold" aria-expanded={false} title={picks.length ? "Show what to get" : "Show more"} onClick={onOpen}>
            <Picture src={place.photo} name={place.name} tint={n} className="pl-photo" />
            <span className="pl-info">
              <span className="pl-name">
                <Stamp n={n} tone={tone} />
                <span>{place.name}</span>
                {place.focus && <em>Top pick</em>}
              </span>
              <span className="pl-facts">
                {typeof place.rating === "number" && <span className="pl-stars"><b>{place.rating.toFixed(1)}</b><span className="pc-pips" aria-hidden="true"><i style={{ ["--fill" as string]: 1 }} /></span></span>}
                {hours && <span className={`pl-hours ${hours.state}`}><Clock arc={hours.arc} state={hours.state} />{hours.text}</span>}
                {!hours && meta[0] && <span className="pl-quiet">{meta[0]}</span>}
                {picks.length > 0 && <span className="pl-quiet">{picks.length === 1 ? "1 pick" : `${picks.length} picks`}</span>}
              </span>
            </span>
          </button>
          {maps && <button className="pc-btn" title={maps} onClick={trusted(() => bridge.openExternal(maps))}>Open in Maps</button>}
        </div>
      </article>
    );
  }
  return (
    <article ref={hook} className={`pl-ticket tone-${tone} ${place.focus ? "focus" : ""}`} aria-label={place.name}>
      <div className="pl-main">
        <Picture src={place.photo} name={place.name} tint={n} className="pl-photo" />
        <div className="pl-info">
          <div className="pl-name">
            <Stamp n={n} tone={tone} />
            <span>{place.name}</span>
            {place.focus && <em>Top pick</em>}
            {tone === "live" && <VoiceBars />}
          </div>
          {meta.length > 0 && <div className="pl-meta">{meta.map((m, i) => <span key={i}>{m}</span>)}</div>}
          {(typeof place.rating === "number" || hours) && (
            <div className="pl-facts">
              {typeof place.rating === "number" && (
                <span className="pl-stars">
                  <b>{place.rating.toFixed(1)}</b>
                  <span className="pc-pips" role="img" aria-label={`${place.rating} out of 5`}>
                    {Array.from({ length: 5 }, (_, i) => <i key={i} style={{ ["--fill" as string]: Math.max(0, Math.min(1, place.rating! - i)) }} />)}
                  </span>
                  {reviewCount(place.reviews) && <small>{reviewCount(place.reviews)} reviews</small>}
                </span>
              )}
              {hours && (
                <span className={`pl-hours ${hours.state}`}>
                  <Clock arc={hours.arc} state={hours.state} />
                  {hours.text}
                </span>
              )}
            </div>
          )}
          {place.address && <div className="pl-address">{place.address}</div>}
        </div>
      </div>
      {picks.length > 0 && (
        <div className="pl-stub">
          <div className="pl-stub-head">What to get</div>
          {picks.map((k, i) => <PickRow key={`${k.name}-${i}`} pick={k} budget={budget} tint={n + i + 1} />)}
        </div>
      )}
      {(maps || menu || site || phone) && (
        <div className="pl-actions">
          {maps && <button className="pc-btn primary" title={maps} onClick={trusted(() => bridge.openExternal(maps))}>Open in Maps</button>}
          {menu && <button className="pc-btn" title={menu} onClick={trusted(() => bridge.openExternal(menu))}>See the menu</button>}
          {site && <button className="pc-btn" title={site} onClick={trusted(() => bridge.openExternal(site))}>Website</button>}
          {phone && <button className="pc-btn" title="Copies the number" onClick={trusted(call)} aria-live="polite">{copied ? "Number copied" : `Call ${place.phone!.trim()}`}</button>}
        </div>
      )}
    </article>
  );
}

function PickRow({ pick, budget, tint }: { pick: PlacePick; budget: Card["budget"]; tint: number }) {
  const fit = budgetFit(pick.amount, budget);
  const source = pickSource(pick.from);
  return (
    <div className="pl-pick">
      <Picture src={pick.photo} name={pick.name} tint={tint} className="pl-pick-photo" dish />
      <div className="pl-pick-body">
        <div className="pl-pick-top">
          <b>{pick.name}</b>
          {pick.price && <span className="pc-fig">{pick.price}</span>}
        </div>
        {pick.why && <div className="pl-why">{pick.why}</div>}
        {fit && budget && (
          <i className={`pl-bar ${fit.over ? "over" : ""}`} aria-hidden="true">
            <i className="p" style={{ width: `${(fit.priceShare * 100).toFixed(1)}%` }} />
            <i className="x" style={{ width: `${(fit.extraShare * 100).toFixed(1)}%` }} />
          </i>
        )}
        {(source || (fit && budget)) && (
          <div className="pl-under">
            {fit && budget && <span className={`pl-fit ${fit.over ? "over" : ""}`}>{fitLine(fit, budget)}</span>}
            {source && <span className={`pl-from from-${pick.from}`}>{source}</span>}
          </div>
        )}
      </div>
    </div>
  );
}

/** A picture, or (when there is none, it is not one the card may load, or it fails to load) a
 * tile with the name's initials, or for a dish a fork and knife: initials on a dish ("RV" for
 * Red Velvet Pancakes) read as a person. Never an empty frame or a broken-image box. */
function Picture({ src, name, tint, className, dish = false }: { src: string | undefined; name: string; tint: number; className: string; dish?: boolean }) {
  const ok = photoSrc(src, backendUrl);
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [ok]);
  if ((!ok || failed) && dish) {
    return (
      <span className={`${className} pl-tile pl-dish tint-${tint % 4}`} aria-hidden="true">
        <svg viewBox="0 0 24 24" width="20" height="20"><path d="M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10M16 3c-1.7 0-3 2.2-3 5.5S14.3 13 16 13v8M16 3v18" /></svg>
      </span>
    );
  }
  if (!ok || failed) return <span className={`${className} pl-tile tint-${tint % 4}`} aria-hidden="true">{initials(name)}</span>;
  return <img className={className} src={ok} alt="" draggable={false} onError={() => setFailed(true)} />;
}

/** A little clock: lit from now round to when the place closes (or dashed round to when it opens). */
function Clock({ arc, state }: { arc: { from: number; to: number } | null; state: "open" | "closing" | "closed" }) {
  const span = arc ? Math.max(0.02, Math.min(1, arc.to - arc.from)) : state === "closed" ? 0 : 1;
  return (
    <svg className={`pl-clock ${state}`} width="22" height="22" viewBox="-12 -12 24 24" aria-hidden="true">
      <circle className="track" r="9" />
      {span > 0 && <circle className="arc" r="9" pathLength={1} strokeDasharray={`${span} 1`} strokeDashoffset={-(arc?.from ?? 0)} transform="rotate(-90)" />}
      <circle className="hub" r="2.6" />
    </svg>
  );
}

/** The place on screen (its row in a list, its pin), its number, and the thread to its ticket. */
function Tie({ n, rect, from, cardLeft, cardRight }: { n: number; rect: { x: number; y: number; w: number; h: number }; from?: Pt; cardLeft: number; cardRight: number }) {
  const pad = 5;
  const [x, y, w, h] = [rect.x - pad, rect.y - pad, rect.w + pad * 2, rect.h + pad * 2];
  const cardIsRight = cardLeft >= x + w;
  const cardIsLeft = cardRight <= x;
  const sx = cardIsRight ? cardLeft : cardRight;
  const tx = cardIsRight ? x + w : x;
  const ty = y + h / 2;
  const mid = (sx + tx) / 2;
  const thread = from && (cardIsRight || cardIsLeft) ? `M ${sx} ${from[1]} C ${mid} ${from[1]}, ${mid} ${ty}, ${tx} ${ty}` : "";
  return (
    <g className="ink-mark">
      <rect className="ink-line pl-frame" x={x} y={y} width={w} height={h} rx="8" pathLength={1} />
      {thread && <path d={thread} className="ink-thread" pathLength={1} />}
      <g className="ink-badge" transform={`translate(${cardIsRight ? x + w : x} ${y})`}>
        <circle r="12" />
        <text y="4.6" textAnchor="middle">{n}</text>
      </g>
    </g>
  );
}
