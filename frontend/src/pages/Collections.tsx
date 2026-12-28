import { ArrowLeft, Undo2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import type { Collection, CollectionDetail } from "../api/client";
import { FileTable } from "../components/FileTable";
import { Button, Card, Heading, Loaded, Message, SearchBox, Tabs } from "../components/ui";
import { useChange, useData } from "../lib/data";
import { count, date, folderOf, plural } from "../lib/format";
import { size } from "../lib/preview";
import { href, useRoute } from "../lib/route";

/** The searches and people in a line. */
const describe = (item: Collection) => [item.terms.join(", "), item.people.length > 0 && `people: ${item.people.join(", ")}`]
  .filter(Boolean).join(item.match === "both" ? " and " : " or ");

/** One search on each line, or with commas between them. Commas inside quotation marks stay. */
const split = (text: string): string[] => (text.match(/(?:[^,\n"]|"[^"\n]*"|")+/g) ?? []).map((term) => term.trim()).filter(Boolean);

function Editor({ start, onDone }: { start?: Collection; onDone: () => void }) {
  const change = useChange();
  const [name, setName] = useState(start?.name ?? "");
  const [terms, setTerms] = useState(start?.terms.join("\n") ?? "");
  const [people, setPeople] = useState(start?.people.join("\n") ?? "");
  const [match, setMatch] = useState<"both" | "either">(start?.match ?? "both");
  const [inside, setInside] = useState(start?.include_inside ?? true);
  async function save(event: FormEvent) {
    event.preventDefault();
    if (await change(start ? `/collections/${start.id}` : "/collections", start ? "PUT" : "POST",
      { name, terms: split(terms), people: split(people), match, include_inside: inside }, `Saved ${name.trim()}.`)) onDone();
  }
  return <Card className="mb-4 p-4"><form onSubmit={save} className="grid gap-3">
    <label className="grid gap-1 font-medium">Name
      <input value={name} onChange={(event) => setName(event.target.value)} maxLength={60} autoFocus
        className="max-w-md rounded-md border border-line bg-card px-2.5 py-1.5 font-normal" /></label>
    <label className="grid gap-1 font-medium">Searches
      <span className="font-normal text-soft">One on each line, or separated by commas. Anything that matches at least one is included. A plain
        word also matches inside longer words, so <code>art</code> finds "party". Use <code>word:art</code> for the whole word only.</span>
      <textarea value={terms} onChange={(event) => setTerms(event.target.value)} rows={6} spellCheck={false}
        className="max-w-xl rounded-md border border-line bg-card px-2.5 py-1.5 font-normal" /></label>
    <label className="grid gap-1 font-medium">People
      <span className="font-normal text-soft">Files shared with or owned by at least one of them. Use an address, a name or a domain, one on each line. If
        you've linked someone's addresses on the People page, any one of them finds them all.</span>
      <textarea value={people} onChange={(event) => setPeople(event.target.value)} rows={3} spellCheck={false}
        className="max-w-xl rounded-md border border-line bg-card px-2.5 py-1.5 font-normal" /></label>
    {split(terms).length > 0 && split(people).length > 0 && <div className="flex flex-wrap items-center gap-2">Include files that match
      <Tabs label="Searches and people" value={match} onChange={setMatch}
        options={[["both", "A search and a person"], ["either", "A search or a person"]]} /></div>}
    <label className="flex items-center gap-2"><input type="checkbox" checked={inside} onChange={(event) => setInside(event.target.checked)} />
      Include everything inside folders that match</label>
    <div className="flex gap-2"><Button type="submit" kind="main" disabled={!name.trim()}>Save</Button>
      <Button kind="quiet" onClick={onDone}>Cancel</Button></div>
  </form></Card>;
}

function ByHand({ id, title, items }: { id: number; title: string; items: CollectionDetail["added"] }) {
  const change = useChange();
  if (!items.length) return null;
  return <details className="mt-4"><summary className="w-fit cursor-pointer text-soft hover:text-ink">{title} ({count(items.length)})</summary>
    <Card className="mt-2 max-h-80 overflow-y-auto"><ul>{items.map((item) => <li key={item.id}
      className="flex items-center gap-4 border-b border-line px-4 py-2 last:border-0">
      <div className="min-w-0 flex-1"><p className="truncate">{item.name}</p><p className="truncate text-xs text-soft">{folderOf(item.path)}</p></div>
      <Button kind="quiet" onClick={() => change(`/collections/${id}/items`, "POST", { ids: [item.id], state: "automatic" },
        `Undone for "${item.name}".`)}><Undo2 size={14} />Undo</Button></li>)}</ul></Card></details>;
}

function One({ id }: { id: number }) {
  const { params, update } = useRoute();
  const change = useChange();
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const state = useData<CollectionDetail>(`/collections/${id}`);
  const found = state.data;
  return <>
    <a href={href("collections")} className="mb-3 inline-flex items-center gap-1 text-accent hover:underline"><ArrowLeft size={14} />All collections</a>
    <Loaded state={state}>{found && <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <Heading title={found.name}>{plural(found.item_count, "item")}, {size(found.size) || "no size shown"}.
          {found.newest && ` Files last changed between ${date(found.oldest)} and ${date(found.newest)}.`}
          {found.not_mine_count > 0 && ` ${count(found.not_mine_count)} owned by others.`}
          {found.anyone_count > 0 && ` ${count(found.anyone_count)} open to anyone with the link.`}</Heading>
        <span className="flex gap-2"><Button onClick={() => setEditing(!editing)}>Edit searches</Button>
          <Button kind="quiet" onClick={async () => {
            if (!deleting) setDeleting(true);
            else if (await change(`/collections/${id}`, "DELETE", undefined, `Deleted the collection ${found.name}. Your files are untouched.`))
              window.location.hash = href("collections");
          }}>{deleting ? "Click again to delete the collection" : "Delete collection"}</Button></span>
      </div>
      {editing && <Editor start={found} onDone={() => setEditing(false)} />}
      {found.error ? <Card><Message title="A search in this collection no longer works">{found.error} Choose Edit searches to fix it.</Message></Card> : <>
        {found.terms.length > 0 && found.people.length > 0 && <p className="mb-2 text-soft">{found.match === "both"
          ? "Files that match one of the searches and involve one of the people:" : "Files that match one of the searches or involve one of the people:"}</p>}
        {found.matches.length > 0 && <ul aria-label="Searches and people" className="mb-4 flex flex-wrap gap-2">{found.matches.map(({ term, kind, count: matched }) =>
          <li key={`${kind} ${term}`}><a className="inline-block rounded-full border border-line bg-card px-3 py-1 hover:bg-hover" title="See what this finds on its own"
            href={href("files", { search: kind === "person" ? `with:"${term}"` : term })}>{kind === "person" && "Person: "}{term} <span className={matched ? "text-soft" : "text-mid"}>{count(matched)}</span></a></li>)}</ul>}
        <div className="mb-3 flex"><SearchBox value={params.search ?? ""} placeholder={`Search in ${found.name}`}
          onSearch={(search) => update({ search, offset: undefined }, true)} /></div>
        <FileTable query={{ collection: id, search: params.search }} collection={found} offset={Number(params.offset) || 0}
          sort={{ by: params.sort ?? "path", descending: params.down === "1" }}
          onSort={(sort) => update({ sort: sort.by, down: sort.descending ? "1" : undefined, offset: undefined }, true)}
          onPage={(offset) => update({ offset: String(offset) })}
          empty={params.search ? "Nothing in this collection matches." : "Nothing here yet. Edit the searches, or add files from the Files page."} />
      </>}
      <ByHand id={id} title="Taken out by hand" items={found.removed} /><ByHand id={id} title="Added by hand" items={found.added} />
    </>}</Loaded>
  </>;
}

export function Collections() {
  const { params } = useRoute();
  const [adding, setAdding] = useState(false);
  const state = useData<Collection[]>(params.id ? null : "/collections");
  if (params.id) return <One key={params.id} id={Number(params.id)} />;
  return <>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <Heading title="Collections">Gather related items, wherever they are in Drive, so you can review them together. New files that match join
        after each sync. Collections are private notes on this Mac and change nothing in Drive.</Heading>
      {!adding && <Button kind="main" onClick={() => setAdding(true)}>New collection</Button>}</div>
    {adding && <Editor onDone={() => setAdding(false)} />}
    <Card className="overflow-hidden"><Loaded state={state}>
      {!state.data?.length ? <Message title="No collections yet">Give one a name and a few searches, such as an old club's name and its files.</Message>
        : <ul>{state.data.map((item) => <li key={item.id} className="border-b border-line last:border-0">
          <a href={href("collections", { id: String(item.id) })} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-hover">
            <span className="min-w-0 flex-1 basis-56"><span className="block truncate font-medium">{item.name}</span>
              <span className={`block truncate text-xs ${item.error ? "text-mid" : "text-soft"}`}>{item.error ?? describe(item)}</span></span>
            <span className="basis-48 text-right text-soft">{item.newest && `${date(item.oldest)} to ${date(item.newest)}`}</span>
            <span className="basis-20 text-right text-soft">{size(Number(item.size))}</span>
            <span className="basis-24 text-right text-accent">{plural(item.item_count, "item")}</span></a></li>)}</ul>}
    </Loaded></Card>
  </>;
}
