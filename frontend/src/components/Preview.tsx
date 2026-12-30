import { ExternalLink, Eye, Maximize2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { DriveFile } from "../api/client";
import { useShared } from "../lib/data";
import { opensQuietly, previewUrl } from "../lib/preview";
import { Button } from "./ui";

/** `grows` lets a click fill the window with the same frame, so Google's page keeps its place and isn't loaded twice. */
export function Preview({ file, className, grows = false }: { file: DriveFile; className: string; grows?: boolean }) {
  const { account } = useShared();
  const [asked, setAsked] = useState(false), [large, setLarge] = useState(false);
  const frame = useRef<HTMLIFrameElement>(null), over = useRef(false), close = useRef<HTMLButtonElement>(null);
  const url = previewUrl(file, account);
  const shown = Boolean(url) && (asked || opensQuietly(file));
  useEffect(() => { setAsked(false); setLarge(false); }, [file.id]);
  useEffect(() => {
    if (!grows || !shown || large) return;
    // A click inside Google's page can't be seen from here, only that the page took the focus. Scrolling doesn't do that,
    // and the pointer has to be over it, so moving through the panel with the Tab key doesn't enlarge anything.
    const clicked = () => { if (over.current && document.activeElement === frame.current) setLarge(true); };
    const soon = () => setTimeout(clicked, 0);
    window.addEventListener("blur", soon);
    return () => window.removeEventListener("blur", soon);
  }, [grows, shown, large]);
  useEffect(() => {
    if (!large) return;
    close.current?.focus();
    // Before the panel sees it, so Escape closes only the large view.
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setLarge(false); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [large]);
  if (!url) return null;
  if (!shown) return <div className="rounded-md bg-hover p-3 text-soft">
    <Button onClick={() => setAsked(true)}><Eye size={15} />Show preview</Button>
    <p className="mt-2 text-xs">{file.owner_email ? `${file.owner_email} owns this file.` : "This file is in a shared drive."}{" "}
      Their organization may be able to see that you viewed it.</p></div>;
  return <div className={large ? "fixed inset-0 z-50 flex flex-col bg-card" : ""} role={large ? "group" : undefined} aria-label={large ? `Large preview of ${file.name}` : undefined}>
    {grows && <div className={`flex flex-wrap items-center justify-end gap-2 ${large ? "border-b border-line px-4 py-2" : "mb-1.5"}`}>
      {large && <p className="min-w-0 flex-1 truncate font-semibold">{file.name}</p>}
      {!large && <Button onClick={() => setLarge(true)}><Maximize2 size={14} />Larger</Button>}
      <a href={url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1.5 rounded-md border border-line px-3 py-1.5 font-medium hover:bg-hover">
        <ExternalLink size={14} />New tab</a>
      {large && <button ref={close} type="button" onClick={() => setLarge(false)} className="inline-flex items-center gap-1.5 rounded-md border border-line px-3 py-1.5 font-medium hover:bg-hover"><X size={14} />Close</button>}</div>}
    <iframe ref={frame} src={url} title={`Preview of ${file.name}`} allow="fullscreen" loading="lazy" onPointerEnter={() => { over.current = true; }} onPointerLeave={() => { over.current = false; }}
      className={large ? "min-h-0 w-full flex-1 bg-hover" : `w-full rounded-md border border-line bg-hover ${className}`} />
  </div>;
}
