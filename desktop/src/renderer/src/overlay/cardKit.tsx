/**
 * The parts every Pyxi card is made of (styled in cards.css):
 *
 * - the tab: a small notch at the card's top edge with the firefly's light in it, the same
 *   shape the app hangs from at the top of the screen. It says whose card this is, and the light
 *   and voice bars are alive while Pyxi is talking the card through;
 * - the stamp: a point's number in a disc. The same disc sits on the card's row and on the thing
 *   on screen that row is about;
 * - rows that are drawn as what they are: a figure with a bar to compare by, a name and its
 *   value, a rating, two sides of a comparison, or a plain sentence (cardShape.ts decides).
 */
import type { ReactNode } from "react";
import { barShare, factShape, type Figure, type Hero, type Ranking, rankingOf, restOf, type Series, seriesOf, tilesOf, type Tone, versusHeads } from "./cardShape";

/** Five bars, the way the website draws a voice. Moving while `live`. */
export function VoiceBars({ live = true }: { live?: boolean }) {
  return (
    <span className={`pc-wave ${live ? "live" : ""}`} aria-hidden="true">
      <i /><i /><i /><i /><i />
    </span>
  );
}

export function CardTab({ label, live = false, children }: { label?: string; live?: boolean; children?: ReactNode }) {
  return (
    <div className={`pc-tab ${live ? "live" : ""}`}>
      <i className="pc-lamp" aria-hidden="true" />
      {label && <span>{label}</span>}
      {children}
      {live && <VoiceBars />}
    </div>
  );
}

export function Stamp({ n, tone = "said" }: { n: number | string; tone?: Tone }) {
  return <b className={`pc-stamp tone-${tone}`}>{n}</b>;
}

/** A figure line: the name, the figure in its own column, and a bar that is its share of the largest. */
export function RankBody({ fig, top, marked, grown = true }: { fig: Figure; top: number; marked: boolean; grown?: boolean }) {
  return (
    <span className={`pc-rank ${marked ? "marked" : ""} ${grown ? "grown" : ""}`}>
      <span className="pc-rank-name">
        {fig.label}
        {restOf(fig) && <small>{restOf(fig)}</small>}
      </span>
      <b className="pc-fig">{fig.figure}</b>
      <i className="pc-bar" aria-hidden="true">
        <i style={{ ["--share" as string]: barShare(fig.value, top) }} />
      </i>
    </span>
  );
}

/** The head of an answer: a poster in butter, its title and the one figure to see. */
export function Poster({ hero, children }: { hero: Hero; children?: ReactNode }) {
  return (
    <div className={`an-poster ${hero.big ? "" : "words"} ${hero.big.length > 11 ? "long" : ""}`}>
      {children}
      <div className="pc-title">{hero.title}</div>
      {hero.big && (
        <div className="answer-figure">
          <span>{hero.big}</span>
          {hero.beside && <small>{hero.beside}</small>}
        </div>
      )}
    </div>
  );
}

/** The same thing over time: a column each, left to right, the figure on top of it. */
function Columns({ ranking, series }: { ranking: Ranking; series: Series }) {
  const top = ranking.rows.reduce((best, f, i) => (f!.value > ranking.rows[best]!.value ? i : best), 0);
  const more = ranking.rows.some((f) => restOf(f!).replace(/\(.*?\)/g, "").trim());
  return (
    <div className="an-columns" style={{ ["--n" as string]: ranking.rows.length }}>
      {ranking.rows.map((f, i) => (
        <div key={i} className={`an-column ${i === top ? "top" : ""}`} style={{ ["--i" as string]: i, ["--share" as string]: barShare(f!.value, ranking.top) }}>
          <b>{f!.figure}</b>
          <i aria-hidden="true" />
          <span>{series.lead && <em>{series.lead} </em>}{series.names[i]}</span>
          {more && <small>{restOf(f!).replace(/\(.*?\)/g, "").trim()}</small>}
        </div>
      ))}
    </div>
  );
}

