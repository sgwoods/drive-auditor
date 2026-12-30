import { ExternalLink, File, Folder } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type DropboxAccount, type DropboxPerson, type DropboxPlace, type DropboxState } from "../api/client";
import { Button, Card, Heading, Loaded, Message, Pager, RiskBadge, SearchBox, Tabs } from "../components/ui";
import { useChange, useData, useShared } from "../lib/data";
import { ago, count, date, plural } from "../lib/format";
import { useRoute } from "../lib/route";

const field = "w-full max-w-md rounded-md border border-line bg-card px-2.5 py-1.5";
const REASONS: Record<string, string> = {
  link_edit: "Anyone with the link can edit it", link_view: "Anyone with the link can view it", link_password: "Anyone with the link and its password can open it",
  untrusted: "Someone you marked as untrusted is on it", unmarked_editor: "Someone you haven't marked as trusted can edit it",
  mostly_editor: "Someone you mostly trust can edit it", private_name: "The name or folder suggests private content",
};
const AUDIENCE = { public: "Anyone with the link", signed_in: "Anyone with the link who is signed in to Dropbox", team: "Only their team", members: "Only people already on it", unknown: "Dropbox didn't say who, so treat it as open" };
const ACCESS: Record<string, string> = { owner: "owns it", editor: "can edit", viewer: "can view", viewer_no_comment: "can view", traverse: "can open part of it" };
const LEVEL = { trusted: "Trusted", mostly: "Mostly trusted", uncertain: "Uncertain", untrusted: "Untrusted" };

function Out({ to, children }: { to: string; children: string }) {
  return <a href={to} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-accent hover:underline">{children}<ExternalLink size={13} aria-hidden /></a>;
}

function SignIn({ label = "Sign in to Dropbox" }: { label?: string }) {
  return <a href="/api/dropbox/sign-in" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 font-medium text-on-accent hover:opacity-90">{label}<ExternalLink size={13} aria-hidden /></a>;
}

