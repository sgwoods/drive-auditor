import { DriveName } from "../components/SavedCopy";
import { ArrowLeft, Undo2, Users } from "lucide-react";
import { useState } from "react";
import { api, type Collection, type CollectionDetail } from "../api/client";
import { CollectionEditor } from "../components/CollectionEditor";
import { FileTable } from "../components/FileTable";
import { Button, Card, Heading, Loaded, Message, SearchBox } from "../components/ui";
import { useChange, useData, useShared } from "../lib/data";
import { count, date, folderOf, plural } from "../lib/format";
import { size } from "../lib/preview";
import { href, useRoute } from "../lib/route";
import { termLabel } from "../lib/terms";

/** The searches and people in a line. */
const describe = (item: Collection) => [item.terms.map(termLabel).join(", "), item.people.length > 0 && `people: ${item.people.join(", ")}`]
  .filter(Boolean).join(item.match === "both" ? " and " : " or ");

function ByHand({ id, title, items }: { id: number; title: string; items: CollectionDetail["added"] }) {
  const change = useChange();
  if (!items.length) return null;
  return <details className="mt-4"><summary className="w-fit cursor-pointer text-soft hover:text-ink">{title} ({count(items.length)})</summary>
    <Card className="mt-2 max-h-80 overflow-y-auto"><ul>{items.map((item) => <li key={item.id}
      className="flex items-center gap-4 border-b border-line px-4 py-2 last:border-0">
      <div className="min-w-0 flex-1"><p className="truncate"><DriveName id={item.id} name={item.name} className="" /></p><p className="truncate text-xs text-soft">{folderOf(item.path)}</p></div>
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
  const { profile, refresh, notify } = useShared();
  async function makeGroup() {
    try {
      const made = await api<{ name: string; added: number; left_out: string[] }>(`/collections/${id}/group`, { profile, method: "POST" });
      refresh();
      notify(`${plural(made.added, "address", "addresses")} added to the group ${made.name}.${made.left_out.length
        ? ` Left out ${made.left_out.join(", ")}, which could mean more than one person.` : ""}`);
      window.location.hash = href("people", { in: made.name });
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  return <>
    <a href={href("collections")} className="mb-3 inline-flex items-center gap-1 text-accent hover:underline"><ArrowLeft size={14} />All collections</a>
    <Loaded state={state}>{found && <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <Heading title={found.name}>{plural(found.item_count, "item")}, {size(found.size) || "no size shown"}.
          {found.newest && ` Files last changed between ${date(found.oldest)} and ${date(found.newest)}.`}
          {found.not_mine_count > 0 && ` ${count(found.not_mine_count)} owned by others.`}
          {found.anyone_count > 0 && ` ${count(found.anyone_count)} open to anyone with the link.`}</Heading>
        <span className="flex flex-wrap gap-2">{found.people.some((entry) => entry.includes("@")) && <Button onClick={makeGroup}
          title="Adds the people in this collection to a group on the People page, so you can filter by them. The collection stays as it is.">
          <Users size={14} />Make a group of these people</Button>}
          <Button onClick={() => setEditing(!editing)}>Edit collection</Button>
          <Button kind="quiet" onClick={async () => {
            if (!deleting) setDeleting(true);
            else if (await change(`/collections/${id}`, "DELETE", undefined, `Deleted the collection ${found.name}. Your files are untouched.`))
              window.location.hash = href("collections");
          }}>{deleting ? "Click again to delete the collection" : "Delete collection"}</Button></span>
      </div>
      {editing && <CollectionEditor start={found} onDone={() => setEditing(false)} />}
      {found.error ? <Card><Message title="A search in this collection no longer works">{found.error} Choose Edit collection to fix it.</Message></Card> : <>
        {found.terms.length > 0 && found.people.length > 0 && <p className="mb-2 text-soft">{found.match === "both"
          ? "Files that match one of the searches and involve one of the people:" : "Files that match one of the searches or involve one of the people:"}</p>}
        {found.matches.length > 0 && <ul aria-label="Searches and people" className="mb-4 flex flex-wrap gap-2">{found.matches.map(({ term, kind, count: matched }) =>
          <li key={`${kind} ${term}`}><a className="inline-block rounded-full border border-line bg-card px-3 py-1 hover:bg-hover" title="See what this finds on its own"
            href={href("files", { search: kind === "person" ? `with:"${term}"` : term })}>{kind === "person" ? `Person: ${term}` : termLabel(term)} <span className={matched ? "text-soft" : "text-mid"}>{count(matched)}</span></a></li>)}</ul>}
        <div className="mb-3 flex"><SearchBox value={params.search ?? ""} placeholder={`Search in ${found.name}`}
          onSearch={(search) => update({ search, offset: undefined }, true)} /></div>
        <FileTable query={{ collection: id, search: params.search }} collection={found} offset={Number(params.offset) || 0}
          sort={{ by: params.sort ?? "path", descending: params.down === "1" }}
          onSort={(sort) => update({ sort: sort.by, down: sort.descending ? "1" : undefined, offset: undefined }, true)}
          onPage={(offset) => update({ offset: String(offset) })}
          empty={params.search ? "Nothing in this collection matches." : "Nothing here yet. Edit the collection, or add files from the Files page."} />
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
        after each sync. Collections are private notes on this Mac and change nothing in Drive. <strong className="font-medium text-ink">A collection holds files.</strong> To name
        a set of people, such as your family, make a <a className="text-accent hover:underline" href={href("people")}>group on the People page</a>.</Heading>
      {!adding && <Button kind="main" onClick={() => setAdding(true)}>New collection</Button>}</div>
    {adding && <CollectionEditor onDone={() => setAdding(false)} />}
    <Card className="overflow-hidden"><Loaded state={state}>
      {!state.data?.length ? <Message title="No collections yet">Name one, then add a few words or people, such as an old club and its members.</Message>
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
