import { Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { AtDomain, Group, OldAccount, Page, Person } from "../api/client";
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
  const done = account.personal ? "closed" : "done";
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
          {plural(can_open, "file")}</a> still open to them{stuck > 0 && `. ${count(stuck)} of these are other people's, or in folders other people own, so only they can change that`}</>}</Step>
      <Step title={account.personal ? "3. Close the account" : "3. Finish"}>
        {!account.personal && <span className="mb-1 block text-xs text-soft">Whoever runs {email.split("@")[1]} controls this account, so there may be nothing for you to close.</span>}
        <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={closed}
        onChange={async ({ target: { checked } }) => {
          setClosed(checked);
          if (!await change(`/old-accounts${query}`, "PATCH", { closed: checked },
            checked ? `Marked ${email} as ${done}.` : `${email} is no longer marked as ${done}.`)) setClosed(!checked);
        }} />
        <span>{closed_at ? `You marked it ${done} on ${date(closed_at)}` : account.personal ? "I've checked that it's closed" : "I'm done with this one"}</span></label></Step>
    </ol>
    {Boolean(closed_at) && left > 0 && <p className="mt-3 rounded-md bg-mid-bg p-2 text-xs text-mid">{plural(left, "file")} they own
      {left === 1 ? " has" : " have"} no copy yet. {account.personal ? "Google deletes an account's files with the account." : "They could disappear if the account is deleted."}</p>}
    <input defaultValue={account.note} placeholder="Add a note" aria-label={`Note about ${email}`} maxLength={500}
      onBlur={(event) => event.target.value !== account.note && change(`/old-accounts${query}`, "PATCH", { note: event.target.value }, "Note saved.")}
      onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
      className="mt-3 w-full max-w-xl rounded-md border border-line bg-card px-2 py-1.5 placeholder:text-soft" />
  </li>;
}

/** Everyone at one domain, to tick the ones who have left. Google doesn't say who has. */
function ByDomain() {
  const change = useChange();
  const [domain, setDomain] = useState("");
  const [ticked, setTicked] = useState<string[]>([]);
  const domains = useData<Page<Person>>("/people", { group_by: "domain", limit: 200 }).data?.items ?? [];
  const state = useData<AtDomain[]>(domain ? `/old-accounts/at/${encodeURIComponent(domain)}` : null);
  const people = domain ? state.data ?? [] : [];
  return <Card className="mb-4 p-4"><label className="flex flex-wrap items-center gap-2">Pick out former addresses at
    <select value={domain} onChange={(event) => { setDomain(event.target.value); setTicked([]); }} className="max-w-full rounded-md border border-line bg-card px-2 py-1.5">
      <option value="">Choose a domain…</option>{domains.map((item) => <option key={item.value}>{item.value}</option>)}</select></label>
    {people.length > 0 && <><ul className="mt-3 max-h-80 overflow-y-auto rounded-md border border-line">{people.map((person) => <li key={person.email}
      className="border-b border-line last:border-0"><label className="flex items-center gap-3 px-3 py-1.5">
        <input type="checkbox" disabled={person.listed} checked={person.listed || ticked.includes(person.email)}
          onChange={(event) => setTicked(event.target.checked ? [...ticked, person.email] : ticked.filter((email) => email !== person.email))} />
        <span className="min-w-0 flex-1"><span className="block truncate">{person.name ?? person.email}</span>
          {person.name && <span className="block truncate text-xs text-soft">{person.email}</span>}</span>
        <span className="text-xs text-soft">{person.listed ? "On the list" : plural(person.file_count, "file")}</span></label></li>)}</ul>
      <Button kind="main" className="mt-3" disabled={!ticked.length || ticked.length > 200} onClick={async () => {
        if (await change("/old-accounts", "POST", { emails: ticked, exact: true }, `Added ${plural(ticked.length, "address", "addresses")}.`)) setTicked([]);
      }}>{ticked.length ? `Add ${plural(ticked.length, "address", "addresses")}` : "Add"}</Button></>}
    {domain && state.data?.length === 0 && <p className="mt-3 text-soft">Nobody at {domain} is on your files by name.</p>}
  </Card>;
}

export function OldAccounts() {
  const change = useChange();
  const [text, setText] = useState("");
  const state = useData<OldAccount[]>("/old-accounts");
  const groups = (useData<Group[]>("/groups").data ?? []).filter((group) => group.member_count);
  const emails = state.data?.map((account) => account.email) ?? [];
  const uncopied = state.data?.some((account) => account.owned > account.copied), open = state.data?.some((account) => account.can_open > account.stuck);
  const add = (body: { emails?: string[]; group?: string }, name: string) =>
    change("/old-accounts", "POST", body, `Added ${name}.`).then(() => setText(""));
  return <>
    <Heading title="Old accounts">Addresses nobody uses any more, such as old work accounts. Save copies of what they own, then take
      away their access. This list stays on your Mac, and Drive Auditor never closes an account itself.</Heading>
    <div className="mb-4 flex flex-wrap items-start gap-3"><div className="min-w-0 flex-1 basis-72">
      <PeopleFinder chosen={emails} text={text} onText={setText} onAdd={([email]) => void add({ emails: [email!] }, email!)} /></div>
      {groups.length > 0 && <select aria-label="Add everyone in a group" value="" className="rounded-md border border-line bg-card px-2 py-1.5"
        onChange={(event) => void add({ group: event.target.value }, event.target.value)}>
        <option value="">Add a whole group…</option>{groups.map((group) => <option key={group.id}>{group.name}</option>)}</select>}</div>
    <ByDomain />
    {emails.length > 1 && <div className="mb-4 flex flex-wrap items-center gap-2">
      <a className="mr-2 text-accent hover:underline" href={href("files", { search: "is:old-account" })}>All files these accounts can open or own</a>
      {emails.length <= 200 && <>{uncopied && <ActionButton action="ownCopy" label="Copy everything they own" request={{ action: "copy", emails }} />}
        {open && <ActionButton action="removeEverywhere" label="Remove all of them from what I own" request={{ action: "remove", emails }} />}</>}</div>}
    <Card className="overflow-hidden"><Loaded state={state}>{!state.data?.length
      ? <Message title="No old accounts yet">Find someone above, which adds all of their linked addresses. To add only one, open the person on the People page.</Message>
      : <ul>{state.data.map((account) => <Account key={account.email} account={account} />)}</ul>}</Loaded></Card>
    <p className="mt-4 max-w-3xl text-soft">Google's page on{" "}<a className="text-accent hover:underline" target="_blank" rel="noreferrer noopener"
      href="https://support.google.com/accounts/troubleshooter/6357590">an account someone can no longer use</a> covers closing it for them. The counts come
      from your last sync, and only cover files you can see.</p>
  </>;
}
