/**
 * Things to buy, found in the background: two or three small cards down the side of the screen,
 * each a picture, a price and one line of why, over whatever page the person is on. Pressing a
 * card opens that product's own page. Nothing opens by itself, and nothing here is loaded from
 * the web: the pictures come with the card.
 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { bridge } from "../shared/bridge";
import { Close } from "../shared/icons";
import type { Product } from "../shared/protocol";
import { trusted } from "../shared/trusted";
import { webLink } from "./answerCardText";
import { useCardLife } from "./cardLife";
import { SIDE_WIDTHS, type SideCard, sideSpot, topEdge } from "./cardPlace";
import { Interactive } from "./Interactive";
import { initials } from "./placesText";
import { countWords, lookedLine, tidyProducts } from "./productsText";
import { BookLadder } from "./BookLadder";
import { PcCheck } from "./PcCheck";
import { hasCheck } from "./pcCheckText";
import { useOverlay } from "./store";

const LINGER_MS = 180_000; // they are busy with something else: time to come to it

export function ProductsCard() {
  const card = useOverlay((s) => s.products);
  const close = useOverlay((s) => s.closeProducts);
  const stage = useOverlay((s) => s.stage);
  const placesUp = useOverlay((s) => !!s.places);
  const life = useCardLife(card?.id, LINGER_MS, close);
  // Under the app's own top strip when there is room, and higher up when all three need it.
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
  const items = tidyProducts(card);
  if (!items.length && !hasCheck(card.check) && !card.book?.rungs?.length) return null;
  const view = { w: innerWidth, h: innerHeight };
  const up: SideCard[] = placesUp ? ["places"] : [];
  const top = topEdge(tall + 12, view);
  const sources = (card.sources ?? []).map((s) => ({ name: (s?.name ?? "").trim(), url: webLink(s?.url) })).filter((s): s is { name: string; url: string } => !!s.name && !!s.url).slice(0, 3);
  return (
    <Interactive
      className={`pd-side ${view.h < 860 ? "short" : ""} ${life.leaving ? "leaving" : ""}`}
      style={{ left: sideSpot("products", up, view, stage), top, width: SIDE_WIDTHS.products(view), maxHeight: view.h - top - 8 }}
      onEnter={life.onEnter}
      onLeave={life.onLeave}
    >
      <div ref={inner} className="pd-stack">
      {hasCheck(card.check) ? <PcCheck check={card.check} live={life.talking} close={close} /> : card.book?.rungs?.length ? <BookLadder book={card.book} live={life.talking} close={close} /> : <>
      <div className="pc-card pd-head">
        <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
        <div className="pc-title">
          <i className={`pc-lamp ${life.talking ? "live" : ""}`} aria-hidden="true" />
          {card.title}
          {card.budget && <span className="pd-budget">under {card.budget}</span>}
        </div>
        <div className="pd-looked">{lookedLine(card)}</div>
      </div>
      {items.map((p, i) => <Card key={p.id} product={p} n={i} />)}
      {sources.length > 0 && (
        <div className="pd-sources">
          <span>Reviews read</span>
          {sources.map((s) => <button key={s.url} title={s.url} onClick={trusted(() => bridge.openExternal(s.url))}>{s.name.replace(/\.(com|ca|net|org|co\.uk)$/, "")}</button>)}
        </div>
      )}
      </>}
      </div>
    </Interactive>
  );
}

function Card({ product: p, n }: { product: Product; n: number }) {
  const url = webLink(p.url)!; // tidyProducts keeps only those with one
  const open = trusted(() => bridge.openExternal(url));
  return (
    <button className={`pc-card pd-card ${n === 0 ? "best" : ""}`} style={{ ["--n" as string]: n }} title={url} aria-label={`${p.name}, ${p.price} at ${p.store}. Opens its page`} onClick={open}>
      <Photo src={p.photo} name={p.name} tint={n + 1} />
      <span className="pd-body">
        {p.label && <em className="pd-label">{p.label}</em>}
        <b className="pd-name">{p.name}</b>
        <span className="pd-price">
          <b>{p.price}</b>
          {p.was && <s>{p.was}</s>}
          {!!p.off && <i>{p.off}% off</i>}
        </span>
        {typeof p.rating === "number" && (
          <span className="pl-stars">
            <b>{p.rating.toFixed(1)}</b>
            <span className="pc-pips" role="img" aria-label={`${p.rating} out of 5`}>
              {Array.from({ length: 5 }, (_, i) => <i key={i} style={{ ["--fill" as string]: Math.max(0, Math.min(1, p.rating! - i)) }} />)}
            </span>
            {countWords(p.ratings) && <small>{countWords(p.ratings)}</small>}
          </span>
        )}
        <span className="pd-go">
          {p.store}
          <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2h6v6M10 2 3 9" /></svg>
        </span>
      </span>
      {(p.why || p.catch || p.deal) && (
        <span className="pd-more">
          {p.deal && <span className="pd-deal">{p.deal}</span>}
          {p.why && <span className="pd-why">{p.why}</span>}
          {p.catch && <span className="pd-catch"><b>But</b> {p.catch}</span>}
        </span>
      )}
    </button>
  );
}

function Photo({ src, name, tint }: { src: string | undefined; name: string; tint: number }) {
  const ok = src?.startsWith("data:image/") ? src : "";
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [ok]);
  if (!ok || failed) return <span className={`pd-photo pl-tile tint-${tint % 4}`} aria-hidden="true">{initials(name)}</span>;
  return <span className="pd-photo"><img src={ok} alt="" draggable={false} onError={() => setFailed(true)} /></span>;
}
