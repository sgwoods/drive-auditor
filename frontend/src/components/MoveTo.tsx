import { useEffect, useState } from "react";
import type { ChangeRequest, DriveFile, Page } from "../api/client";
import { useData } from "../lib/data";
import { folderOf } from "../lib/format";
import { Button } from "./ui";

/** Where to move things: a new private folder, or one of your own. Choosing asks for a new preview. */
export function MoveTo({ request, name, onChoose }: { request: ChangeRequest; /** What the chosen folder is called. */ name?: string; onChoose: (request: ChangeRequest) => void }) {
  const [own, setOwn] = useState(!request.to_new);
  const [called, setCalled] = useState(request.to_new ?? "Moved files");
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => { const wait = setTimeout(() => setSearch(typed.trim()), 250); return () => clearTimeout(wait); }, [typed]);
  const found = useData<Page<DriveFile>>(own ? "/files" : null, { search: `type:folder is:mine ${search}`.trim(), under: "root", limit: 8 });
  const choose = (where: Pick<ChangeRequest, "to_folder" | "to_new">) => onChoose({ action: "move", file_ids: request.file_ids, ...(request.end_hidden ? { end_hidden: true } : {}), ...(request.keep ? { keep: request.keep } : {}), ...where });
  const box = "min-w-0 flex-1 rounded-md border border-line bg-card px-2.5 py-1.5 placeholder:text-soft";
  return <fieldset className="mt-3 min-w-0 rounded-md border border-line bg-paper p-3"><legend className="px-1 font-medium">Where to</legend>
    <label className="flex items-center gap-2"><input type="radio" name="where" checked={!own} onChange={() => setOwn(false)} />A new folder that only you can open</label>
    {!own && <form className="mt-2 flex gap-2 pl-6" onSubmit={(event) => { event.preventDefault(); if (called.trim()) choose({ to_new: called.trim() }); }}>
      <input aria-label="Name of the new folder" value={called} maxLength={100} onChange={(event) => setCalled(event.target.value)} className={box} />
      {called.trim() !== request.to_new && <Button type="submit" disabled={!called.trim()}>Use this name</Button>}</form>}
    <label className="mt-2 flex items-center gap-2"><input type="radio" name="where" checked={own} onChange={() => setOwn(true)} />A folder of mine{own && request.to_folder && name ? `: ${name}` : ""}</label>
    {own && <div className="mt-2 pl-6"><div className="flex"><input aria-label="Find a folder of yours" placeholder="Type part of a folder's name" value={typed}
      onChange={(event) => setTyped(event.target.value)} className={box} /></div>
      <ul className="mt-1 max-h-44 overflow-y-auto">{found.data?.items.map((folder) => <li key={folder.id}><button type="button" aria-pressed={request.to_folder === folder.id}
        className={`w-full rounded px-2 py-1 text-left hover:bg-hover ${request.to_folder === folder.id ? "bg-tint text-accent" : ""}`} onClick={() => choose({ to_folder: folder.id })}>
        <span className="block truncate font-medium">{folder.name}</span>
        <span className="block truncate text-xs text-soft">{folderOf(folder.path)}{folder.permissions.some((p) => p.type === "anyone") ? ". Open to anyone with the link" : ""}</span></button></li>)}
        {found.data && !found.data.items.length && <li className="px-2 py-1 text-soft">No folder of yours matches.</li>}</ul></div>}
  </fieldset>;
}
