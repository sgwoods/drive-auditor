import { PublicFolders } from "../components/PublicFolders";
import { ShareList } from "../components/ShareList";
import { Heading, SearchBox, Tabs, Toggle } from "../components/ui";
import { useRoute } from "../lib/route";

export function Links() {
  const { params, update } = useRoute();
  const type = params.type === "domain" || params.type === "folders" ? params.type : "anyone";
  const kept = type === "anyone" && params.kept === "1", mine = params.mine === "1", search = params.search ?? "";
  const set = (changes: Record<string, string | undefined>) => update({ ...changes, offset: undefined }, true);
  const offset = Number(params.offset) || 0, onPage = (to: number) => update({ offset: String(to) });
  return <>
    <Heading title="Links">{type === "folders" ? `Folders that are public, or that hold files with a public link of their own. Stopping link
      sharing on a folder covers everything inside it. Files that aren't in a folder are under Anyone with the link.`
      : "Each row is the folder or file where the sharing starts. Items inside that have the same access are counted, not listed."}</Heading>
    <div className="mb-3 flex"><SearchBox value={search} placeholder="Search by folder or file name" onSearch={(text) => set({ search: text || undefined })} /></div>
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <Tabs label="Link type" value={type} options={[["anyone", "Anyone with the link"], ["folders", "Folders with public files"],
        ["domain", "Whole organizations"]]} onChange={(value) => set({ type: value === "anyone" ? undefined : value })} />
      {type !== "folders" && <Toggle on={params.role === "writer"} onChange={(on) => set({ role: on ? "writer" : undefined })}>Can edit</Toggle>}
      <Toggle on={mine} onChange={(on) => set({ mine: on ? "1" : undefined })}>Owned by me</Toggle>
      {type === "anyone" && <Toggle on={kept} onChange={(on) => set({ kept: on ? "1" : undefined })}>Public on purpose</Toggle>}
    </div>
    {type === "folders" ? <PublicFolders query={{ owned_only: mine, search }} offset={offset} onPage={onPage} />
      : <ShareList key={type} path="/links" query={{ type, role: params.role, owned_only: mine, search, ...(type === "anyone" && { kept: String(kept) }) }} offset={offset}
        onPage={onPage} pick={type === "anyone"} empty={search ? "No links match your search." : kept ? "Nothing is marked as public on purpose." : "No links like this."} />}
  </>;
}
