import { createColumnHelper, flexRender, getCoreRowModel, useReactTable, type RowSelectionState } from "@tanstack/react-table";
import { ArrowDown, ArrowUp, FileLock2, UserMinus, Wrench } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import type { DriveFile, Page, Params } from "../api/client";
import { useData, useShared, useUntick } from "../lib/data";
import { count, date, folderOf, pathTitle, plural, severalDomain } from "../lib/format";
import { AccessSummary } from "./AccessSummary";
import { FinishedTag, Flag } from "./Flag";
import { FileIcon } from "./FileIcon";
import { FolderContents, ItemName } from "./FolderContents";
import { HoverCard } from "./HoverCard";
import { MOST, NotShown, Picking, useSelectAll, type Picked } from "../lib/picks";
import { ActionButton } from "./Actions";
import { BulkActions } from "./BulkActions";
import { PeopleDialog } from "./PeopleDialog";
import { Button, Card, Loaded, Message, PAGE_SIZE, Pager, RiskBadge } from "./ui";

export interface Sort { by: string; descending: boolean }
const column = createColumnHelper<DriveFile>();

export function FileTable({ query, sort, offset, onSort, onPage, onOpenFolder, showFolder = true, collection, empty }: {
  query: Params; sort: Sort; offset: number; onSort: (sort: Sort) => void; onPage: (offset: number) => void;
  onOpenFolder?: (id: string) => void; showFolder?: boolean; collection?: { id: number; name: string }; empty: string;
}) {
  const { openFile, ask, hoverPreview, setHoverPreview } = useShared();
  const [expanded, setExpanded] = useState<string>();
  const [selected, setSelected] = useState<RowSelectionState>({});
  const [removing, setRemoving] = useState(false);
  const chosen = Object.keys(selected).filter((id) => selected[id]);
  const state = useData<Page<DriveFile>>("/files",
    { ...query, sort: sort.by, descending: sort.descending, limit: PAGE_SIZE, offset });
  const queryKey = JSON.stringify(query);
  useEffect(() => setSelected({}), [queryKey]);

  useUntick((done) => setSelected((now) => Object.fromEntries(Object.entries(now).filter(([id]) => !done.includes(id)))));

  // The same ticks, in the shape that opened folders and Select all use.
  const picked: Picked = { ids: new Set(chosen), set: (ids) => setSelected(Object.fromEntries([...ids].map((id) => [id, true]))),
    toggle: (id) => setSelected((now) => ({ ...now, [id]: !now[id] })) };
  const everything = useSelectAll<DriveFile>("/files", { ...query, sort: sort.by, descending: sort.descending }, state.data?.total ?? 0, (file) => file.id, picked);

  const domain = severalDomain(query.search);
  const columns = useMemo(() => [
    column.display({
      id: "select",
      header: ({ table }) => <input type="checkbox" aria-label="Select everything on this page"
        checked={table.getIsAllRowsSelected()} onChange={table.getToggleAllRowsSelectedHandler()} />,
      cell: ({ row }) => <input type="checkbox" aria-label={`Select ${row.original.name}`} checked={row.getIsSelected()}
        onChange={row.getToggleSelectedHandler()} onClick={(event) => event.stopPropagation()} />,
    }),
    column.accessor("name", {
      header: "Name",
      cell: ({ row: { original: file } }) => <HoverCard id={file.id} className="flex min-w-0 items-start gap-2">
        {(!file.is_folder || onOpenFolder) && <span className="mt-0.5"><FileIcon mime={file.mime_type} /></span>}
        <div className="min-w-0">
          {file.is_folder && !onOpenFolder ? <ItemName id={file.id} name={file.name} mime={file.mime_type} isFolder
            open={expanded === file.id} onToggle={() => setExpanded(expanded === file.id ? undefined : file.id)} />
          : <span className="flex min-w-0 items-center gap-1"><button type="button" className="block min-w-0 truncate text-left font-medium hover:underline" title={file.name}
            onClick={(event) => {
              event.stopPropagation();
              if (file.is_folder && onOpenFolder) onOpenFolder(file.id); else openFile(file.id);
            }}>{file.name}</button><Flag id={file.id} /><FinishedTag id={file.id} /></span>}
          {showFolder && <span className="block truncate text-xs text-soft" title={pathTitle(file.path)}>{folderOf(file.path)}</span>}
          {file.copy_id && <span className="block text-xs text-accent">You have your own copy</span>}
          {file.copy_of !== null && <span className="block truncate text-xs text-accent" title={file.copy_of}>Your copy{file.copy_of && ` of a file owned by ${file.copy_of}`}</span>}
        </div>
        {file.on_fix_list && <Wrench size={14} className="mt-1 shrink-0 text-accent" aria-label="On your fix list" />}
      </HoverCard>,
    }),
    column.accessor("risk", { header: "Risk", cell: (cell) => <RiskBadge value={cell.getValue()} /> }),
    column.display({ id: "people", header: "Who can open it", cell: ({ row }) => <AccessSummary file={row.original} domain={domain} /> }),
    column.accessor("owner_email", {
      id: "owner", header: "Owner",
      cell: ({ row: { original: file } }) => file.owned_by_me ? "You"
        : <span className="block truncate" title={file.owner_email ?? ""}>{file.owner_name ?? file.owner_email ?? "Shared drive"}</span>,
    }),
    column.accessor("modified", {
      header: "Changed", cell: (cell) => <span className="whitespace-nowrap text-soft">{date(cell.getValue())}</span>,
    }),
  ], [domain, expanded, onOpenFolder, openFile, showFolder]);

  const data = useMemo(() => state.data?.items ?? [], [state.data]);
  const table = useReactTable({
    data, columns, state: { rowSelection: selected }, onRowSelectionChange: setSelected,
    getRowId: (file) => file.id, getCoreRowModel: getCoreRowModel(), manualSorting: true, manualPagination: true,
  });
  const widths: Record<string, string> = { select: "w-9", risk: "w-16", people: "w-52", owner: "w-36", modified: "w-28" };
  const sortable = new Set(["name", "risk", "people", "owner", "modified"]);

  return <Card className="overflow-hidden">
    {removing && <PeopleDialog ids={chosen} onClose={() => setRemoving(false)} />}
    <div className="flex min-h-12 flex-wrap items-center justify-between gap-3 border-b border-line px-3 py-2">
      {chosen.length ? <>
        <span className="font-medium">{count(chosen.length)} selected</span>
        <span className="flex flex-wrap justify-end gap-2">
          {chosen.length <= MOST && <Button onClick={() => setRemoving(true)}><UserMinus size={14} />Remove people…</Button>}
          <BulkActions ids={chosen} collection={collection} onDone={() => setSelected({})}><ActionButton action="move" request={{ action: "move", file_ids: chosen }} />{chosen.length <= 500 && <Button onClick={() => ask(chosen)}><FileLock2 size={14} />Request a fix…</Button>}</BulkActions>
          {everything.offered && <Button disabled={everything.busy} onClick={everything.all}>{everything.label}</Button>}
        </span>
        {state.data && <NotShown picked={picked} shown={state.data.items.map((file) => file.id)} />}
      </> : <>
        <span className="text-soft">{state.data ? plural(state.data.total, "item") : state.error ? "" : "Loading…"}</span>
        <label className="hidden items-center gap-2 text-soft md:flex"><input type="checkbox" checked={hoverPreview}
          onChange={(event) => setHoverPreview(event.target.checked)} />Preview files on hover</label>
      </>}
    </div>
    <Loaded state={state}>
      {data.length === 0 ? <Message title={empty} /> : <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] table-fixed text-left">
          <thead className="border-b border-line text-xs text-soft">
            {table.getHeaderGroups().map((group) => <tr key={group.id}>{group.headers.map((header) => {
              const active = sort.by === header.id;
              const title = flexRender(header.column.columnDef.header, header.getContext());
              return <th key={header.id} scope="col" className={`px-3 py-2 font-medium ${widths[header.id] ?? ""}`}
                aria-sort={active ? (sort.descending ? "descending" : "ascending") : undefined}>
                {sortable.has(header.id) ? <button type="button" className="inline-flex items-center gap-1 hover:text-ink"
                  onClick={() => onSort({ by: header.id, descending: active ? !sort.descending
                    : ["risk", "people", "modified"].includes(header.id) })}>
                  {title}{active && (sort.descending ? <ArrowDown size={12} /> : <ArrowUp size={12} />)}</button> : title}
              </th>;
            })}</tr>)}
          </thead>
          <tbody>{table.getRowModel().rows.map((row) => <Fragment key={row.id}><tr onClick={() => openFile(row.id)}
            className={`cursor-pointer border-b border-line align-top last:border-0 hover:bg-hover
              ${row.getIsSelected() ? "bg-tint" : ""}`}>
            {row.getVisibleCells().map((cell) => <td key={cell.id} className="px-3 py-2"
              onClick={cell.column.id === "select" ? (event) => event.stopPropagation() : undefined}>
              {flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}
          </tr>{expanded === row.id && <tr className="border-b border-line"><td colSpan={6} className="bg-paper py-2 pl-10 pr-3">
            <Picking picked={picked} id={row.id}><FolderContents id={row.id} name={row.original.name} /></Picking></td></tr>}</Fragment>)}</tbody>
        </table>
      </div>}
      <Pager total={state.data?.total ?? 0} offset={offset} onChange={onPage} />
    </Loaded>
  </Card>;
}
