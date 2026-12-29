import { Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { Group, OldAccount } from "../api/client";
import { ActionButton } from "../components/Actions";
import { PeopleFinder } from "../components/PeopleFinder";
import { Button, Card, Heading, Loaded, Message } from "../components/ui";
import { useChange, useData } from "../lib/data";
import { count, date, plural } from "../lib/format";
import { href } from "../lib/route";

function Step({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return <li className="min-w-0 flex-1 basis-56"><p className="text-xs font-medium text-soft">{title}</p>
    <p className="mt-0.5">{children}</p>{action && <div className="mt-2">{action}</div>}</li>;
}

function Account({ account }: { account: OldAccount }) {
  const change = useChange();
  const { email, name, owned, copied, can_open, stuck, closed_at } = account;
  const [closed, setClosed] = useState(Boolean(closed_at));  // Ticks at once, before the list reloads.
  const left = owned - copied, removable = can_open - stuck;
  const query = `?email=${encodeURIComponent(email)}`;
  return <li className="border-b border-line px-4 py-4 last:border-0">
    <div className="flex items-start gap-3"><div className="min-w-0 flex-1"><p className="font-medium [overflow-wrap:anywhere]">{name ?? email}</p>
      {name && <p className="text-xs text-soft [overflow-wrap:anywhere]">{email}</p>}</div>
      <Button kind="quiet" aria-label={`Take ${email} off the list`} className="px-1.5"
        onClick={() => change(`/old-accounts${query}`, "DELETE", undefined, `Took ${email} off the list.`)}><Trash2 size={16} /></Button></div>
    <ol className="mt-3 flex flex-wrap gap-x-6 gap-y-4">
      <Step title="1. Copy what they own" action={left > 0 && <ActionButton action="ownCopy" label={`Copy ${plural(left, "file")}`}
        request={{ action: "copy", emails: [email] }} />}>
        {!owned ? "They own no files you can see." : <><a className="text-accent hover:underline" href={href("files", { search: `owner:${email}` })}>
          {count(copied)} of {plural(owned, "file")}</a> copied</>}</Step>
      <Step title="2. Remove their access" action={removable > 0 && <ActionButton action="removeEverywhere" request={{ action: "remove", emails: [email] }} />}>
        {!can_open ? "They aren't named on any other files." : <><a className="text-accent hover:underline" href={href("people", { search: email, open: email })}>
          {plural(can_open, "file")}</a> still open to them{stuck > 0 && `. Google won't let you change ${count(stuck)} of these`}</>}</Step>
      <Step title="3. Close the account"><label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={closed}
        onChange={async ({ target: { checked } }) => {
          setClosed(checked);
          if (!await change(`/old-accounts${query}`, "PATCH", { closed: checked },
            checked ? `Marked ${email} as closed.` : `${email} is no longer marked as closed.`)) setClosed(!checked);
        }} />
        <span>{closed_at ? `You marked it closed on ${date(closed_at)}` : "I've checked that it's closed"}</span></label></Step>
    </ol>
    {Boolean(closed_at) && left > 0 && <p className="mt-3 rounded-md bg-mid-bg p-2 text-xs text-mid">{plural(left, "file")} they own
      {left === 1 ? " has" : " have"} no copy yet. Google deletes an account's files with the account.</p>}
    <input defaultValue={account.note} placeholder="Add a note" aria-label={`Note about ${email}`} maxLength={500}
      onBlur={(event) => event.target.value !== account.note && change(`/old-accounts${query}`, "PATCH", { note: event.target.value }, "Note saved.")}
      onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
      className="mt-3 w-full max-w-xl rounded-md border border-line bg-card px-2 py-1.5 placeholder:text-soft" />
  </li>;
}

export function OldAccounts() {
  const change = useChange();
  const [text, setText] = useState("");
  const state = useData<OldAccount[]>("/old-accounts");
  const groups = (useData<Group[]>("/groups").data ?? []).filter((group) => group.member_count);
  const emails = state.data?.map((account) => account.email) ?? [];
  const add = (body: { emails?: string[]; group?: string }, name: string) =>
    change("/old-accounts", "POST", body, `Added ${name}.`).then(() => setText(""));
  return <>
    <Heading title="Old accounts">Accounts nobody should be using any more. Save copies of what they own, take away their access, then
      close them. This list stays on your Mac, and Drive Auditor never closes an account itself.</Heading>
    <div className="mb-4 flex flex-wrap items-start gap-3"><div className="min-w-0 flex-1 basis-72">
      <PeopleFinder chosen={emails} text={text} onText={setText} onAdd={([email]) => void add({ emails: [email!] }, email!)} /></div>
      {groups.length > 0 && <select aria-label="Add everyone in a group" value="" className="rounded-md border border-line bg-card px-2 py-1.5"
        onChange={(event) => void add({ group: event.target.value }, event.target.value)}>
        <option value="">Add a whole group…</option>{groups.map((group) => <option key={group.id}>{group.name}</option>)}</select>}</div>
    <Card className="overflow-hidden"><Loaded state={state}>{!state.data?.length
      ? <Message title="No old accounts yet">Find someone above. All of their linked addresses are added.</Message>
      : <ul>{state.data.map((account) => <Account key={account.email} account={account} />)}</ul>}</Loaded></Card>
    <p className="mt-4 max-w-3xl text-soft">Google's page on{" "}<a className="text-accent hover:underline" target="_blank" rel="noreferrer noopener"
      href="https://support.google.com/accounts/troubleshooter/6357590">an account someone can no longer use</a> covers closing it for them. The counts come
      from your last sync, and only cover files you can see.</p>
  </>;
}
