import { Plus, X } from "lucide-react";
import { useState } from "react";
import type { NearMiss, Person, Suggestion } from "../api/client";
import { useChange, useData } from "../lib/data";
import { plural } from "../lib/format";
import { PeopleFinder } from "./PeopleFinder";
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
    <p className="mb-2 text-soft">{several ? "Addresses this person has. Mark the ones they no longer use." : "Does this person use another address? Link it to treat both as one person."}</p>
    <div className="flex flex-wrap items-center gap-2">
      {person.addresses.map((address) => { const old = person.old_addresses.includes(address); return <span key={address}
        className="inline-flex flex-wrap items-center gap-1.5 rounded-full border border-line bg-card py-1 pl-3 pr-1.5">
        <span className={old ? "text-soft line-through" : ""}>{address}</span>
        <button type="button" aria-pressed={old} title={old ? "Put back in use" : "Add only this address to your old accounts"}
          className={`rounded-full px-2 text-xs ${old ? "bg-mid-bg text-mid" : "text-accent hover:bg-hover"}`}
          onClick={() => old ? change(`/old-accounts?email=${encodeURIComponent(address)}`, "DELETE", undefined, `${address} is in use again.`)
            : change("/old-accounts", "POST", { emails: [address], exact: true }, `Marked ${address} as no longer used.`)}>
          {old ? "No longer used" : "Mark as no longer used"}</button>
        {several && <button type="button" aria-label={`Unlink ${address}`} title="Unlink" className="rounded-full p-0.5 text-soft hover:bg-hover hover:text-ink"
          onClick={() => change(`/people/links?email=${encodeURIComponent(address)}`, "DELETE", undefined, `${address} is separate again.`)}><X size={14} /></button>}</span>; })}
      {person.addresses.length > 2 && <Button kind="quiet" className="py-1" title="Makes every address a separate person again. Each keeps the trust level and groups it has now."
        onClick={() => change(`/people/links?everyone=true&email=${encodeURIComponent(person.value)}`, "DELETE", undefined, "Every address is separate again.")}>Split all apart</Button>}
    </div>
    <MyOwn person={person} />
    <MoreAddresses person={person} text={text} onText={setText} onLink={link} />
  </section>;
}

/** For when this "person" is really the owner, using another of their addresses. */
function MyOwn({ person }: { person: Person }) {
  const change = useChange();
  const [asking, setAsking] = useState<string>();
  return <div className="mt-3 flex flex-wrap items-center gap-2 text-soft">{asking === undefined
    ? <button type="button" className="text-accent hover:underline" onClick={() => setAsking(person.addresses.length > 1 ? "" : person.value)}>This is one of my own addresses</button>
    : <>{person.addresses.length > 1 && <select aria-label="Which one is yours" value={asking} onChange={(event) => setAsking(event.target.value)}
        className="rounded-md border border-line bg-card px-2 py-1"><option value="">Which one is yours?</option>{person.addresses.map((email) => <option key={email}>{email}</option>)}</select>}
      {asking && <span>Is <strong className="font-medium text-ink [overflow-wrap:anywhere]">{asking}</strong> spelled exactly like your address? It will always be trusted, and Drive Auditor will never remove its access.</span>}
      <Button disabled={!asking} onClick={() => change("/people/mine", "POST", { email: asking }, `${asking} now counts as yours.`)}>Yes, it's mine</Button>
      <Button kind="quiet" onClick={() => setAsking(undefined)}>Cancel</Button></>}</div>;
}

/** The addresses that count as the owner's, whose access is never taken away. */
export function MyAddresses() {
  const change = useChange();
  const mine = useData<{ email: string; fixed: boolean }[]>("/people/mine").data ?? [];
  if (!mine.length) return null;
  return <p className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-soft">Your own addresses, which never lose access here:
    {mine.map(({ email, fixed }) => <span key={email} className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2.5 py-0.5 text-ink">{email}
      {!fixed && <button type="button" aria-label={`${email} is not mine`} title="Not mine" className="rounded-full p-0.5 text-soft hover:bg-hover"
        onClick={() => change(`/people/mine?email=${encodeURIComponent(email)}`, "DELETE", undefined, `${email} no longer counts as yours.`)}><X size={14} /></button>}</span>)}</p>;
}

