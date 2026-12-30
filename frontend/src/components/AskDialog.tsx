import { Copy, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Ask, type AskChoice, type Wish } from "../api/client";
import { download } from "../lib/asks";
import { useShared } from "../lib/data";
import { folderOf, plural } from "../lib/format";
import { href } from "../lib/route";
import { Button, Tabs } from "./ui";

const EDITS = new Set(["writer", "fileOrganizer", "organizer"]);
const field = "w-full rounded-md border border-line bg-card px-2.5 py-1.5";

/** The code for a request that was just saved. It's kept nowhere, so it only shows here. */
export function AskCode({ code }: { code: string }) {
  const { notify } = useShared();
  return <div className="mt-3 rounded-md border border-line bg-paper p-3">
    <p>The file is in your downloads. It only opens with this code:</p>
    <p className="my-2 flex flex-wrap items-center gap-3"><code className="text-base font-semibold [overflow-wrap:anywhere]">{code}</code>
      <Button onClick={() => navigator.clipboard.writeText(code).then(() => notify("Code copied."), () => notify("Couldn't copy it. Select the code instead.", true))}><Copy size={14} />Copy code</Button></p>
    <p className="text-soft">Give them the file one way and the code another, such as the file by AirDrop and the code by phone. The code isn't kept. If you lose it, save the file again
      from <a className="text-accent hover:underline" href={href("requests")}>Requests</a> and you get a new one.</p></div>;
}

/** Choose what to ask an owner to fix, and save it as a protected file. */
export function AskDialog({ ids, onClose }: { ids: string[]; onClose: () => void }) {
  const { profile, refresh } = useShared();
  const panel = useRef<HTMLDialogElement>(null);
  const [choices, setChoices] = useState<AskChoice[]>();
  const [owner, setOwner] = useState<string>();
  const [wishes, setWishes] = useState<Map<string, Wish>>(new Map());
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const [saved, setSaved] = useState<string>();
  useEffect(() => { panel.current?.showModal(); }, []);
  useEffect(() => { api<AskChoice[]>("/asks/options", { profile, method: "POST", body: { ids } }).then((found) => {
    setChoices(found);
    setOwner(found[0]?.owner);
    setWishes(new Map(found.filter((item) => item.link).map((item) => [`${item.id} `, "close"])));
  }, (error: Error) => setProblem(error.message)); }, [profile, ids]);
  const owners = [...new Set(choices?.map((choice) => choice.owner))];
  const shown = choices?.filter((choice) => choice.owner === owner) ?? [];
  const set = (key: string, wish: Wish | "") => setWishes((before) => { const next = new Map(before); if (wish) next.set(key, wish); else next.delete(key); return next; });
  const items = shown.flatMap((choice) => [null, ...choice.people.map((one) => one.email)].flatMap((who) => {
    const wish = wishes.get(`${choice.id} ${who ?? ""}`);
    return wish ? [{ file_id: choice.id, wish, who }] : [];
  }));
  async function save() {
    setBusy(true);
    setProblem(undefined);
    try {
      const made = await api<Ask>("/asks", { profile, method: "POST", body: { owner, note, items } });
      const file = await api<{ file_name: string; data: string; code: string }>(`/asks/${made.id}/file`, { profile, method: "POST", body: {} });
      download(file.file_name, file.data);
      setSaved(file.code);
      refresh();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return <dialog ref={panel} aria-label="Request a fix" onCancel={(event) => { event.preventDefault(); onClose(); }}
    className="m-auto max-h-[90dvh] w-full max-w-2xl rounded-lg border border-line bg-card p-5 text-ink shadow-xl backdrop:bg-black/40">
    <div className="flex items-start justify-between gap-3"><h2 className="text-lg font-semibold">Request a fix</h2>
      <Button kind="quiet" aria-label="Close" className="px-1.5" onClick={onClose}><X size={18} /></Button></div>
    {saved ? <AskCode code={saved} /> : <>
      <p className="mt-2 text-soft">For someone who uses Drive Auditor too. You save a protected file and give it to them yourself. They open it in their own account, and accept or decline
        each fix after seeing a preview. Nothing changes until they do.</p>
      {choices && !choices.length && <p className="mt-3">Nothing here can go in a request. It works for things someone else owns, when Google shows who that is.</p>}
      {choices && choices.length > 0 && <>
        {choices.length < ids.length && <p className="mt-2 text-mid">{plural(ids.length - choices.length, "item")} left out, because you own {ids.length - choices.length === 1 ? "it" : "them"} or Google doesn't show who does.</p>}
        {owners.length > 1 && <div className="mt-3"><p className="mb-1">These have different owners. Make one request for each.</p><Tabs label="Owner" value={owner!} options={owners.map((one) => [one, one])} onChange={setOwner} /></div>}
        <p className="mt-3">For <strong className="[overflow-wrap:anywhere]">{owner}</strong></p>
        <ul className="mt-2 max-h-72 overflow-y-auto rounded-md border border-line">{shown.map((choice) => <li key={choice.id} className="border-b border-line px-3 py-2 last:border-0">
          <p className="font-medium [overflow-wrap:anywhere]">{choice.name}</p>{choice.path && <p className="text-xs text-soft [overflow-wrap:anywhere]">{folderOf(choice.path)}</p>}
          {choice.link && <label className="mt-1 flex items-center gap-2"><input type="checkbox" checked={wishes.has(`${choice.id} `)} onChange={(event) => set(`${choice.id} `, event.target.checked ? "close" : "")} />
            Close the link <span className="text-soft">(anyone with it can {EDITS.has(choice.link) ? "edit" : "open this"})</span></label>}
          {choice.people.map((one) => <label key={one.email} className="mt-1 flex flex-wrap items-center justify-between gap-2"><span className="min-w-0 [overflow-wrap:anywhere]">{one.name ? `${one.name}, ` : ""}{one.email}</span>
            <select aria-label={`${one.email} on ${choice.name}`} className="rounded-md border border-line bg-card px-2 py-1" value={wishes.get(`${choice.id} ${one.email}`) ?? ""}
              onChange={(event) => set(`${choice.id} ${one.email}`, event.target.value as Wish | "")}><option value="">Leave as is</option>{EDITS.has(one.role) && <option value="view">Let them only view</option>}<option value="remove">Remove them</option></select></label>)}
          {!choice.link && !choice.people.length && <p className="text-xs text-soft">{choice.permissions_known ? "Only you and the owner can open this." : "Google doesn't show who can open this, so there's nothing to choose. Ask them in a message."}</p>}</li>)}</ul>
        <label className="mt-3 block"><span className="mb-1 block font-medium">Note to them (optional)</span><textarea rows={3} maxLength={2000} value={note} onChange={(event) => setNote(event.target.value)} className={field} /></label></>}
      {problem && <p role="alert" className="mt-3 rounded-md bg-high-bg p-3 text-high">{problem}</p>}
      <div className="mt-4 flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button>
        <Button kind="main" disabled={busy || !items.length || items.length > 500} onClick={() => void save()}>{items.length ? `Save a request with ${plural(items.length, "fix", "fixes")}` : "Choose what to ask for"}</Button></div></>}
    {saved && <div className="mt-4 flex justify-end"><Button kind="main" onClick={onClose}>Done</Button></div>}
  </dialog>;
}
