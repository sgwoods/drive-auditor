import { Archive, ChevronDown, ChevronRight, Wrench } from "lucide-react";
import { useState } from "react";
import type { Group, Page, Person } from "../api/client";
import { ShareList } from "../components/ShareList";
import { Addresses } from "../components/Addresses";
import { PastAccessList, PastPeople } from "../components/PastPeople";
import { GroupPicker } from "../components/GroupPicker";
import { PeopleFinder } from "../components/PeopleFinder";
import { ActionButton } from "../components/Actions";
import { Button, Card, Heading, Loaded, Message, PAGE_SIZE, Pager, RiskBadge, SearchBox, Tabs, Toggle } from "../components/ui";
import { useChange, useData } from "../lib/data";
import { plural, roleText } from "../lib/format";
import { href, useRoute } from "../lib/route";

const LEVELS: Record<string, string> = { trusted: "Trusted", mostly: "Mostly trusted", uncertain: "Uncertain" };

function PersonRow({ person, groups, open, onToggle }: { person: Person; groups: Group[]; open: boolean; onToggle: () => void }) {
  const change = useChange();
  const [offset, setOffset] = useState(0);
  const [mine, setMine] = useState(false);
  const { trust, kind, value } = person;
  const target = kind === "email" ? { emails: person.addresses.length ? person.addresses : [value] } : { domain: value };
  return <li className="border-b border-line last:border-0">
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <button type="button" aria-expanded={open} onClick={onToggle} className="flex min-w-0 flex-1 basis-64 items-center gap-2 text-left">
        {open ? <ChevronDown size={16} className="shrink-0" /> : <ChevronRight size={16} className="shrink-0" />}
        <span className="min-w-0"><span className="block truncate font-medium" title={value}>{person.name || value}</span>
          <span className="block truncate text-xs text-soft">{person.name ? value : ""}{person.addresses.length > 1 && ` and ${plural(person.addresses.length - 1, "other address", "other addresses")}`}{person.is_group && kind === "email" && " Group"}
            {kind === "domain" && plural(person.people_count, "person", "people")}</span>
          {person.suggested.length > 0 && <span className="block truncate text-xs text-mid">May also be {person.suggested.join(", ")}</span>}</span></button>
      <span className="basis-40"><a className="text-accent hover:underline" href={href("files", { [kind]: value })}>
        {plural(person.file_count, "file")}</a>
        <span className="block text-xs text-soft">from {plural(person.source_count, "place")}, {person.closed ? "account closed" : roleText[person.highest_role]}</span>
        {kind === "domain" && <a className="text-xs text-accent hover:underline"
          href={href("files", { search: `several:${value}` })}>With two or more people</a>}</span>
      <RiskBadge value={person.max_risk} />
      <select aria-label={`Trust for ${value}`} value={trust?.match_type === kind ? trust.level : ""}
        className="w-40 rounded-md border border-line bg-card px-2 py-1.5" onChange={(event) => {
          const level = event.target.value;
          if (level) void change("/trusted", "PUT", { match_type: kind, value, level }, `${value}: ${LEVELS[level]!.toLowerCase()}.`);
          else if (trust) void change(`/trusted/${trust.id}`, "DELETE", undefined, `${value}: no trust level.`);
        }}>
        <option value="">{trust && trust.match_type !== kind ? `${LEVELS[trust.level]} (domain)` : "Not set"}</option>
        {Object.entries(LEVELS).map(([level, label]) => <option key={level} value={level}>{label}</option>)}</select>
      <GroupPicker person={person} groups={groups} />
      <Button kind={person.on_fix_list ? "quiet" : "plain"} disabled={person.on_fix_list}
        onClick={() => change("/fix-list", "POST", { items: [{ kind, value }] }, `Added ${value} to your fix list.`)}>
        <Wrench size={14} />{person.on_fix_list ? "On fix list" : "Add to fix list"}</Button>
    </div>
    {open && <div className="bg-paper px-4 py-3">{kind === "email" && <Addresses key={person.name} person={person} />}<div className="mb-2 flex flex-wrap items-center
      justify-between gap-2"><span className="flex flex-wrap items-center gap-2"><span className="text-soft">Where this access starts</span>
        <Toggle on={mine} onChange={(on) => { setMine(on); setOffset(0); }}>Only what I own</Toggle></span><span className="flex flex-wrap gap-2">
        {kind === "email" && person.old_addresses.length < person.addresses.length && <Button onClick={() => change("/old-accounts", "POST", target, `Added ${value} to your old accounts.`)}>
          <Archive size={14} />{person.addresses.length > 1 ? "Add all addresses to old accounts" : "Add to old accounts"}</Button>}
        {!person.closed && person.highest_role !== "reader" && <ActionButton action="changeRole" label="Change access everywhere"
          request={{ action: "change_role", new_role: "reader", owned_only: mine, ...target }} />}
        <ActionButton action="removeMine" request={{ action: "remove", owned_only: true, ...target }} />
        <ActionButton action="removeEverywhere" request={{ action: "remove", ...target }} /></span></div>
      <ShareList path="/shares" query={{ [kind]: value, owned_only: mine }} onePerson={kind === "email" && person.addresses.length === 1} offset={offset} onPage={setOffset}
        empty={mine ? "Nothing you own is shared with them." : "No shares found."} />
      {kind === "email" && <PastAccessList email={value} title />}</div>}
  </li>;
}

