import { useState } from "react";
import type { FinishedItem } from "../api/client";
import { ActionButton } from "../components/Actions";
import { FolderContents, ItemName, Owner } from "../components/FolderContents";
import { Button, Card, Heading, Loaded, Message, PAGE_SIZE, Pager, SearchBox } from "../components/ui";
import { useChange, useData } from "../lib/data";
import { folderOf, pathTitle, plural } from "../lib/format";
import { size } from "../lib/preview";
import { href, useRoute } from "../lib/route";

function Row({ item }: { item: FinishedItem }) {
  const [open, setOpen] = useState(false);
  const change = useChange();
  const inside = { under: item.id, under_name: item.name };
  return <li className="border-b border-line last:border-0"><div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
    <div className="min-w-0 flex-1 basis-64"><ItemName id={item.id} name={item.name} mime={item.mime_type} isFolder={item.is_folder} open={open} onToggle={() => setOpen(!open)} tag={false} />
      <p className="truncate text-xs text-soft" title={pathTitle(item.path)}>{folderOf(item.path)}</p>
      <Owner mine={item.owned_by_me} email={item.owner_email} />
      {item.in_marked && <p className="mt-0.5 text-xs text-soft">Also inside {item.in_marked}, which you marked too</p>}
      {item.inside_match && <p className="mt-0.5 text-xs text-soft">Something inside matches your search</p>}</div>
    {item.is_folder && <div className="basis-60">
      {item.mine ? <a className="font-medium text-mid hover:underline" href={href("files", { ...inside, search: "is:mine" })}>You own {plural(item.mine, "item")} inside{item.mine_size > 0 && ` (${size(item.mine_size)})`}</a>
        : <p>Nothing you own inside</p>}
      {item.others > 0 && <p className="text-xs text-soft"><a className="hover:underline" href={href("files", { ...inside, search: "is:not-mine" })}>{plural(item.others, "item")} owned by others</a>
        {item.to_copy > 0 && `, ${plural(item.to_copy, "file")} without a copy of yours`}</p>}</div>}
    <div className="flex flex-wrap gap-2">
      {!item.owned_by_me && !item.household && (["copyLeave", "abandon"] as const).map((action) => <ActionButton key={action} action={action}
        request={{ action: action === "abandon" ? "abandon" : "copy_leave", file_ids: [item.id] }} />)}
      <Button onClick={() => change("/finished", "POST", { ids: [item.id], finished: false }, "Taken off. Nothing changed in Drive.")}>Not finished with</Button></div></div>
    {open && <div className="px-4 pb-3 pl-8"><FolderContents id={item.id} name={item.name} /></div>}</li>;
}

/** Folders and files you're probably done with, and what of yours is still in them. */
export function Finished() {
  const { params, update } = useRoute();
  const change = useChange();
  const search = params.search ?? "", offset = Number(params.offset ?? 0);
  const state = useData<{ items: FinishedItem[]; gone: string[] }>("/finished", { search });
  const items = state.data?.items ?? [], gone = state.data?.gone ?? [];
  return <>
    <Heading title="Finished with">Folders and files you're probably done with. This is only a note on your Mac: nothing is deleted, moved or shared differently. For each folder, check what you own inside before you let it go.</Heading>
    <div className="mb-3 flex"><SearchBox value={search} placeholder="Search these, and what's inside them" onSearch={(value) => update({ search: value || undefined, offset: undefined }, true)} /></div>
    <Card className="overflow-hidden"><Loaded state={state}>
      {!items.length ? <Message title={search ? "Nothing here matches your search" : "Nothing marked yet"}>{!search && "Tick folders or files in any list and choose Mark finished with, or use the same button in an item's details."}</Message>
        : <ul>{items.slice(offset, offset + PAGE_SIZE).map((item) => <Row key={item.id} item={item} />)}</ul>}
      <Pager total={items.length} offset={offset} onChange={(next) => update({ offset: next ? String(next) : undefined })} />
      {gone.length > 0 && <p className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-2 text-soft">{plural(gone.length, "more item")} you marked {gone.length === 1 ? "isn't" : "aren't"} in the last sync any more.
        <Button kind="quiet" onClick={() => change("/finished", "POST", { ids: gone, finished: false }, "Cleared.")}>Clear</Button></p>}
    </Loaded></Card>
  </>;
}
