import { ChevronDown, ChevronRight, File, FileImage, FileSpreadsheet, FileText, Film, Map, Music, Presentation, SquareCheck,
  type LucideIcon } from "lucide-react";
import { useState } from "react";
import type { Page, TypeCount, TypeFolder } from "../api/client";
import { FinishedTag, Flag } from "../components/Flag";
import { Card, Heading, Loaded, Message, PAGE_SIZE, Pager, Toggle } from "../components/ui";
import { useData } from "../lib/data";
import { folderOf, pathTitle, plural } from "../lib/format";
import { size } from "../lib/preview";
import { href, useRoute } from "../lib/route";

const KINDS: Record<string, [string, LucideIcon]> = {
  image: ["Images", FileImage], video: ["Videos", Film], audio: ["Audio", Music], document: ["Documents", FileText],
  spreadsheet: ["Spreadsheets", FileSpreadsheet], presentation: ["Slides", Presentation], pdf: ["PDFs", FileText],
  form: ["Forms", SquareCheck], map: ["Maps", Map], other: ["Other files", File],
};

function Holders({ kind, mine }: { kind: string; mine: boolean }) {
  const [offset, setOffset] = useState(0);
  const state = useData<Page<TypeFolder>>(`/types/${kind}/folders`, { owned_only: mine, limit: PAGE_SIZE, offset });
  return <Card className="overflow-hidden"><Loaded state={state}>
    <ul>{state.data?.items.map((folder) => <li key={folder.folder_id}
      className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line px-4 py-2.5 last:border-0">
      <div className="min-w-0 flex-1 basis-64"><span className="flex items-center gap-1"><a className="truncate font-medium hover:underline"
        href={href("folders", { folder: folder.folder_id })}>{folder.name}</a>{folder.path && <><Flag id={folder.folder_id} /><FinishedTag id={folder.folder_id} /></>}</span>
        {folder.path && <p className="truncate text-xs text-soft" title={pathTitle(folder.path)}>{folderOf(folder.path)}</p>}</div>
      <span className="basis-20 text-right text-soft">{size(folder.size)}</span>
      <a className="basis-24 text-right text-accent hover:underline" href={href("files", { search: `type:${kind}${mine ? " is:mine" : ""}`,
        parent_id: folder.folder_id, parent_name: folder.name })}>{plural(folder.file_count, "file")}</a>
    </li>)}</ul>
    <Pager total={state.data?.total ?? 0} offset={offset} onChange={setOffset} /></Loaded></Card>;
}

export function Types() {
  const { params, update } = useRoute();
  const mine = params.mine === "1";
  const state = useData<TypeCount[]>("/types", { owned_only: mine });
  return <>
    <Heading title="Types">What kinds of files you have, and which folders hold them. Open a type to see its folders, fullest
      first.</Heading>
    <div className="mb-4"><Toggle on={mine} onChange={(on) => update({ mine: on ? "1" : undefined }, true)}>Owned by me</Toggle></div>
    <Card className="overflow-hidden"><Loaded state={state}>
      {!state.data?.length ? <Message title="No files yet" /> : <ul>{state.data.map((row) => {
        const [label, Icon] = KINDS[row.kind] ?? [row.kind, File];
        const open = params.open === row.kind;
        return <li key={row.kind} className="border-b border-line last:border-0">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
            <button type="button" aria-expanded={open} className="flex flex-1 basis-48 items-center gap-2 text-left font-medium"
              onClick={() => update({ open: open ? undefined : row.kind }, true)}>
              {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}<Icon size={16} className="text-soft" aria-hidden />{label}</button>
            <span className="basis-52 text-right">{row.anyone_count > 0 && <a className="text-mid hover:underline"
              href={href("files", { search: `type:${row.kind} is:public${mine ? " is:mine" : ""}` })}>
              {plural(row.anyone_count, "file")} open to anyone</a>}</span>
            <span className="basis-20 text-right text-soft">{size(row.size)}</span>
            <a className="basis-24 text-right text-accent hover:underline"
              href={href("files", { search: `type:${row.kind}${mine ? " is:mine" : ""}` })}>{plural(row.file_count, "file")}</a>
          </div>
          {open && <div className="bg-paper px-4 py-3"><Holders key={String(mine)} kind={row.kind} mine={mine} /></div>}
        </li>;
      })}</ul>}
    </Loaded></Card>
  </>;
}