/** Addresses one letter away from the owner's or a trusted person's, which may have let in a stranger. */
export function NearMisses({ onOpen }: { onOpen: (email: string) => void }) {
  const change = useChange();
  const found = useData<{ value: string; file_count: number; near: NearMiss }[]>("/people/near-misses").data ?? [];
  if (!found.length) return null;
  return <section aria-label="Check these addresses" className="mb-4 rounded-md border border-line bg-card">
    <p className="border-b border-line bg-mid-bg px-4 py-2 text-mid"><strong className="font-medium">Check {found.length === 1 ? "this address" : "these addresses"}.</strong> One
      letter away from someone you trust, so a typing mistake may have given a stranger access.</p>
    <ul className="max-h-72 overflow-y-auto">{found.map(({ value, file_count, near }) => <li key={value} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-2.5 last:border-0">
      <span className="min-w-0 flex-1 basis-60"><span className="block font-medium [overflow-wrap:anywhere]">{value}</span>
        <span className="block text-xs text-soft [overflow-wrap:anywhere]">{near.mine ? "Yours is" : near.name ? `${near.name} is` : "You trust"} {near.email}. On {plural(file_count, "file")}.</span></span>
      <Button onClick={() => onOpen(value)}>See what they can open</Button>
      <Button kind="quiet" title="Stops flagging this address. Nothing changes in Drive." onClick={() => change("/people/not-same", "POST", { email: value, other: near.email },
        `${value} won't be flagged again. To undo this, open them below.`)}>It's someone I know</Button></li>)}</ul></section>;
}

/** Likely other addresses of the same person, and a box to find any other. Linking is always the owner's choice. */
function MoreAddresses({ person, text, onText, onLink }: { person: Person; text: string; onText: (text: string) => void; onLink: (other: string) => void }) {
  const state = useData<Suggestion[]>("/people/alike", { email: person.value });
  const change = useChange();
  const apart = useData<string[]>("/people/not-same", { email: person.value }).data ?? [];
  const who = person.name ?? person.value;
  return <div className="mt-3 max-w-xl">
    <label className="block text-soft">Find another address of theirs
      <input value={text} onChange={(event) => onText(event.target.value)} spellCheck={false} autoComplete="off" placeholder="Type part of a name or address"
        onKeyDown={(event) => event.key === "Escape" && onText("")}
        className="mt-1 block w-full rounded-md border border-line bg-card px-2.5 py-1.5 text-ink placeholder:text-soft" /></label>
    {text.trim().length >= 2 ? <PeopleFinder listOnly verb="Link" text={text} onText={onText} chosen={person.addresses} onAdd={([other]) => onLink(other!)} />
      : state.error ? <p className="mt-2 text-high">{state.error}</p> : !state.data ? <p className="mt-2 text-soft">Looking for likely matches…</p>
      : !state.data.length ? <p className="mt-2 text-soft">No other address here looks like {who}. If you know of one, type part of it above.</p>
      : <div className="mt-2 overflow-hidden rounded-md border border-line bg-card">
        <p className="border-b border-line bg-paper px-3 py-1.5 text-soft">These may also be {who}. Link the ones you're sure of.</p>
        <ul aria-label="May be the same person">{state.data.map((other) => <li key={other.value} className="flex items-center gap-3 border-b border-line px-3 py-1.5 last:border-0">
          <span className="min-w-0 flex-1"><span className="block [overflow-wrap:anywhere]">{other.addresses.join(", ")}</span>
            <span className="block text-xs text-soft">{other.name && `${other.name}. `}<span className={other.likely || other.typo ? "text-mid" : ""}>{other.reason}</span>, on {plural(other.file_count, "file")}</span></span>
          <Button className="py-1" aria-label={`Link ${other.value}`} onClick={() => onLink(other.value)}><Plus size={14} />Link</Button>
          <Button kind="quiet" className="py-1" aria-label={`${other.value} is not them`} title="Stops suggesting this address for them. You can undo it."
            onClick={() => change("/people/not-same", "POST", { email: person.value, other: other.value }, `${other.value} won't be suggested for ${who} again.`)}>Not them</Button></li>)}</ul></div>}
    {apart.length > 0 && <details className="mt-2 text-soft"><summary className="w-fit cursor-pointer hover:text-ink">{plural(apart.length, "address", "addresses")} you said {apart.length === 1 ? "isn't" : "aren't"} them</summary>
      <ul className="mt-1">{apart.map((other) => <li key={other} className="flex items-center gap-2"><span className="[overflow-wrap:anywhere]">{other}</span>
        <Button kind="quiet" className="py-0.5" aria-label={`Suggest ${other} again`} onClick={() => change(`/people/not-same?email=${encodeURIComponent(person.value)}&other=${encodeURIComponent(other)}`,
          "DELETE", undefined, `${other} can be suggested again.`)}>Undo</Button></li>)}</ul></details>}
  </div>;
}