/** One small step on screen at a time. */
function Setup({ state, onCancel }: { state: DropboxState; onCancel?: () => void }) {
  const { notify } = useShared();
  const change = useChange();
  const [step, setStep] = useState(state.app_key ? 4 : 0);
  const [key, setKey] = useState("");
  const steps = [
    { title: "Make a Dropbox app", body: <><p>This gives Drive Auditor its own way in to your Dropbox. It's free, and only you use it.</p>
      <ol className="mt-2 list-decimal space-y-1 pl-5"><li>Open <Out to="https://www.dropbox.com/developers/apps/create">Create a Dropbox app</Out> and sign in.</li><li>Choose <b>Scoped access</b>, then <b>Full Dropbox</b>. The next step limits it to reading.</li>
        <li>Give it any name that's free, such as your initials and "sharing check".</li><li>Choose <b>Create app</b>.</li></ol></> },
    { title: "Allow reading only", body: <><p>On the app's <b>Permissions</b> tab, tick these three and nothing else, then choose <b>Submit</b>:</p>
      <ul className="mt-2 list-disc space-y-1 pl-5"><li><code>account_info.read</code></li><li><code>files.metadata.read</code></li><li><code>sharing.read</code></li></ul></> },
    { title: "Tell Dropbox where to send you back", body: <><p>On the <b>Settings</b> tab, find <b>Redirect URIs</b>, paste this and choose <b>Add</b>:</p>
      <p className="mt-2 flex flex-wrap items-center gap-2"><code className="rounded bg-paper px-2 py-1 [overflow-wrap:anywhere]">{state.return_to}</code>
        <Button onClick={() => void navigator.clipboard.writeText(state.return_to).then(() => notify("Copied."), () => notify("Select it and copy it by hand.", true))}>Copy</Button></p></> },
    { title: "Paste the app key", body: <form onSubmit={(event) => { event.preventDefault(); void change("/dropbox/app", "PUT", { app_key: key }).then((ok) => { if (ok) setStep(4); }); }}>
      <label className="block"><span className="mb-1 block">On the same tab, copy the <b>App key</b>. Leave the App secret alone, because Drive Auditor never needs it.</span>
        <input value={key} onChange={(event) => setKey(event.target.value)} autoComplete="off" spellCheck={false} className={field} /></label>
      <Button type="submit" kind="main" className="mt-3" disabled={!key.trim()}>Save the key</Button></form> },
    { title: "Sign in", body: <><p className="mb-3">Dropbox opens in a new tab and asks you to allow reading. Come back here when it says you're connected.</p><SignIn /></> },
  ];
  const now = steps[step]!;
  return <Card className="mb-4 p-5"><section aria-label="Connect Dropbox"><p className="text-soft">Step {step + 1} of {steps.length}</p><h2 className="mb-2 text-base font-semibold">{now.title}</h2>
    <div className="max-w-[70ch]">{now.body}</div>
    <div className="mt-4 flex flex-wrap gap-2">{step > 0 && <Button onClick={() => setStep(step - 1)}>Back</Button>}{step < 3 && <Button kind="main" onClick={() => setStep(step + 1)}>Done, next step</Button>}
      {onCancel && <Button kind="quiet" onClick={onCancel}>Not now</Button>}</div></section></Card>;
}

function Gaps({ account }: { account: DropboxAccount }) {
  const { asked, to_ask, every_item, left_out, team, files, folders, hidden } = account.summary;
  const all = files + folders;
  return <details className="mb-4 rounded-lg border border-line bg-card p-4" open={left_out > 0 && !every_item}><summary className="cursor-pointer font-medium">What this can miss</summary>
    <ul className="mt-2 max-w-[80ch] list-disc space-y-1 pl-5">
      <li>{left_out > 0 ? `Dropbox's own list left out ${plural(left_out, "link")} that turned up when Drive Auditor asked about things one by one.` : asked > 0 ? "Dropbox's own list has been known to leave out newer links that allow editing. Asking one by one found none missing so far."
        : "Dropbox's own list has been known to leave out newer links that allow editing."} {count(asked)} of {plural(all, "file and folder", "files and folders")} {asked === 1 ? "was" : "were"} asked about one by one{asked < to_ask ? `, because the check stopped before the ${count(to_ask)} it planned` : ""}.
        {(!every_item || asked < to_ask) && " Check every item to be sure."}</li>
      <li>Links that other people made to your things may not appear. Only they can see those, in their own Dropbox.</li>
      {hidden > 0 && <li>On {plural(hidden, "thing")} shared with you, Dropbox doesn't say who else is there.</li>}
      {team && <li>This is a work or team account. Things in the team's shared space may not be listed.</li>}
      <li>It shows Dropbox as it was at the last check. It doesn't update by itself.</li></ul></details>;
}

function Place({ place }: { place: DropboxPlace }) {
  const others = place.people.filter((person) => !person.me);
  const Icon = place.is_folder ? Folder : File;
  return <li className="border-t border-line px-4 py-3 first:border-t-0"><div className="flex items-start gap-3"><RiskBadge value={place.score} />
    <div className="min-w-0 flex-1"><div className="flex flex-wrap items-baseline justify-between gap-x-4"><h3 className="font-medium [overflow-wrap:anywhere]"><Icon size={15} aria-hidden className="mr-1.5 inline text-soft" />{place.name}</h3><Out to={place.open_url}>Open in Dropbox</Out></div>
      <p className="text-soft [overflow-wrap:anywhere]">{place.path ? place.path : place.shared ? "Shared with you, but not added to your Dropbox" : "Dropbox didn't say where this is"}{place.inside > 0 && `, with ${plural(place.inside, "file")} inside`}</p>
      {place.reasons.length > 0 && <p className="mt-1">{place.reasons.map((reason) => REASONS[reason]).join(". ")}.</p>}
      {place.links.map((link, index) => <p key={index} className="mt-1 text-soft"><b className="font-medium text-ink">Link:</b> {AUDIENCE[link.audience]}, {link.can_edit ? "can edit" : "can view"}{link.password && ", with a password"}
        {link.expires && (link.ended ? `. Ended ${date(link.expires)}` : `, until ${date(link.expires)}`)}{link.created && `. Made ${date(link.created)}`}{link.left_out && ". Missing from Dropbox's own list"}</p>)}
      {place.shared && !place.mine && <p className="mt-1 text-soft">{place.owners.length ? `Owned by ${place.owners.join(", ")}` : "Someone else owns this"}. {place.my_access && ACCESS[place.my_access] && `You ${ACCESS[place.my_access]}.`}</p>}
      {place.shared && !place.people_known && <p className="mt-1 text-soft">Dropbox doesn't show you who else is on it.</p>}
      {others.length > 0 && <details className="mt-1" open={others.length <= 4}><summary className="cursor-pointer text-soft">{plural(others.length, "other person or group", "other people and groups")}</summary>
        <ul className="mt-1 space-y-0.5">{others.map((person, index) => <li key={index} className="[overflow-wrap:anywhere]">{person.name ?? person.email ?? "Someone without a visible address"}{person.name && person.email && <span className="text-soft"> {person.email}</span>}
          <span className="text-soft">{person.kind === "group" && " (group)"}{person.kind === "invited" ? `, invited but hasn't joined, ${ACCESS[person.access] ?? "access unknown"}` : `, ${ACCESS[person.access] ?? "access unknown"}`}{person.from_above && ", from a folder above"}{person.level && `. ${LEVEL[person.level]}`}</span></li>)}</ul></details>}
    </div></div></li>;
}

const TABS: [string, string][] = [["all", "Worst first"], ["open", "Open links"], ["mine", "Folders and files I share"], ["theirs", "Shared with me"], ["people", "People"]];

function Results({ account }: { account: DropboxAccount }) {
  const { params, update } = useRoute();
  const tab = TABS.some(([key]) => key === params.show) ? params.show! : "all";
  const search = params.search ?? "", who = params.who ?? "", offset = Number(params.offset) || 0;
  const set = (changes: Record<string, string | undefined>) => update({ ...changes, offset: undefined }, true);
  const people = tab === "people";
  const state = useData<{ total: number; items: (DropboxPlace | DropboxPerson)[] }>(`/dropbox/${account.slug}/${people ? "people" : "places"}`, { search, offset, ...(!people && { kind: tab, who }) });
  const fits = state.data && (!state.data.items.length || ("reasons" in state.data.items[0]!) !== people);
  return <><div className="mb-3 flex"><SearchBox value={search} placeholder={people ? "Search by name or address" : "Search by name, folder or person"} onSearch={(text) => set({ search: text || undefined })} /></div>
    <div className="mb-4"><Tabs label="Show" value={tab} options={TABS} onChange={(value) => set({ show: value === "all" ? undefined : value, search: undefined, who: undefined })} /></div>
    {who && !people && <p className="mb-3">Only what <b className="[overflow-wrap:anywhere]">{who}</b> is on. <Button kind="quiet" onClick={() => set({ who: undefined })}>Show everything</Button></p>}
    <Loaded state={fits || state.error ? state : { loading: true }}>{state.data && fits && (state.data.items.length === 0 ? <Card><Message title={search || who ? "Nothing matches" : "Nothing here"}>{!search && !who && "Dropbox reported nothing of this kind at the last check."}</Message></Card>
      : <><Card className="mb-3 overflow-hidden"><ul>{people ? (state.data.items as DropboxPerson[]).map((person) => <li key={person.key} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-4 py-2.5 first:border-t-0">
        <div className="min-w-0 flex-1 basis-56"><p className="font-medium [overflow-wrap:anywhere]">{person.name ?? person.email}{person.kind === "group" && " (group)"}{person.kind === "invited" && " (invited, hasn't joined)"}</p>
          <p className="text-soft [overflow-wrap:anywhere]">{person.name && person.email}{person.level && ` ${LEVEL[person.level]}`}</p></div>
        <p className="text-soft">On {count(person.on_mine)} of yours{person.places > person.on_mine && ` and ${count(person.places - person.on_mine)} of other people's`}{person.can_edit > 0 && `, can edit ${count(person.can_edit)}`}</p>
        <Button kind="quiet" onClick={() => set({ show: undefined, search: undefined, who: person.key })}>Show</Button></li>)
        : (state.data.items as DropboxPlace[]).map((place) => <Place key={place.key} place={place} />)}</ul></Card>
        <Pager total={state.data.total} offset={offset} onChange={(to) => update({ offset: String(to) })} /></>)}</Loaded></>;
}

function Account({ account }: { account: DropboxAccount }) {
  const { profile, refresh, notify } = useShared();
  const change = useChange();
  const [sure, setSure] = useState(false);
  const { summary: found, task } = account;
  const running = task?.status === "running";
  const items = found.files + found.folders, minutes = Math.max(1, Math.round(items / 300));
  const start = (every_item: boolean) => api(`/dropbox/${account.slug}/check`, { profile, method: "POST", body: { every_item } }).then(refresh, (error: Error) => notify(error.message, true));
  return <section aria-label={account.email}><Card className="mb-4 p-4"><div className="flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><h2 className="font-semibold [overflow-wrap:anywhere]">{account.email}</h2>
    <p className="text-soft">{found.checked_at ? `Checked ${ago(found.checked_at)}: ${plural(found.files, "file")} in ${plural(found.folders, "folder")}.` : "Not checked yet."}</p></div>
    <div className="flex flex-wrap gap-2">{!account.signed_in ? <SignIn label="Sign in to Dropbox again" /> : running ? <Button onClick={() => void change(`/dropbox/${account.slug}/stop`, "POST", undefined, "Stopping after the current step.")}>Stop</Button>
      : <><Button kind="main" onClick={() => void start(false)}>{found.checked_at ? "Check again" : "Check my Dropbox"}</Button>
        {found.checked_at && <Button title="Asks Dropbox about each file and folder in turn, which finds links its own list leaves out" onClick={() => void start(true)}>Check every item (about {minutes < 90 ? plural(minutes, "minute") : plural(Math.round(minutes / 60), "hour")})</Button>}</>}</div></div>
    {running && <p role="status" className="mt-3">{task.stage ? <>Reading Dropbox: {count(task.count)}{task.total > 0 && ` of ${count(task.total)}`} {task.stage}.</> : "Starting…"} You can leave this page.</p>}
    {task?.status === "failed" && <p role="alert" className="mt-3 rounded-md bg-high-bg p-3 text-high">{task.message}</p>}
    {found.checked_at && <p className="mt-3 max-w-[80ch]">{found.open ? <><b>{plural(found.open, "thing is", "things are")} open through a link</b>{found.open_edit > 0 && `, and ${count(found.open_edit)} of them can be edited that way`}.</> : "No open links were found."}{" "}
      You share {plural(found.shared_mine, "folder or file", "folders and files")} with people by name, others share {count(found.shared_theirs)} with you, and {plural(found.people, "other person or group is", "other people and groups are")} involved.</p>}
    {found.checked_at && <p className="mt-2 max-w-[80ch] text-soft">Drive Auditor only reads Dropbox. To fix something, choose Open in Dropbox beside it and change its sharing there, then check again. Before you unshare a folder there, know that it disappears from everyone else's Dropbox unless you let them keep a copy.</p>}
    <div className="mt-3 text-xs">{sure ? <span className="flex flex-wrap items-center gap-2">Remove its list and sign-in from this Mac? Dropbox itself stays the same.<Button onClick={() => void change(`/dropbox/${account.slug}`, "DELETE", undefined, "Removed from this Mac. You can also remove the app at dropbox.com, under Settings, Connected apps.")}>Remove</Button><Button kind="quiet" onClick={() => setSure(false)}>Keep it</Button></span>
      : <button type="button" className="text-accent hover:underline disabled:opacity-50" disabled={running} onClick={() => setSure(true)}>Disconnect this account</button>}</div></Card>
    {found.checked_at && <><Gaps account={account} /><Results account={account} /></>}</section>;
}

export function Dropbox() {
  const { refresh } = useShared();
  const { params, update } = useRoute();
  const state = useData<DropboxState>("/dropbox");
  const [adding, setAdding] = useState(false);
  const accounts = state.data?.accounts ?? [];
  const account = accounts.find((item) => item.slug === params.account) ?? accounts[0];
  const running = accounts.some((item) => item.task?.status === "running"), many = accounts.length;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(refresh, 2000);
    return () => clearInterval(timer);
  }, [running, refresh]);
  // Signing in happens in another tab, so look again on the way back.
  useEffect(() => {
    const look = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, [refresh]);
  useEffect(() => setAdding(false), [many]);
  return <><Heading title="Dropbox">See what your Dropbox shares and with whom, worst first. It reads names, sizes, dates and sharing. It changes nothing and downloads no files.</Heading>
    <Loaded state={state}>{state.data && <>
      {(!account || adding) && <Setup key={String(!!state.data.app_key)} state={state.data} onCancel={account ? () => setAdding(false) : undefined} />}
      {account && !adding && <>{many > 1 && <div className="mb-3"><Tabs label="Dropbox account" value={account.slug} options={accounts.map((item) => [item.slug, item.email])} onChange={(slug) => update({ account: slug, offset: undefined, who: undefined, search: undefined })} /></div>}
        <Account key={account.slug} account={account} /><p className="mt-4"><Button kind="quiet" onClick={() => setAdding(true)}>Add another Dropbox account</Button></p></>}</>}</Loaded></>;
}
