import { useState } from "react";
import type { ChangeRequest, Job } from "../api/client";
import { count, date, plural, roleText } from "../lib/format";
import { Button } from "./ui";

type Keep = NonNullable<ChangeRequest["keep"]>;
const box = "rounded-md border border-line bg-card px-2 py-1";

/** For a move's preview: choose who keeps the access it would end. Nobody does unless you say so. */
export function KeepPeople({ losing, keep, onKeep, onEdit }: { losing: Job["losing"]; keep: Keep | undefined; onKeep: (keep: Keep | undefined) => void; /** Whether there are choices the preview doesn't show yet. */ onEdit: (waiting: boolean) => void }) {
  const [chosen, setChosen] = useState<Keep>(keep ?? {});
  const [all, setAll] = useState(losing.length <= 8);
  const waiting = (next: Keep) => losing.some((one) => next[one.id] !== keep?.[one.id]);
  const set = (next: Keep) => { setChosen(next); onEdit(waiting(next)); };
  const choose = (id: string, value: string) => { const next = { ...chosen }; if (value) next[id] = value as Keep[string]; else delete next[id]; set(next); };
  const canEdit = (one: Job["losing"][number]) => one.role !== "reader" && one.role !== "commenter";
  const open = losing.filter((one) => one.temporary < one.items);  // The rest only have access until a date.
  const same = new Set(open.map((one) => chosen[one.id] ?? ""));
  return <fieldset className="mt-3 min-w-0 rounded-md border border-line bg-paper p-3"><legend className="px-1 font-medium">Would you like anyone to keep access?</legend>
    <p className="text-soft">This move would end or lower {losing.length === 1 ? "this person's" : `${count(losing.length)} people's`} access. Anyone you keep is added back by name right after it, without an email, and never with more than they have now.</p>
    {open.length > 1 && <label className="mt-2 flex flex-wrap items-center gap-2 font-medium">Everyone
      <select className={box} value={same.size === 1 ? [...same][0] : "mixed"} onChange={(event) => { const value = event.target.value;
        set(value ? Object.fromEntries(open.map((one) => [one.id, value === "writer" && canEdit(one) ? "writer" : "reader"])) : {}); }}>
        {same.size > 1 && <option value="mixed" disabled>Different choices</option>}
        <option value="">Don't keep</option><option value="reader">Keep as viewer</option>{open.some(canEdit) && <option value="writer">Keep as editor, if they are one now</option>}</select></label>}
    <ul className="mt-2 max-h-56 space-y-1.5 overflow-y-auto">{(all ? losing : losing.slice(0, 8)).map((one) => <li key={one.id} className="flex flex-wrap items-center justify-between gap-2">
      <span className="min-w-0 [overflow-wrap:anywhere]">{one.name && one.name !== one.email ? `${one.name} (${one.email})` : one.email}<span className="block text-xs text-soft">{one.type === "group" && "A group. "}{roleText[one.role]} now, on {plural(one.items, "item")}{one.to && `. ${roleText[one.to]} in the new folder`}{one.temporary > 0 && one.temporary < one.items && `. On ${count(one.temporary)} of them only until a set date, so not kept there`}</span></span>
      {one.temporary === one.items ? <span className="max-w-72 text-xs text-mid">Only has access until {date(one.expires)}. Adding them back would make it permanent, so they can't be kept here.</span> : <select aria-label={`Access for ${one.email}`} className={box} value={chosen[one.id] ?? ""} onChange={(event) => choose(one.id, event.target.value)}>
        <option value="">{one.to ? "Don't add anything" : "Loses access"}</option><option value="reader">Keep as viewer</option>{canEdit(one) && <option value="writer">Keep as editor</option>}</select>}</li>)}</ul>
    {!all && <button type="button" className="mt-1 text-accent hover:underline" onClick={() => setAll(true)}>Show all {count(losing.length)}</button>}
    {waiting(chosen) && <Button kind="main" className="mt-3" onClick={() => onKeep(Object.keys(chosen).length ? chosen : undefined)}>Update the preview</Button>}
  </fieldset>;
}
