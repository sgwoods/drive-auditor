import { Merge, Split, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Group, type Person } from "../api/client";
import { useChange, useShared } from "../lib/data";
import { count, plural } from "../lib/format";
import { Button } from "./ui";

export const LEVELS: Record<string, string> = { trusted: "Trusted", mostly: "Mostly trusted", uncertain: "Uncertain", untrusted: "Untrusted" };
const levelOf = (person: Person) => person.trust?.match_type === "email" ? person.trust.level : "";
const choose = "rounded-md border border-line bg-card px-2 py-1.5";

/** Asks what to call the combined person. Trust and groups are asked only when the people differ. */
function Combine({ people, onClose, onDone }: { people: Person[]; onClose: () => void; onDone: (value: string) => void }) {
  const { profile, refresh, notify } = useShared();
  const panel = useRef<HTMLDialogElement>(null);
  useEffect(() => { panel.current?.showModal(); }, []);
  const names = [...new Set(people.flatMap((person) => person.name ? [person.name] : []))];
  const [name, setName] = useState(names[0] ?? "");
  const levels = [...new Set(people.map(levelOf))];
  const [level, setLevel] = useState<string | undefined>(levels.length === 1 ? levels[0] : undefined);
  const groups = [...new Map(people.flatMap((person) => person.groups.map((group) => [group.id, group] as const))).values()];
  const mixed = groups.filter((group) => !people.every((person) => person.groups.some((other) => other.id === group.id)));
  const [joined, setJoined] = useState(groups.map((group) => group.id));
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    try {
      const emails = people.map((person) => person.value);
      const made = await api<{ value: string; addresses: string[] }>("/people/combine", { profile, method: "POST",
        body: { emails, name: name.trim(), level: level || null, groups: joined } });
      refresh();
      notify(`${plural(made.addresses.length, "address", "addresses")} combined as ${name.trim() || made.value}.`);
      onDone(made.value);
    } catch (error) {
      notify((error as Error).message, true);
      setBusy(false);
    }
  }
  return <dialog ref={panel} aria-label="Combine into one person" onCancel={(event) => { event.preventDefault(); onClose(); }}
    className="m-auto max-h-[90dvh] w-full max-w-lg rounded-lg border border-line bg-card p-5 text-ink shadow-xl backdrop:bg-black/40">
    <div className="flex items-start justify-between gap-3"><h2 className="text-lg font-semibold">Combine into one person</h2>
      <Button kind="quiet" aria-label="Close" className="px-1.5" onClick={onClose}><X size={18} /></Button></div>
    <p className="mt-2 text-soft">Drive Auditor will treat these addresses as the same person. Nothing changes in Drive, and you can split them apart again.</p>
    <ul className="mt-2 max-h-40 list-disc overflow-y-auto pl-5">{people.flatMap((person) => person.addresses).map((address) =>
      <li key={address} className="[overflow-wrap:anywhere]">{address}</li>)}</ul>
    <label className="mt-4 grid gap-1 font-medium">Name to show
      <input value={name} maxLength={80} placeholder="Add a name" onChange={(event) => setName(event.target.value)}
        className="rounded-md border border-line bg-card px-2.5 py-1.5 font-normal placeholder:text-soft" /></label>
    {names.length > 1 && <div className="mt-2 flex flex-wrap gap-2">{names.map((each) => <button key={each} type="button" aria-pressed={name === each}
      onClick={() => setName(each)} className={`rounded-full border px-3 py-1 ${name === each ? "border-accent bg-tint text-accent" : "border-line hover:bg-hover"}`}>{each}</button>)}</div>}
    {levels.length > 1 && <fieldset className="mt-4 min-w-0"><legend className="font-medium">Their trust levels differ. Which one should count?</legend>
      {levels.map((each) => <label key={each} className="mt-1 flex items-center gap-2"><input type="radio" name="level" checked={level === each}
        onChange={() => setLevel(each)} />{LEVELS[each] ?? "Not set"}<span className="truncate text-xs text-soft">{people.filter((person) => levelOf(person) === each)
          .map((person) => person.value).join(", ")}</span></label>)}</fieldset>}
    {mixed.length > 0 && <fieldset className="mt-4 min-w-0"><legend className="font-medium">Only some of them are in these groups. Keep the person in:</legend>
      {mixed.map((group) => <label key={group.id} className="mt-1 flex items-center gap-2"><input type="checkbox" checked={joined.includes(group.id)}
        onChange={(event) => setJoined(event.target.checked ? [...joined, group.id] : joined.filter((id) => id !== group.id))} />{group.name}</label>)}</fieldset>}
    <div className="mt-5 flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button>
      <Button kind="main" disabled={busy || level === undefined} onClick={save}>Combine</Button></div>
  </dialog>;
}

