import { Check, FolderOpen, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type Ask, type AskItem, type AskState, type ChangeRequest } from "../api/client";
import { ActionButton, type Action } from "../components/Actions";
import { AskCode } from "../components/AskDialog";
import { Button, Card, Heading, Loaded, Message } from "../components/ui";
import { download, readFile, wishText } from "../lib/asks";
import { useChange, useData, useShared } from "../lib/data";
import { date, folderOf, plural } from "../lib/format";

const field = "w-full rounded-md border border-line bg-card px-2.5 py-1.5";
const THEIRS: Record<AskState, string> = { open: "Not decided yet", done: "They say it's done", declined: "They said no", missing: "They can't find it", not_yours: "They say they don't own it", hidden: "They can't check it" };
const MINE: Record<AskState, string> = { open: "Waiting for you", done: "Done", declined: "You said no", missing: "Drive Auditor hasn't seen this in your Drive. Press Update, then look again", not_yours: "You don't own this, so it isn't yours to fix", hidden: "Google doesn't show who can open this" };

/** Accepting is an ordinary change, with the usual preview. The request itself never starts one. */
function fixes(items: AskItem[]): { action: Action; label: string; request: ChangeRequest }[] {
  const groups = new Map<string, AskItem[]>();
  for (const item of items) groups.set(`${item.wish} ${item.who ?? ""}`, [...groups.get(`${item.wish} ${item.who ?? ""}`) ?? [], item]);
  return [...groups.values()].map((group) => {
    const { wish, who } = group[0]!, file_ids = group.map((item) => item.file_id);
    const label = `${wishText(wish, who)}${group.length > 1 ? ` (${group.length})` : ""}…`;
    return wish === "close" ? { action: "stopLink", label, request: { action: "remove", link: true, file_ids } }
      : wish === "view" ? { action: "changeRole", label, request: { action: "change_role", new_role: "reader", emails: [who!], file_ids } }
      : { action: "removePerson", label, request: { action: "remove", emails: [who!], file_ids } };
  });
}

function OpenFile() {
  const { profile, refresh, notify } = useShared();
  const [file, setFile] = useState<File>();
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState<string>();
  const answer = file?.name.endsWith(".daanswer");
  async function open() {
    setProblem(undefined);
    try {
      const found = await api<Ask & { again: boolean }>("/asks/open", { profile, method: "POST", body: { data: await readFile(file!), code } });
      notify(found.again ? "You already had this one, so nothing changed." : answer ? "Their answer is below." : "The request is below. Nothing has changed in Drive.");
      setFile(undefined);
      setCode("");
      refresh();
    } catch (error) {
      setProblem((error as Error).message);
    }
  }
  return <Card className="mb-4 p-4"><form onSubmit={(event) => { event.preventDefault(); void open(); }}><h2 className="font-medium">Open a file someone gave you</h2>
    <p className="mt-1 max-w-[75ch] text-soft">A request ends in .darequest and needs its code. An answer to your own request ends in .daanswer and doesn't.</p>
    <div className="mt-3 flex flex-wrap items-end gap-3">
      <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-line bg-card px-3 py-1.5 font-medium focus-within:outline-2 hover:bg-hover"><FolderOpen size={14} aria-hidden />{file ? file.name : "Choose a file…"}
        <input key={file ? "chosen" : "none"} type="file" accept=".darequest,.daanswer" className="sr-only" onChange={(event) => { setFile(event.target.files?.[0]); setProblem(undefined); }} /></label>
      {file && !answer && <label className="min-w-0 flex-1 basis-64"><span className="mb-1 block">Code</span><input value={code} autoComplete="off" spellCheck={false} maxLength={60} onChange={(event) => setCode(event.target.value)} className={field} /></label>}
      {file && <Button type="submit" kind="main" disabled={!answer && !code.trim()}>Open</Button>}</div>
    {problem && <p role="alert" className="mt-3 rounded-md bg-high-bg p-3 text-high">{problem}</p>}</form></Card>;
}

