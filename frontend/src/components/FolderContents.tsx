import { ChevronDown, ChevronRight, Info } from "lucide-react";
import { useState } from "react";
import type { Difference, DriveFile, Page } from "../api/client";
import { useData, useShared } from "../lib/data";
import { plural, roleText, who } from "../lib/format";
import { Deeper, InsideTick } from "../lib/picks";
import { href } from "../lib/route";
import { AccessSummary } from "./AccessSummary";
import { FinishedTag, Flag } from "./Flag";
import { FileIcon } from "./FileIcon";
import { HoverCard } from "./HoverCard";
import { Loaded, PAGE_SIZE, Pager, RiskBadge } from "./ui";

/** A name that opens a folder where it stands, or a file's details. */
export function ItemName({ id, name, mime, isFolder, open, onToggle, tag = true }: {
  id: string; name: string; mime: string; isFolder: boolean; open: boolean; onToggle: () => void; tag?: boolean;
}) {
  const { openFile } = useShared();
  return <span className="flex min-w-0 items-center gap-2">
    <button type="button" aria-expanded={isFolder ? open : undefined} title={name}
      onClick={(event) => { event.stopPropagation(); if (isFolder) onToggle(); else openFile(id); }}
      className="flex min-w-0 items-center gap-2 text-left font-medium hover:underline">
      {isFolder && (open ? <ChevronDown size={14} className="-mr-1 shrink-0" /> : <ChevronRight size={14} className="-mr-1 shrink-0" />)}
      <FileIcon mime={mime} /><span className="truncate">{name}</span></button>
    {isFolder && <button type="button" aria-label={`Details for ${name}`} title="Details and sharing"
      onClick={(event) => { event.stopPropagation(); openFile(id); }}
      className="shrink-0 rounded p-1 text-soft hover:bg-hover hover:text-ink"><Info size={14} /></button>}
    <Flag id={id} />{tag && <FinishedTag id={id} />}
  </span>;
}

/** Who owns an item, on every row, so yours stand apart from other people's. */
export function Owner({ mine, email }: { mine: boolean; email: string | null }) {
  return mine ? <p className="mt-0.5"><span className="rounded bg-tint px-1.5 py-0.5 text-xs font-medium text-accent">You own this</span></p>
    : <p className="mt-0.5 truncate text-xs text-mid" title={email ?? ""}>Owned by {email ?? "a shared drive"}</p>;
}

function Differs({ value }: { value: Difference }) {
  const list = (people: Difference["extra"]) => people.map((p) => `${who(p)} ${roleText[p.role]}`).join("\n");
  const parts = [value.extra.length > 0 && `${value.extra.length} added`, value.missing.length > 0 && `${value.missing.length} missing`];
  return <span className="inline-block rounded bg-mid-bg px-1.5 py-0.5 text-xs text-mid" title={[
    value.extra.length > 0 && `Only on this item:\n${list(value.extra)}`,
    value.missing.length > 0 && `Only on its folder:\n${list(value.missing)}`].filter(Boolean).join("\n\n")}>
    Differs from folder: {parts.filter(Boolean).join(", ")}</span>;
}

function Row({ file }: { file: DriveFile }) {
  const [open, setOpen] = useState(false);
  return <li className="border-b border-line last:border-0">
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2">
      <InsideTick id={file.id} name={file.name} />
      <RiskBadge value={file.risk} />
      <HoverCard id={file.id} className="min-w-0 flex-1 basis-56">
        <ItemName id={file.id} name={file.name} mime={file.mime_type} isFolder={file.is_folder} open={open} onToggle={() => setOpen(!open)} />
        <Owner mine={file.owned_by_me} email={file.owner_email} />
      </HoverCard>
      <div className="basis-56"><AccessSummary file={file} />{file.differs && <Differs value={file.differs} />}</div>
    </div>
    {open && <div className="pb-2 pl-6 pr-2"><Deeper id={file.id}><FolderContents id={file.id} name={file.name} /></Deeper></div>}
  </li>;
}

/** What is directly inside a folder. Folders inside it open the same way. */
export function FolderContents({ id, name }: { id: string; name: string }) {
  const [offset, setOffset] = useState(0);
  const state = useData<Page<DriveFile>>("/files", { parent_id: id, sort: "name", descending: false, limit: PAGE_SIZE, offset });
  return <section aria-label={`Inside ${name}`} className="rounded-md border border-line bg-card"><Loaded state={state}>
    <div className="flex items-center justify-between gap-3 border-b border-line px-3 py-1.5 text-xs text-soft">
      <span>{plural(state.data?.total ?? 0, "item")} directly inside</span>
      <a className="text-accent hover:underline" href={href("folders", { folder: id })}>Open in Folders</a></div>
    {state.data?.items.length ? <ul>{state.data.items.map((file) => <Row key={file.id} file={file} />)}</ul>
      : <p className="px-3 py-2 text-soft">Nothing inside that this account can see.</p>}
    <Pager total={state.data?.total ?? 0} offset={offset} onChange={setOffset} />
  </Loaded></section>;
}
