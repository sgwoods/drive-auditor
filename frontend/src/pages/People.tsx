import { Archive, ChevronDown, ChevronRight, ListChecks, Plus, Wrench } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import type { Group, Page, Person } from "../api/client";
import { ShareList } from "../components/ShareList";
import { Addresses, MyAddresses, NearMisses } from "../components/Addresses";
import { PastAccessList, PastPeople } from "../components/PastPeople";
import { GroupPicker } from "../components/GroupPicker";
import { LEVELS, PeopleBar } from "../components/PeopleBar";
import { PeopleFinder } from "../components/PeopleFinder";
import { ActionButton } from "../components/Actions";
import { Button, Card, Heading, Loaded, Message, PAGE_SIZE, Pager, RiskBadge, SearchBox, Tabs, Toggle } from "../components/ui";
import { useChange, useData } from "../lib/data";
import { plural, roleText, waysText } from "../lib/format";
import { href, useRoute } from "../lib/route";

const planLink = "inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-line bg-card px-3 py-1.5 font-medium hover:bg-hover";

function PersonRow({ person, groups, open, onToggle, picked, onPick }: { person: Person; groups: Group[]; open: boolean; onToggle: () => void;
  picked: boolean; onPick: () => void }) {
  const change = useChange();
  const [offset, setOffset] = useState(0);
  const [mine, setMine] = useState(false);
  const { trust, kind, value } = person;
  const everyone = person.addresses.length ? person.addresses : [value];
  // The addresses out of use come first, because those are the ones to clean up. The choice starts again when the addresses or marks change.
  const marks = [...everyone, "|", ...person.old_addresses].join();
  const [choice, setChoice] = useState<{ marks: string; emails: string[] }>();
  const own = choice?.marks === marks ? choice.emails : undefined;
  const emails = own ?? (person.old_addresses.length ? everyone.filter((email) => person.old_addresses.includes(email)) : everyone);
  const several = kind === "email" && everyone.length > 1;
  const choose = (email: string, on: boolean) => { setOffset(0); setChoice({ marks, emails: everyone.filter((each) => each === email ? on : emails.includes(each)) }); };
  // Someone still has what their current addresses own, so copying leaves those files out until the owner picks the address.
  const skipOwners = several ? everyone.filter((email) => own ? !own.includes(email) : !person.old_addresses.includes(email)) : [];
  const target = kind === "email" ? { emails } : { domain: value };
  return <li className="border-b border-line last:border-0">
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <input type="checkbox" aria-label={`Select ${person.name ?? value}`} checked={picked} onChange={onPick} />
      <button type="button" aria-expanded={open} onClick={onToggle} className="flex min-w-0 flex-1 basis-48 items-center gap-2 text-left">
        {open ? <ChevronDown size={16} className="shrink-0" /> : <ChevronRight size={16} className="shrink-0" />}
        <span className="min-w-0"><span className="block truncate font-medium" title={value}>{person.name || value}</span>
          <span className="block truncate text-xs text-soft">{person.name ? value : ""}{person.addresses.length > 1 && ` and ${plural(person.addresses.length - 1, "other address", "other addresses")}`}{person.is_group && kind === "email" && " Group"}
            {kind === "domain" && plural(person.people_count, "person", "people")}</span>
          {person.near_miss && <span className="block truncate text-xs text-mid">One letter away from {person.near_miss.mine ? "your address" : person.near_miss.email}</span>}
          {person.suggested.length > 0 && <span className="block truncate text-xs text-mid">May also be {person.suggested.join(", ")}</span>}</span></button>
      <span className="basis-40"><a className="text-accent hover:underline" href={href("files", { [kind]: value })}>
        {plural(person.file_count, "file")}</a>
        <span className="block text-xs text-soft">from {plural(person.source_count, "place")}, {person.closed ? "account closed" : roleText[person.highest_role]}</span>
        {kind === "domain" && <a className="text-xs text-accent hover:underline"
          href={href("files", { search: `several:${value}` })}>With two or more people</a>}</span>
      <RiskBadge value={person.max_risk} />
      <select aria-label={`Trust for ${value}`} value={trust?.match_type === kind ? trust.level : ""}
        className="w-36 rounded-md border border-line bg-card px-2 py-1.5" onChange={(event) => {
          const level = event.target.value;
          if (level) void change("/trusted", "PUT", { match_type: kind, value, level }, level === "untrusted" ? `${value}: untrusted. Nothing changed in Drive. What they can open is on Priority To Do.` : `${value}: ${LEVELS[level]!.toLowerCase()}.`);
          else if (trust) void change(`/trusted/${trust.id}`, "DELETE", undefined, `${value}: no trust level.`);
        }}>
        <option value="">{trust && trust.match_type !== kind ? `${LEVELS[trust.level]} (domain)` : "Not set"}</option>
        {Object.entries(LEVELS).map(([level, label]) => <option key={level} value={level}>{label}</option>)}</select>
      <GroupPicker person={person} groups={groups} />
      <Button kind={person.on_fix_list ? "quiet" : "plain"} disabled={person.on_fix_list}
        onClick={() => change("/fix-list", "POST", { items: [{ kind, value }] }, `Added ${value} to your fix list.`)}>
        <Wrench size={14} />{person.on_fix_list ? "On fix list" : "Add to fix list"}</Button>
    </div>
    {trust?.level === "untrusted" && <p className="px-4 pb-3 pl-14 text-xs text-mid">{person.ways && waysText(person.ways)}{" "}<a className="underline" href={href("todo")}>See Priority To Do</a></p>}
    {open && <div className="bg-paper px-4 py-3">{kind === "email" && <Addresses key={person.name} person={person} />}
      {several && <div role="group" aria-label="Which addresses" className="mb-3 flex flex-wrap items-center gap-2 rounded-md border border-line bg-card px-3 py-2">
        <span className="font-medium">The list and buttons below cover</span>
        {everyone.map((email) => <label key={email} className="inline-flex items-center gap-1.5"><input type="checkbox" checked={emails.includes(email)}
          disabled={emails.length === 1 && emails[0] === email} onChange={(event) => choose(email, event.target.checked)} />{email}</label>)}
        {skipOwners.length > 0 && <span className="w-full text-xs text-soft">Copying leaves out files owned by {skipOwners.join(", ")}.{!own && !person.old_addresses.length
          && <>{" "}<button type="button" className="text-accent hover:underline" onClick={() => setChoice({ marks, emails: everyone })}>Include them</button></>}</span>}</div>}
      <div className="mb-2 flex flex-wrap items-center
      justify-between gap-2"><span className="flex flex-wrap items-center gap-2"><span className="text-soft">Where this access starts</span>
        <Toggle on={mine} onChange={(on) => { setMine(on); setOffset(0); }}>Only what I own</Toggle></span><span className="flex flex-wrap gap-2">
        <a className={planLink} href={href("plans", { kind: kind === "email" ? "person" : "domain", value, plan: kind === "domain" ? "old-account" : undefined })}>
          <ListChecks size={14} />Start a plan</a>
        {kind === "email" && person.old_addresses.length < person.addresses.length && <Button onClick={() => change("/old-accounts", "POST", { emails: everyone }, `Added ${value} to your old accounts.`)}>
          <Archive size={14} />{person.addresses.length > 1 ? "Add all addresses to old accounts" : "Add to old accounts"}</Button>}
        {!person.closed && person.highest_role !== "reader" && <ActionButton action="changeRole" label="Change access to what I own"
          request={{ action: "change_role", new_role: "reader", ...target }} />}
        <ActionButton action="copyAll" request={{ action: "copy", reach: true, skip_owners: skipOwners, ...target }} />
        <ActionButton action="removeEverywhere" request={{ action: "remove", ...target }} /></span></div>
      <ShareList path="/shares" pick whose={target} skipOwners={skipOwners}
        query={{ ...(several ? { emails: emails.join() } : { [kind]: value }), owned_only: mine }} onePerson={kind === "email" && emails.length === 1} offset={offset} onPage={setOffset}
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
    { group_by: group, untrusted_only: params.untrusted === "1", level: params.level, search: params.search, group: params.in, limit: PAGE_SIZE, offset });
  const groups = useData<Group[]>("/groups").data ?? [];
  const isOpen = (person: Person) => Boolean(params.open) && (person.value === params.open || person.addresses.includes(params.open!));
  const [naming, setNaming] = useState<string>();
  async function addGroup(event: FormEvent) {
    event.preventDefault();
    if (naming && await change("/groups", "POST", { name: naming }, `Made the group ${naming.trim()}. Add people with the Groups button beside their name.`)) setNaming(undefined);
  }
  const [renaming, setRenaming] = useState<string>();
  useEffect(() => setRenaming(undefined), [params.in]);
  async function renameGroup(event: FormEvent) {
    event.preventDefault();
    const name = (renaming ?? "").trim().replace(/\s+/g, " ");
    if (chosen && name && await change(`/groups/${chosen.id}`, "PUT", { name }, `${chosen.name} is now called ${name}.`)) {
      setRenaming(undefined);
      update({ in: name }, true);
    }
  }
  // Kept while you search again, so one person's addresses can be ticked from different searches.
  const [picked, setPicked] = useState<Person[]>([]);
  useEffect(() => setPicked([]), [group, past]);
  const pick = (person: Person) => setPicked((now) => now.some((other) => other.value === person.value)
    ? now.filter((other) => other.value !== person.value) : [...now, person].sort((a, b) => b.file_count - a.file_count));
  const chosen = groups.find((item) => item.name === params.in);
  return <>
    <Heading title="People">Everyone who has been given access by name, including accounts Google has since closed.
      Trust levels and groups are private notes on this Mac. Trust lowers the risk score, untrusted people raise it, and neither changes anything in Drive.</Heading>
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <Tabs label="Group by" value={past ? "past" : group} options={[["email", "People"], ["domain", "Domains"], ["past", "Past access"]]}
        onChange={(value) => update({ group: value === "email" ? undefined : value, offset: undefined, open: undefined }, true)} />
      <SearchBox value={params.search ?? ""} placeholder={group === "email" ? "Search by name or address" : "Search domains"}
        onSearch={(search) => update({ search, offset: undefined }, true)} />
      {!past && <Toggle on={params.untrusted === "1"} onChange={(on) => update({ untrusted: on ? "1" : undefined, offset: undefined }, true)}>
        Not marked as trusted</Toggle>}
      {!past && <Toggle on={params.level === "untrusted"} onChange={(on) => update({ level: on ? "untrusted" : undefined, offset: undefined }, true)}>
        Untrusted</Toggle>}
    </div>
    {past ? <><p className="mb-3 text-soft">People whose access you removed with Drive Auditor, and what they could open before.</p>
      <PastPeople search={params.search} offset={offset} onPage={(next) => update({ offset: String(next) })} /></> : <>
    <MyAddresses />
    <NearMisses onOpen={(email) => update({ group: undefined, in: undefined, untrusted: undefined, level: undefined, offset: undefined, search: email, open: email }, true)} />
    <p className="mb-2 text-soft"><strong className="font-medium text-ink">A group holds people</strong>, so you can filter by them here and in Files. To gather files,
      use a <a className="text-accent hover:underline" href={href("collections")}>collection</a>.</p>
    <div role="group" aria-label="Groups" className="mb-4 flex flex-wrap items-center gap-2">
      {groups.map((item) => <Toggle key={item.id} on={params.in === item.name}
        onChange={(on) => { setDeleting(false); update({ in: on ? item.name : undefined, offset: undefined }, true); }}>
        {item.name} ({item.member_count})</Toggle>)}
      {!chosen && (naming === undefined ? <Button kind="quiet" onClick={() => setNaming("")}><Plus size={14} />New group</Button>
        : <form className="flex gap-2" onSubmit={addGroup}><input autoFocus value={naming} onChange={(event) => setNaming(event.target.value)} maxLength={40}
          aria-label="New group name" placeholder="Group name" className="min-w-0 rounded-md border border-line bg-card px-2.5 py-1 placeholder:text-soft" />
          <Button type="submit" disabled={!naming.trim()}>Add</Button><Button kind="quiet" onClick={() => setNaming(undefined)}>Cancel</Button></form>)}
      {chosen && <><a className="px-2 text-accent hover:underline" href={href("files", { search: `group:"${chosen.name}"` })}>
        Files shared with {chosen.name}</a>
        <a className={planLink} href={href("plans", { kind: "group", value: String(chosen.id) })}><ListChecks size={14} />Start a plan</a>
        <ActionButton action="ownCopy" label="Copy files they own" request={{ action: "copy", group: chosen.name }} />
        <Button onClick={() => change("/old-accounts", "POST", { group: chosen.name }, `Added ${chosen.name} to your old accounts.`)}>
          <Archive size={14} />Add to old accounts</Button>
        {renaming === undefined ? <Button kind="quiet" onClick={() => setRenaming(chosen.name)}>Rename</Button>
          : <form className="flex gap-2" onSubmit={renameGroup}><input autoFocus value={renaming} onChange={(event) => setRenaming(event.target.value)} maxLength={40}
            aria-label={`New name for ${chosen.name}`} className="min-w-0 rounded-md border border-line bg-card px-2.5 py-1" />
            <Button type="submit" disabled={!renaming.trim()}>Save</Button><Button kind="quiet" onClick={() => setRenaming(undefined)}>Cancel</Button></form>}
        {groups.length > 1 && <select aria-label={`Merge ${chosen.name} into another group`} value="" title="Moves everyone into the other group and removes this one. Nothing changes in Drive."
          className="rounded-md border border-line bg-card px-2 py-1.5" onChange={async (event) => {
            const into = groups.find((item) => String(item.id) === event.target.value);
            if (into && await change(`/groups/${chosen.id}/merge?into=${into.id}`, "POST", undefined, `Everyone in ${chosen.name} is now in ${into.name}.`)) {
              setDeleting(false);
              update({ in: into.name }, true);
            }
          }}><option value="">Merge into…</option>{groups.filter((item) => item.id !== chosen.id).map((item) => <option key={item.id} value={item.id}>{item.name} ({item.member_count})</option>)}</select>}
        <Button kind="quiet" onClick={async () => {
          if (!deleting) setDeleting(true);
          else if (await change(`/groups/${chosen.id}`, "DELETE", undefined, `Deleted the group ${chosen.name}.`)) {
            setDeleting(false);
            update({ in: undefined }, true);
          }
        }}>{deleting ? "Click again to delete the group" : "Delete group"}</Button></>}
    </div>
    <Card>{picked.length > 0 ? <PeopleBar people={picked} groups={groups} onClear={() => setPicked([])}
      onCombined={(value) => { setPicked([]); update({ open: value }, true); }} />
      : group === "email" && <p className="border-b border-line px-4 py-2.5 text-soft">Tick people to combine several addresses into one person, or to set trust or a group for all of them.</p>}
      <Loaded state={state}>
      {state.data?.items.length ? <ul>{state.data.items.map((person) => <PersonRow key={person.value} person={person} groups={groups}
        open={isOpen(person)} picked={picked.some((other) => other.value === person.value)} onPick={() => pick(person)}
        onToggle={() => update({ open: isOpen(person) ? undefined : person.value }, true)} />)}</ul>
        : <Message title={params.in ? `No one in ${params.in} matches.` : "No one matches."}>{params.in && "To add people, turn the group off and use Groups beside their name."}</Message>}
      {state.data?.total === 0 && group === "email" && !params.in && params.untrusted !== "1" && !params.level && params.search && <div className="px-4 pb-6">
        <p className="mb-3"><button type="button" className="text-accent hover:underline" onClick={() => update({ group: "past" }, true)}>
          Look in past access</button></p><p className="mb-2 text-soft">Close matches</p><PeopleFinder listOnly text={params.search} onText={(search) => update({ search }, true)}
          onAdd={([value]) => update({ search: value, open: value })} /></div>}
      <Pager total={state.data?.total ?? 0} offset={offset} onChange={(next) => update({ offset: String(next) })} />
    </Loaded></Card></>}
  </>;
}
