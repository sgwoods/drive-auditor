import { X } from "lucide-react";
import { Fragment, useState } from "react";
import { FileTable } from "../components/FileTable";
import { PeopleFinder } from "../components/PeopleFinder";
import { Button, Heading, SearchBox, Toggle } from "../components/ui";
import { severalDomain } from "../lib/format";
import type { Group } from "../api/client";
import { useData } from "../lib/data";
import { useRoute } from "../lib/route";

const SHARING: [string, string][] = [
  ["is:public-edit", "Anyone can edit"], ["is:public", "Anyone with the link"], ["is:external", "Shared outside"],
  ["is:closed", "Closed accounts"], ["is:old-account", "Old accounts"], ["is:untrusted", "Untrusted people"], ["is:finished", "Finished with"], ["is:mine", "Owned by me"], ["is:not-mine", "Owned by others"],
];
const TYPES: [string, string][] = [
  ["type:folder", "Folders"], ["type:document", "Documents"], ["type:spreadsheet", "Spreadsheets"],
  ["type:presentation", "Slides"], ["type:pdf", "PDFs"], ["type:image", "Images"], ["type:video", "Videos"],
  ["type:audio", "Audio"], ["type:form", "Forms"], ["type:map", "Maps"], ["type:other", "Other"],
];
const COMMANDS: [string, string][] = [
  ["budget 2024", "Names with both words"], ["with:sam@example.com", "Shared with or owned by someone, or a whole domain"],
  ["several:example.com", "Two or more people from one domain"], ["owner:lee", "Owned by someone"],
  ["group:family", "Shared with or owned by anyone in one of your groups"],
  ['in:"folder name"', "In a folder, or anywhere below it"], ["type:image", "One type of file"],
  ["word:art", "A whole word in the name, so not party"],
  ["is:public", "Open to anyone with the link"], ["is:on-purpose", "Marked as public on purpose"], ["is:untrusted", "Owned by or shared with someone untrusted"], ["is:finished", "Probably finished with, or inside such a folder"], ["is:unknown", "Google doesn't show the sharing"],
  ["-is:mine", "A minus sign leaves something out"],
];
const words = (text: string): string[] => text.match(/(?:[^\s"]|"[^"]*")+/g) ?? [];

export function Files() {
  const { params, update } = useRoute();
  const search = params.search ?? "";
  const set = (changes: Record<string, string | undefined>) => update({ ...changes, offset: undefined }, true);
  const parts = words(search);
  const [person, setPerson] = useState<string>();
  const names = parts.filter((part) => !part.includes(":")), whole = parts.filter((part) => /^-?word:/i.test(part));
  const setWhole = (on: boolean) => set({ search: parts.map((part) => on && names.includes(part) ? part.replace(/^-?/, "$&word:")
    : on ? part : part.replace(/^(-?)word:/i, "$1")).join(" ") });
  const groups = (useData<Group[]>("/groups").data ?? []).filter((group) => group.member_count > 0);
  const pivot = params.source_id ? `Shared through "${params.source_name ?? "one folder"}"`
    : params.under ? `Anywhere inside "${params.under_name ?? "one folder"}"`
    : params.parent_id ? `Directly in "${params.parent_name ?? "one folder"}"`
    : params.email ? `Shared with ${params.email}` : params.domain ? `Shared with ${params.domain}`
    : params.people ? `Owned by or shared with ${params.people.split(",").join(", ")}` : null;
  return <>
    <Heading title="Files">Search by name, or combine the buttons and commands below to narrow it down.</Heading>
    <div className="mb-3 flex"><SearchBox value={search} placeholder="Search files and folders" onSearch={(text) => set({ search: text })} /></div>
    <details className="mb-3 text-soft"><summary className="w-fit cursor-pointer hover:text-ink">Search commands</summary>
      <dl className="mt-2 grid gap-x-6 gap-y-1.5 rounded-md border border-line bg-card p-3 sm:grid-cols-[auto_1fr] xl:grid-cols-[auto_1fr_auto_1fr]">
        {COMMANDS.map(([command, meaning]) => <Fragment key={command}><dt><code className="text-ink">{command}</code></dt>
          <dd>{meaning}</dd></Fragment>)}</dl></details>
    <div role="group" aria-label="Type" className="mb-2 flex flex-wrap items-center gap-2">
      {TYPES.map(([filter, label]) => <Toggle key={filter} on={parts.includes(filter)}
        onChange={(on) => set({ search: [...parts.filter((part) => !/^type:/i.test(part)), ...(on ? [filter] : [])].join(" ") })}>
        {label}</Toggle>)}
    </div>
    <div role="group" aria-label="Sharing" className="mb-4 flex flex-wrap items-center gap-2">
      {SHARING.map(([filter, label]) => <Toggle key={filter} on={parts.includes(filter)}
        onChange={(on) => set({ search: (on ? [...parts, filter] : parts.filter((part) => part !== filter)).join(" ") })}>
        {label}</Toggle>)}
      {groups.map(({ id, name }) => {
        const mine = (part: string) => part.replace(/"/g, "").toLowerCase() === `group:${name.toLowerCase()}`;
        return <Toggle key={id} on={parts.some(mine)} onChange={(on) => set({ search: [...parts.filter((part) => !mine(part)),
          ...(on ? [/\s/.test(name) ? `group:"${name}"` : `group:${name}`] : [])].join(" ") })}>{name}</Toggle>;
      })}
      <Toggle on={person !== undefined} onChange={(on) => setPerson(on ? "" : undefined)}>Find a person</Toggle>
      {(names.length > 0 || whole.length > 0) && <Toggle on={whole.length > 0 && !names.length} onChange={setWhole}>Whole words only</Toggle>}
      <Toggle on={params.risk === "50"} onChange={(on) => set({ risk: on ? "50" : undefined })}>High risk</Toggle>
      {pivot && <Button kind="quiet" onClick={() => set({ source_id: undefined, permission_id: undefined, source_name: undefined,
        email: undefined, domain: undefined, parent_id: undefined, parent_name: undefined,
        under: undefined, under_name: undefined, people: undefined })}>{pivot}<X size={14} aria-label="Remove this filter" /></Button>}
    </div>
    {person !== undefined && <div className="mb-4"><PeopleFinder verb="Show files for" text={person} onText={setPerson} onAdd={([value]) => {
      set({ search: [...parts.filter((part) => !/^with:/i.test(part)), `with:${value}`].join(" ") });
      setPerson(undefined);
    }} /></div>}
    <FileTable query={{ search, risk_min: params.risk, source_id: params.source_id, permission_id: params.permission_id,
        email: params.email, domain: params.domain, people: params.people, parent_id: params.parent_id, under: params.under }}
      sort={{ by: params.sort ?? (severalDomain(search) ? "people" : "risk"), descending: params.up !== "1" }} offset={Number(params.offset) || 0}
      onSort={(sort) => set({ sort: sort.by, up: sort.descending ? undefined : "1" })}
      onPage={(offset) => update({ offset: String(offset) })} empty={search && (pivot || params.risk) ? "No files match. Other filters above are still on." : "No files match."} />
  </>;
}
