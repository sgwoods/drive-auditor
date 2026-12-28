import { Trash2 } from "lucide-react";
import type { FixEntry } from "../api/client";
import { AccessSummary } from "../components/AccessSummary";
import { FileIcon } from "../components/FileIcon";
import { Planned } from "../components/Planned";
import { Button, Card, Heading, Loaded, Message, RiskBadge } from "../components/ui";
import { useChange, useData, useShared } from "../lib/data";
import { folderOf, plural } from "../lib/format";
import { href } from "../lib/route";

export function FixList() {
  const { openFile } = useShared();
  const change = useChange();
  const state = useData<FixEntry[]>("/fix-list");
  return <>
    <Heading title="Fix list">Folders, files and people you want to deal with. This list stays on your Mac. This version can't
      change Drive, so nothing here has been fixed yet.</Heading>
    {Boolean(state.data?.length) && <div className="mb-3"><Planned action="review" /></div>}
    <Card className="overflow-hidden"><Loaded state={state}>
      {!state.data?.length ? <Message title="Your fix list is empty">Choose "Add to fix list" beside a file, folder, link or
        person.</Message> : <ul>{state.data.map((entry) => <li key={entry.id}
        className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-3 last:border-0">
        <div className="min-w-0 flex-1 basis-64">
          {entry.kind !== "file" ? <><a className="font-medium hover:underline"
            href={href("people", { search: entry.value, open: entry.value, group: entry.kind === "domain" ? "domain" : undefined })}>
            {entry.value}</a><p className="text-xs text-soft">Named on {plural(entry.file_count ?? 0, "file")}</p></>
            : entry.file ? <><span className="flex items-center gap-2"><FileIcon mime={entry.file.mime_type} />
              <button type="button" className="truncate font-medium hover:underline" title={entry.file.name}
                onClick={() => openFile(entry.value)}>{entry.file.name}</button></span>
              <p className="truncate text-xs text-soft">{folderOf(entry.file.path)}</p></>
              : <span className="text-soft">A file that is no longer in the last sync</span>}
        </div>
        {entry.file && <><RiskBadge value={entry.file.risk} /><div className="basis-52"><AccessSummary file={entry.file} />
          {!entry.file.can_share && <p className="text-xs text-soft">You can't change this sharing</p>}</div></>}
        <input defaultValue={entry.note} placeholder="Add a note" aria-label="Note" maxLength={500}
          onBlur={(event) => event.target.value !== entry.note
            && change(`/fix-list/${entry.id}`, "PATCH", { note: event.target.value }, "Note saved.")}
          onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
          className="min-w-0 flex-1 basis-40 rounded-md border border-line bg-card px-2 py-1.5 placeholder:text-soft" />
        <Button kind="quiet" aria-label="Remove from the fix list" className="px-1.5"
          onClick={() => change(`/fix-list/${entry.id}`, "DELETE", undefined, "Removed from your fix list.")}><Trash2 size={16} /></Button>
      </li>)}</ul>}
    </Loaded></Card>
  </>;
}
