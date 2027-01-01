import type { FileDetail } from "../api/client";
import { FileTable } from "../components/FileTable";
import { FolderTree } from "../components/FolderTree";
import { ActionButton, Planned } from "../components/Actions";
import { FolderNames, NamesLink } from "../components/FolderNames";
import { LooseGroups } from "../components/LooseGroups";
import { Button, Card, Heading, SearchBox, Toggle } from "../components/ui";
import { useData, useShared } from "../lib/data";
import { NO_FOLDER, NO_FOLDER_WHY, OUTSIDE, OUTSIDE_WHY } from "../lib/format";
import { newName } from "../lib/moves";
import { useRoute } from "../lib/route";

const SECTIONS: Record<string, string> = {
  root: "My Drive", "~shared": "Shared with me", "~drives": "Shared drives", "~orphaned": NO_FOLDER, "~outside": OUTSIDE,
};

export function Folders() {
  const { params, update } = useRoute();
  const { openFile } = useShared();
  const current = params.folder || "root";
  const isSection = current in SECTIONS;
  const detail = useData<FileDetail>(isSection ? null : `/files/${encodeURIComponent(current)}`);
  const folder = !isSection && detail.data?.id === current ? detail.data : undefined;
  const trail = folder?.breadcrumbs ?? [];
  // A search looks through every subfolder, as in Drive.
  const everything = params.all === "1" || Boolean(params.search);
  const open = (id: string) => update({ folder: id, offset: undefined, search: undefined });
  if (params.names) return <FolderNames onClose={() => update({ names: undefined })} />;
  return <>
    <Heading title="Folders">The number beside a folder is how many items inside it are open to anyone with the link.</Heading>
    <div className="grid items-start gap-4 lg:grid-cols-[17rem_minmax(0,1fr)]">
      <Card className="max-h-80 overflow-y-auto p-2 lg:sticky lg:top-6 lg:max-h-[calc(100dvh-9rem)]">
        <FolderTree current={current} trail={trail.map((crumb) => crumb.id)} onOpen={open} /></Card>
      <div className="min-w-0">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <nav aria-label="Folder path" className="flex min-w-0 flex-wrap items-center gap-1 text-soft">
            {trail.map((crumb) => <span key={crumb.id}><button type="button" className="hover:underline"
              onClick={() => open(crumb.id)}>{crumb.name}</button> /</span>)}
            <strong className="text-ink">{SECTIONS[current] ?? folder?.name ?? "…"}</strong></nav>
          {folder && <span className="ml-auto flex flex-wrap gap-2"><Planned action="matchFolder" label="Match everything inside" />
            {folder.owned_by_me ? <ActionButton action="move" request={{ action: "move", file_ids: [folder.id] }} />
              : <ActionButton action="moveOut" request={{ action: "move", file_ids: [folder.id], to_new: newName(folder.name) }} />}
            <Button onClick={() => openFile(folder.id)}>Folder sharing</Button></span>}
        </div>
        {current === "root" && !params.search && <NamesLink onOpen={() => update({ names: "1" })} />}
        {current === "~outside" && <p className="mb-3 max-w-prose text-soft">{OUTSIDE_WHY}</p>}
        {current === "~orphaned" && <div className="mb-3 space-y-2"><p className="max-w-prose text-soft">{NO_FOLDER_WHY}</p><LooseGroups /><ActionButton action="gather" request={{ action: "gather" }} /></div>}
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <SearchBox value={params.search ?? ""} placeholder="Search in this folder and its subfolders"
            onSearch={(search) => update({ search, offset: undefined }, true)} />
          {!params.search && <Toggle on={everything} onChange={(on) => update({ all: on ? "1" : undefined, offset: undefined }, true)}>
            Include subfolders</Toggle>}
        </div>
        <FileTable query={{ [everything ? "under" : "parent_id"]: current, search: params.search }} showFolder={everything}
          sort={{ by: params.sort ?? "name", descending: params.down === "1" }} offset={Number(params.offset) || 0}
          onSort={(sort) => update({ sort: sort.by, down: sort.descending ? "1" : undefined, offset: undefined }, true)}
          onPage={(offset) => update({ offset: String(offset) })} onOpenFolder={open}
          empty={params.search ? "Nothing here matches this search." : "This folder is empty."} />
      </div>
    </div>
  </>;
}
