import { useState } from "react";
import type { FileDetail } from "../api/client";
import { useChange, useShared, useUntick } from "../lib/data";
import { count, date, plural, roleText, who } from "../lib/format";
import { href } from "../lib/route";
import { ActionButton } from "./Actions";
import { LEVELS } from "./PeopleBar";
import { Button } from "./ui";

const MOST = 200; // As many addresses as one change takes.

/** Who can open a file or folder, with ticks to act on several people at once. The owner and your own addresses have no tick. */
export function Sharing({ file }: { file: FileDetail }) {
  const { openFile } = useShared();
  const change = useChange();
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  useUntick((done) => { if (done.includes(file.id)) setTicked(new Set()); });
  const tickable = file.permissions.filter((p) => p.email && p.role !== "owner" && !p.mine);
  const chosen = tickable.filter((p) => ticked.has(p.email!)), all = tickable.slice(0, MOST);
  const tick = (email: string, on: boolean) => setTicked((old) => { const next = new Set(old); if (on) next.add(email); else next.delete(email); return next; });
  const emails = chosen.map((p) => p.email!), canLower = chosen.filter((p) => !p.closed && p.role !== "reader").map((p) => p.email!);
  const folders = [...new Set(chosen.flatMap((p) => p.source_id && p.source_id !== file.id ? [p.source_name] : []))];
  const mayChange = file.owned_by_me && file.can_share;
  return <>
    {tickable.length > 1 && <div role="group" aria-label="Selected people" className="mb-1 rounded-md bg-paper p-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="mr-auto flex items-center gap-3"><input type="checkbox" checked={all.every((p) => ticked.has(p.email!))}
          ref={(box) => { if (box) box.indeterminate = chosen.length > 0 && chosen.length < all.length; }}
          onChange={(event) => setTicked(new Set(event.target.checked ? all.map((p) => p.email!) : []))} />
          {chosen.length ? `${count(chosen.length)} selected` : "Select everyone named"}</label>
        {chosen.length > 0 && <>
          {mayChange && chosen.length <= MOST && <><ActionButton action="removePerson" request={{ action: "remove", emails, file_ids: [file.id] }} />
            {canLower.length > 0 && <ActionButton action="changeRole" label="Lower to viewing" request={{ action: "change_role", new_role: "reader", emails: canLower, file_ids: [file.id] }} />}</>}
          <select aria-label="Set trust for everyone selected" value="" className="rounded-md border border-line bg-card px-2 py-1.5" onChange={async (event) => {
            const level = event.target.value;
            if (await change("/people/many", "PUT", { match_type: "email", values: emails, level }, `${plural(chosen.length, "person", "people")}: ${(LEVELS[level] ?? "no trust level").toLowerCase()}. Nothing changed in Drive.`)) setTicked(new Set());
          }}><option value="">Set trust…</option>{Object.entries(LEVELS).map(([level, label]) => <option key={level} value={level}>{label}</option>)}<option value="none">Not set</option></select>
          <Button kind="quiet" onClick={() => setTicked(new Set())}>Clear</Button></>}
      </div>
      {mayChange && folders.length > 0 && <p className="mt-2 text-xs text-soft">Some of this access comes from {folders.join(", ")}, so it would change there, for
        everything inside. The preview shows what that covers.</p>}
    </div>}
    <ul className="divide-y divide-line">{file.permissions.map((p) => <li key={p.permission_id} className="flex gap-3 py-2.5">
      {tickable.length > 1 && <span className="w-4 shrink-0 pt-0.5">{tickable.includes(p) && <input type="checkbox" aria-label={`Select ${p.email}`}
        checked={ticked.has(p.email!)} onChange={(event) => tick(p.email!, event.target.checked)} />}</span>}
      <div className="min-w-0 flex-1"><div className="flex justify-between gap-3">
        {p.email ? <a className="min-w-0 font-medium [overflow-wrap:anywhere] hover:underline"
          href={href("people", { search: p.email, open: p.email })}>{p.email}</a>
          : <span className="font-medium">{who(p)}</span>}
        <span className="flex shrink-0 items-center gap-2">
          <span className={p.type === "anyone" ? "text-mid" : "text-soft"}>{p.closed ? "account closed" : roleText[p.role]}</span>
          {file.owned_by_me && file.can_share && !p.mine && p.role !== "owner" && <>
            {!p.closed && p.role !== "reader" && <ActionButton action="changeRole" iconOnly request={{ action: "change_role",
              new_role: "reader", file_ids: [file.id], ...(p.type === "anyone" ? { link: true } : { permission_id: p.permission_id }) }} />}
            <ActionButton action={p.type === "anyone" ? "stopLink" : "removePerson"} iconOnly request={{ action: "remove",
              file_ids: [file.id], ...(p.type === "anyone" ? { link: true } : { permission_id: p.permission_id }) }} /></>}</span>
      </div>
      <p className="text-xs text-soft">
        {p.role === "owner" ? "" : p.source_id && p.source_id !== file.id ? <>Comes from{" "}
          <button type="button" className="text-accent hover:underline" onClick={() => openFile(p.source_id!)}>
            {p.source_name}</button></> : "Shared on this item itself"}
        {p.closed && ". Can no longer open it"}{p.mine && p.role !== "owner" && (p.this_account ? ". This is you" : ". Your address, but not the account signed in here")}{p.old && ". You marked this address as no longer used"}{p.external && ". Not marked as trusted"}{p.findable && ". Can be found by searching"}
        {p.expires && `. Ends ${date(p.expires)}`}</p></div>
    </li>)}</ul>
  </>;
}
