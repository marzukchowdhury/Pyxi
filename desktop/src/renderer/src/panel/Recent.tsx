// What Pyxi gave them lately, to open again: the cards that left the screen before they were seen
// (places, products, an answer, a post) and the files it made or changed. Each one stands in Chat
// where it happened, and the Recent button over the box has them all in one list.
import { useState } from "react";
import { bridge } from "../shared/bridge";
import type { RecentItem } from "../shared/protocol";
import { brain } from "../shared/socket";
import { trusted } from "../shared/trusted";
import { kindOf } from "../overlay/fileReadyText";
import { whenText } from "./filesText";
import { usePanel } from "./store";
import { badgeOf, barLabel } from "./recentText";

export function RecentRow({ item }: { item: RecentItem }) {
  const file = item.files[0];
  const more = item.files.length - 1;
  const link = /^https?:\/\//.test(item.link) ? item.link : "";
  const kind = file ? kindOf(file.name) : null;
  const again = () => brain.send({ type: "show_again", id: item.id });
  return (
    <div className="recent-row">
      <span className={`file-row-badge ${file ? "" : "card"}`} style={{ "--kind": kind?.color ?? "#ffd84d" } as React.CSSProperties}>{kind ? kind.badge : badgeOf(item.kind)}</span>
      <div className="file-row-info">
        <div className="file-row-name" title={file?.path ?? item.title}>{item.title}{more > 0 && ` and ${more} more`}</div>
        <div className="file-row-meta">{[item.note, whenText(item.at * 1000)].filter(Boolean).join(" · ")}</div>
      </div>
      <div className="file-row-actions">
        {file ? (
          <>
            <button className="primary" onClick={() => bridge.openFile(file.path)}>Open</button>
            <button onClick={more > 0 ? again : () => bridge.showInFolder(file.path)}>{more > 0 ? "See all" : "Folder"}</button>
          </>
        ) : link ? (
          <button className="primary" title={link} onClick={trusted(() => bridge.openExternal(link))}>Open</button>
        ) : (
          <button className="primary" onClick={again}>Show again</button>
        )}
      </div>
    </div>
  );
}

export function RecentBar({ items }: { items: RecentItem[] }) {
  const [open, setOpen] = useState(false);
  if (!items.length) return null;
  return (
    <div className={`recent-bar ${open ? "open" : ""}`}>
      <button className="recent-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <b>Recent</b> <span>{barLabel(items)}</span><i aria-hidden="true">{open ? "×" : "▴"}</i>
      </button>
      {open && (
        <div className="recent-list">
          {items.map((i) => <RecentRow key={i.id} item={i} />)}
          <button className="recent-all" onClick={() => usePanel.setState({ goTo: "files" })}>All files Pyxi made</button>
        </div>
      )}
    </div>
  );
}
