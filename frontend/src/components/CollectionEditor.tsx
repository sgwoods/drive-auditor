import { Plus, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { api, type Collection, type CollectionPreview } from "../api/client";
import { useChange, useShared } from "../lib/data";
import { count, plural } from "../lib/format";
import { readTerm, splitTerms, writeTerm, type Term } from "../lib/terms";
import { PeopleFinder } from "./PeopleFinder";
import { Button, Card, Tabs } from "./ui";

const field = "rounded-md border border-line bg-card px-2.5 py-1.5 placeholder:text-soft";

export function CollectionEditor({ start, onDone }: { start?: Collection; onDone: () => void }) {
  const change = useChange();
  const { profile } = useShared();
  const [name, setName] = useState(start?.name ?? "");
  const [terms, setTerms] = useState<Term[]>(() => (start?.terms ?? []).map(readTerm));
  const [newTerm, setNewTerm] = useState("");
  const [people, setPeople] = useState(start?.people ?? []);
  const [person, setPerson] = useState("");
  const [match, setMatch] = useState<"both" | "either">(start?.match ?? "both");
  const [inside, setInside] = useState(start?.include_inside ?? true);
  const [preview, setPreview] = useState<{ data?: CollectionPreview; error?: string; loading: boolean }>({ loading: false });

  const written = terms.map(writeTerm);
  const body = { terms: written.filter(Boolean), people, match, include_inside: inside };
  const key = JSON.stringify(body);
  const empty = !body.terms.length && !people.length;
  useEffect(() => {
    if (empty) { setPreview({ loading: false }); return; }
    const control = new AbortController();
    setPreview((last) => ({ data: last.data, loading: true }));
    const timer = setTimeout(() => {
      api<CollectionPreview>("/collections/preview", { profile, method: "POST", body: { ...JSON.parse(key), id: start?.id ?? 0 }, signal: control.signal })
        .then((data) => setPreview({ data, loading: false }))
        .catch((error: Error) => { if (!control.signal.aborted) setPreview({ error: error.message, loading: false }); });
    }, 350);
    return () => { clearTimeout(timer); control.abort(); };
  }, [key, profile]);

  const found = (kind: "search" | "person", term: string) => preview.data?.matches.find((item) => item.kind === kind && item.term === term)?.count;
  // Hides someone as soon as they are added, before the next suggestions arrive.
  const alongside = people.length ? (preview.data?.alongside ?? []).filter((other) => !other.addresses.some((address) => people.includes(address))) : [];
  const [allShown, setAllShown] = useState(false);
  const matched = (value: number | undefined) => <span className={`w-20 shrink-0 text-right text-xs ${value === 0 ? "text-mid" : "text-soft"}`}>
    {value === undefined ? "" : value ? plural(value, "item") : "Nothing"}</span>;
  const withNew = (text: string): Term[] => [...terms, ...splitTerms(text).map(readTerm)
    .filter((term) => !written.includes(writeTerm(term)))];
  const addTerm = (text: string) => { setTerms(withNew(text)); setNewTerm(""); };
  const edit = (index: number, next: Partial<Term>) => setTerms(terms.map((term, i) => i === index ? { ...term, ...next } : term));

  async function save(event: FormEvent) {
    event.preventDefault();
    // Whatever is still in the search box counts too, so nothing typed is lost.
    const all = [...new Set(withNew(newTerm).map(writeTerm).filter(Boolean))];
    if (await change(start ? `/collections/${start.id}` : "/collections", start ? "PUT" : "POST",
      { ...body, name, terms: all }, `Saved ${name.trim()}.`)) onDone();
  }

  return <Card className="mb-4 p-4"><form onSubmit={save} className="grid grid-cols-[minmax(0,1fr)] gap-5">
    <label className="grid gap-1 font-medium">Collection name
      <input value={name} onChange={(event) => setName(event.target.value)} maxLength={60} autoFocus className={`max-w-xl font-normal ${field}`} /></label>

    <fieldset className="min-w-0"><legend className="font-medium">Words in the file or folder name</legend>
      <p className="mb-2 text-soft">Anything that matches at least one line is included. You can paste a list with commas.</p>
      {terms.length > 0 && <ul className="mb-2 grid max-w-xl gap-1.5">{terms.map((term, index) => <li key={index} className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
        <input value={term.text} aria-label={`Search ${index + 1}`} spellCheck={false} maxLength={150} onChange={(event) => edit(index, { text: event.target.value })}
          className={`min-w-0 flex-1 basis-40 ${field}`} />
        {term.how === "typed" ? <span className="w-40 shrink-0 px-2 text-soft">Search command</span>
          : <select value={term.how} aria-label={`How to match ${term.text}`} className="w-40 shrink-0 rounded-md border border-line bg-card px-2 py-1.5"
            onChange={(event) => edit(index, { how: event.target.value as Term["how"] })}>
            <option value="anywhere">Anywhere in it</option><option value="whole">Whole word only</option></select>}
        {matched(found("search", written[index]!))}
        <button type="button" aria-label={`Remove ${term.text}`} className="rounded p-1 text-soft hover:bg-hover hover:text-ink"
          onClick={() => setTerms(terms.filter((_, i) => i !== index))}><X size={14} /></button></li>)}</ul>}
      <div className="flex max-w-xl gap-2"><input value={newTerm} aria-label="Add a word or phrase" placeholder="Add a word or phrase" spellCheck={false}
        onChange={(event) => setNewTerm(event.target.value)}
        onPaste={(event) => {
          const pasted = event.clipboardData.getData("text");
          if (splitTerms(pasted).length > 1) { event.preventDefault(); addTerm(newTerm + pasted); }
        }}
        onKeyDown={(event) => { if (event.key === "Enter" && newTerm.trim()) { event.preventDefault(); addTerm(newTerm); } }}
        className={`min-w-0 flex-1 ${field}`} /><Button disabled={!newTerm.trim()} onClick={() => addTerm(newTerm)}>Add</Button></div>
    </fieldset>

    <fieldset className="min-w-0"><legend className="font-medium">People</legend>
      <p className="mb-2 text-soft">Finds files shared with or owned by any of them. Misspellings are fine. Adding addresses here doesn't link them as one person.</p>
      {people.length > 0 && <ul className="mb-2 flex max-w-3xl flex-wrap gap-2">{people.map((entry) => <li key={entry}
        className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card py-1 pl-3 pr-1.5">
        {entry.includes("@") ? entry : `Contains "${entry}"`}
        {found("person", entry) !== undefined && <span className="text-xs text-soft">{count(found("person", entry)!)}</span>}
        <button type="button" aria-label={`Remove ${entry}`} className="rounded-full p-0.5 text-soft hover:bg-hover hover:text-ink"
          onClick={() => setPeople(people.filter((other) => other !== entry))}><X size={14} /></button></li>)}
        {people.length > 1 && <li><Button kind="quiet" className="px-2 py-1" onClick={() => setPeople([])}>Remove all</Button></li>}</ul>}
      <PeopleFinder freeText chosen={people} text={person} onText={setPerson}
        onAdd={(more) => { setPeople([...new Set([...people, ...more])]); if (more.length === 1 && more[0] === person.trim()) setPerson(""); }} />
      {alongside.length > 0 && <section aria-label="Also on their files" className="mt-3 max-w-xl"><p className="mb-1.5 text-soft">Also on their files. Click to add.</p>
        <ul className={`flex flex-wrap gap-2 ${preview.loading ? "opacity-60" : ""}`}>{alongside.slice(0, allShown ? undefined : 6).map((other) => <li key={other.value} className="min-w-0">
          <button type="button" onClick={() => setPeople([...people, other.value])} title={`${other.addresses.join("\n")}\nOn ${plural(other.file_count, "file")}, ${count(other.shared_count)} of them with the people you've added`}
            className="flex max-w-full items-center gap-2 rounded-md border border-dashed border-line bg-card px-2.5 py-1 text-left hover:border-solid hover:bg-hover">
            <Plus size={14} className="shrink-0 text-accent" /><span className="min-w-0"><span className="block truncate">{other.name ?? other.value}{other.is_group && " (group)"}</span>
              <span className="block truncate text-xs text-soft">{other.name && `${other.value}, `}{plural(other.shared_count, "shared file")}</span></span></button></li>)}</ul>
        {alongside.length > 6 && <Button kind="quiet" className="mt-1 px-1 py-0.5" onClick={() => setAllShown(!allShown)}>{allShown ? "Show fewer" : `Show ${alongside.length - 6} more`}</Button>}
      </section>}
    </fieldset>

    {people.length > 0 && !body.terms.length && <p className="max-w-3xl rounded-md bg-tint p-3">This will gather every file these people are on or own. If you
      want to name the people themselves, such as your family, so you can filter by them, make a group instead. After saving, choose <strong>Make a group of these people</strong>.</p>}
    {body.terms.length > 0 && people.length > 0 && <div className="flex flex-wrap items-center gap-2">Include files that match
      <Tabs label="Words and people" value={match} onChange={setMatch}
        options={[["both", "A word and a person"], ["either", "A word or a person"]]} /></div>}
    <label className="flex items-center gap-2"><input type="checkbox" checked={inside} onChange={(event) => setInside(event.target.checked)} />
      Include everything inside folders that match</label>
    <div className="flex flex-wrap items-center gap-3"><Button type="submit" kind="main" disabled={!name.trim()}>Save</Button>
      <Button kind="quiet" onClick={onDone}>Cancel</Button>
      <span role="status" className={preview.error ? "text-high" : "text-soft"}>{preview.error ?? (preview.data && !empty
        ? `${plural(preview.data.item_count, "item")} in this collection${preview.loading ? "…" : ""}` : "")}</span></div>
  </form></Card>;
}
