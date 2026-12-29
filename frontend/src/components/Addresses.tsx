import { Plus, X } from "lucide-react";
import { useState } from "react";
import type { Person } from "../api/client";
import { useChange } from "../lib/data";
import { Button } from "./ui";

/** Links the addresses one person uses, so trust, groups, filters and collections treat them as one. */
export function Addresses({ person }: { person: Person }) {
  const change = useChange();
  const [text, setText] = useState("");
  const [name, setName] = useState(person.name ?? "");
  const several = person.addresses.length > 1;
  const link = async (other: string) => {
    if (await change("/people/links", "POST", { email: person.value, other }, `${other} is linked to ${person.name ?? person.value}.`)) setText("");
  };
  const rename = () => name.trim() !== (person.name ?? "") && change("/people/name", "PUT", { email: person.value, name },
    name.trim() ? `Now called ${name.trim()} here.` : "Back to the name Google gives.");
  return <section aria-label="Addresses" className="mb-4">
    <label className="mb-3 flex flex-wrap items-center gap-2 text-soft">Name shown here
      <input value={name} maxLength={80} placeholder="Add a name" onChange={(event) => setName(event.target.value)} onBlur={rename}
        onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
        className="w-64 rounded-md border border-line bg-card px-2.5 py-1 text-ink placeholder:text-soft" /></label>
    <p className="mb-2 text-soft">{several ? "Addresses this person uses" : "Does this person use another address? Link it to treat both as one person."}</p>
    <div className="flex flex-wrap items-center gap-2">
      {several && person.addresses.map((address) => <span key={address} className="inline-flex items-center gap-1 rounded-full border border-line bg-card py-1 pl-3 pr-1.5">
        {address}<button type="button" aria-label={`Unlink ${address}`} title="Unlink" className="rounded-full p-0.5 text-soft hover:bg-hover hover:text-ink"
          onClick={() => change(`/people/links?email=${encodeURIComponent(address)}`, "DELETE", undefined, `${address} is separate again.`)}><X size={14} /></button></span>)}
      {person.suggested.map((address) => <Button key={address} className="py-1" onClick={() => link(address)}><Plus size={14} />Link {address}</Button>)}
      <form className="flex gap-2" onSubmit={(event) => { event.preventDefault(); void link(text.trim()); }}>
        <input type="email" value={text} onChange={(event) => setText(event.target.value)} aria-label="Another address" placeholder="Another address"
          className="w-56 rounded-md border border-line bg-card px-2.5 py-1 placeholder:text-soft" />
        <Button type="submit" disabled={!text.trim()} className="py-1">Link</Button></form>
    </div>
  </section>;
}