/** What to do with every ticked person or domain at once. All of it is private notes on this Mac. */
export function PeopleBar({ people, groups, onClear, onCombined }: { people: Person[]; groups: Group[]; onClear: () => void; onCombined: (value: string) => void }) {
  const change = useChange();
  const { profile, refresh, notify } = useShared();
  const [combining, setCombining] = useState(false);
  const match_type = people[0]!.kind;
  const values = people.map((person) => person.value);
  const joined = people.filter((person) => person.addresses.length > 1);
  const noun = (total: number) => match_type === "email" ? plural(total, "person", "people") : plural(total, "domain");
  const canCombine = people.length > 1 && people.length <= 50 && !people.some((person) => person.is_group);
  async function set(body: object, done: string) {
    if (await change("/people/many", "PUT", { match_type, values, ...body }, done)) onClear();
  }
  async function split() {
    try {
      for (const person of joined) await api(`/people/links?everyone=true&email=${encodeURIComponent(person.value)}`, { profile, method: "DELETE" });
      notify(`${joined.map((person) => person.name ?? person.value).join(", ")}: every address is separate again.`);
      onClear();
    } catch (error) {
      notify((error as Error).message, true);
    }
    refresh();
  }
  return <div role="region" aria-label="Selected people" className="sticky top-0 z-10 flex flex-wrap items-center gap-2 border-b border-line bg-card px-4 py-2">
    <span className="mr-auto min-w-0 truncate" title={values.join("\n")}><strong className="font-medium">{count(people.length)} selected</strong>{" "}
      <span className="text-xs text-soft">{people.slice(0, 3).map((person) => person.name ?? person.value).join(", ")}{people.length > 3 && ` and ${people.length - 3} more`}</span></span>
    {match_type === "email" && <Button kind="main" disabled={!canCombine} onClick={() => setCombining(true)}
      title={people.some((person) => person.is_group) ? "A Google group can't be combined with a person" : people.length < 2 ? "Tick at least two people" : undefined}>
      <Merge size={14} />Combine into one person</Button>}
    {joined.length > 0 && <Button onClick={split} title="Makes every address a separate person again. Each keeps the trust level and groups it has now."><Split size={14} />Split apart</Button>}
    <select aria-label="Set trust for everyone selected" value="" className={choose} onChange={(event) => { const level = event.target.value;
      void set({ level }, `${noun(people.length)}: ${(LEVELS[level] ?? "no trust level").toLowerCase()}.${level === "untrusted" ? " Nothing changed in Drive. What they can open is on Priority To Do." : ""}`); }}>
      <option value="">Set trust…</option>{Object.entries(LEVELS).map(([level, label]) => <option key={level} value={level}>{label}</option>)}<option value="none">Not set</option></select>
    {groups.length > 0 && <select aria-label="Add everyone selected to a group" value="" className={choose} onChange={(event) => {
      const group = groups.find((item) => item.id === Number(event.target.value));
      if (group) void set({ group: group.id }, `Added ${noun(people.length)} to ${group.name}.`); }}>
      <option value="">Add to group…</option>{groups.map((group) => <option key={group.id} value={group.id}>{group.name}</option>)}</select>}
    <Button kind="quiet" onClick={onClear}>Clear</Button>
    {combining && <Combine people={people} onClose={() => setCombining(false)} onDone={(value) => { setCombining(false); onCombined(value); }} />}
  </div>;
}
