import type { Dashboard } from "../api/client";
import { Notices } from "../components/Notices";
import { ShareList } from "../components/ShareList";
import { TodoSummary } from "../components/TodoSummary";
import { Card, Heading, Loaded } from "../components/ui";
import { useData } from "../lib/data";
import { count } from "../lib/format";
import { href } from "../lib/route";

export function Overview() {
  const state = useData<Dashboard>("/dashboard");
  const data = state.data;
  if (data && !data.last_full_sync_at) return <Heading title="Nothing synced yet">
    Choose Full sync on the left to read this account's file names and sharing.</Heading>;
  const main = data && [
    { value: data.anyone_writer_count, text: "files and folders anyone with the link can edit", to: href("files", { search: "is:public-edit" }), hot: true },
    { value: data.anyone_count, text: "files and folders anyone with the link can open", to: href("files", { search: "is:public" }) },
    { value: data.external_people, text: "people outside your trusted list have access", to: href("people", { untrusted: "1" }) },
  ];
  const more = data && [
    { value: data.high_risk_files, text: "high risk", to: href("files", { risk: "50" }) },
    { value: data.findable_count, text: "can be found by searching", to: href("files", { search: "is:findable" }) },
    { value: data.non_owned_files, text: "owned by someone else", to: href("files", { search: "is:not-mine" }) },
    { value: data.unknown_files, text: "with sharing Google doesn't show", to: href("files", { search: "is:unknown" }) },
    { value: data.total_files, text: "files and folders in all", to: href("files") },
  ];
  return <>
    <Heading title="Overview">Who can open this account's Drive files, as of the last sync.</Heading>
    <TodoSummary />
    <Notices />
    <Loaded state={state}>
      <div className="grid gap-3 md:grid-cols-3">{main?.map((tile) => <a key={tile.text} href={tile.to}
        className="rounded-lg border border-line bg-card p-4 hover:border-accent">
        <span className={`block text-3xl font-semibold tabular-nums ${tile.hot && tile.value ? "text-high" : ""}`}>
          {count(tile.value)}</span><span className="text-soft">{tile.text}</span></a>)}</div>
      <Card className="mt-3 flex flex-wrap gap-x-8 gap-y-2 px-4 py-3">{more?.map((item) => <a key={item.text}
        href={item.to} className="hover:underline"><strong className="tabular-nums">{count(item.value)}</strong>{" "}
        <span className="text-soft">{item.text}</span></a>)}</Card>
      {data?.needs_full_sync && <p className="mt-3 rounded-md bg-mid-bg p-3 text-mid">A folder changed since the last full
        sync, so some files below it may be out of date. Run a full sync to be sure.</p>}
    </Loaded>
    <div className="mb-2 mt-8 flex items-baseline justify-between gap-4">
      <h2 className="text-base font-semibold">Riskiest public links</h2>
      <a href={href("links")} className="text-accent hover:underline">See all links</a></div>
    <p className="mb-3 max-w-[70ch] text-soft">Each row is where the sharing starts. Changing a folder's sharing usually changes
      everything counted in its row.</p>
    <ShareList path="/links" query={{ owned_only: true }} limit={8} empty="None of your files are open to anyone with the link." />
  </>;
}
