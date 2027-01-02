import { CornerDownRight, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type ChangeRequest, type Job, type OthersReason, type JobPerson, type JobPlace, type JobSummary, type Profile } from "../api/client";
import { size } from "../lib/preview";
import { ago, count, date, DATE_FROM, folderOf, NO_HISTORY, plural, roleText, who } from "../lib/format";
import { useTask } from "./Account";
import { FileIcon } from "./FileIcon";
import { KeepPeople } from "./KeepPeople";
import { MoveTo } from "./MoveTo";
import { DriveName, SavedCopy } from "./SavedCopy";
import { newName } from "../lib/moves";
import { href } from "../lib/route";
import { Button, Message, Tabs } from "./ui";

export function jobTitle(job: Pick<JobSummary, "action" | "new_role" | "link" | "who" | "target">): string {
  const who = job.link ? "anyone with the link" : job.who.length ? job.who[0]! + (job.who.length > 1 ? ` and ${plural(job.who.length - 1, "other address", "other addresses")}` : "") : "one person or group";
  if (job.action === "copy") return `Copy files owned by ${job.who.length ? who : "other people"}`;
  if (job.action === "leave") return "Leave files you've copied";
  if (job.action === "copy_leave") return "Copy, then remove yourself";
  if (job.action === "abandon") return "Remove yourself without a copy";
  if (job.action === "add_me") return "Add yourself by name";
  if (job.action === "move") return `Move your files to "${job.target.new ?? job.target.name}"`;
  if (job.action === "gather") return "Gather files that aren't in any folder";
  if (job.action === "file_group") return `File a group as "${job.target.group}"`;
  if (job.action === "rename") return "Rename folders";
  if (job.action === "rename_back") return "Change folder names back";
  if (job.action === "move_back") return "Move files back";
  if (job.action === "restore_dates") return "Put old dates back";
  if (job.action === "change_role") return `Limit ${who} to ${job.new_role === "reader" ? "viewing" : "commenting"}`;
  return job.link ? "Stop link sharing" : `Remove access for ${who}`;
}

type Skipped = Job["skipped"][number];
function whyNot({ reason, owner, owned_by_me, reach }: Skipped): string {
  if (reason === "no_copy") return "You don't have your own copy yet. Make one first.";
  if (reason === "yours") return "You own this.";
  if (reason === "not_yours") return `${owner ?? "Someone else"} owns this, so it stays where it is.`;
  if (reason === "holds_others") return "Other people have files in this folder, and they would move with it. Open it and move your own files instead.";
  if (reason === "not_yours_name") return `${owner ?? "Someone else"} owns this, so its name stays.`;
  if (reason === "same_name") return "It already has this name.";
  if (reason === "renamed_since") return "It has been renamed again since.";
  if (reason === "already_there") return "It's already in that folder.";
  if (reason === "inside_itself") return "A folder can't be moved into itself.";
  if (reason === "hidden_folder" || reason === "maybe_hidden") return "This may be in a folder of someone else's that you can't see, because other people can open it. Moving it could take it away from them.";
  if (reason === "added_directly") return "Nobody gets this from a folder you can't see, so filing it here wouldn't make it private. To keep them on it, tick it in the list below the groups and choose Move. To take them off, choose Remove people.";
  if (reason === "outside_my_drive") return "This is in a folder outside My Drive, where Google Drive keeps backups of computers and USB drives. Moving or renaming it could upset the backup, so it stays.";
  if (reason === "unconfirmed") return "Drive never confirmed this move. Press Update, then try again.";
  if (reason === "no_old_folder") return "It wasn't in any folder before.";
  if (reason === "moved_since") return "It has been moved again since.";
  if (reason === "old_folder_gone") return "The folder it came from is gone, or you can no longer open it.";
  if (reason === "old_folder_hidden") return "Google doesn't show who can open the folder it came from.";
  if (reason === "already_named") return "You're already on this by name.";
  if (reason === "not_a_file") return "Only single files can be left, not folders or items in shared drives.";
  if (reason === "through_folder") return "This reaches you through a folder, so you can't leave it by itself.";
  if (reason === "in_shared_drive") return "This is in a shared drive. Its managers decide who's in it.";
  if (reason === "not_named") return "You aren't named on this. It reaches you through a link, a group or a domain, so there's nothing to take you off.";
  if (reason === "shortcut") return "A shortcut only points to something somewhere else, so there's nothing in it to copy.";
  if (reason === "no_copying") return "The owner blocks copying, so this can't be saved here. You could ask them for it.";
  if (reason === "not_all_copied") return "Some files inside can't be copied, so you'd stay on this folder.";
  if (reason === "others" && reach === "above") return `This is a folder above what you ticked, owned by ${owner ?? "someone else"}. The access comes from there, so it stays as it is. For your own files inside, open that folder and choose Move my files out.`;
  if (reason === "others") return `${reach === "inside" ? "This is inside a folder you ticked. " : ""}${owner ? `${owner} owns this` : "Someone else owns this"}, so its sharing is left alone.`;
  if (reason === "others_folder") return `You own this, but the access comes from ${owner ? `a folder owned by ${owner}` : "someone else's folder"}. That's for them to change.`;
  if (reason === "kept") return "You marked this as public on purpose, or it's inside something you marked.";
  if (reason === "holds_kept") return "Something inside is marked as public on purpose, and would lose its link too.";
  if (reason === "own_address") return "This is one of your own addresses, so your access stays.";
  if (reason === "own_unclear") return "Google doesn't show which of these people is you, so this is left alone.";
  if (reason === "own_access") return "Your own access depends on this, so changing it could lock you out.";
  if (reason === "shared_drive") return "This comes from a shared drive. Its managers can change it.";
  if (owned_by_me) return "Google won't let you change this.";
  return owner ? `Ask ${owner}, who owns it.` : "Only its owner can change it.";
}
/** Which things belong to other people, and where they are compared with what was ticked. */
function Theirs({ items }: { items: Skipped[] }) {
  const named = (found: Skipped[]) => <>{found.slice(0, 3).map((item, index) => <span key={item.file_id}>{index > 0 && ", "}<DriveName id={item.file_id} name={item.name} /> ({item.owner ?? "someone else"})</span>)}{found.length > 3 && ` and ${count(found.length - 3)} more`}</>;
  const above = items.filter((item) => item.reach === "above"), inside = items.filter((item) => item.reach === "inside"), ticked = items.filter((item) => item.reach === "chosen");
  return <ul className="mt-1 list-disc space-y-1 pl-5 [overflow-wrap:anywhere]">
    {above.map((item) => <li key={item.file_id}><strong>A folder above:</strong> <DriveName id={item.file_id} name={item.name} />, owned by {item.owner ?? "someone else"}. {item.picked ? `${plural(item.picked, "item")} you ticked ${item.picked === 1 ? "gets" : "get"} this access from it` : "The access comes from it"}, even if you own what's inside.{" "}
      <span className="text-mid">Choosing a reason would change the whole folder: {plural(item.count, "item")}, not just what you ticked.</span></li>)}
    {inside.length > 0 && <li><strong>Inside what you ticked:</strong> {named(inside)}. {inside.length === 1 ? "It's" : "They're"} also shared separately from your folder.</li>}
    {ticked.length > 0 && <li><strong>Ticked by you:</strong> {named(ticked)}.</li>}</ul>;
}

