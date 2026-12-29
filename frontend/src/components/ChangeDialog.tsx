import { CornerDownRight, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type ChangeRequest, type Job, type JobPlace, type JobSummary, type Profile } from "../api/client";
import { size } from "../lib/preview";
import { ago, count, folderOf, plural, roleText } from "../lib/format";
import { useTask } from "./Account";
import { FileIcon } from "./FileIcon";
import { SavedCopy } from "./SavedCopy";
import { href } from "../lib/route";
import { Button, Message, Tabs } from "./ui";

export function jobTitle(job: Pick<JobSummary, "action" | "new_role" | "link" | "who">): string {
  const who = job.link ? "anyone with the link" : job.who.length ? job.who[0]! + (job.who.length > 1 ? ` and ${plural(job.who.length - 1, "other address", "other addresses")}` : "") : "one person or group";
  if (job.action === "copy") return `Copy files owned by ${job.who.length ? who : "other people"}`;
  if (job.action === "leave") return "Leave files you've copied";
  if (job.action === "add_me") return "Add yourself by name";
  if (job.action === "change_role") return `Limit ${who} to ${job.new_role === "reader" ? "viewing" : "commenting"}`;
  return job.link ? "Stop link sharing" : `Remove access for ${who}`;
}

type Skipped = Job["skipped"][number];
function whyNot({ reason, owner, owned_by_me }: Skipped): string {
  if (reason === "no_copy") return "You don't have your own copy yet. Make one first.";
  if (reason === "yours") return "You own this.";
  if (reason === "already_named") return "You're already on this by name.";
  if (reason === "not_a_file") return "Only single files can be left, not folders or items in shared drives.";
  if (reason === "through_folder") return "This reaches you through a folder, so you can't leave it by itself.";
  if (reason === "others_folder") return `You own this, but the access comes from ${owner ? `a folder owned by ${owner}` : "someone else's folder"}. Choose Everything I can change to include it.`;
  if (reason === "kept") return "You marked this as public on purpose, or it's inside something you marked.";
  if (reason === "holds_kept") return "Something inside is marked as public on purpose, and would lose its link too.";
  if (reason === "own_address") return "This is one of your own addresses, so your access stays.";
  if (reason === "own_unclear") return "Google doesn't show which of these people is you, so this is left alone.";
  if (reason === "own_access") return "Your own access depends on this, so changing it could lock you out.";
  if (reason === "shared_drive") return "This comes from a shared drive. Its managers can change it.";
  if (owned_by_me) return "Google won't let you change this.";
  return owner ? `Ask ${owner}, who owns it.` : "Only its owner can change it.";
}
const RESULT: Record<string, string> = { succeeded: "Done", failed: "Not changed", skipped: "Left alone", started: "Not confirmed",
  removed_via_parent: "Done", changed_via_parent: "Done" };

function Place({ place, preview, copying, leaving, adding }: { place: JobPlace; preview: boolean; copying: boolean; leaving: boolean; adding: boolean }) {
  return <li className="flex items-start gap-2 border-b border-line px-3 py-2 last:border-0">
    <span className="mt-0.5"><FileIcon mime={place.mime_type ?? ""} /></span>
    <div className="min-w-0 flex-1">
      <p className="font-medium [overflow-wrap:anywhere]">{place.name}</p>
      <p className="text-xs text-soft [overflow-wrap:anywhere]">{folderOf(place.path)}</p>
      {!place.owned_by_me && !copying && <p className="text-xs text-mid [overflow-wrap:anywhere]">Owned by {place.owner ?? "a shared drive"}</p>}
      {place.below > 0 && <p className="mt-0.5 flex items-center gap-1 text-xs"><CornerDownRight size={12} aria-hidden />
        Also applies to {plural(place.below, "item")} inside{place.below_others > 0 && `, ${count(place.below_others)} owned by other people`}</p>}
      {preview && place.reach === "above" && <p className="mt-0.5 text-xs text-mid">The access you chose starts at this folder, so it has to change here.</p>}
      {preview && place.reach === "inside" && <p className="mt-0.5 text-xs text-soft">Inside something you chose, and shared separately.</p>}
      {place.copy_id && <SavedCopy id={place.copy_id} path={place.copy_path} folder={place.copy_folder_id} className="mt-0.5 text-xs" />}
      {!preview && (leaving || !place.copy_id) && place.message && <p className="mt-0.5 text-xs text-mid">{place.message}</p>}
    </div>
    <p className="basis-40 text-right text-xs text-soft [overflow-wrap:anywhere]">{leaving ? "You" : adding ? `You, ${place.who}` : place.type === "anyone" ? "Anyone with the link" : place.who ?? "No visible address"}
      {adding ? <span className="block text-ink">can edit, by name</span> : !copying && <span className="block text-ink">{roleText[place.old_role] ?? "can open"} → {place.new_role ? roleText[place.new_role] : "no access"}</span>}
      {!preview && <span className="block">{RESULT[place.status]}</span>}</p>
  </li>;
}

