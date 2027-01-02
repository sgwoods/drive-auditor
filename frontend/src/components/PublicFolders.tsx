import { ChevronRight } from "lucide-react";
import { useState } from "react";
import type { Page, Params, PublicFolder } from "../api/client";
import { useData } from "../lib/data";
import { count, folderOf, pathTitle, plural } from "../lib/format";
import { href } from "../lib/route";
import { FolderContents, ItemName, Owner } from "./FolderContents";
import { HoverCard } from "./HoverCard";
import { Picking, usePicked } from "../lib/picks";
import { PickBar } from "./PickBar";
import { Card, Loaded, Message, PAGE_SIZE, Pager } from "./ui";

/** Folders to clean up, fullest first. Turning off links on one covers everything inside it. */
export function PublicFolders({ query, offset, onPage }: { query: Params; offset: number; onPage: (offset: number) => void }) {
  const [open, setOpen] = useState<string>();
  const state = useData<Page<PublicFolder>>("/public-folders", { ...query, limit: PAGE_SIZE, offset });
  const picked = usePicked(query, state.data?.total, state.search ?? "");
  return <Card className="overflow-hidden"><Loaded state={state}>
    {state.data && <PickBar<PublicFolder> shown={state.data.items.map((folder) => folder.id)} path="/public-folders" query={query} total={state.data.total} idOf={(folder) => folder.id}
      noun="folder" picked={picked} />}
    {!state.data?.items.length ? <Message title={query.search ? "No folders match your search." : "No folders hold public files."} /> : <ul>{state.data.items.map((folder) =>
      <li key={folder.id} className="border-b border-line last:border-0"><div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <input type="checkbox" aria-label={`Select ${folder.name}`} checked={picked.ids.has(folder.id)} onChange={() => picked.toggle(folder.id)} />
        <HoverCard id={folder.id} className="min-w-0 flex-1 basis-64">
          <ItemName id={folder.id} name={folder.name} mime={folder.mime_type} isFolder open={open === folder.id}
            onToggle={() => setOpen(open === folder.id ? undefined : folder.id)} />
          <p className="truncate text-xs text-soft" title={pathTitle(folder.path)}>{folderOf(folder.path)}</p>
          {folder.inside && <p className="text-xs text-soft">Something inside matches your search</p>}
          <Owner mine={folder.owned_by_me} email={folder.owner_email} />
        </HoverCard>
        <div className="basis-60"><p>{folder.starts_here ? "The folder itself is public" : "The folder isn't public"}</p>
          {folder.own_links > 0 && <p className="text-xs text-soft">{plural(folder.own_links, "file")} in it {folder.own_links === 1 ? "has its" : "have their"} own link</p>}</div>
        <div className="basis-40 text-right">{folder.public_files > 0 ? <a className="inline-flex items-center text-accent hover:underline"
          href={href("files", { under: folder.id, under_name: folder.name, search: "is:public" })}>{plural(folder.public_files, "public file")}
          <ChevronRight size={14} /></a> : <span className="text-soft">No files inside</span>}
          {folder.editable > 0 && <p className="text-xs text-high">Anyone can edit {count(folder.editable)}</p>}</div></div>
        {open === folder.id && <div className="px-4 pb-3 pl-8"><Picking picked={picked} id={folder.id}><FolderContents id={folder.id} name={folder.name} /></Picking></div>}
      </li>)}</ul>}
    <Pager total={state.data?.total ?? 0} offset={offset} onChange={onPage} />
  </Loaded></Card>;
}
