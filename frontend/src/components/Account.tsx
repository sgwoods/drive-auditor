import { RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, watchTask, type Profile, type Task } from "../api/client";
import { useShared } from "../lib/data";
import { ago, count, plural } from "../lib/format";
import { Button } from "./ui";

export function ProfileSwitcher({ profiles, current, onChange, onAdd }: {
  profiles: Profile[]; current: Profile; onChange: (slug: string) => void; onAdd: () => void;
}) {
  return <label className="block">
    <span className="mb-1 block text-xs text-soft">Google account</span>
    <select value={current.slug} className="w-full rounded-md border border-line bg-card px-2 py-1.5 font-medium"
      onChange={(event) => event.target.value === "+" ? onAdd() : onChange(event.target.value)}>
      {profiles.map((profile) => <option key={profile.slug} value={profile.slug}>{profile.label}</option>)}
      <option value="+">Add an account…</option>
    </select>
    <span className="mt-1 block truncate text-xs text-soft" title={current.email}>{current.email}</span>
  </label>;
}

/** Follow a sync or sign-in until it ends. */
export function useTask(onDone: (task: Task) => void) {
  const [task, setTask] = useState<Task | null>(null);
  const done = useRef(onDone);
  done.current = onDone;
  const stop = useRef<() => void>(undefined);
  useEffect(() => () => stop.current?.(), []);
  function follow(id: string) {
    stop.current?.();
    stop.current = watchTask(id, (next) => {
      setTask(next.status === "running" ? next : null);
      if (next.status !== "running") done.current(next);
    }, () => {
      setTask(null);
      done.current({ id, kind: "", status: "failed", stage: "", count: 0, total: 0, job_id: null, needs_sign_in: false,
        message: "The connection to Drive Auditor was lost. Reload the page to see the current state." });
    });
  }
  return { task, follow };
}

export function SyncControl({ profile, onDone, notify }: {
  profile: Profile; onDone: () => void; notify: (message: string, isError?: boolean) => void;
}) {
  const { task, follow } = useTask((ended) => {
    if (ended.status === "failed") notify(ended.message, true);
    else notify(ended.kind === "sign_in" ? "Signed in." : ended.kind === "job" ? ended.result?.status === "completed" ? "The change is finished." : ended.result?.status === "paused" ? "The change is paused." : "The change was stopped." : ended.kind === "dates" ? "Finished looking for old dates." : ended.result?.notices ? `Sync finished. ${plural(ended.result.notices, "change")} to look at on the Overview page.` : "Sync finished.");
    onDone();
  });
  const runningId = profile.task?.id;
  useEffect(() => { if (runningId) follow(runningId); }, [runningId]);
  async function start(path: string, body?: unknown) {
    try {
      const started = await api<{ sync_id?: string; task_id?: string }>(path, { method: "POST", profile: profile.slug, body });
      follow((started.sync_id ?? started.task_id)!);
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  const { openJob } = useShared();
  const running = task ?? profile.task;
  if (running?.kind === "job") return <div role="status"><p className="flex items-center gap-2 text-soft">
    <RefreshCw size={14} className="animate-spin" />{running.total ? `${count(running.count)} of ${count(running.total)} changed or checked` : running.stage}</p>
    {running.job_id && <Button kind="quiet" className="mt-1 !px-0" onClick={() => openJob(running.job_id!)}>Show or pause</Button>}</div>;
  if (running) return <p role="status" className="flex items-center gap-2 text-soft">
    <RefreshCw size={14} className="animate-spin" />
    {running.kind === "sign_in" ? "Finish signing in, in the browser tab that opened"
      : running.count ? `${count(running.count)} ${running.stage || "files read"}` : "Syncing…"}</p>;
  if (profile.auth_status === "sign_in_needed") return <div>
    <p className="mb-2 text-xs text-mid">Your Google sign-in has ended. You can still browse the last sync.</p>
    <Button kind="main" className="w-full justify-center"
      onClick={() => start("/profiles/auth", { slug: profile.slug })}>Sign in again</Button></div>;
  if (profile.auth_status === "keychain_unavailable") return <p className="text-xs text-mid">
    The Keychain is locked or unavailable, so syncing is off.</p>;
  return <div>
    <p className="mb-2 text-xs text-soft">Last sync: {ago(profile.last_sync_at)}{profile.last_sync_at && profile.daily_sync
      && <span className="block">Also syncs by itself once a day</span>}</p>
    {profile.daily_problem && <p className="mb-2 text-xs text-mid">The daily sync didn't work: {profile.daily_problem}</p>}
    <div className="flex gap-2">
      {profile.last_sync_at && <Button className="flex-1 justify-center"
        title="Reads only what changed since the last sync" onClick={() => start("/sync/incremental")}>Update</Button>}
      <Button className="flex-1 justify-center" title="Reads everything again. Large accounts take a while"
        onClick={() => start("/sync/full")}>Full sync</Button>
    </div></div>;
}

export function AddAccount({ onDone, onCancel, notify }: {
  onDone: (slug: string) => void; onCancel?: () => void; notify: (message: string, isError?: boolean) => void;
}) {
  const [name, setName] = useState("");
  const slug = name.trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^[-_]+|[-_]+$/g, "").slice(0, 40);
  const { task, follow } = useTask((ended) => {
    if (ended.status === "completed") onDone(slug); else notify(ended.message, true);
  });
  async function submit() {
    try {
      follow((await api<{ task_id: string }>("/profiles/auth", { method: "POST", body: { slug, label: name.trim() } })).task_id);
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  return <form className="mx-auto mt-24 max-w-md rounded-lg border border-line bg-card p-6"
    onSubmit={(event) => { event.preventDefault(); void submit(); }}>
    <h1 className="text-xl font-semibold">Add a Google account</h1>
    <p className="mt-2 text-soft">Drive Auditor will ask Google for file names, details and sharing. It can't open your files
      or change anything in Drive.</p>
    <label className="mt-4 block font-medium">Name for this account
      <input value={name} onChange={(event) => setName(event.target.value)} placeholder="Personal" maxLength={40} autoFocus
        className="mt-1 w-full rounded-md border border-line bg-card px-3 py-2 font-normal" /></label>
    <div className="mt-4 flex gap-2">
      <Button kind="main" type="submit" disabled={!slug || !!task}>{task ? "Waiting for Google…" : "Sign in with Google"}</Button>
      {onCancel && <Button onClick={onCancel}>Cancel</Button>}
    </div>
  </form>;
}