/** What still has to be set up before the first change, with what it means. */
function Setup({ profile, onAllow }: { profile: Profile; onAllow: () => void }) {
  const waiting = profile.task?.kind === "sign_in";
  return <section className="mt-4 rounded-md border border-line bg-paper p-4">
    <h3 className="font-semibold">Before your first change</h3>
    <ol className="mt-2 list-decimal space-y-3 pl-5">
      {!profile.backup.ready && <li><p className="font-medium">Set up backups</p>
        <p className="text-soft">An encrypted backup is saved before every change. In a new terminal window, in the project's{" "}
          <code>backend</code> folder, run:</p>
        <code className="mt-1 block overflow-x-auto rounded bg-card p-2 text-xs">.venv/bin/drive-auditor backup setup</code>
        <p className="mt-1 text-soft">Backups go to iCloud Drive. It shows a recovery code to keep in your password
          manager, because that's the only way to open them on another Mac. Then reload this page.</p></li>}
      {!profile.can_change && <li><p className="font-medium">Allow changes</p>
        <p className="text-soft">Google has no permission just for sharing, so it will say Drive Auditor can see, edit, create and
          delete all your Drive files. Drive Auditor only uses it to lower or remove access, and to make copies in your archive
          folder, after you confirm. It can also take you off files you've copied, or add you by name to files you can already edit, if you ask. It doesn't open, edit or delete files. You can go back to read-only at any time from the left menu.</p>
        <Button className="mt-2" disabled={Boolean(profile.task)} onClick={onAllow}>
          {waiting ? "Finish in the browser tab that opened…" : "Allow changes with Google"}</Button></li>}
    </ol>
  </section>;
}

export function ChangeDialog({ request: first, job: jobId, profile, onAllow, onClose, onChanged }: {
  request?: ChangeRequest; job?: string; profile: Profile; onAllow: () => void; onClose: () => void; onChanged: () => void;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const [request, setRequest] = useState(first);
  const [job, setJob] = useState<Job>();
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const slug = profile.slug;
  const reload = (id: string) => api<Job>(`/jobs/${id}`, { profile: slug }).then(setJob);
  const { task, follow } = useTask((ended) => {
    setBusy(false);
    setProblem(ended.status === "failed" ? ended.message : undefined);
    if (ended.job_id) void reload(ended.job_id);
    onChanged();
  });
  useEffect(() => {
    const dialog = panel.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  useEffect(() => {
    let current = true;
    setProblem(undefined);
    setJob(undefined);
    (request ? api<Job>("/jobs/plan", { method: "POST", profile: slug, body: request }) : api<Job>(`/jobs/${jobId}`, { profile: slug }))
      .then((found) => {
        if (!current) return;
        setJob(found);
        if (profile.task?.job_id === found.id) follow(profile.task.id);
      }).catch((error: Error) => current && setProblem(error.message));
    return () => { current = false; };
  }, [request, jobId, slug]);

  async function send(what: "execute" | "resume" | "pause" | "cancel") {
    if (!job) return;
    setBusy(true);
    setProblem(undefined);
    try {
      const started = await api<{ task_id: string } | undefined>(`/jobs/${job.id}/${what}`,
        { method: "POST", profile: slug, body: what === "execute" ? { total: job.total } : undefined });
      if (started) {
        follow(started.task_id);
        onChanged();
      } else if (!task) {
        await reload(job.id);
        setBusy(false);
        onChanged();
      }
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  }

  const preview = job?.status === "dry_run" && !task;
  const copying = (job?.action ?? request?.action) === "copy";
  const leaving = (job?.action ?? request?.action) === "leave";
  const adding = (job?.action ?? request?.action) === "add_me";
  const special = copying || leaving || adding;  // Not a change to someone else's access.
  const choices: [string, string][] = [["remove", request?.link ? "Turn off the link" : "Remove access"],
    ...(request?.link ? [] : [["commenter", "Can comment"] as [string, string]]), ["reader", "Can only view"]];
  const ready = profile.can_change && profile.backup.ready;
  return <dialog ref={panel} aria-label={copying ? "Make copies" : leaving ? "Leave files" : adding ? "Add yourself" : "Change sharing"} onCancel={(event) => { event.preventDefault(); onClose(); }}
    className="m-auto max-h-[90dvh] w-full max-w-2xl rounded-lg border border-line bg-card text-ink shadow-xl backdrop:bg-black/40">
    <div className="p-5">
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-lg font-semibold [overflow-wrap:anywhere]">{job ? jobTitle(job) : copying ? "Make copies" : leaving ? "Leave files" : adding ? "Add yourself" : "Change sharing"}</h2>
        <Button kind="quiet" aria-label="Close" className="px-1.5" onClick={onClose}><X size={18} /></Button></div>
      {request && !special && !task && (!job || preview) && <div className="mt-3"><Tabs label="What to do" value={request.new_role ?? "remove"} options={choices}
        onChange={(value) => setRequest(value === "remove" ? { ...request, action: "remove", new_role: undefined }
          : { ...request, action: "change_role", new_role: value as "reader" | "commenter" })} /></div>}
      {request && !special && !request.file_ids && !task && (!job || preview) && <div className="mt-2"><Tabs label="Where" value={request.owned_only ? "mine" : "all"}
        options={[["mine", "Only what I own"], ["all", "Everything I can change"]]} onChange={(value) => setRequest({ ...request, owned_only: value === "mine" })} /></div>}
      {problem && <p role="alert" className="mt-3 rounded-md bg-mid-bg p-3 text-mid">{problem}</p>}
      {!job && !problem && <Message title="Working out what would change…" />}
      {job && <>
        {task ? <div role="status" className="mt-3">
          <p className="mb-1.5">{task.total ? `${count(task.count)} of ${count(task.total)} ${copying ? "copied" : "changed or checked"}` : `${task.stage || "Starting"}…`}</p>
          <progress className="w-full accent-accent" max={task.total || 1} value={task.total ? task.count : undefined} />
          <p className="mt-1 text-xs text-soft">You can close this. It keeps going while Drive Auditor is running.</p></div>
          : preview && copying ? <div className="mt-3 space-y-2"><p>Nothing has been copied yet. This would save <strong>{plural(job.total, "copy", "copies")}</strong>
              {job.size > 0 && ` (about ${size(job.size)} of your storage)`} in your Drive, in a folder called <strong>{job.archive}</strong>. Inside
              it, each owner has a folder that keeps the folders their files were in. <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            {job.already > 0 && <p>{plural(job.already, "more file")} already {job.already === 1 ? "has" : "have"} a copy.</p>}
            <p className="text-soft">Google makes the copies, with their open comments. Older versions and resolved comments stay with the
              original. The originals don't change.</p></div>
          : preview && leaving && job.total > 0 ? <div className="mt-3 space-y-2"><p>Nothing has changed yet. This would take you off <strong>{plural(job.total, "file")}</strong> that
              other people own. <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            <p className="rounded-md bg-mid-bg p-3 text-mid">Only the owner can let you back in. Stay on anything you still need to follow, because your copy won't
              pick up later changes. Older versions, resolved comments and form responses stay with the original.</p>
            <p className="text-soft">Just before leaving each file, Drive Auditor checks in Drive that your copy is there and that the original hasn't changed
              since. If either check fails, you stay on it. A file with a public link still opens for anyone who has the link.</p></div>
          : preview && adding && job.total > 0 ? <div className="mt-3 space-y-2"><p>Nothing has changed yet. This would add your own account by name to{" "}
              <strong>{plural(job.total, "item")}</strong> you can already edit. <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            <p className="text-soft">You'd keep the access you have now, even if a link or a group is later turned off. The owner and everyone on it can see you're listed.
              For a folder, this also covers everything inside. Drive Auditor can only add the account that's signed in, never anyone else.</p></div>
          : preview ? <p className="mt-3">{job.total ? <>Nothing has changed yet. This would affect <strong>{plural(job.total, "item")}</strong>,
            by changing sharing in {plural(job.place_count, "place")}.{job.link && !job.new_role && " People you added by name keep their access."}</>
            : "There's nothing here that Drive Auditor can change."} <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
          : <p className="mt-3">{job.status === "completed" ? "Finished. " : job.status === "cancelled" ? "Stopped. " : "Paused. "}
            {plural(job.succeeded, "item")} done of {count(job.total)}{job.failed ? `, ${count(job.failed)} not changed` : ""}. {job.message}</p>}
        {preview && !special && job.others.length > 0 && <p className="mt-3 rounded-md bg-mid-bg p-3 text-mid [overflow-wrap:anywhere]">
          {plural(job.others.reduce((sum, item) => sum + item.count, 0), "item")} here {job.others.length === 1 && job.others[0]!.count === 1 ? "belongs" : "belong"} to other
          people: {job.others.slice(0, 4).map((item) => `${item.owner || "a shared drive"} (${count(item.count)})`).join(", ")}{job.others.length > 4
            && ` and ${plural(job.others.length - 4, "other owner")}`}. The owners keep their files and
          their own access. {job.owned_only ? `These files are inside your folders. ${job.link ? "The public link on your folders" : "The people you're changing"} would ${job.new_role
            ? "have less access to them through those folders" : job.link ? "stop opening them" : "no longer be able to open them through those folders"}. Anything shared directly on a file stays the same.`
            : "Google lets you change their sharing, and the owners can turn it back on."}</p>}
        {job.places.length > 0 && <ul className="mt-3 max-h-72 overflow-y-auto rounded-md border border-line">
          {job.places.map((place) => <Place key={place.id} place={place} preview={preview} copying={copying} leaving={leaving} adding={adding} />)}
          {job.place_count > job.places.length && <li className="px-3 py-2 text-soft">and {plural(job.place_count - job.places.length, copying || leaving ? "more file" : "more place")}</li>}</ul>}
        {!preview && !task && job.problems.length > 0 && <div className="mt-3"><p className="font-medium">Worth checking</p>
          <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto text-xs">{job.problems.map((item, at) => <li key={at} className="[overflow-wrap:anywhere]">
            <strong>{item.name}</strong> {item.message ?? RESULT[item.status]}</li>)}</ul></div>}
        {job.skipped.length > 0 && <div className="mt-3"><p className="font-medium">{plural(job.skipped.length, "place")} {preview ? "would stay" : "stayed"} the same</p>
          <ul className="mt-1 max-h-40 space-y-1.5 overflow-y-auto text-xs">{job.skipped.map((item) => <li key={`${item.file_id} ${item.reason}`}
            className="[overflow-wrap:anywhere]"><span className="font-medium">{item.name}</span>{item.count > 1 && ` (${plural(item.count, "item")})`}
            <span className="block text-soft">{whyNot(item)}</span></li>)}</ul></div>}
        {preview && job.total > 0 && !ready && <Setup profile={profile} onAllow={onAllow} />}
        {!preview && !task && copying && job.succeeded > 0 && <p className="mt-3 rounded-md bg-tint p-3">Your copies are in My Drive, in the folder <strong>{job.archive}</strong>.
          You can find them again under <a className="text-accent hover:underline" href={href("copies")} onClick={onClose}>My copies</a> and in Files.</p>}
        {preview && !special && job.total > 0 && ready && <p className="mt-3 text-xs text-soft">There's no undo button. History records who had what access, so
          you can share again in Drive if you need to. An encrypted backup is saved first.</p>}
      </>}
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        {task ? <><Button disabled={!task.total} onClick={() => send("cancel")}>Stop for good</Button><Button onClick={() => send("pause")}>Pause</Button></>
          : job?.status === "paused" ? <><Button disabled={busy} onClick={() => send("cancel")}>Stop for good</Button>
            <Button kind="main" disabled={busy || !ready} onClick={() => send("resume")}>Continue</Button></>
          : preview && job.total > 0 ? <><Button onClick={onClose}>Cancel</Button>
            <Button kind="main" disabled={busy || !ready || Boolean(profile.task)} onClick={() => send("execute")}>
              {copying ? `Make ${plural(job.total, "copy", "copies")}` : leaving ? `Leave ${plural(job.total, "file")}` : adding ? `Add me to ${plural(job.total, "item")}` : `${job.new_role ? "Change" : "Remove"} access on ${plural(job.total, "item")}`}</Button></>
          : <Button onClick={onClose}>Close</Button>}
      </div>
    </div>
  </dialog>;
}
