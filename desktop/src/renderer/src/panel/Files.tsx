// The panel's Files tab: every document Pyxi made, newest first, to open, find in its folder or
// drag out. A result card goes away after a while; the file stays findable here.
import { useEffect, useState } from "react";
import { bridge, type MadeFile } from "../shared/bridge";
import { kindOf, sizeText } from "../overlay/fileReadyText";
import { grouped, matching, whenText } from "./filesText";
import { usePanel } from "./store";

export function Files() {
  const [files, setFiles] = useState<MadeFile[] | null>(null);
  const [query, setQuery] = useState("");
  // A teammate finishing is when a new file turns up: look again then.
  const done = usePanel((s) => Object.values(s.jobs).filter((j) => j.status !== "running").length);
  useEffect(() => {
    let live = true;
    void bridge
      .madeFiles()
      .then((all) => live && setFiles(all))
      .catch(() => live && setFiles([]));
    return () => {
      live = false;
    };
  }, [done]);
  if (files === null) return <div className="files"><p className="muted">Looking for your files...</p></div>;
  const shown = matching(files, query);
  return (
    <div className="files">
      <div className="section-head">
        <h3>Files Pyxi made {files.length > 0 && <span className="count">{files.length}</span>}</h3>
      </div>
      {files.length === 0 ? (
        <div className="jobs-empty">
          <p>Documents, sheets, decks and PDFs Pyxi and its teammates make show up here, so you can open them again any time.</p>
        </div>
      ) : (
        <>
          <input className="files-search" type="search" placeholder="Search your files" value={query} onChange={(e) => setQuery(e.target.value)} />
          {!shown.length && <p className="muted">No file matches "{query}".</p>}
          {grouped(shown).map(([group, list]) => (
            <section key={group} className="files-group">
              <h4>{group}</h4>
              {list.map((f) => <FileRow key={f.path} file={f} />)}
            </section>
          ))}
        </>
      )}
    </div>
  );
}

function FileRow({ file }: { file: MadeFile }) {
  const kind = kindOf(file.name);
  return (
    <div
      className="file-row"
      draggable
      title={`${file.folder}\\${file.name}\nDrag it into an email, a chat or a folder`}
      onDragStart={(e) => {
        e.preventDefault(); // Windows does the real drag, with the real file
        bridge.dragFile(file.path);
      }}
      onDoubleClick={() => bridge.openFile(file.path)}
    >
      <span className="file-row-badge" style={{ "--kind": kind.color } as React.CSSProperties}>{kind.badge}</span>
      <div className="file-row-info">
        <div className="file-row-name">{file.name}</div>
        <div className="file-row-meta">{[whenText(file.modified), sizeText(file.size), `In ${file.folderName}`].join(" · ")}</div>
      </div>
      <div className="file-row-actions">
        <button className="primary" onClick={() => bridge.openFile(file.path)}>Open</button>
        <button onClick={() => bridge.showInFolder(file.path)}>Show in folder</button>
      </div>
    </div>
  );
}
