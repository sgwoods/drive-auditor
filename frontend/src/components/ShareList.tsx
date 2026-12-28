import { ChevronRight, Wrench } from "lucide-react";
import type { Page, Params, Share } from "../api/client";
import { useChange, useData, useShared } from "../lib/data";
import { folderOf, plural, roleText, who } from "../lib/format";
import { href } from "../lib/route";
import { FileIcon } from "./FileIcon";
import { HoverCard } from "./HoverCard";
import { Planned } from "./Planned";
import { Button, Card, Loaded, Message, PAGE_SIZE, Pager, RiskBadge } from "./ui";

/** Shares grouped by the folder or file they start from, so one change covers each row. */
export function ShareList({ path, query, offset = 0, onPage, limit = PAGE_SIZE, onePerson = false, empty }: {
  path: "/links" | "/shares"; query: Params; offset?: number; onPage?: (offset: number) => void; limit?: number;
  onePerson?: boolean; empty: string;
}) {
  const { openFile } = useShared();
  const change = useChange();
  const state = useData<Page<Share>>(path, { ...query, limit, offset });
  return <Card className="overflow-hidden">
    <Loaded state={state}>
      {!state.data?.items.length ? <Message title={empty} /> : <ul>
        {state.data.items.map((share) => <li key={`${share.source_id} ${share.permission_id}`}
          className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-3 last:border-0">
          <RiskBadge value={share.max_risk} />
          <HoverCard id={share.source_id} className="min-w-0 flex-1 basis-64">
            <div className="flex items-center gap-2">
              <FileIcon mime={share.mime_type} />
              <button type="button" onClick={() => openFile(share.source_id)} title={share.name}
                className="truncate text-left font-medium hover:underline">{share.name}</button>
            </div>
            <p className="truncate text-xs text-soft" title={share.path}>{folderOf(share.path)}
              {!share.owned_by_me && `, owned by ${share.owner_email ?? "a shared drive"}`}</p>
          </HoverCard>
          <div className="basis-44">
            <p className={share.type === "anyone" && share.role === "writer" ? "font-medium text-high" : ""}>
              {share.closed ? (onePerson ? "Account closed" : `${who(share)}, account closed`)
                : onePerson ? roleText[share.role].replace(/^./, (first) => first.toUpperCase())
                : share.type === "anyone" ? `Anyone ${roleText[share.role]}` : `${who(share)} ${roleText[share.role]}`}</p>
            {share.findable && <p className="text-xs text-mid">Can be found by searching</p>}
            {!share.can_share && <p className="text-xs text-soft">You can't change this sharing</p>}
          </div>
          <div className="basis-32 text-right">
            {share.item_count > 1 ? <a className="inline-flex items-center text-accent hover:underline"
              href={href("files", { source_id: share.source_id, permission_id: share.permission_id, source_name: share.name })}>
              {plural(share.item_count, "item")}<ChevronRight size={14} /></a> : <span className="text-soft">Only this</span>}
          </div>
          <span className="w-8">{share.can_share && <Planned action={share.type === "anyone" ? "stopLink" : "removePerson"} iconOnly />}</span>
          <Button kind={share.on_fix_list ? "quiet" : "plain"} disabled={share.on_fix_list}
            onClick={() => change("/fix-list", "POST", { items: [{ kind: "file", value: share.source_id }] },
              `Added "${share.name}" to your fix list.`)}>
            <Wrench size={14} />{share.on_fix_list ? "On fix list" : "Add to fix list"}</Button>
        </li>)}
      </ul>}
      {onPage && <Pager total={state.data?.total ?? 0} offset={offset} onChange={onPage} />}
    </Loaded>
  </Card>;
}
