import { Check, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import type { Suggestion } from "../api/client";
import { useData } from "../lib/data";
import { plural } from "../lib/format";
import { Button } from "./ui";

/** Finds people while you type part of a name or address, allowing for misspellings. */
export function PeopleFinder({ chosen = [], onAdd, text, onText, freeText = false, listOnly = false, verb = "Add" }: {
  chosen?: string[]; onAdd: (people: string[]) => void; text: string; onText: (text: string) => void; freeText?: boolean; listOnly?: boolean; verb?: string;
}) {
  const [query, setQuery] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setQuery(text.trim()), 200);
    return () => clearTimeout(timer);
  }, [text]);
  const ready = query.length >= 2;
  const state = useData<Suggestion[]>(ready ? "/people/suggest" : null, { q: query });
  const found = ready ? state.data ?? [] : [];
  const isChosen = (person: Suggestion) => person.addresses.some((address) => chosen.includes(address));
  const likely = found.filter((person) => person.likely), others = found.filter((person) => !person.likely);
  const left = likely.filter((person) => !isChosen(person));

  const row = (person: Suggestion) => <li key={person.value} className="border-b border-line last:border-0">
    <button type="button" disabled={isChosen(person)} onClick={() => onAdd([person.value])}
      className="flex w-full items-center gap-3 px-3 py-1.5 text-left enabled:hover:bg-hover disabled:text-soft">
      <span className="min-w-0 flex-1"><span className="block truncate">{person.name ?? person.value}{person.is_group && " (group)"}</span>
        {(person.name || person.addresses.length > 1) && <span className="block truncate text-xs text-soft" title={person.addresses.join("\n")}>
          {person.addresses.join(", ")}</span>}
        {person.near_miss && <span className="block text-xs text-mid">Check first: one letter away from {person.near_miss.email}</span>}</span>
      <span className="shrink-0 text-xs text-soft">{plural(person.file_count, "file")}</span>
      {isChosen(person) ? <Check size={14} aria-label="Added" /> : <Plus size={14} aria-label={verb} className="text-accent" />}</button></li>;

  return <div className="max-w-xl">
    {!listOnly && <input value={text} onChange={(event) => onText(event.target.value)} spellCheck={false} autoComplete="off"
      aria-label="Find a person" placeholder="Type part of a name or address"
      onKeyDown={(event) => {
        if (event.key === "Enter") { event.preventDefault(); if (left.length === 1 && query === text.trim()) onAdd([left[0]!.value]); }
        if (event.key === "Escape") onText("");
      }}
      className="w-full rounded-md border border-line bg-card px-2.5 py-1.5 placeholder:text-soft" />}
    {ready && <div aria-live="polite" className="mt-1 overflow-hidden rounded-md border border-line bg-card">
      {state.error ? <p className="px-3 py-2 text-high">{state.error}</p> : !state.data ? <p className="px-3 py-2 text-soft">Looking…</p> : <>
        {freeText && left.length > 1 && <div className="flex items-center justify-between gap-3 border-b border-line bg-paper px-3 py-1.5">
          <span className="text-soft">{plural(likely.length, "likely match", "likely matches")}</span>
          <Button kind="quiet" className="px-2 py-0.5" onClick={() => onAdd(left.map((person) => person.value))}>Add all {left.length}</Button></div>}
        <div className="max-h-72 overflow-y-auto">
          <ul aria-label="Likely matches">{likely.map(row)}</ul>
          {others.length > 0 && <><p className="border-y border-line bg-paper px-3 py-1 text-xs text-soft">Matches only part of what you typed</p>
            <ul aria-label="Partial matches">{others.map(row)}</ul></>}
          {!found.length && <p className="px-3 py-2 text-soft">No one on your files matches, even allowing for misspellings.</p>}</div>
        {freeText && <button type="button" onClick={() => onAdd([query])} className="block w-full border-t border-line px-3 py-1.5 text-left text-accent hover:bg-hover">
          Add anyone whose name or address contains "{query}"</button>}
      </>}
    </div>}
  </div>;
}
