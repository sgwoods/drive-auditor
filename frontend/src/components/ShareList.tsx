import { ChevronRight, Wrench } from "lucide-react";
import { useState } from "react";
import type { Page, Params, Share } from "../api/client";
import { useChange, useData } from "../lib/data";
import { folderOf, pathTitle, plural, roleText, who, yourAccess } from "../lib/format";
import { href } from "../lib/route";
import { FolderContents, ItemName, Owner } from "./FolderContents";
import { HoverCard } from "./HoverCard";
import { ActionButton } from "./Actions";
import { Picking, usePicked } from "../lib/picks";
import type { Whose } from "./BulkActions";
import { PickBar } from "./PickBar";
import { Button, Card, Loaded, Message, PAGE_SIZE, Pager, RiskBadge } from "./ui";

/** Shares grouped by the folder or file they start from, so one change covers each row. */
export function ShareList({ path, query, offset = 0, onPage, limit = PAGE_SIZE, onePerson = false, pick = false, whose, skipOwners, empty }: {
  path: "/links" | "/shares"; query: Params; offset?: number; onPage?: (offset: number) => void; limit?: number;
  onePerson?: boolean; /** Offer ticks. */ pick?: boolean; /** The person or domain this list is about. */ whose?: Whose; skipOwners?: string[]; empty: string;
}) {
  const [open, setOpen] = useState<string>();
  const change = useChange();
  const state = useData<Page<Share>>(path, { ...query, limit, offset });
  const picked = usePicked(query, state.data?.total, state.search ?? "");
  return <Card className="overflow-hidden">
    {pick && state.data && <PickBar<Share> shown={state.data.items.map((share) => share.source_id)} path={path} query={query} total={state.data.total} idOf={(share) => share.source_id}
      noun={whose ? "place" : "link"} whose={whose} skipOwners={skipOwners} picked={picked} kept={query.kept === "true"} />}
    <Loaded state={state}>
      {!state.data?.items.length ? <Message title={empty} /> : <ul>
        {state.data.items.map((share) => { const key = `${share.source_id} ${share.permission_id}`; return <li key={key}
          className="border-b border-line last:border-0"><div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          {pick && <input type="checkbox" aria-label={`Select ${share.name}`} checked={picked.ids.has(share.source_id)}
            onChange={() => picked.toggle(share.source_id)} />}
          <RiskBadge value={share.max_risk} />
          <HoverCard id={share.source_id} className="min-w-0 flex-1 basis-64">
            <ItemName id={share.source_id} name={share.name} mime={share.mime_type} isFolder={share.is_folder}
              open={open === key} onToggle={() => setOpen(open === key ? undefined : key)} />
            <p className="truncate text-xs text-soft" title={pathTitle(share.path)}>{folderOf(share.path)}</p>
            {share.inside && <p className="text-xs text-soft">Something inside matches your search</p>}
            <Owner mine={share.owned_by_me} email={share.owner_email} />
          </HoverCard>
          <div className="basis-44">
            <p className={share.type === "anyone" && share.role === "writer" ? "font-medium text-high" : ""}>
              {share.closed ? (onePerson ? "Account closed" : `${who(share)}, account closed`)
                : onePerson ? roleText[share.role].replace(/^./, (first) => first.toUpperCase())
                : share.type === "anyone" ? `Anyone ${roleText[share.role]}` : `${who(share)} ${roleText[share.role]}`}</p>
            <p className="text-xs text-soft">{yourAccess(share.my_access)}</p>
            {share.findable && <p className="text-xs text-mid">Can be found by searching</p>}
            {share.old && <p className="text-xs text-mid">Address no longer used</p>}
            {share.kept && <p className="text-xs text-accent">Public on purpose</p>}
            {!share.can_share && <p className="text-xs text-soft">You can't change this sharing</p>}
          </div>
          <div className="basis-32 text-right">
            {share.item_count > 1 ? <a className="inline-flex items-center text-accent hover:underline"
              href={href("files", { source_id: share.source_id, permission_id: share.permission_id, source_name: share.name })}>
              {plural(share.item_count, "item")}<ChevronRight size={14} /></a> : <span className="text-soft">Only this</span>}
          </div>
          <span className="flex min-w-8 justify-end gap-1">{share.my_access.can_add && <ActionButton iconOnly action="addMe" request={{ action: "add_me", file_ids: [share.source_id] }} />}
            {share.can_share && <ActionButton iconOnly
            action={share.type === "anyone" ? "stopLink" : "removePerson"} request={{ action: "remove", file_ids: [share.source_id],
              ...(share.type === "anyone" ? { link: true } : { permission_id: share.permission_id }) }} />}</span>
          <Button kind={share.on_fix_list ? "quiet" : "plain"} disabled={share.on_fix_list}
            onClick={() => change("/fix-list", "POST", { items: [{ kind: "file", value: share.source_id }] },
              `Added "${share.name}" to your fix list.`)}>
            <Wrench size={14} />{share.on_fix_list ? "On fix list" : "Add to fix list"}</Button></div>
          {open === key && <div className="px-4 pb-3 pl-8">{pick ? <Picking picked={picked} id={share.source_id}><FolderContents id={share.source_id} name={share.name} /></Picking>
            : <FolderContents id={share.source_id} name={share.name} />}</div>}
        </li>; })}
      </ul>}
      {onPage && <Pager total={state.data?.total ?? 0} offset={offset} onChange={onPage} />}
    </Loaded>
  </Card>;
}
