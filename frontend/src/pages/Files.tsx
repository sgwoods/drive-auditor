import { X } from "lucide-react";
import { FileTable } from "../components/FileTable";
import { Button, Heading, SearchBox, Toggle } from "../components/ui";
import { severalDomain } from "../lib/format";
import { useRoute } from "../lib/route";

const FILTERS: [string, string][] = [
  ["is:public-edit", "Anyone can edit"], ["is:public", "Anyone with the link"], ["is:external", "Shared outside"],
  ["is:closed", "Closed accounts"],
  ["is:mine", "Owned by me"], ["is:not-mine", "Owned by others"], ["type:folder", "Folders"],
  ["type:document", "Documents"], ["type:spreadsheet", "Spreadsheets"], ["type:pdf", "PDFs"],
];
const words = (text: string): string[] => text.match(/(?:[^\s"]|"[^"]*")+/g) ?? [];

export function Files() {
  const { params, update } = useRoute();
  const search = params.search ?? "";
  const set = (changes: Record<string, string | undefined>) => update({ ...changes, offset: undefined }, true);
  const parts = words(search);
  const pivot = params.source_id ? `Shared through "${params.source_name ?? "one folder"}"`
    : params.email ? `Shared with ${params.email}` : params.domain ? `Shared with ${params.domain}` : null;
  return <>
    <Heading title="Files">Search by name, or narrow it down with filters such as <code>with:sam@example.com</code>,{" "}
      <code>owner:lee</code>, <code>in:"folder name"</code>, <code>type:pdf</code>,{" "}
      <code>several:example.com</code> (two or more people from there) or <code>-is:mine</code>.</Heading>
    <div className="mb-3 flex"><SearchBox value={search} placeholder="Search files and folders" onSearch={(text) => set({ search: text })} /></div>
    <div className="mb-4 flex flex-wrap items-center gap-2">
      {FILTERS.map(([filter, label]) => <Toggle key={filter} on={parts.includes(filter)}
        onChange={(on) => set({ search: (on ? [...parts, filter] : parts.filter((part) => part !== filter)).join(" ") })}>
        {label}</Toggle>)}
      <Toggle on={params.risk === "50"} onChange={(on) => set({ risk: on ? "50" : undefined })}>High risk</Toggle>
      {pivot && <Button kind="quiet" onClick={() => set({ source_id: undefined, permission_id: undefined, source_name: undefined,
        email: undefined, domain: undefined })}>{pivot}<X size={14} aria-label="Remove this filter" /></Button>}
    </div>
    <FileTable query={{ search, risk_min: params.risk, source_id: params.source_id, permission_id: params.permission_id,
        email: params.email, domain: params.domain }}
      sort={{ by: params.sort ?? (severalDomain(search) ? "people" : "risk"), descending: params.up !== "1" }} offset={Number(params.offset) || 0}
      onSort={(sort) => set({ sort: sort.by, up: sort.descending ? undefined : "1" })}
      onPage={(offset) => update({ offset: String(offset) })} empty={search && (pivot || params.risk) ? "No files match. Other filters above are still on." : "No files match."} />
  </>;
}
