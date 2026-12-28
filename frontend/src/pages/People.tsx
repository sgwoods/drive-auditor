import { ChevronDown, ChevronRight, Wrench } from "lucide-react";
import { useState } from "react";
import type { Page, Person } from "../api/client";
import { ShareList } from "../components/ShareList";
import { Planned } from "../components/Planned";
import { Button, Card, Heading, Loaded, Message, PAGE_SIZE, Pager, RiskBadge, SearchBox, Tabs, Toggle } from "../components/ui";
import { useChange, useData } from "../lib/data";
import { plural, roleText } from "../lib/format";
import { href, useRoute } from "../lib/route";

const LABELS: Record<string, string> = { self: "You", family: "Family", work: "Work", trusted_external: "Trusted" };

function PersonRow({ person, open, onToggle }: { person: Person; open: boolean; onToggle: () => void }) {
  const change = useChange();
  const [offset, setOffset] = useState(0);
  const { trust, kind, value } = person;
  return <li className="border-b border-line last:border-0">
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <button type="button" aria-expanded={open} onClick={onToggle} className="flex min-w-0 flex-1 basis-64 items-center gap-2 text-left">
        {open ? <ChevronDown size={16} className="shrink-0" /> : <ChevronRight size={16} className="shrink-0" />}
        <span className="min-w-0"><span className="block truncate font-medium" title={value}>{person.name || value}</span>
          <span className="block truncate text-xs text-soft">{person.name ? value : ""}{person.is_group && kind === "email" && " Group"}
            {kind === "domain" && plural(person.people_count, "person", "people")}</span></span></button>
      <span className="basis-40"><a className="text-accent hover:underline" href={href("files", { [kind]: value })}>
        {plural(person.file_count, "file")}</a>
        <span className="block text-xs text-soft">from {plural(person.source_count, "place")}, {person.closed ? "account closed" : roleText[person.highest_role]}</span>
        {kind === "domain" && <a className="text-xs text-accent hover:underline"
          href={href("files", { search: `several:${value}` })}>With two or more people</a>}</span>
      <RiskBadge value={person.max_risk} />
      {trust && trust.match_type !== kind ? <span className="w-40 text-soft">{LABELS[trust.label]} (whole domain)</span>
        : <select aria-label={`Trust for ${value}`} value={trust?.label ?? ""}
          className="w-40 rounded-md border border-line bg-card px-2 py-1.5" onChange={async (event) => {
            const label = event.target.value;
            if (trust && !(await change(`/trusted/${trust.id}`, "DELETE", undefined, label ? undefined : `${value} is no longer trusted.`))) return;
            if (label) await change("/trusted", "POST", { match_type: kind, value, label }, `${value} is now trusted.`);
          }}>
          <option value="">Not trusted</option><option value="family">Family</option><option value="work">Work</option>
          <option value="trusted_external">Trusted</option></select>}
      <Button kind={person.on_fix_list ? "quiet" : "plain"} disabled={person.on_fix_list}
        onClick={() => change("/fix-list", "POST", { items: [{ kind, value }] }, `Added ${value} to your fix list.`)}>
        <Wrench size={14} />{person.on_fix_list ? "On fix list" : "Add to fix list"}</Button>
    </div>
    {open && <div className="bg-paper px-4 py-3"><div className="mb-2 flex flex-wrap items-center
      justify-between gap-2"><p className="text-soft">Where this access starts</p><span className="flex gap-2">
        {!person.closed && <Planned action="changeRole" />}<Planned action="removeEverywhere" /></span></div>
      <ShareList path="/shares" query={{ [kind]: value }} onePerson={kind === "email"} offset={offset} onPage={setOffset}
        empty="No shares found." /></div>}
  </li>;
}

export function People() {
  const { params, update } = useRoute();
  const group = params.group === "domain" ? "domain" : "email";
  const offset = Number(params.offset) || 0;
  const state = useData<Page<Person>>("/people",
    { group_by: group, untrusted_only: params.untrusted === "1", search: params.search, limit: PAGE_SIZE, offset });
  return <>
    <Heading title="People">Everyone who has been given access by name, including accounts Google has since closed. Marking someone as trusted is a private note here.
      It lowers their files' risk score and changes nothing in Drive.</Heading>
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <Tabs label="Group by" value={group} options={[["email", "People"], ["domain", "Domains"]]}
        onChange={(value) => update({ group: value === "domain" ? value : undefined, offset: undefined, open: undefined }, true)} />
      <SearchBox value={params.search ?? ""} placeholder={group === "email" ? "Search by name or address" : "Search domains"}
        onSearch={(search) => update({ search, offset: undefined }, true)} />
      <Toggle on={params.untrusted === "1"} onChange={(on) => update({ untrusted: on ? "1" : undefined, offset: undefined }, true)}>
        Not trusted only</Toggle>
    </div>
    <Card className="overflow-hidden"><Loaded state={state}>
      {state.data?.items.length ? <ul>{state.data.items.map((person) => <PersonRow key={person.value} person={person}
        open={params.open === person.value}
        onToggle={() => update({ open: params.open === person.value ? undefined : person.value }, true)} />)}</ul>
        : <Message title="No one matches." />}
      <Pager total={state.data?.total ?? 0} offset={offset} onChange={(next) => update({ offset: String(next) })} />
    </Loaded></Card>
  </>;
}
