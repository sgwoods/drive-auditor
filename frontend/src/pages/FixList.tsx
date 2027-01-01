import { Trash2 } from "lucide-react";
import { useState } from "react";
import type { FixEntry } from "../api/client";
import { AccessSummary } from "../components/AccessSummary";
import { FolderContents, ItemName } from "../components/FolderContents";
import { ActionButton } from "../components/Actions";
import { Button, Card, Heading, Loaded, Message, RiskBadge, SearchBox } from "../components/ui";
import { useChange, useData, useShared } from "../lib/data";
import { folderOf, matches, plural } from "../lib/format";
import { href } from "../lib/route";

export function FixList() {
  const [open, setOpen] = useState<number>();
  const change = useChange();
  const { openFile } = useShared();
  const state = useData<FixEntry[]>("/fix-list");
  const [search, setSearch] = useState("");
  const entries = (state.data ?? []).filter((entry) => !search.trim() || matches(search, entry.file?.name ?? entry.value, entry.file?.path, entry.note));
  return <>
    <Heading title="Fix list">Folders, files and people you want to deal with. This list stays on your Mac. Open an item to
      change one person's access.</Heading>
    {(state.data?.length ?? 0) > 10 && <div className="mb-3 flex"><SearchBox value={search} placeholder="Search by name, folder, address or note" onSearch={setSearch} /></div>}
    <Card className="overflow-hidden"><Loaded state={state}>
      {!state.data?.length ? <Message title="Your fix list is empty">Choose "Add to fix list" beside a file, folder, link or
        person.</Message> : !entries.length ? <Message title="Nothing here matches your search" /> : <ul>{entries.map((entry) => <li key={entry.id}
        className="border-b border-line last:border-0"><div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          {entry.kind !== "file" ? <><a className="font-medium hover:underline"
            href={href("people", { search: entry.value, open: entry.value, group: entry.kind === "domain" ? "domain" : undefined })}>
            {entry.value}</a><p className="text-xs text-soft">Named on {plural(entry.file_count ?? 0, "file")}</p></>
            : entry.file ? <><ItemName id={entry.value} name={entry.file.name} mime={entry.file.mime_type}
              isFolder={entry.file.is_folder} open={open === entry.id} onToggle={() => setOpen(open === entry.id ? undefined : entry.id)} />
              <p className="truncate text-xs text-soft">{folderOf(entry.file.path)}</p></>
              : <span className="text-soft">A file that is no longer in the last sync</span>}
        </div>
        {entry.file && <><RiskBadge value={entry.file.risk} /><div className="basis-52"><AccessSummary file={entry.file} />
          {!entry.file.can_share && <p className="text-xs text-soft">You can't change this sharing</p>}</div></>}
        {entry.kind !== "file" ? <ActionButton action="removeEverywhere" request={{ action: "remove",
            ...(entry.kind === "email" ? { emails: [entry.value] } : { domain: entry.value }) }} />
          : entry.file && <>{entry.file.can_share && entry.file.permissions.some((p) => p.type === "anyone")
            && <ActionButton action="stopLink" request={{ action: "remove", link: true, file_ids: [entry.value] }} />}
            <Button onClick={() => openFile(entry.value)}>Open</Button></>}
        <input defaultValue={entry.note} placeholder="Add a note" aria-label="Note" maxLength={500}
          onBlur={(event) => event.target.value !== entry.note
            && change(`/fix-list/${entry.id}`, "PATCH", { note: event.target.value }, "Note saved.")}
          onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
          className="min-w-0 flex-1 basis-40 rounded-md border border-line bg-card px-2 py-1.5 placeholder:text-soft" />
        <Button kind="quiet" aria-label="Remove from the fix list" className="px-1.5"
          onClick={() => change(`/fix-list/${entry.id}`, "DELETE", undefined, "Removed from your fix list.")}><Trash2 size={16} /></Button></div>
        {open === entry.id && entry.file && <div className="px-4 pb-3 pl-8"><FolderContents id={entry.value} name={entry.file.name} /></div>}
      </li>)}</ul>}
    </Loaded></Card>
  </>;
}
