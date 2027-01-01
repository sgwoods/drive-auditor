import { useState } from "react";
import { api, type AlteredDate, type AlteredDates } from "../api/client";
import { useData, useShared } from "../lib/data";
import { count, date, DATE_FROM, folderOf, pathTitle, plural } from "../lib/format";
import { useTask } from "./Account";
import { DriveName } from "./SavedCopy";
import { Button, Card, Heading, Loaded, Message, PAGE_SIZE, Pager, Tabs } from "./ui";

const KINDS = { file: "Files", google: "Docs, Sheets and Slides", folder: "Folders" };
type Group = "known" | "guess" | "none";
const groupOf = (item: AlteredDate): Group => !item.old ? "none" : item.source === "created" ? "guess" : "known";

/** One line on the History page, only while something shows the day of a change. */
export function OldDatesLink({ onOpen }: { onOpen: () => void }) {
  const { data } = useData<AlteredDates>("/dates");
  if (!data || (!data.items.length && !data.unsynced)) return null;
  return <p className="mb-3 flex flex-wrap items-center gap-2 rounded-md bg-mid-bg px-3 py-2 text-mid"><span className="min-w-0 flex-1 basis-60">
    {data.items.length ? `${plural(data.items.length, "item")} of yours ${data.items.length === 1 ? "shows" : "show"} the day of a sharing change as the modified date.` : "Some modified dates may have changed since your last sync."}</span>
    <Button onClick={onOpen}>Put old dates back</Button></p>;
}

export function OldDates({ onClose }: { onClose: () => void }) {
  const { profile, propose, notify, refresh } = useShared();
  const state = useData<AlteredDates>("/dates");
  const [group, setGroup] = useState<Group>("known"), [picked, setKind] = useState<AlteredDate["kind"]>(), [offset, setOffset] = useState(0);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const { task, follow } = useTask((ended) => {
    notify(ended.status === "failed" ? ended.message : "Finished looking for old dates.", ended.status === "failed");
    refresh();
  });
  const all = state.data?.items ?? [];
  const inGroup = all.filter((item) => groupOf(item) === group);
  // Until a kind is picked, show the first that has something.
  const kind = picked ?? (Object.keys(KINDS) as AlteredDate["kind"][]).find((one) => inGroup.some((item) => item.kind === one)) ?? "file";
  const items = inGroup.filter((item) => item.kind === kind);
  const chosen = items.filter((item) => ticked.has(item.id));
  const show = (change: () => void) => { change(); setOffset(0); setTicked(new Set()); };
  async function look() {
    try {
      follow((await api<{ task_id: string }>("/dates/look", { method: "POST", profile })).task_id);
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  const number = (which: Group) => count(all.filter((item) => groupOf(item) === which).length);
  return <>
    <Heading title="Put old dates back">When someone is removed, a link is closed or something is moved, Google can set its modified date to that day. These items still show the time of a change made here. Anything edited since isn't
      listed. Nothing changes until you confirm a preview.</Heading>
    <div className="mb-3 flex flex-wrap items-center gap-2"><Button onClick={onClose}>Back to History</Button>
      <Button disabled={Boolean(task)} onClick={() => void look()}>{task ? task.total ? `Asked about ${count(task.count)} of ${count(task.total)}…` : "Looking…" : state.data?.looked ? "Look again for old dates" : "Look for old dates"}</Button>
      <span className="text-xs text-soft">This only reads: dates saved from your backups, and Google's version history for documents. Press Update first, so the list is complete.</span></div>
    {Boolean(state.data?.unsynced) && <p className="mb-3 rounded-md bg-mid-bg p-3 text-mid">{plural(state.data!.unsynced, "item")} changed after your last sync. Press Update to see whether {state.data!.unsynced === 1 ? "its date" : "their dates"} changed too.</p>}
    <div className="mb-3 flex flex-wrap gap-3">
      <Tabs label="Which dates" value={group} options={[["known", `Old date found (${number("known")})`], ["guess", `Only a guess (${number("guess")})`], ["none", `No old date (${number("none")})`]]} onChange={(value) => show(() => setGroup(value as Group))} />
      <Tabs label="What kind" value={kind} options={Object.entries(KINDS).map(([key, label]) => [key, `${label} (${count(inGroup.filter((item) => item.kind === key).length)})`] as [string, string])} onChange={(value) => show(() => setKind(value as AlteredDate["kind"]))} /></div>
    {group === "guess" && <p className="mb-3 rounded-md bg-mid-bg p-3 text-mid">No old date was found for these. The guess is the day each was created or uploaded, which may not be when it was last edited.</p>}
    {group !== "none" && items.length > 0 && <div className="mb-3 flex flex-wrap items-center gap-2">
      <Button onClick={() => setTicked(chosen.length ? new Set() : new Set(items.slice(0, 5000).map((item) => item.id)))}>{chosen.length ? "Clear ticks" : `Tick all ${count(Math.min(items.length, 5000))}`}</Button>
      <Button kind="main" disabled={!chosen.length} onClick={() => propose({ action: "restore_dates", file_ids: chosen.map((item) => item.id), ...(group === "guess" ? { guesses: true } : {}) })}>Put {plural(chosen.length, "date")} back…</Button>
      <span className="text-soft">Try one that doesn't matter first, in each of the three kinds, then check it in Drive.</span></div>}
    <Card className="overflow-hidden"><Loaded state={state}>
      {!items.length ? <Message title="Nothing here" />
        : <ul>{items.slice(offset, offset + PAGE_SIZE).map((item) => <li key={item.id} className="flex items-start gap-3 border-b border-line px-4 py-2 last:border-0">
          {group !== "none" && <input type="checkbox" className="mt-1" aria-label={`Choose ${item.name}`} checked={ticked.has(item.id)}
            onChange={() => setTicked((now) => { const next = new Set(now); if (!next.delete(item.id)) next.add(item.id); return next; })} />}
          <div className="min-w-0 flex-1 [overflow-wrap:anywhere]"><p><DriveName id={item.id} name={item.name} /> <span className="text-soft" title={pathTitle(item.path)}>in {folderOf(item.path)}</span></p>
            <p className="text-xs text-soft">Now {date(item.altered)}{item.old && <>, before <strong className="text-ink">{date(item.old)}</strong> ({DATE_FROM[item.source!]})</>}</p></div></li>)}</ul>}
      <Pager total={items.length} offset={offset} onChange={setOffset} /></Loaded></Card>
    {Boolean(state.data?.others) && <p className="mt-3 max-w-prose text-soft">{plural(state.data!.others, "more item")} {state.data!.others === 1 ? "belongs" : "belong"} to someone else, so {state.data!.others === 1 ? "its date is" : "their dates are"} left alone.</p>}
  </>;
}
