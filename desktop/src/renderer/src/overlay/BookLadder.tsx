/**
 * One certain book and the cheapest ways to have it, as a ladder: the cheapest copy is the widest
 * rung and on top, each dearer one a little shorter. Pressing a rung opens that copy's own page.
 */
import { useEffect, useState } from "react";
import { bridge } from "../shared/bridge";
import { Close } from "../shared/icons";
import type { BookFound } from "../shared/protocol";
import { trusted } from "../shared/trusted";
import { webLink } from "./answerCardText";
import { rungLine, tidyRungs } from "./bookText";

export function BookLadder({ book, live, close }: { book: BookFound; live: boolean; close: () => void }) {
  const rungs = tidyRungs(book);
  const free = webLink(book.free?.url);
  const by = [book.author, book.edition].filter(Boolean).join(", ");
  return (
    <div className="pc-card bk-card">
      <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
      <div className="bk-top">
        <Cover src={book.photo} title={book.title} />
        <div>
          <div className="bk-title"><i className={`pc-lamp ${live ? "live" : ""}`} aria-hidden="true" />{book.title}</div>
          {by && <div className="bk-by">{by}</div>}
          {book.exact && (
            <span className="bk-exact" title={book.isbn ? `ISBN ${book.isbn}` : undefined}>
              <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.5 5 9l4.5-6" /></svg>
              {book.edition ? "Exact edition" : "Exact book"}
            </span>
          )}
        </div>
      </div>
      <div className="bk-ladder">
        {rungs.map((r, i) => (
          <button
            key={`${r.url} ${i}`}
            className={`bk-rung ${i === 0 ? "best" : ""}`}
            style={{ ["--n" as string]: i, ["--w" as string]: `${100 - i * 6}%` }}
            title={r.url}
            aria-label={`${r.label}, ${r.price} at ${r.store}. Opens its page`}
            onClick={trusted(() => bridge.openExternal(r.url))}
          >
            <b>{r.label}</b>
            <strong>{r.price}</strong>
            <small>{rungLine(r)}</small>
          </button>
        ))}
      </div>
      {(free || book.saves) && (
        <div className="bk-foot">
          {free && (
            <button title={free} onClick={trusted(() => bridge.openExternal(free))}>
              {book.free!.text}
              <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2h6v6M10 2 3 9" /></svg>
            </button>
          )}
          {book.saves && <span className="bk-saves">{book.saves} less than new</span>}
        </div>
      )}
    </div>
  );
}

function Cover({ src, title }: { src: string | undefined; title: string }) {
  const ok = src?.startsWith("data:image/") ? src : "";
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [ok]);
  return <span className="bk-cover" aria-hidden="true">{ok && !failed ? <img src={ok} alt="" draggable={false} onError={() => setFailed(true)} /> : <span>{title}</span>}</span>;
}