/** Folders of other people that give the access being changed. Listed once each, because no run can change what they give. */
function Held({ folders, who, preview, lowering, onMove, onEnd }: { onEnd?: (ids: string[]) => void; folders: Skipped[]; who: string[]; preview: boolean; lowering: boolean; onMove?: (folder: Skipped) => void }) {
  const hidden = folders.filter((item) => item.owned_by_me).map((item) => item.file_id);
  return <section className="mt-3 rounded-md bg-mid-bg p-3 text-mid"><p className="font-medium">{plural(folders.reduce((sum, item) => sum + item.count, 0), "item")} {preview ? "left out" : "were left out"}, because a folder above gives this access</p>
    <p className="mt-1 text-xs">Google passes a folder's sharing to everything in it, so it can't be {lowering ? "lowered" : "taken off"} on each file. Running this again won't change that.</p>
    <ul className="mt-2 max-h-56 space-y-2 overflow-y-auto text-xs">{folders.map((item) => <li key={item.file_id} className="[overflow-wrap:anywhere]">
      {item.owned_by_me ? <><DriveName id={item.file_id} name={item.name} /> is in a folder Google doesn't show you. Moving it to a folder of your own is the way out.</>
        : <><DriveName id={item.file_id} name={item.name} />, a folder owned by {item.owner ?? "someone else"} ({plural(item.count, "item")} inside).{" "}
          {item.owner && who.includes(item.owner) ? "Its owner is who you're changing, so the way out is to move your own files to a folder of yours."
            : `You can ask ${item.owner ?? "its owner"} to change the folder, or move your own files to a folder of yours.`}{" "}
          <a className="text-accent hover:underline" href={`https://drive.google.com/drive/folders/${encodeURIComponent(item.file_id)}`} target="_blank" rel="noreferrer">Open the folder in Drive</a>{onMove && <Button className="mt-1 text-ink" onClick={() => onMove(item)}>Move my files out of this folder</Button>}</>}</li>)}</ul>
    {onEnd && hidden.length > 0 && <Button className="mt-2 text-ink" onClick={() => onEnd(hidden)}>{hidden.length === 1 ? "Move it to a folder of mine" : `Move these ${count(hidden.length)} to a folder of mine`}</Button>}
    <p className="mt-2 text-xs">Moving a file also ends the access of everyone else who only has it through that folder.</p></section>;
}

const REASONS: [OthersReason, string][] = [["personal", "It has something personal of mine in it"], ["family", "Someone in my family shared it by accident"],
  ["direct", "Someone outside my family shared it with only me"]];
const RESULT: Record<string, string> = { succeeded: "Done", failed: "Not changed", skipped: "Left alone", started: "Not confirmed", unconfirmed: "Not confirmed",
  removed_via_parent: "Done", changed_via_parent: "Done" };

const STEP = { reader: 0, commenter: 1, writer: 2, fileOrganizer: 3, organizer: 4, owner: 5 };
const called = (person: JobPerson) => person.me ? "You" : person.name ?? who(person);

