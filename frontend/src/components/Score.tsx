import type { RiskScore } from "../api/client";
import { useData } from "../lib/data";
import { ago, count, date, plural } from "../lib/format";
import { href } from "../lib/route";
import { Card } from "./ui";

const colour = (score: number) => score >= 50 ? "text-high" : score >= 20 ? "text-mid" : "text-low";
const fill = (score: number) => score >= 50 ? "bg-high" : score >= 20 ? "bg-mid" : "bg-low";

/** How the score moved since the first one noted in the last week. */
function moved({ score, since }: RiskScore): string {
  if (score === null || !since) return "";
  const by = score - since.score;
  return by ? `${by < 0 ? "Down" : "Up"} ${Math.abs(by)} since ${date(since.at)}` : `No change since ${date(since.at)}`;
}

/** The score on every page. It opens the list it comes from. */
export function ScoreBadge() {
  const { data, error } = useData<RiskScore>("/todo/score");
  if (error) return <p className="mb-4 text-xs text-soft">The risk score couldn't be worked out.</p>;
  if (!data || data.score === null) return null;
  return <a href={href("todo")} aria-label={`Risk score ${data.score} out of 100. Lower is better. ${moved(data)}. See what to work on`} className="mb-4 block rounded-lg border border-line p-3 hover:border-accent">
    <span className="flex items-baseline justify-between gap-2"><span className="text-soft">Risk score</span><span><strong className={`text-2xl font-semibold tabular-nums ${colour(data.score)}`}>{data.score}</strong><span className="text-xs text-soft"> / 100</span></span></span>
    <span className="mt-1.5 block h-1.5 overflow-hidden rounded-full bg-hover"><span className={`block h-full rounded-full ${fill(data.score)}`} style={{ width: `${data.score}%` }} /></span>
    <span className="mt-1.5 block text-xs text-soft">{moved(data) || "Lower is better"}</span></a>;
}

/** What the score is made of, worst first. Each line opens its fix in the list below. */
export function ScoreReport({ onOpen }: { onOpen: (entry: string) => void }) {
  const { data } = useData<RiskScore>("/todo/score");
  if (!data || data.score === null) return null;
  const out = data.left_out;
  const left = [out.others && <a key="o" className="text-accent hover:underline" href={href("todo", { whose: "shared" })}>{plural(out.others, "thing")} other people own</a>,
    out.aside && `${count(out.aside)} you set aside`, out.on_purpose && `${plural(out.on_purpose, "item")} public on purpose`,
    out.stuck && `${plural(out.stuck, "place")} only someone else can fix`, out.unknown && `${plural(out.unknown, "item")} whose sharing Google doesn't show`].filter(Boolean);
  return <Card className="mb-6 p-4"><section aria-label="Your risk score">
    <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1"><h2 className="text-base font-semibold">Risk score <span className={`ml-1 text-3xl tabular-nums ${colour(data.score)}`}>{data.score}</span><span className="text-sm font-normal text-soft"> out of 100. Lower is better.</span></h2>
      <p className="text-soft">{moved(data)}</p></div>
    <p className="mt-1 text-xs text-soft">From the sync {ago(data.synced_at)}, plus changes made here since.</p>
    {data.parts.length ? <ul className="mt-3 divide-y divide-line">{data.parts.map((part) => <li key={part.key}><button type="button" onClick={() => onOpen(part.entry!)}
      className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 rounded px-1 py-2 text-left hover:bg-hover"><span className="min-w-0 flex-1 basis-56 font-medium">{part.title}</span>
      <span className="w-24 text-right text-soft tabular-nums">{plural(part.items, "item")}</span>
      <span aria-hidden className="h-2 w-28 overflow-hidden rounded-full bg-hover"><span className="block h-full rounded-full bg-accent" style={{ width: `${part.points / Math.max(...data.weights.map((each) => each.most)) * 100}%` }} /></span>
      <span className="w-40 text-right tabular-nums">Fixing it takes off <strong>{part.points}</strong></span></button></li>)}</ul>
      : <p className="mt-3">Nothing on your list needs fixing.</p>}
    {left.length > 0 && <p className="mt-3 text-soft">Not in the score: {left.map((item, index) => <span key={index}>{index > 0 && ", "}{item}</span>)}.</p>}
    {data.history.length > 1 && <p className="mt-1 text-soft">Earlier: {data.history.slice(-6).map((row) => `${date(row.at)}, ${row.score}`).join(" · ")}</p>}
    <details className="mt-3 text-soft"><summary className="cursor-pointer">How it's worked out</summary>
      <div className="mt-2 max-w-[75ch] space-y-2"><p>Each problem has a most it can add. One item adds a third of that, 10 add half, 100 add two thirds, 1,000 add five sixths, and 10,000 or more add all of it.
        So a few serious things still show beside thousands of harmless ones, and finishing a problem completely takes off the most.</p>
        <ul className="list-disc pl-5">{data.weights.map((part) => <li key={part.title}>{part.title}: up to {part.most}</li>)}</ul>
        <p>For people and addresses, an item counts once for each address that can open it. The number can also go up when you tell the tool more, such as marking someone as untrusted or an address as no longer used,
          because it can then count something it didn't know about.</p></div></details>
  </section></Card>;
}
