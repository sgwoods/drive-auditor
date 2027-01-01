import { Download } from "lucide-react";
import { useState } from "react";
import type { JobSummary } from "../api/client";
import { jobTitle } from "../components/ChangeDialog";
import { Card, Heading, Loaded, Message, SearchBox } from "../components/ui";
import { OldDates, OldDatesLink } from "../components/OldDates";
import { useData, useShared } from "../lib/data";
import { count, matches, plural } from "../lib/format";

const STATUS: Record<string, string> = { running: "Running", paused: "Paused", completed: "Finished", cancelled: "Stopped" };

export function History() {
  const { profile, openJob } = useShared();
  const [dates, setDates] = useState(false);
  const state = useData<JobSummary[]>("/jobs");
  const [search, setSearch] = useState("");
  const when = (job: JobSummary) => new Date(job.started_at ?? job.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  const jobs = (state.data ?? []).filter((job) => !search.trim() || matches(search, jobTitle(job), when(job), STATUS[job.status], ...job.who));
  if (dates) return <OldDates onClose={() => setDates(false)} />;
  return <>
    <Heading title="History">Every change Drive Auditor has made to sharing, every copy it has made, and every file you left, item by item. The download lists who had what access
      before.</Heading>
    <OldDatesLink onOpen={() => setDates(true)} />
    {Boolean(state.data?.length) && <a href={`/api/audit-log?format=csv&profile=${encodeURIComponent(profile)}`} download
      className="mb-3 inline-flex items-center gap-1.5 rounded-md border border-line bg-card px-3 py-1.5 font-medium hover:bg-hover">
      <Download size={15} />Download everything as a spreadsheet</a>}
    {(state.data?.length ?? 0) > 10 && <div className="mb-3 flex"><SearchBox value={search} placeholder="Search by what was done, person or date" onSearch={setSearch} /></div>}
    <Card className="overflow-hidden"><Loaded state={state}>
      {!state.data?.length ? <Message title="No changes yet">When you stop link sharing or change someone's access, it's recorded here.</Message>
        : !jobs.length ? <Message title="Nothing here matches your search" />
        : <ul>{jobs.map((job) => <li key={job.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line px-4 py-3 last:border-0">
          <button type="button" className="min-w-0 flex-1 basis-64 text-left" onClick={() => openJob(job.id)}>
            <span className="block truncate font-medium hover:underline">{jobTitle(job)}</span>
            <span className="block text-xs text-soft">{when(job)}</span></button>
          <span className={job.status === "paused" ? "text-mid" : "text-soft"}>{STATUS[job.status]}</span>
          <span className="basis-44 text-right">{plural(job.succeeded, "item")} done
            {job.failed > 0 && <span className="block text-xs text-mid">{count(job.failed)} not changed</span>}</span></li>)}</ul>}
    </Loaded></Card>
  </>;
}