/** One line of names, which opens to show each address and what they can do. */
function People({ label, people, few }: { label: string; people: JobPerson[]; few: boolean }) {
  const [open, setOpen] = useState(few && people.length <= 6);
  const names = people.slice(0, 3).map(called).join(", ");
  return <div className="mt-0.5 text-xs [overflow-wrap:anywhere]"><button type="button" className="text-left hover:underline" aria-expanded={open} onClick={() => setOpen(!open)}>
    <span className="text-soft">{label}:</span> {open ? plural(people.length, people.some((person) => person.type !== "user") ? "entry" : "person", people.some((person) => person.type !== "user") ? "entries" : "people") : `${names}${people.length > 3 ? ` and ${count(people.length - 3)} more` : ""}`}{" "}
    <span className="text-accent">{open ? "Hide" : "Show"}</span></button>
    {open && <ul className="mt-0.5 space-y-0.5 border-l border-line pl-2">{people.map((person) => <li key={person.id}>{called(person)}
      <span className="text-soft">{(person.me || person.name) && person.email ? ` (${person.email})` : ""}{person.type === "group" ? ", a group," : ""} {person.was ? `${roleText[person.was]} → ${roleText[person.role]}` : roleText[person.role]}{person.kept && ", added back by name"}{person.items > 0 && `, on ${plural(person.items, "item")}`}</span></li>)}</ul>}</div>;
}

function Moving({ place, preview, few, grouped }: { place: JobPlace; preview: boolean; few: boolean; /** They all go to one folder, named above the list. */ grouped: boolean }) {
  const { move } = place;
  const keeps = move?.keeps.filter((person) => !person.was) ?? [], more = move?.keeps.filter((person) => person.was && STEP[person.role] > STEP[person.was]) ?? [];
  const less = move?.keeps.filter((person) => person.was && STEP[person.role] < STEP[person.was]) ?? [];
  return <li className="flex items-start gap-2 border-b border-line px-3 py-2 last:border-0">
    <span className="mt-0.5"><FileIcon mime={place.mime_type ?? ""} /></span>
    <div className="min-w-0 flex-1"><p className="[overflow-wrap:anywhere]"><DriveName id={place.file_id} name={place.name} /></p>
      <p className="text-xs text-soft [overflow-wrap:anywhere]">From: {folderOf(place.path)}{move?.to && `. To: ${folderOf(move.to === "/" ? "/" : `${move.to}/`)}`}{move?.inside && !grouped && `. Keeps its folder, ${move.inside}`}</p>
      {move && <>
        {move.loses.length > 0 && <People label={preview ? "Loses access" : "Expected to lose access"} people={move.loses} few={few} />}
        {move.gains.length > 0 && <People label={preview ? "Gains access" : "Gained access"} people={move.gains} few={few} />}
        {more.length > 0 && <People label={preview ? "Can do more in the new folder" : "Can do more now"} people={more} few={few} />}
        {less.length > 0 && <People label={preview ? "Can do less afterwards" : "Can do less now"} people={less} few={few} />}
        {preview && move.ending && keeps.length > 0 && <p className="text-xs text-mid">{move.unclear ? "Drive doesn't say where the access of those below comes from. If it's from a folder you can't see, they lose it. Drive is asked again afterwards, and you'll be told." : "Those below were added to the file itself, so moving it doesn't end their access. Remove them separately."}</p>}
        {keeps.length > 0 && <People label={preview ? "Keeps access" : "Kept access"} people={keeps} few={few} />}
        {!move.known ? <p className="text-xs text-mid">Google doesn't show everyone who can open this.</p>
          : move.loses.length + move.gains.length + move.keeps.length === 0 && <p className="text-xs text-soft">Only you can open it, before and after.</p>}
        {preview && move.twin && <p className="text-xs text-mid [overflow-wrap:anywhere]">You have a file with the same name and size at {folderOf(`${move.twin}/`)}. One of them may be a spare.</p>}</>}
      {!preview && place.message && <p className="text-xs text-mid [overflow-wrap:anywhere]">{place.message}</p>}</div>
    {!preview && <span className="text-right text-xs text-soft">{RESULT[place.status]}{place.status === "succeeded" && move?.folder && <a className="block text-accent hover:underline"
      href={`https://drive.google.com/drive/folders/${encodeURIComponent(move.folder)}`} target="_blank" rel="noreferrer">Open folder</a>}</span>}
  </li>;
}

function Renaming({ place, preview, few }: { place: JobPlace; preview: boolean; few: boolean }) {
  return <li className="flex items-start gap-2 border-b border-line px-3 py-2 last:border-0">
    <span className="mt-0.5"><FileIcon mime={place.mime_type ?? ""} /></span>
    <div className="min-w-0 flex-1 [overflow-wrap:anywhere]"><p><DriveName id={place.file_id} name={`${place.rename!.old} → ${place.rename!.new}`} /></p>
      <p className="text-xs text-soft">{folderOf(place.path)}</p>
      {place.people && place.people.length > 0 && <People label="They'll see the new name too" people={place.people} few={few} />}
      {!preview && place.message && <p className="text-xs text-mid">{place.message}</p>}</div>
    {!preview && <span className="text-xs text-soft">{RESULT[place.status]}</span>}</li>;
}

