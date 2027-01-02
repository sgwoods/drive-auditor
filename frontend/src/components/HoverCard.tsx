import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { FileDetail } from "../api/client";
import { useData, useShared } from "../lib/data";
import { date, folderOf, reasonText, roleText, who } from "../lib/format";
import { opensQuietly, previewUrl, typeAndSize } from "../lib/preview";
import { PhotoFacts } from "./PhotoFacts";
import { Preview } from "./Preview";
import { RiskBadge } from "./ui";

const WIDTH = 384;

function Contents({ id }: { id: string }) {
  const { hoverPreview, account } = useShared();
  const { data: file, error } = useData<FileDetail>(`/files/${encodeURIComponent(id)}`);
  if (error) return <p className="text-soft">{error}</p>;
  if (!file) return <p className="text-soft">Loading…</p>;
  const people = file.permissions.filter((p) => p.role !== "owner");
  return <>
    <div className="flex items-start justify-between gap-3">
      <p className="font-semibold [overflow-wrap:anywhere]">{file.name}</p><RiskBadge value={file.risk} /></div>
    <p className="mt-0.5 text-xs text-soft [overflow-wrap:anywhere]">{folderOf(file.path)}</p>
    {hoverPreview && opensQuietly(file) && previewUrl(file, account) && <div className="mt-2"><Preview file={file} className="h-56" /></div>}
    <p className="mt-2 text-xs text-soft [overflow-wrap:anywhere]">{typeAndSize(file)}. Changed {date(file.modified)}. Owned by{" "}
      {file.owned_by_me ? "you" : file.owner_email ?? "a shared drive"}.</p>
    <PhotoFacts file={file} />
    {file.reasons.length > 0 && <ul className="mt-2 list-disc pl-4 text-xs">{file.reasons.map((reason) =>
      <li key={reason}>{reasonText[reason] ?? reason}</li>)}</ul>}
    {people.length > 0 && <ul className="mt-2 border-t border-line pt-2 text-xs">{people.slice(0, 6).map((p) =>
      <li key={p.permission_id} className="flex justify-between gap-3 py-0.5"><span className="min-w-0 truncate">{who(p)}</span>
        <span className="shrink-0 text-soft">{p.closed ? "account closed" : roleText[p.role]}</span></li>)}
      {people.length > 6 && <li className="text-soft">and {people.length - 6} more</li>}</ul>}
  </>;
}

/** Shows a file's details while the mouse rests on it. Everything here is also in the details panel. */
export function HoverCard({ id, className = "", children }: { id: string; className?: string; children: ReactNode }) {
  const [at, setAt] = useState<{ left: number; top: number }>();
  const { hoverPreview } = useShared();
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const close = () => { clearTimeout(timer.current); setAt(undefined); };
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (!at) return;
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && close();
    window.addEventListener("scroll", close, true);
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("scroll", close, true); window.removeEventListener("keydown", onKey); };
  }, [at]);

  function enter(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType !== "mouse") return;
    const box = event.currentTarget.getBoundingClientRect();
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setAt({
      // Beside the name, so the names above and below stay reachable.
      left: Math.max(8, Math.min(box.right + 8, window.innerWidth - WIDTH - 24)),
      // Leaves room for the tallest card, so the end is never cut off.
      top: Math.max(8, Math.min(box.top - 8, window.innerHeight - (hoverPreview ? 690 : 460))),
    }), 400);
  }
  const leave = () => { clearTimeout(timer.current); timer.current = setTimeout(() => setAt(undefined), 200); };
  return <div className={className} onPointerEnter={enter} onPointerLeave={leave} onPointerDown={close}
    // A flag has its own card, so the two never open together.
    onPointerOver={(event) => { if ((event.target as Element).closest("[data-no-card]")) close(); }}>
    {children}
    {at && createPortal(<div style={{ ...at, width: WIDTH, maxHeight: "calc(100dvh - 16px)" }} onClick={(event) => event.stopPropagation()}
      onPointerDown={(event) => event.stopPropagation()}
      onPointerEnter={(event) => { event.stopPropagation(); clearTimeout(timer.current); }}
      className="fixed z-40 overflow-hidden rounded-lg border border-line bg-card p-4 text-left text-ink shadow-xl">
      <Contents id={id} /></div>, document.body)}
  </div>;
}
