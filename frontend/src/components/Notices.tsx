import { DriveName } from "./SavedCopy";
import { useState } from "react";
import type { Notice, Page } from "../api/client";
import { useChange, useData, useShared } from "../lib/data";
import { count, date, folderOf, plural } from "../lib/format";
import { Flag } from "./Flag";
import { inDrive } from "./SavedCopy";
import { Button, Card } from "./ui";

const what: Record<Notice["kind"], string> = {
  lost: "You can't open this any more, or its owner deleted it",
  public_edit: "Anyone with the link can now edit this",
  public: "Anyone with the link can now open this",
  original: "The original changed after you copied it",
};

/** What syncs found since you last cleared the list. Nothing shows when there is nothing to say. */
export function Notices() {
  const { openFile } = useShared();
  const change = useChange();
  const [all, setAll] = useState(false);
  const { data } = useData<Page<Notice>>("/notices", { limit: all ? 200 : 6 });
  if (!data?.total) return null;
  return <section className="mb-6">
    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-base font-semibold">Changed in Drive since you last cleared this list</h2>
      <Button kind="quiet" onClick={() => void change(`/notices?up_to=${encodeURIComponent(data.items[0]!.found_at)}`, "DELETE", undefined)}>Clear the list</Button></div>
    <Card className="overflow-hidden"><ul>{data.items.map((item) => <li key={`${item.kind} ${item.id}`}
      className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-line px-4 py-2.5 last:border-0">
      <div className="min-w-0 flex-1 basis-72">
        {item.there && <span className="float-right"><Flag id={item.id} /></span>}
        {item.there ? <button type="button" className="text-left font-medium hover:underline [overflow-wrap:anywhere]" onClick={() => openFile(item.id)}>{item.name}</button>
          : <span className="[overflow-wrap:anywhere]"><DriveName id={item.id} name={item.name} /></span>}
        <p className={item.kind === "public_edit" ? "text-high" : item.kind === "original" ? "text-soft" : "text-mid"}>{what[item.kind]}
          {item.inside > 0 && `, along with ${plural(item.inside, "item")} inside it`}</p>
        <p className="text-xs text-soft [overflow-wrap:anywhere]">{item.path && `In ${folderOf(item.path)}`}{(item.kind === "lost" || item.kind === "original") && item.owner && `. Owned by ${item.owner}`}
          {item.copy_id && <>. <a className="text-accent hover:underline" href={inDrive(item.copy_id)} target="_blank" rel="noreferrer noopener">Open your copy</a></>}</p></div>
      <span className="shrink-0 text-xs text-soft">Found {date(item.found_at)}</span></li>)}</ul>
      {data.total > data.items.length && (all ? <p className="border-t border-line px-4 py-2 text-soft">And {count(data.total - data.items.length)} more. Clear the list to start fresh.</p>
        : <Button kind="quiet" className="m-2" onClick={() => setAll(true)}>Show all {count(data.total)}</Button>)}</Card>
  </section>;
}