function Dated({ place, preview }: { place: JobPlace; preview: boolean }) {
  const { altered, old, source } = place.date!;
  return <li className="flex items-start gap-2 border-b border-line px-3 py-2 last:border-0">
    <span className="mt-0.5"><FileIcon mime={place.mime_type ?? ""} /></span>
    <div className="min-w-0 flex-1 [overflow-wrap:anywhere]"><p><DriveName id={place.file_id} name={place.name} /></p>
      <p className="text-xs text-soft">{folderOf(place.path)}</p>
      <p className="text-xs">{date(altered)} → <strong>{date(old)}</strong> <span className={source === "created" || source === "unclear" ? "text-mid" : "text-soft"}>{DATE_FROM[source]}</span></p>
      {preview && place.date!.no_history && <p className="text-xs text-mid">{NO_HISTORY}.</p>}
      {!preview && place.message && <p className="text-xs text-mid">{place.message}</p>}</div>
    {!preview && <span className="text-xs text-soft">{RESULT[place.status]}</span>}</li>;
}

function Place({ place, preview, few, copying, leaving, adding }: { place: JobPlace; preview: boolean; few: boolean; copying: boolean; leaving: boolean; adding: boolean }) {
  const owners = place.owners_inside ?? [];
  return <li className="flex items-start gap-2 border-b border-line px-3 py-2 last:border-0">
    <span className="mt-0.5"><FileIcon mime={place.mime_type ?? ""} /></span>
    <div className="min-w-0 flex-1">
      <p className="[overflow-wrap:anywhere]"><DriveName id={place.file_id} name={place.name} /></p>
      <p className="text-xs text-soft [overflow-wrap:anywhere]">{folderOf(place.path)}</p>
      <p className={`text-xs [overflow-wrap:anywhere] ${place.owned_by_me || copying ? "text-soft" : "text-mid"}`}>Owned by {place.owned_by_me ? "you" : place.owner_name ? `${place.owner_name} (${place.owner})` : place.owner ?? "a shared drive"}</p>
      {place.people && (place.people.length ? <People label={copying || leaving || adding ? "Shared with" : "Keeps access"} people={place.people} few={few} />
        : <p className="mt-0.5 text-xs text-soft">{place.people_known ? copying || leaving || adding ? "Google shows nobody else on this." : "Nobody else is on this." : "Google doesn't show you who else is on this."}</p>)}
      {place.below > 0 && <p className="mt-0.5 flex items-center gap-1 text-xs"><CornerDownRight size={12} aria-hidden />
        Also applies to {plural(place.below, "item")} inside{!preview && place.below_others > 0 && `, ${count(place.below_others)} owned by other people`}</p>}
      {owners.length > 0 && <p className="mt-0.5 text-xs text-mid [overflow-wrap:anywhere]">Inside, {owners.slice(0, 3).map((item) => `${count(item.count)} owned by ${item.mine ? "you" : item.owner ?? "a shared drive"}`).join(", ")}{owners.length > 3 && ` and ${plural(owners.length - 3, "other owner")}`}</p>}
      {place.people_inside && place.people_inside.length > 0 && <People label="Also on some items inside" people={place.people_inside} few={false} />}
      {preview && place.reach === "above" && <p className="mt-0.5 text-xs text-mid">The access you chose starts at this folder, so it has to change here.{!place.owned_by_me && ` That changes the whole folder, which ${place.owner ?? "someone else"} owns, not just what you ticked.`}</p>}
      {preview && !copying && place.reach === "inside" && <p className="mt-0.5 text-xs text-soft">Inside something you chose, and shared separately.</p>}
      {preview && place.refused && <p className="mt-0.5 text-xs text-mid">Google refused this last time, and may again. If it does, open it in Drive and choose Share.</p>}
      {preview && place.remains && <p className="mt-0.5 text-xs text-mid">They still {roleText[place.remains.role]?.replace(/^can /, "could ")} this afterwards, through "{place.remains.name}", a folder owned by {place.remains.owner ?? "someone else"}.</p>}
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
          folder, after you confirm. It can also take you off things other people shared with you, or add you by name to files you can already edit, if you ask. It can also move files you own to another folder of yours, and rename your folders. When it files a suggested group, it also fills in empty descriptions. It doesn't open, edit or delete files. You can go back to read-only at any time from the left menu.</p>
        <Button className="mt-2" disabled={Boolean(profile.task)} onClick={onAllow}>
          {waiting ? "Finish in the browser tab that opened…" : "Allow changes with Google"}</Button></li>}
    </ol>
  </section>;
}

