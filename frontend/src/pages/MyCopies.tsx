import type { OwnCopy, Page } from "../api/client";
import { ActionButton } from "../components/Actions";
import { Flag } from "../components/Flag";
import { FileIcon } from "../components/FileIcon";
import { inDrive, SavedCopy } from "../components/SavedCopy";
import { Button, Card, Heading, Loaded, Message, PAGE_SIZE, Pager, SearchBox, Tabs } from "../components/ui";
import { useData, useShared } from "../lib/data";
import { count, date, folderOf, plural } from "../lib/format";
import { NotShown, usePicked } from "../lib/picks";
import { useRoute } from "../lib/route";

function Original({ copy }: { copy: OwnCopy }) {
  const { openFile } = useShared();
  if (copy.left_at) return <>You left the original on {date(copy.left_at)}. <a className="text-accent hover:underline" href={inDrive(copy.id)}
    target="_blank" rel="noreferrer noopener">Its address</a></>;
  if (!copy.original_there) return <>The original is gone, or you can't open it any more</>;
  return <>{copy.changed && <span className="text-mid">The original changed after you copied it. </span>}<button type="button" className="text-accent hover:underline" onClick={() => openFile(copy.id)}>
    {copy.owned_by_me ? "You own the original now" : "You're still on the original"}</button></>;
}

/** Copies this tool made, where each came from, and leaving the originals one by one. */
export function MyCopies() {
  const { params, update } = useRoute();
  const search = params.search ?? "", offset = Number(params.offset ?? 0);
  const query = { search, state: params.state };
  const state = useData<Page<OwnCopy>>("/own-copies", { ...query, limit: PAGE_SIZE, offset });
  const picked = usePicked(query, state.data?.total);
  const settled = new Set(state.data?.items.filter((copy) => !copy.can_leave).map((copy) => copy.id));
  const ids = [...picked.ids].filter((id) => !settled.has(id));
  return <>
    <Heading title="My copies">Copies Drive Auditor made of files other people own, with where each one came from. They're saved in My Drive, in the folder Drive Auditor archive. Once you have a copy, you can leave the
      original. Tick only the ones you no longer need to follow.</Heading>
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <Tabs label="Which copies" value={params.state ?? "all"} options={[["all", "All"], ["kept", "Still on the original"], ["left", "Left"]]}
        onChange={(value) => update({ state: value === "all" ? undefined : value, offset: undefined })} />
      <div className="min-w-0 flex-1 basis-64"><SearchBox value={search} placeholder="Name, folder or owner"
        onSearch={(value) => update({ search: value || undefined, offset: undefined })} /></div></div>
    <Card className="overflow-hidden"><Loaded state={state}>
      {!state.data?.total ? <Message title={search || params.state ? "No copies match" : "No copies yet"}>{!search && !params.state
        && "Open a file someone else owns and choose Make my own copy."}</Message> : <>
        <div className="flex min-h-12 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2">
          <span className={ids.length ? "font-medium" : "text-soft"}>{ids.length ? `${count(ids.length)} selected` : plural(state.data.total, "copy", "copies")}</span>
          {ids.length > 0 && <span className="flex flex-wrap gap-2"><ActionButton action="leave" label="Leave the originals" request={{ action: "leave", file_ids: ids }} />
            <Button kind="quiet" onClick={() => picked.set(new Set())}>Clear</Button></span>}
          <NotShown picked={{ ...picked, ids: new Set(ids) }} shown={state.data.items.map((copy) => copy.id)} /></div>
        <ul>{state.data.items.map((copy) => <li key={copy.id} className="flex items-start gap-3 border-b border-line px-4 py-3 last:border-0">
          <input type="checkbox" className="mt-1" aria-label={`Select ${copy.name}`} disabled={!copy.can_leave} checked={copy.can_leave && picked.ids.has(copy.id)}
            onChange={() => picked.toggle(copy.id)} />
          <span className="mt-0.5"><FileIcon mime={copy.mime_type ?? ""} /></span>
          <div className="min-w-0 flex-1"><p className="font-medium [overflow-wrap:anywhere]">{copy.name} {copy.copy_there && <Flag id={copy.copy_id} />}</p>
            <p className="text-xs text-soft [overflow-wrap:anywhere]">Owned by {copy.owner_name ? `${copy.owner_name} (${copy.owner})` : copy.owner ?? "someone else"}{copy.path && `. Was in ${folderOf(copy.path)}`}</p>
            <p className="mt-0.5 text-xs"><Original copy={copy} /></p>
            {copy.copy_there ? <SavedCopy id={copy.copy_id} path={copy.copy_path} folder={copy.copy_folder_id} className="mt-1.5 text-xs" />
              : <p className="mt-1.5 text-xs text-mid">Your copy isn't in Drive any more</p>}</div>
          <p className="shrink-0 text-right text-xs text-soft">Copied {date(copy.copied_at)}</p></li>)}</ul></>}
      <Pager total={state.data?.total ?? 0} offset={offset} onChange={(next) => update({ offset: next ? String(next) : undefined })} /></Loaded></Card>
  </>;
}