function Request({ ask }: { ask: Ask }) {
  const { profile, notify, refresh, openFile } = useShared();
  const change = useChange();
  const incoming = ask.direction === "in";
  const [ids, setIds] = useState<Set<number>>(new Set());
  const [note, setNote] = useState(ask.answer ?? "");
  const [code, setCode] = useState<string>();
  const [sure, setSure] = useState(false);
  const waiting = ask.items.filter((item) => item.state === "open");
  const ticked = waiting.filter((item) => ids.has(item.n));
  const done = ask.items.filter((item) => item.state === "done").length;
  const toggle = (n: number) => setIds((before) => { const next = new Set(before); if (!next.delete(n)) next.add(n); return next; });
  const decline = (numbers: number[], declined: boolean) => change(`/asks/${ask.id}/declined`, "PUT", { numbers, declined }, declined ? "Declined. Nothing changed in Drive." : "Back to waiting.").then((ok) => { if (ok) setIds(new Set()); });
  async function save() {
    try {
      const file = await api<{ file_name: string; data: string; code: string | null }>(`/asks/${ask.id}/file`, { profile, method: "POST", body: { note: incoming ? note : "" } });
      download(file.file_name, file.data);
      if (file.code) setCode(file.code);
      else { notify("The answer is in your downloads. Give it to them yourself."); refresh(); }
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  return <Card className="mb-4 overflow-hidden"><section aria-label={`${incoming ? "Request from" : "Request to"} ${ask.person}`}>
    <div className="p-4"><div className="flex items-start justify-between gap-3"><h3 className="font-semibold [overflow-wrap:anywhere]">{incoming ? "From" : "To"} {ask.person}</h3>
      {sure ? <span className="flex gap-2"><Button onClick={() => change(`/asks/${ask.id}`, "DELETE", undefined, "Taken off this list. Nothing changed in Drive.")}>Take it off the list</Button><Button kind="quiet" onClick={() => setSure(false)}>Keep it</Button></span>
        : <Button kind="quiet" aria-label="Take this request off the list" onClick={() => setSure(true)}><Trash2 size={16} /></Button>}</div>
      <p className="text-soft">Made {date(ask.made_at)}. {done} of {plural(ask.items.length, "fix", "fixes")} done{incoming ? "" : ", as of your last sync"}.</p>
      {incoming && <p className="text-soft">The address above comes from the file, so check with them if you weren't expecting it.</p>}
      {ask.note && <blockquote className="mt-2 max-w-[75ch] whitespace-pre-wrap border-l-2 border-line pl-3 [overflow-wrap:anywhere]">{ask.note}</blockquote>}
      {!incoming && ask.answered_at && <p className="mt-2">They answered on {date(ask.answered_at)}.{ask.answer && " "}{ask.answer && <q className=" [overflow-wrap:anywhere]">{ask.answer}</q>}</p>}</div>
    {incoming && waiting.length > 0 && <div className="flex flex-wrap items-center gap-2 border-t border-line bg-paper px-4 py-3">
      <label className="mr-2 inline-flex items-center gap-2"><input type="checkbox" checked={ticked.length === waiting.length} onChange={() => setIds(ticked.length === waiting.length ? new Set() : new Set(waiting.map((item) => item.n)))} />Select all waiting</label>
      {ticked.length ? <>{fixes(ticked).slice(0, 6).map((fix) => <ActionButton key={fix.label} action={fix.action} label={fix.label} request={fix.request} />)}
        {fixes(ticked).length > 6 && <span className="text-soft">Tick fewer to see the other fixes.</span>}
        <Button kind="quiet" onClick={() => decline(ticked.map((item) => item.n), true)}>Decline</Button></> : <span className="text-soft">Tick what you want to decide on. Each fix opens a preview first.</span>}</div>}
    <ul>{ask.items.map((item) => <li key={item.n} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-4 py-2.5">
      {incoming && <input type="checkbox" aria-label={`${wishText(item.wish, item.who)}: ${item.name}`} disabled={item.state !== "open"} checked={item.state === "open" && ids.has(item.n)} onChange={() => toggle(item.n)} />}
      <div className="min-w-0 flex-1 basis-56">{item.known ? <button type="button" className="text-left font-medium hover:underline [overflow-wrap:anywhere]" onClick={() => openFile(item.file_id)}>{item.name}</button>
        : <span className="font-medium [overflow-wrap:anywhere]">{item.name ? `They call it "${item.name}"` : "Something you can't see"}</span>}
        {item.path && <p className="text-xs text-soft [overflow-wrap:anywhere]">{folderOf(item.path)}</p>}<p className="[overflow-wrap:anywhere]">{wishText(item.wish, item.who)}</p></div>
      <div className="basis-52 text-right text-soft">{item.state === "done" ? <p className="inline-flex items-center gap-1 text-accent"><Check size={14} aria-hidden />Done</p>
        : <p>{incoming ? MINE[item.state] : item.state === "missing" ? "You can no longer see it" : item.state === "hidden" ? "Google doesn't show you whether it's done" : "Still open to them, as of your last sync"}</p>}
        {!incoming && item.answer && item.state !== "done" && <p>{THEIRS[item.answer]}</p>}
        {item.state === "declined" && <Button kind="quiet" onClick={() => decline([item.n], false)}>Decide again</Button>}</div></li>)}</ul>
    <div className="border-t border-line p-4">{incoming ? <><label className="block"><span className="mb-1 block font-medium">Tell them how it went</span>
        <textarea rows={2} maxLength={2000} placeholder="A note, if you like" value={note} onChange={(event) => setNote(event.target.value)} className={`${field} max-w-xl placeholder:text-soft`} /></label>
        <Button className="mt-2" onClick={() => void save()}>Save an answer file</Button><p className="mt-1 text-xs text-soft">It says which fixes are done or declined, and your note. It holds no file names, and only their copy of Drive Auditor can open it.</p></>
      : code ? <AskCode code={code} /> : <Button onClick={() => void save()}>Save the file again, with a new code</Button>}</div>
  </section></Card>;
}

export function Requests() {
  const state = useData<Ask[]>("/asks");
  const inbox = state.data?.filter((ask) => ask.direction === "in") ?? [], sent = state.data?.filter((ask) => ask.direction === "out") ?? [];
  return <><Heading title="Requests">Ask someone who also uses Drive Auditor to fix sharing on things they own, or go through what they asked you. Files pass between you by hand. Drive Auditor sends nothing.</Heading>
    <OpenFile />
    <Loaded state={state}>
      {inbox.length > 0 && <><h2 className="mb-2 mt-6 text-base font-semibold">Asked of you</h2>{inbox.map((ask) => <Request key={ask.id} ask={ask} />)}</>}
      {sent.length > 0 && <><h2 className="mb-2 mt-6 text-base font-semibold">You asked</h2>{sent.map((ask) => <Request key={ask.id} ask={ask} />)}</>}
      {!inbox.length && !sent.length && <Card><Message title="No requests yet">To make one, open something another person owns, or tick several on Files, and choose Request a fix.</Message></Card>}</Loaded></>;
}