export function ChangeDialog({ request: first, job: jobId, profile, onAllow, onClose, onChanged, onEnded, onBusy }: {
  request?: ChangeRequest; job?: string; profile: Profile; onAllow: () => void; onClose: () => void; onChanged: () => void; /** Called first when a run ends, so ticks are right before the lists load again. */ onEnded: (job: string) => Promise<void>; onBusy: () => void;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const [request, setRequest] = useState(first);
  const [job, setJob] = useState<Job>();
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState(false);
  const [choosing, setChoosing] = useState(false);  // There are choices that the preview doesn't show yet.
  const [waiting, setWaiting] = useState<string>();
  const slug = profile.slug;
  const reload = (id: string) => api<Job>(`/jobs/${id}`, { profile: slug }).then(setJob);
  const { task, follow } = useTask((ended) => {
    setBusy(false);
    setProblem(ended.status === "failed" ? ended.message : undefined);
    if (ended.job_id) void reload(ended.job_id);
    void (ended.job_id ? onEnded(ended.job_id) : Promise.resolve()).then(onChanged);
  });
  useEffect(() => {
    const dialog = panel.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  const unplaced = request?.action === "move" && !request.to_folder && !request.to_new;
  useEffect(() => {
    if (unplaced) return;
    let current = true, told = false;
    let again: ReturnType<typeof setTimeout>;
    setProblem(undefined);
    setJob(undefined);
    setChoosing(false);
    // While a sync runs, ask again until it ends. Then the preview uses what the sync found.
    const load = () => (request ? api<Job>("/jobs/plan", { method: "POST", profile: slug, body: request }) : api<Job>(`/jobs/${jobId}`, { profile: slug }))
      .then((found) => {
        if (!current) return;
        setWaiting(undefined);
        setJob(found);
        if (profile.task?.job_id === found.id) follow(profile.task.id);
      }).catch((error: Error) => {
        if (!current) return;
        const busy = error instanceof ApiError ? error.busy : undefined;
        setWaiting(busy);
        if (!busy) return setProblem(error.message);
        if (!told) onBusy();
        told = true;
        again = setTimeout(load, 1500);
      });
    void load();
    return () => { current = false; clearTimeout(again); };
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
  const both = (job?.action ?? request?.action) === "copy_leave";
  const abandoning = (job?.action ?? request?.action) === "abandon";
  const moving = ["move", "gather", "file_group", "move_back"].includes(job?.action ?? request?.action ?? "");
  const renaming = ["rename", "rename_back"].includes(job?.action ?? request?.action ?? "");
  const dating = (job?.action ?? request?.action) === "restore_dates";
  const special = copying || leaving || adding || both || abandoning || moving || renaming || dating;  // Not a change to someone else's access.
  const ending = Boolean(job?.places.some((place) => place.move?.ending)), allEnding = Boolean(job?.places.every((place) => place.move?.ending));
  const choices: [string, string][] = [["remove", request?.link ? "Turn off the link" : "Remove access"],
    ...(request?.link ? [] : [["commenter", "Can comment"] as [string, string]]), ["reader", "Can only view"]];
  const ready = profile.can_change && profile.backup.ready;
  const heading = dating ? "Put old dates back" : renaming ? "Rename folders" : moving ? "Move files" : copying ? "Make copies" : leaving || both || abandoning ? "Remove yourself" : adding ? "Add yourself" : "Change sharing";
  // Taking a name off doesn't close other ways in.
  const stillOpen = job && job.action === "remove" && !job.link ? job.places.filter((place) => place.people?.some((person) => person.type !== "user")).length : 0;
  const held = job?.skipped.filter((item) => item.reason === "held_above") ?? [];
  const same = job?.skipped.filter((item) => item.reason !== "held_above") ?? [];
  const hiding = same.filter((item) => item.reason === "hidden_folder" || item.reason === "maybe_hidden").map((item) => item.file_id);
  // One line for each reason, however many files it stopped.
  const problems = new Map<string, Map<string, string>>();
  for (const item of job?.problems ?? []) {
    const why = item.message ?? RESULT[item.status] ?? "";
    problems.set(why, (problems.get(why) ?? new Map<string, string>()).set(item.file_id, item.name));
  }
  const leaves = job ? job.total - job.copy_count : 0;
  // Only asked when files were chosen, because it's an answer about those files.
  const askWhy = preview && !special && Boolean(request?.file_ids) && (Boolean(request?.others_reason) || job.skipped.some((item) => item.reason === "others"));
  return <dialog ref={panel} aria-label={heading} onCancel={(event) => { event.preventDefault(); onClose(); }}
    className="m-auto max-h-[90dvh] w-full max-w-2xl rounded-lg border border-line bg-card text-ink shadow-xl backdrop:bg-black/40">
    <div className="p-5">
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-lg font-semibold [overflow-wrap:anywhere]">{job ? jobTitle(job) : heading}</h2>
        <Button kind="quiet" aria-label="Close" className="px-1.5" onClick={onClose}><X size={18} /></Button></div>
      {request && !special && !task && (!job || preview) && <div className="mt-3"><Tabs label="What to do" value={request.new_role ?? "remove"} options={choices}
        onChange={(value) => setRequest(value === "remove" ? { ...request, action: "remove", new_role: undefined }
          : { ...request, action: "change_role", new_role: value as "reader" | "commenter" })} /></div>}
      {problem && <p role="alert" className="mt-3 rounded-md bg-mid-bg p-3 text-mid">{problem}</p>}
      {request?.action === "move" && !task && (!job || preview) && <MoveTo request={request} name={job?.target.name} onChoose={setRequest} />}
      {!job && !problem && !unplaced && (waiting ? <div role="status" className="mt-4"><p>{waiting}</p><progress className="mt-2 w-full accent-accent" />
        <p className="mt-1 text-soft">Your preview opens here by itself when that ends. You can also close this and come back later.</p></div> : <Message title={request?.end_hidden ? "Asking Drive who can open each file. This can take a minute for a large group…" : "Working out what would change…"} />)}
      {job && <>
        {task ? <div role="status" className="mt-3">
          <p className="mb-1.5">{task.total ? `${count(task.count)} of ${count(task.total)} ${copying ? "copied" : both ? "copied or checked" : "changed or checked"}` : `${task.stage || "Starting"}…`}</p>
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
          : preview && both && job.total > 0 ? <div className="mt-3 space-y-2"><p>Nothing has changed yet. This would first save <strong>{plural(job.copy_count, "copy", "copies")}</strong>
              {job.size > 0 && ` (about ${size(job.size)} of your storage)`} in your folder called <strong>{job.archive}</strong>{leaves > 0 && <>, then take you off <strong>{plural(leaves, "item")}</strong> that other people
              own</>}. <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            {job.already > 0 && <p>{plural(job.already, "more file")} already {job.already === 1 ? "has" : "have"} a copy.</p>}
            {leaves === 0 && <p className="rounded-md bg-mid-bg p-3 text-mid">You'd stay on everything here, for the reasons below. The copies would still be made.</p>}
            {leaves > 0 && <p className="rounded-md bg-mid-bg p-3 text-mid">Only the owner can let you back in, and your copies won't pick up later changes. Older versions, resolved comments and form responses stay with the original.</p>}
            {job.mine_inside > 0 && <p>{plural(job.mine_inside, "file")} of your own {job.mine_inside === 1 ? "is" : "are"} inside. You keep {job.mine_inside === 1 ? "it" : "them"}, but once you're off the folder you may only find {job.mine_inside === 1 ? "it" : "them"} by searching in Drive.</p>}
            <p className="text-soft">Before you come off a folder, Drive Auditor looks through it in Drive again, including files added since your last sync. If any file has no up-to-date copy, you stay on it.</p></div>
          : preview && abandoning && job.total > 0 ? <div className="mt-3 space-y-2"><p>Nothing has changed yet. This would take you off <strong>{plural(job.total, "item")}</strong> that other people own.{" "}
              <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            <div className="rounded-md bg-high-bg p-3 text-high"><p><strong>No copy is saved.</strong> You can lose {job.total === 1 ? "this" : "these"} for good, because only the owner can let you back in.
              {job.inside > 0 && ` That includes ${plural(job.inside, "file")} inside you haven't copied.`}</p>
              <label className="mt-2 flex items-start gap-2"><input type="checkbox" className="mt-1" checked={sure} onChange={(event) => setSure(event.target.checked)} />I don't need a copy</label></div>
            {job.mine_inside > 0 && <p>{plural(job.mine_inside, "file")} of your own {job.mine_inside === 1 ? "is" : "are"} inside. You keep {job.mine_inside === 1 ? "it" : "them"}, but may only find {job.mine_inside === 1 ? "it" : "them"} by searching in Drive.</p>}
            <p className="text-soft">History keeps the name, owner and address of each one, so you can ask for it later. Anything with a public link still opens for anyone who has the link.</p></div>
          : preview && moving && job.total > 0 ? <div className="mt-3 space-y-2"><p>Nothing has moved yet. This would move <strong>{plural(job.total, "item")}</strong> you own{job.action === "move_back" ? " back to where they were"
              : job.target.group ? <> to a new folder, <strong>{job.target.group}</strong>, inside your private <strong>{job.target.new}</strong> folder</> : <> to <strong>{job.target.new ?? job.target.name}</strong>{job.target.new && (job.action === "gather" ? ", a private folder in My Drive" : ", a new private folder in My Drive")}</>}.{" "}
              <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            <p className="text-soft">A file takes on the sharing of the folder it's in. People who were added to the file itself keep it. Google doesn't always show which of the two it is, so
              someone listed as losing access may keep it, and you'll be told.{job.action === "move" && !ending && !job.places.some((place) => place.move?.loose) && " You can move everything back from History."}{(job.action === "gather" || job.action === "file_group" || job.action === "move" && !ending && job.places.some((place) => place.move?.loose)) && " A file can't go back to being in no folder, but you can move it on from here."}</p>
            {ending && <p className="rounded-md bg-mid-bg p-3 text-mid">{job.places.some((place) => place.move?.unclear) ? (job.total === 1 ? "This file may come" : "These files may come") : job.total === 1 ? "This file comes" : allEnding ? "These files come" : "Some of these files come"} out of a folder you can't see, and Drive Auditor can't put {job.total === 1 ? "it" : "them"} back there. People listed
              under "Loses access" can't open {job.total === 1 ? "it" : "them"} afterwards, and Drive is asked again to make sure.</p>}
            {job.action === "file_group" && <p className="text-soft">File names stay as they are. Each file's name, dates and camera are saved on this Mac, and in its description in Drive if that's empty.</p>}</div>
          : preview && renaming && job.total > 0 ? <div className="mt-3 space-y-2"><p>Nothing has been renamed yet. This would rename <strong>{plural(job.total, "folder")}</strong> you own.{" "}
              <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            <p className="text-soft">Sharing, links and what's inside stay the same. People who can open a folder see its new name. You can change the names back from History.</p></div>
          : preview && dating ? <div className="mt-3 space-y-2"><p>Nothing has changed yet. This would set the modified date of <strong>{plural(job.total, "item")}</strong> you own back to an
              older one. <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            {request?.guesses && <p className="rounded-md bg-mid-bg p-3 text-mid">{job.places.some((place) => place.date?.source === "unclear") ? "These items changed around the time a change was interrupted. Google or an edit may have set the date they have now, so only put the old one back if you know nobody edited them."
              : "These dates are guesses. Each one is the day the item was created or uploaded, which may not be when it was last edited."}</p>}
            <p className="text-soft">Contents and sharing stay the same. Each item is looked at in Drive first, and one that has been edited since keeps its date. If Google doesn't accept the first
              folder, document or file, the others like it aren't tried.</p>
            <p className="text-soft">An old date is the latest one seen before the change. Google's version history shows later edits to Docs, Sheets and Slides, but for other files and folders an edit made between a backup and the change can be missed.</p></div>
          : preview && moving ? <p className="mt-3">There's nothing here to move. <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
          : preview && adding && job.total > 0 ? <div className="mt-3 space-y-2"><p>Nothing has changed yet. This would add your own account by name to{" "}
              <strong>{plural(job.total, "item")}</strong> you can already edit. <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
            <p className="text-soft">You'd keep the access you have now, even if a link or a group is later turned off. The owner and everyone on it can see you're listed.
              For a folder, this also covers everything inside. Drive Auditor can only add the account that's signed in, never anyone else.</p></div>
          : preview ? <p className="mt-3">{job.total ? <>Nothing has changed yet. This would affect <strong>{plural(job.total, "item")}</strong>,
            by changing sharing in {plural(job.place_count, "place")}.{job.link && !job.new_role && " People you added by name keep their access."}</>
            : "There's nothing here that Drive Auditor can change."} <span className="text-soft">Based on your sync {ago(job.last_sync_at)}.</span></p>
          : <p className="mt-3">{job.status === "completed" ? "Finished. " : job.status === "cancelled" ? "Stopped. " : "Paused. "}
            {plural(job.succeeded, "item")} done of {count(job.total)}{job.failed ? `, ${count(job.failed)} not changed` : ""}. {job.message}</p>}
        {preview && stillOpen > 0 && <p className="mt-3 rounded-md bg-mid-bg p-3 text-mid">In {plural(stillOpen, "place")} here, a link, a group or a whole domain stays on. It could still let them in, so close that too if you want them out. "Keeps access" shows which.</p>}
        {askWhy && <fieldset className="mt-3 rounded-md border border-line bg-paper p-3"><legend className="px-1 font-medium">Some of these belong to other people</legend>
          <Theirs items={job.skipped.filter((item) => item.reason === "others")} />
          <p className="mt-2 text-soft">Their sharing stays as it is, unless one of these is true. Drive Auditor can't tell for sure, so it's your call.</p>
          <div className="mt-2 space-y-1">{([[undefined, "None of these. Leave their sharing alone"], ...REASONS] as [OthersReason | undefined, string][]).map(([value, label]) =>
            <label key={label} className="flex items-start gap-2"><input type="radio" name="others" className="mt-1" checked={request!.others_reason === value}
              onChange={() => setRequest({ ...request!, others_reason: value })} />{label}</label>)}</div></fieldset>}
        {preview && !special && job.others.length > 0 && <p className="mt-3 rounded-md bg-mid-bg p-3 text-mid [overflow-wrap:anywhere]">
          {plural(job.others.reduce((sum, item) => sum + item.count, 0), "item")} here {job.others.length === 1 && job.others[0]!.count === 1 ? "belongs" : "belong"} to other
          people: {job.others.slice(0, 4).map((item) => `${item.owner || "a shared drive"} (${count(item.count)})`).join(", ")}{job.others.length > 4
            && ` and ${plural(job.others.length - 4, "other owner")}`}. The owners keep their files and
          their own access. {!job.others_reason ? `These files are inside your folders. ${job.link ? "The public link on your folders" : "The people you're changing"} would ${job.new_role
            ? "have less access to them through those folders" : job.link ? "stop opening them" : "no longer be able to open them through those folders"}. Anything shared directly on a file stays the same.`
            : "Google lets you change their sharing, and the owners can turn it back on."}</p>}
        {preview && job.losing.length > 0 && <KeepPeople key={job.id} losing={job.losing} keep={request?.keep} onEdit={setChoosing} onKeep={(keep) => setRequest({ ...request!, keep })} />}
        {job.places.length > 0 && <ul className="mt-3 max-h-96 overflow-y-auto rounded-md border border-line">
          {job.places.map((place) => place.date ? <Dated key={place.id} place={place} preview={preview} /> : place.rename ? <Renaming key={place.id} place={place} preview={preview} few={job.places.length <= 3} /> : moving ? <Moving key={place.id} grouped={job.action === "file_group"} place={place} preview={preview} few={job.places.length <= 3} /> : <Place key={place.id} place={place} preview={preview} few={job.places.length <= 3} copying={copying || both && !place.leaving} leaving={leaving || Boolean(place.leaving)} adding={adding} />)}
          {job.place_count > job.places.length && <li className="px-3 py-2 text-soft">and {plural(job.place_count - job.places.length, special ? "more item" : "more place")}</li>}</ul>}
        {!preview && !task && job.problems.length > 0 && <div className="mt-3"><p className="font-medium">Worth checking</p>
          <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto text-xs">{[...problems].map(([why, files]) => <li key={why} className="[overflow-wrap:anywhere]">
            {[...files].map(([id, name], index) => <span key={id}>{index > 0 && ", "}<DriveName id={id} name={name} /></span>)}: {why}</li>)}</ul></div>}
        {held.length > 0 && <Held folders={held} who={job.who} preview={preview} lowering={Boolean(job.new_role)}
          onEnd={task ? undefined : (ids) => setRequest({ action: "move", file_ids: ids, to_new: "Moved files", end_hidden: true })}
          onMove={task ? undefined : (folder) => setRequest({ action: "move", file_ids: [folder.file_id], to_new: newName(folder.name) })} />}
        {preview && request?.action === "move" && !request.end_hidden && hiding.length > 0 && <div className="mt-3 rounded-md bg-mid-bg p-3 text-mid">
          <p>{plural(hiding.length, "file")} may be in a folder you can't see, which lets other people in. Moving {hiding.length === 1 ? "it" : "them"} to a folder of yours ends that access. Drive couldn't confirm where it comes from.</p>
          <Button className="mt-2 text-ink" onClick={() => setRequest({ ...request, file_ids: hiding, end_hidden: true })}>Show who would keep or lose access</Button></div>}
        {same.length > 0 && <div className="mt-3"><p className="font-medium">{plural(same.length, "place")} {preview ? "would stay" : "stayed"} the same</p>
          <ul className="mt-1 max-h-40 space-y-1.5 overflow-y-auto text-xs">{same.map((item) => <li key={`${item.file_id} ${item.reason}`}
            className="[overflow-wrap:anywhere]"><DriveName id={item.file_id} name={item.name} />{item.count > 1 && ` (${plural(item.count, "item")})`}
            <span className="block text-soft">{whyNot(item)}</span></li>)}</ul></div>}
        {preview && job.total > 0 && !ready && <Setup profile={profile} onAllow={onAllow} />}
        {!preview && !task && (copying || both && job.copy_count > 0) && job.succeeded > 0 && <p className="mt-3 rounded-md bg-tint p-3">Your copies are in My Drive, in the folder <strong>{job.archive}</strong>.
          You can find them again under <a className="text-accent hover:underline" href={href("copies")} onClick={onClose}>My copies</a> and in Files.</p>}
        {preview && request?.any_date && <p className="mt-3 rounded-md bg-mid-bg p-3 text-mid">The modified date of {job.total === 1 ? "this item" : "these items"} couldn't be read, so it may show the day of this change afterwards.</p>}
        {preview && job.total > 0 && !renaming && !dating && !copying && <p className="mt-3 text-xs text-soft">Drive Auditor doesn't have Google email anyone about this. People can still notice it if they look in Drive.</p>}
        {preview && !special && job.total > 0 && ready && <p className="mt-3 text-xs text-soft">There's no undo button. History records who had what access, so
          you can share again in Drive if you need to. An encrypted backup is saved first.</p>}
      </>}
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        {task ? <><Button disabled={!task.total} onClick={() => send("cancel")}>Stop for good</Button><Button onClick={() => send("pause")}>Pause</Button></>
          : job?.status === "paused" ? <><Button disabled={busy} onClick={() => send("cancel")}>Stop for good</Button>
            <Button kind="main" disabled={busy || !ready} onClick={() => send("resume")}>Continue</Button></>
          : preview && job.total > 0 ? <><Button onClick={onClose}>Cancel</Button>
            <Button kind="main" disabled={busy || choosing || !ready || Boolean(profile.task) || abandoning && !sure} onClick={() => send("execute")}>
              {copying ? `Make ${plural(job.total, "copy", "copies")}` : leaving ? `Leave ${plural(job.total, "file")}` : abandoning ? `Remove me from ${plural(job.total, "item")}` : both ? [job.copy_count && `Make ${plural(job.copy_count, "copy", "copies")}`, leaves && `${job.copy_count ? "then remove" : "Remove"} me from ${plural(leaves, "item")}`].filter(Boolean).join(", ") : dating ? `Put ${plural(job.total, "date")} back` : renaming ? `Rename ${plural(job.total, "folder")}` : moving ? `Move ${plural(job.total, "item")}` : adding ? `Add me to ${plural(job.total, "item")}` : `${job.new_role ? "Change" : "Remove"} access on ${plural(job.total, "item")}`}</Button></>
          : <>{job?.action === "move" && !preview && !ending && job.succeeded > 0 && !job.places.every((place) => place.move?.loose) && <Button onClick={() => setRequest({ action: "move_back", undo_job: job.id })}>Move back…</Button>}
            {job?.undated && !preview && <Button onClick={() => setRequest(job.undated!)}>Change {plural(job.undated.file_ids?.length ?? 0, "item")} without keeping the date…</Button>}
            {job?.action === "rename" && !preview && job.succeeded > 0 && <Button onClick={() => setRequest({ action: "rename_back", undo_job: job.id })}>Change names back…</Button>}
            <Button onClick={onClose}>Close</Button></>}
      </div>
    </div>
  </dialog>;
}
