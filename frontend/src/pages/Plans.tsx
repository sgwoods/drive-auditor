import { Check, ChevronDown, ChevronRight, ListChecks, Minus, Trash2 } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, type ChangeRequest, type Group, type Page, type Person, type Plan, type PlanStep, type PlanTemplate } from "../api/client";
import { ActionButton } from "../components/Actions";
import { LEVELS } from "../components/PeopleBar";
import { PeopleFinder } from "../components/PeopleFinder";
import { Button, Card, Heading, Loaded, Message, Tabs } from "../components/ui";
import { useChange, useData, useShared } from "../lib/data";
import { plural } from "../lib/format";
import { href, useRoute } from "../lib/route";

const GUIDE = "https://github.com/sgwoods/drive-auditor/blob/main/docs/GOOD-PATTERNS.md";
const box = "max-w-full rounded-md border border-line bg-card px-2 py-1.5";
const A = ({ to, children }: { to: string; children: ReactNode }) => <a className="text-accent hover:underline" href={to}>{children}</a>;

/** Choose a plan, then who it's for. */
function Start({ templates, onStarted }: { templates: PlanTemplate[]; onStarted: (id: number) => void }) {
  const { profile, notify, refresh } = useShared();
  const { params, update } = useRoute();
  const { plan, kind = "person", value = "" } = params;
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [only, setOnly] = useState("");
  useEffect(() => setOnly(""), [value, plan]);
  const groups = (useData<Group[]>(plan ? "/groups" : null).data ?? []).filter((group) => group.member_count);
  const domains = useData<Page<Person>>(plan && kind === "domain" ? "/people" : null, { group_by: "domain", limit: 200 }).data?.items ?? [];
  const found = useData<Page<Person>>(plan && kind === "person" && value ? "/people" : null, { search: value, limit: 50 }).data?.items
    .find((person) => person.value === value || person.addresses.includes(value));
  const several = kind === "person" && found && found.addresses.length > 1 ? found.addresses : [];
  // One old address often belongs to someone who still uses their others, so that choice is never made for you.
  const mustChoose = plan === "old-account" && several.length > 0;
  const chosen = templates.find((item) => item.id === plan);

  async function start() {
    setBusy(true);
    try {
      const one = only && only !== "all";
      const made = await api<{ id: number }>("/plans", { profile, method: "POST",
        body: { template: plan, kind: one ? "address" : kind, value: one ? only : value } });
      setText("");
      refresh();
      onStarted(made.id);
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  return <Card className="mb-6 p-4"><h2 className="font-medium">Start a plan</h2>
    <div role="group" aria-label="Which plan" className="mt-3 grid gap-2 sm:grid-cols-2">{templates.map((item) => <button key={item.id} type="button" aria-pressed={plan === item.id}
      onClick={() => update({ plan: plan === item.id ? undefined : item.id }, true)} className={`rounded-md border p-3 text-left ${plan === item.id ? "border-accent bg-tint" : "border-line hover:bg-hover"}`}>
      <span className="block font-medium">{item.title}</span><span className="mt-0.5 block text-soft">{item.text}</span></button>)}</div>
    {chosen && <div className="mt-4 space-y-3">
      <p className="text-soft">Steps: {chosen.steps.map((step, index) => `${index + 1}. ${step}`).join("  ")}</p>
      <div className="flex flex-wrap items-center gap-2"><span>Who is it for?</span>
        <Tabs label="Who it's for" value={kind as "person" | "group" | "domain"} options={[["person", "A person"], ["group", "A group"], ["domain", "A whole domain"]]}
          onChange={(next) => update({ kind: next, value: undefined }, true)} />
        {kind === "group" && <select aria-label="Group" value={value} className={box} onChange={(event) => update({ value: event.target.value }, true)}>
          <option value="">Choose a group…</option>{groups.map((group) => <option key={group.id} value={group.id}>{group.name} ({group.member_count})</option>)}</select>}
        {kind === "domain" && <select aria-label="Domain" value={value} className={box} onChange={(event) => update({ value: event.target.value }, true)}>
          <option value="">Choose a domain…</option>{value && !domains.some((item) => item.value === value) && <option>{value}</option>}
          {domains.map((item) => <option key={item.value}>{item.value}</option>)}</select>}</div>
      {kind === "person" && (value ? <p className="flex flex-wrap items-center gap-2"><strong className="font-medium">{found?.name ?? value}</strong>
        {several.length > 0 ? <select aria-label="Which of their addresses" value={only} className={box} onChange={(event) => setOnly(event.target.value)}>
          {mustChoose ? <option value="">Which address is out of use?</option> : <option value="">All {several.length} of their addresses</option>}
          {mustChoose && <option value="all">All {several.length} of them</option>}
          {several.map((email) => <option key={email} value={email}>Only {email}</option>)}</select> : found?.name && <span className="text-soft">{value}</span>}
        <Button kind="quiet" onClick={() => update({ value: undefined }, true)}>Change</Button></p>
        : <div className="max-w-xl"><PeopleFinder verb="Choose" text={text} onText={setText} onAdd={([email]) => update({ value: email }, true)} /></div>)}
      <Button kind="main" disabled={busy || !value || (mustChoose && !only)} onClick={start}>Start</Button>
      <span className="ml-3 text-soft">Starting changes nothing. Each step that changes Drive shows a preview first.</span></div>}
  </Card>;
}

/** What a step says about now, and its buttons. */
function useStep(plan: Plan) {
  const change = useChange();
  const groups = useData<Group[]>(plan.steps.some((step) => step.key === "group") ? "/groups" : null).data ?? [];
  const { facts, kind, value } = plan;
  const people: Pick<ChangeRequest, "emails" | "domain"> = kind === "domain" ? { domain: value } : { emails: plan.addresses };
  const many = { match_type: kind === "domain" ? "domain" : "email", values: kind === "domain" ? [value] : plan.addresses };
  const search = kind === "group" ? `group:"${plan.name}"` : `with:${value}`;
  const copied = facts.copied ? `${plural(facts.copied, "file")} copied` : "";
  const by = kind === "person" ? { people: plan.addresses.join() } : { search };
  const files = <A to={href("files", by)}>Files they can open or own</A>;
  return (step: PlanStep): ReactNode => ({
    see: () => <>{files}{kind === "group" ? <A to={href("people", { in: plan.name! })}>People in this group</A>
      : <A to={href("people", { group: kind === "domain" ? "domain" : undefined, search: value, open: value })}>The list on People, with ticks</A>}</>,
    copy: () => facts.to_copy ? <><ActionButton action={plan.reach ? "copyAll" : "ownCopy"} label={`Copy ${plural(facts.to_copy, "file")}`}
      request={{ action: "copy", reach: plan.reach, ...people }} /><span className="text-soft">{copied}</span></> : <span>{copied ? `${copied}, nothing left.` : "Nothing to copy."}</span>,
    check: () => facts.copied ? <A to={href("copies")}>{plural(facts.copied, "copy", "copies")} on My copies</A> : <span>No copies yet.</span>,
    remove: () => <>{facts.open ? <ActionButton action="removeEverywhere" label={`Remove from ${plural(facts.open, "file")}`}
      request={{ action: "remove", ...people }} /> : <span>Nothing left to remove.</span>}
      {facts.stuck ? <span className="text-soft">{plural(facts.stuck, "file")} they can open are other people's, or in folders other people own, so that access stays as it is.</span> : null}
      {facts.open && facts.to_copy ? <span className="w-full rounded-md bg-mid-bg p-2 text-mid">{plural(facts.to_copy, "file")} {facts.to_copy === 1 ? "has" : "have"} no copy yet.
        Copy what you need first, because owners can move or delete their files.</span> : null}</>,
    retire: () => facts.not_marked ? <Button onClick={() => change(`/plans/${plan.id}/retire`, "POST", undefined, "Marked as no longer used.")}>
      Mark {plural(facts.not_marked, "address", "addresses")}</Button> : <A to={href("old")}>On Old accounts</A>,
    trust: () => facts.not_trusted ? (["trusted", "mostly"] as const).map((level) => <Button key={level}
      onClick={() => change("/people/many", "PUT", { ...many, level }, `${LEVELS[level]}: ${plan.name}.`)}>{LEVELS[level]}</Button>) : <span>Trust is set.</span>,
    group: () => kind === "group" ? <span>They're already in {plan.name}.</span> : groups.length ? <select aria-label="Add to a group" value="" className={box}
      onChange={async (event) => {
        const group = groups.find((item) => String(item.id) === event.target.value);
        if (group && await change("/people/many", "PUT", { ...many, group: group.id }, `Added to ${group.name}.`))
          await change(`/plans/${plan.id}/steps/group`, "PUT", { state: "done" });
      }}><option value="">Add to a group…</option>{groups.map((group) => <option key={group.id} value={group.id}>{group.name}</option>)}</select>
      : <A to={href("people")}>Make a group on People first</A>,
    links: () => <A to={href("files", kind === "person" ? { ...by, search: "is:public" } : { search: `${search} is:public` })}>Files shared with them that also have an open link</A>,
    close: () => <><a className="text-accent hover:underline" target="_blank" rel="noreferrer noopener"
      href="https://support.google.com/accounts/troubleshooter/6357590">Google's page for family</a><span className="text-soft">Drive Auditor never closes an account itself.</span></>,
  }[step.key] ?? (() => null))();
}

function PlanCard({ plan, open, onToggle }: { plan: Plan; open: boolean; onToggle: () => void }) {
  const change = useChange();
  const [deleting, setDeleting] = useState(false);
  const show = useStep(plan);
  const settled = plan.steps.filter((step) => step.state !== "open").length;
  const next = plan.steps.find((step) => step.state === "open");
  const mark = (step: PlanStep, state: PlanStep["state"]) => change(`/plans/${plan.id}/steps/${step.key}`, "PUT", { state });
  const gone = !plan.address_count || plan.name === null;
  return <li className="border-b border-line last:border-0">
    <div className="flex items-center gap-2 px-4 py-3">
      <button type="button" aria-expanded={open} onClick={onToggle} className="flex min-w-0 flex-1 items-center gap-2 text-left">
        {open ? <ChevronDown size={16} className="shrink-0" /> : <ChevronRight size={16} className="shrink-0" />}
        <span className="min-w-0"><span className="block truncate font-medium">{plan.name ?? "Deleted group"}</span>
          <span className="block text-xs text-soft">{plan.title}. {plan.finished ? "Finished" : `${settled} of ${plan.steps.length} steps done. Next: ${next!.title}`}</span></span></button>
      <Button kind="quiet" onClick={() => deleting ? change(`/plans/${plan.id}`, "DELETE", undefined, "Deleted the plan. Nothing else changed.") : setDeleting(true)}>
        {deleting ? "Click again to delete the plan" : <><Trash2 size={16} /><span className="sr-only">Delete the plan for {plan.name}</span></>}</Button></div>
    {open && <div className="bg-paper px-4 pb-4 pt-3">
      {gone ? <p>Nobody is left in this plan. The group was deleted or emptied, or your last sync no longer finds them. You can delete it.</p> : <>
      <p className="mb-3 text-xs text-soft [overflow-wrap:anywhere]">Covers {plan.kind === "domain" ? `everyone at ${plan.value}, ${plural(plan.address_count, "address", "addresses")} so far`
        : plan.addresses.join(", ")}.{plan.whole_domains.length > 0 && ` Not covered: ${plan.whole_domains.join(", ")}. Start a separate plan for each whole domain.`}</p>
      <ol className="space-y-2">{plan.steps.map((step, index) => <li key={step.key} className={`flex gap-3 rounded-md border bg-card p-3 ${step === next ? "border-accent" : "border-line"}`}>
        <span aria-hidden className={`mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full text-xs font-medium ${step.state === "done" ? "bg-accent text-on-accent" : "bg-tint text-accent"}`}>
          {step.state === "done" ? <Check size={13} /> : step.state === "skipped" ? <Minus size={13} /> : index + 1}</span>
        <div className="min-w-0 flex-1"><p className="font-medium">{step.title}{step.state !== "open" && <span className="ml-2 text-xs font-normal text-soft">{step.state === "done" ? "Done" : "Skipped"}</span>}</p>
          <p className="mt-0.5 max-w-[75ch] text-soft">{step.text}{step.patterns.length > 0 && <>{" "}<a className="whitespace-nowrap text-accent hover:underline" target="_blank" rel="noreferrer noopener"
            href={GUIDE}>Good patterns {step.patterns.join(", ")}</a></>}</p>
          {step.state !== "skipped" && <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">{show(step)}</div>}</div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          {step.state === "open" ? <>{!step.settles && <Button onClick={() => mark(step, "done")}>Done</Button>}
            <Button kind="quiet" onClick={() => mark(step, "skipped")}>Skip</Button></>
            : (step.state === "skipped" || !step.settles) && <Button kind="quiet" onClick={() => mark(step, "open")}>Undo</Button>}</div></li>)}</ol></>}</div>}
  </li>;
}

export function Plans() {
  const { params, update } = useRoute();
  const templates = useData<PlanTemplate[]>("/plans/templates").data ?? [];
  const state = useData<Plan[]>("/plans");
  return <>
    <Heading title="Plans">Ready-made steps for common situations. Pick one for a person, a group or a whole domain, and work through it at your own pace.
      You can skip any step, and it remembers where you got to.</Heading>
    <Start templates={templates} onStarted={(id) => update({ plan: undefined, kind: undefined, value: undefined, open: String(id) }, true)} />
    <Card className="overflow-hidden"><Loaded state={state}>{state.data?.length
      ? <ul>{state.data.map((plan) => <PlanCard key={plan.id} plan={plan} open={params.open === String(plan.id)}
        onToggle={() => update({ open: params.open === String(plan.id) ? undefined : String(plan.id) }, true)} />)}</ul>
      : <Message title="No plans started"><ListChecks className="mx-auto mb-2" aria-hidden />Choose one above to begin.</Message>}</Loaded></Card>
    <p className="mt-4 text-soft">Steps with a count are done once nothing is left, and open again if a later sync finds more. Counts come from your last sync and the changes made here.</p>
  </>;
}