export function People() {
  const { params, update } = useRoute();
  const past = params.group === "past";
  const group = params.group === "domain" ? "domain" : "email";
  const offset = Number(params.offset) || 0;
  const change = useChange();
  const [deleting, setDeleting] = useState(false);
  const state = useData<Page<Person>>(past ? null : "/people",
    { group_by: group, untrusted_only: params.untrusted === "1", search: params.search, group: params.in, limit: PAGE_SIZE, offset });
  const groups = useData<Group[]>("/groups").data ?? [];
  const isOpen = (person: Person) => Boolean(params.open) && (person.value === params.open || person.addresses.includes(params.open!));
  const chosen = groups.find((item) => item.name === params.in);
  return <>
    <Heading title="People">Everyone who has been given access by name, including accounts Google has since closed.
      Trust levels and groups are private notes on this Mac. Trust lowers the risk score, and neither changes anything in Drive.</Heading>
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <Tabs label="Group by" value={past ? "past" : group} options={[["email", "People"], ["domain", "Domains"], ["past", "Past access"]]}
        onChange={(value) => update({ group: value === "email" ? undefined : value, offset: undefined, open: undefined }, true)} />
      <SearchBox value={params.search ?? ""} placeholder={group === "email" ? "Search by name or address" : "Search domains"}
        onSearch={(search) => update({ search, offset: undefined }, true)} />
      {!past && <Toggle on={params.untrusted === "1"} onChange={(on) => update({ untrusted: on ? "1" : undefined, offset: undefined }, true)}>
        Not trusted only</Toggle>}
    </div>
    {past ? <><p className="mb-3 text-soft">People whose access you removed with Drive Auditor, and what they could open before.</p>
      <PastPeople search={params.search} offset={offset} onPage={(next) => update({ offset: String(next) })} /></> : <>
    <div role="group" aria-label="Groups" className="mb-4 flex flex-wrap items-center gap-2">
      {groups.map((item) => <Toggle key={item.id} on={params.in === item.name}
        onChange={(on) => { setDeleting(false); update({ in: on ? item.name : undefined, offset: undefined }, true); }}>
        {item.name} ({item.member_count})</Toggle>)}
      {chosen && <><a className="px-2 text-accent hover:underline" href={href("files", { search: `group:"${chosen.name}"` })}>
        Files shared with {chosen.name}</a>
        <ActionButton action="ownCopy" label="Copy files they own" request={{ action: "copy", group: chosen.name }} />
        <Button onClick={() => change("/old-accounts", "POST", { group: chosen.name }, `Added ${chosen.name} to your old accounts.`)}>
          <Archive size={14} />Add to old accounts</Button>
        <Button kind="quiet" onClick={async () => {
          if (!deleting) setDeleting(true);
          else if (await change(`/groups/${chosen.id}`, "DELETE", undefined, `Deleted the group ${chosen.name}.`)) {
            setDeleting(false);
            update({ in: undefined }, true);
          }
        }}>{deleting ? "Click again to delete the group" : "Delete group"}</Button></>}
    </div>
    <Card className="overflow-hidden"><Loaded state={state}>
      {state.data?.items.length ? <ul>{state.data.items.map((person) => <PersonRow key={person.value} person={person} groups={groups}
        open={isOpen(person)}
        onToggle={() => update({ open: isOpen(person) ? undefined : person.value }, true)} />)}</ul>
        : <Message title={params.in ? `No one in ${params.in} matches.` : "No one matches."}>{params.in && "To add people, turn the group off and use Groups beside their name."}</Message>}
      {state.data?.total === 0 && group === "email" && !params.in && params.untrusted !== "1" && params.search && <div className="px-4 pb-6">
        <p className="mb-3"><button type="button" className="text-accent hover:underline" onClick={() => update({ group: "past" }, true)}>
          Look in past access</button></p><p className="mb-2 text-soft">Close matches</p><PeopleFinder listOnly text={params.search} onText={(search) => update({ search }, true)}
          onAdd={([value]) => update({ search: value, open: value })} /></div>}
      <Pager total={state.data?.total ?? 0} offset={offset} onChange={(next) => update({ offset: String(next) })} />
    </Loaded></Card></>}
  </>;
}