/** One line of a list of winners: the bar is the row itself, filled as far as its share. */
function Lane({ fig, top, marked, place }: { fig: Figure; top: number; marked: boolean; place: number }) {
  const stars = fig.unit === "star"; // 4.7 beside 4.6 says nothing as a bar: its place does
  const words = (
    <>
      {stars && <em>{place}</em>}
      <span>
        {fig.label}
        {restOf(fig) && <small>{restOf(fig)}</small>}
      </span>
      <b>{stars ? fig.figure.replace(/\s*stars?$/i, "") : fig.figure}{stars && <i aria-label="stars">★</i>}</b>
    </>
  );
  return (
    <div className={`an-lane ${marked ? "marked" : ""} ${stars ? "stars" : ""}`} style={{ ["--share" as string]: stars ? 1 : barShare(fig.value, top), ["--i" as string]: place - 1 }}>
      {words}
      {marked && <span className="an-lane-on" aria-hidden="true">{words}</span>}
    </div>
  );
}

/** A rating out of five (or ten): the number, and pips filled to match. */
function Rating({ value, of, text }: { value: number; of: number; text: string }) {
  const pips = 5;
  const filled = (value / of) * pips;
  return (
    <div className="pc-row pc-rating">
      <b className="pc-fig">{value}</b>
      <span className="pc-pips" role="img" aria-label={`${value} out of ${of}`}>
        {Array.from({ length: pips }, (_, i) => (
          <i key={i} style={{ ["--fill" as string]: Math.max(0, Math.min(1, filled - i)) }} />
        ))}
      </span>
      <span className="pc-rating-note">{text ? `out of ${of}, ${text}` : `out of ${of}`}</span>
    </div>
  );
}

/**
 * An answer card's facts, each drawn as what it is. Lines that carry the same kind of figure
 * become a ranking with bars; "name: value" lines a small table; "a vs b" lines two columns;
 * a rating gets its pips; anything else is a sentence with a dot.
 */
export function Facts({ id, facts, title }: { id: string; facts: string[]; title: string }) {
  const ranking = rankingOf(facts);
  const shapes = facts.map((f, i) => (ranking?.rows[i] ? null : factShape(f)));
  const firstVersus = shapes.findIndex((s) => s?.kind === "versus");
  const heads = firstVersus >= 0 ? versusHeads(title) : null;
  if (!facts.length) return null;
  const series = ranking && seriesOf(ranking);
  if (series) return <Columns ranking={ranking} series={series} />;
  const tiles = ranking ? null : tilesOf(facts);
  if (tiles)
    return (
      <div className="an-tiles">
        {tiles.map((t, i) => (
          <div key={i} style={{ ["--i" as string]: i }}>
            <span>{t.label}</span>
            <b>{t.value}</b>
            {t.more && <small>{t.more}</small>}
          </div>
        ))}
      </div>
    );
  return (
    <div className="pc-facts">
      {facts.map((_fact, i) => {
        const key = `${id}-${i}`;
        const delay = { ["--i" as string]: i };
        const fig = ranking?.rows[i];
        if (fig) return <Lane key={key} fig={fig} top={ranking!.top} marked={ranking!.marked === i} place={ranking!.rows.slice(0, i + 1).filter(Boolean).length} />;
        const s = shapes[i]!;
        if (s.kind === "rating") return <Rating key={key} value={s.value} of={s.of} text={s.text} />;
        if (s.kind === "versus")
          return (
            <div key={key} className="pc-versus" style={delay}>
              {i === firstVersus && heads && (
                <div className="pc-row pc-versus-row head">
                  <span />
                  <b>{heads[0]}</b>
                  <b>{heads[1]}</b>
                </div>
              )}
              <div className="pc-row pc-versus-row">
                <span className="pc-k">{s.label}</span>
                <span>{s.left}</span>
                <span>{s.right}</span>
              </div>
            </div>
          );
        if (s.kind === "pair")
          return (
            <div key={key} className="pc-row pc-pair" style={delay}>
              <span className="pc-k">{s.label}</span>
              <span className="pc-v">{s.value}</span>
            </div>
          );
        return (
          <div key={key} className="pc-row pc-plain" style={delay}>
            <i className="pc-dot" aria-hidden="true" />
            <span>{s.text}</span>
          </div>
        );
      })}
    </div>
  );
}
