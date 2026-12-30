import { ChevronDown, ChevronRight, Globe } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Folder } from "../api/client";
import { useData } from "../lib/data";
import { Flag } from "./Flag";
import { count, plural } from "../lib/format";

function Branch({ folder, current, trail, onOpen, level }: {
  folder: Folder; current: string; trail: string[]; onOpen: (id: string) => void; level: number;
}) {
  const isCurrent = folder.id === current;
  const inTrail = isCurrent || trail.includes(folder.id);
  const row = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(level === 0 && folder.id === "root");
  useEffect(() => { if (inTrail) setOpen(true); }, [inTrail]);
  useEffect(() => { if (isCurrent) row.current?.scrollIntoView({ block: "nearest" }); }, [isCurrent]);
  const canOpen = folder.has_folders ?? true;
  const state = useData<Folder[]>(open && canOpen ? "/folders/tree" : null, { parent_id: folder.id });
  const about = folder.descendant_count === undefined ? undefined
    : `${plural(folder.descendant_count, "item")} inside, ${count(folder.anyone_count ?? 0)} open to anyone with the link, `
      + `${plural(folder.external_user_count ?? 0, "outside person", "outside people")}`;
  return <li>
    <div ref={row} className={`flex items-center rounded-md ${isCurrent ? "bg-tint text-accent" : "hover:bg-hover"}`}
      style={{ paddingLeft: level * 14 }}>
      <button type="button" aria-label={`${open ? "Close" : "Open"} ${folder.name}`} aria-expanded={open} disabled={!canOpen}
        onClick={() => setOpen(!open)} className="p-1 disabled:invisible">
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>
      <button type="button" title={about ? `${folder.name}: ${about}` : folder.name} onClick={() => onOpen(folder.id)}
        aria-current={isCurrent ? "true" : undefined}
        className="flex min-w-0 flex-1 items-center gap-1.5 py-1.5 pr-2 text-left">
        <span className="truncate">{folder.name}</span>
        {folder.is_public && <Globe size={12} className="shrink-0 text-mid" aria-label="Open to anyone with the link" />}
        {!!folder.anyone_count && <span className="ml-auto rounded bg-mid-bg px-1.5 text-xs tabular-nums text-mid">
          {count(folder.anyone_count)}</span>}
      </button>
      {level > 0 && <Flag id={folder.id} />}
    </div>
    {open && canOpen && state.error && <p className="px-6 py-1 text-high">{state.error}</p>}
    {open && canOpen && state.data && <ul>{state.data.map((child) => <Branch key={child.id} folder={child}
      current={current} trail={trail} onOpen={onOpen} level={level + 1} />)}</ul>}
  </li>;
}

export function FolderTree({ current, trail, onOpen }: { current: string; trail: string[]; onOpen: (id: string) => void }) {
  const state = useData<Folder[]>("/folders/tree");
  return <nav aria-label="Folders">
    <ul>{state.data?.map((section) => <Branch key={section.id} folder={section} current={current} trail={trail}
      onOpen={onOpen} level={0} />)}</ul>
    {state.error && <p className="p-2 text-high">{state.error}</p>}
  </nav>;
}
