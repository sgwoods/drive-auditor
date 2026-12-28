import { Users } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type MouseEvent } from "react";
import type { Group, Person } from "../api/client";
import { useChange } from "../lib/data";
import { Button } from "./ui";

/** Puts one person or domain in your own groups. Groups are private notes on this Mac. */
export function GroupPicker({ person, groups }: { person: Person; groups: Group[] }) {
  const change = useChange();
  const menu = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState({ left: 0, top: 0 });
  const [name, setName] = useState("");
  const { kind: match_type, value } = person;
  const toggle = (event: MouseEvent<HTMLButtonElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    setAt({ left: Math.max(8, Math.min(box.left, window.innerWidth - 248)),
      top: Math.max(8, Math.min(box.bottom + 4, window.innerHeight - 110 - 32 * Math.min(groups.length, 8))) });
    menu.current?.togglePopover();
  };
  const saved = person.groups.map((group) => group.id);
  const [ticked, setTicked] = useState(saved);
  useEffect(() => setTicked(saved), [saved.join()]);
  async function set(group: Group, on: boolean) {
    setTicked(on ? [...ticked, group.id] : ticked.filter((id) => id !== group.id));
    const done = await change(`/groups/${group.id}/members`, on ? "PUT" : "DELETE", { match_type, value },
      on ? `${value} is in ${group.name}.` : `${value} is no longer in ${group.name}.`);
    if (!done) setTicked(saved);
  }
  async function add(event: FormEvent) {
    event.preventDefault();
    if (await change("/groups", "POST", { name })) setName("");
  }
  return <>
    <Button aria-haspopup="dialog" aria-label={`Groups for ${value}`} className="w-32 px-2" onClick={toggle}>
      <Users size={14} className="shrink-0" /><span className="truncate">{person.groups.map((group) => group.name).join(", ") || "Groups"}</span></Button>
    <div ref={menu} role="dialog" aria-label={`Groups for ${value}`} {...{ popover: "auto" }} style={{ ...at, right: "auto", bottom: "auto" }}
      className="fixed m-0 w-60 rounded-md border border-line bg-card p-3 text-ink shadow-xl">
      <ul className="max-h-64 overflow-y-auto">{groups.map((group) => <li key={group.id}>
        <label className="flex items-center gap-2 py-1"><input type="checkbox" checked={ticked.includes(group.id)}
          onChange={(event) => set(group, event.target.checked)} />{group.name}</label></li>)}</ul>
      <form className="mt-2 flex gap-2 border-t border-line pt-3" onSubmit={add}>
        <input value={name} onChange={(event) => setName(event.target.value)} maxLength={40} aria-label="New group name" placeholder="New group"
          className="min-w-0 flex-1 rounded-md border border-line bg-card px-2 py-1 placeholder:text-soft" />
        <Button type="submit" disabled={!name.trim()} className="py-1">Add</Button></form>
    </div>
  </>;
}
