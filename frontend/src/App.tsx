import { Archive, Box, Copy, Inbox, FileSearch, Library, Shapes, FolderTree as FoldersIcon, Gauge, History as HistoryIcon, Link2, ListChecks, ListTodo, PackageCheck, Users, Wrench } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type ChangeRequest, type Job, type Profile } from "./api/client";
import { AddAccount, ProfileSwitcher, SyncControl } from "./components/Account";
import { PageGuard } from "./components/PageGuard";
import { AskDialog } from "./components/AskDialog";
import { BuildInfo } from "./components/BuildInfo";
import { ChangeDialog } from "./components/ChangeDialog";
import { LoginStart } from "./components/LoginStart";
import { ScoreBadge } from "./components/Score";
import { FileDrawer } from "./components/FileDrawer";
import { Message } from "./components/ui";
import { SharedContext } from "./lib/data";
import { MarksProvider } from "./lib/marks";
import { href, useRoute } from "./lib/route";
import { Collections } from "./pages/Collections";
import { Dropbox } from "./pages/Dropbox";
import { Files } from "./pages/Files";
import { Finished } from "./pages/Finished";
import { FixList } from "./pages/FixList";
import { Folders } from "./pages/Folders";
import { History } from "./pages/History";
import { Links } from "./pages/Links";
import { OldAccounts } from "./pages/OldAccounts";
import { MyCopies } from "./pages/MyCopies";
import { Overview } from "./pages/Overview";
import { Todo } from "./pages/Todo";
import { Types } from "./pages/Types";
import { People } from "./pages/People";
import { Requests } from "./pages/Requests";
import { Plans } from "./pages/Plans";

const PAGES = {
  overview: { title: "Overview", icon: Gauge, view: Overview },
  todo: { title: "Priority To Do", icon: ListTodo, view: Todo },
  folders: { title: "Folders", icon: FoldersIcon, view: Folders },
  files: { title: "Files", icon: FileSearch, view: Files },
  types: { title: "Types", icon: Shapes, view: Types },
  collections: { title: "Collections", icon: Library, view: Collections },
  people: { title: "People", icon: Users, view: People },
  plans: { title: "Plans", icon: ListChecks, view: Plans },
  links: { title: "Links", icon: Link2, view: Links },
  fix: { title: "Fix list", icon: Wrench, view: FixList },
  finished: { title: "Finished with", icon: PackageCheck, view: Finished },
  old: { title: "Old accounts", icon: Archive, view: OldAccounts },
  copies: { title: "My copies", icon: Copy, view: MyCopies },
  requests: { title: "Requests", icon: Inbox, view: Requests },
  dropbox: { title: "Dropbox", icon: Box, view: Dropbox },
  history: { title: "History", icon: HistoryIcon, view: History },
};

export function App() {
  const { page, params, update } = useRoute();
  const [profiles, setProfiles] = useState<Profile[]>();
  const [problem, setProblem] = useState<string>();
  const [slug, setSlug] = useState(() => localStorage.getItem("account") ?? "");
  const [hoverPreview, setHover] = useState(() => localStorage.getItem("hoverPreview") === "1");
  const [adding, setAdding] = useState(false);
  const [version, setVersion] = useState(0);
  const [note, setNote] = useState<{ text: string; isError: boolean }>();
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  const load = useCallback(() => api<Profile[]>("/profiles")
    .then((found) => { setProfiles(found); setProblem(undefined); })
    .catch((error: Error) => setProblem(error.message)), []);
  useEffect(() => { void load(); }, [load]);

  const notify = useCallback((text: string, isError = false) => {
    clearTimeout(timer.current);
    setNote({ text, isError });
    timer.current = setTimeout(() => setNote(undefined), isError ? 9000 : 4000);
  }, []);
  // Notice a daily sync that is running, or ran while the page was open or in the background.
  useEffect(() => {
    const look = () => { if (document.visibilityState === "visible") void load(); };
    const every = setInterval(look, 60_000);
    document.addEventListener("visibilitychange", look);
    return () => { clearInterval(every); document.removeEventListener("visibilitychange", look); };
  }, [load]);
  const refresh = useCallback(() => setVersion((value) => value + 1), []);
  const setHoverPreview = useCallback((on: boolean) => {
    localStorage.setItem("hoverPreview", on ? "1" : "0");
    setHover(on);
  }, []);
  const openFile = useCallback((file: string) => update({ file }), [update]);
  const [changing, setChanging] = useState<{ request?: ChangeRequest; job?: string }>();
  const propose = useCallback((request: ChangeRequest) => setChanging({ request }), []);
  const openJob = useCallback((job: string) => setChanging({ job }), []);
  const [doneWith, setDoneWith] = useState<string[]>();
  const [asking, setAsking] = useState<string[]>();
  const ask = useCallback((ids: string[]) => setAsking(ids), []);
  const choose = (next: string) => {
    localStorage.setItem("account", next);
    setSlug(next);
    setAdding(false);
    window.location.hash = href("overview");
  };

  const profile = profiles?.find((item) => item.slug === slug) ?? profiles?.[0];
  const ended = useCallback((job: string) => api<Job>(`/jobs/${job}`, { profile: profile?.slug }).then((found) => setDoneWith(found.done_with)).catch(() => undefined), [profile?.slug]);
  const running = useRef<string>(undefined);
  useEffect(() => {
    // Also when its window was closed while it ran.
    const now = profile?.task?.job_id ?? undefined;
    if (running.current && running.current !== now) void ended(running.current);
    running.current = now;
  }, [profile?.task?.job_id, ended]);
  const synced = useRef<Record<string, string | null>>({});
  useEffect(() => {
    if (!profile) return;
    const before = synced.current[profile.slug];
    synced.current[profile.slug] = profile.last_sync_at;
    if (before !== undefined && before !== profile.last_sync_at) refresh();
  }, [profile?.slug, profile?.last_sync_at, refresh]);
  const shared = useMemo(() => ({ profile: profile?.slug ?? "", account: profile?.email ?? "", version, refresh, notify, openFile,
    propose, openJob, doneWith, ask, hoverPreview, setHoverPreview }), [profile?.slug, profile?.email, version, refresh, notify, openFile, propose, openJob, doneWith, ask, hoverPreview, setHoverPreview]);
  const signIn = async (changes: boolean) => {
    try {
      await api("/profiles/auth", { method: "POST", body: { slug: profile!.slug, changes } });
      await load();
    } catch (error) {
      notify((error as Error).message, true);
    }
  };
  const current = PAGES[page as keyof typeof PAGES] ?? PAGES.overview;
  useEffect(() => { document.title = `${current.title} · Drive Auditor`; }, [current.title]);
  const View = current.view;

  const toast = <div role="status" aria-live="polite" className="fixed bottom-5 left-1/2 z-50 -translate-x-1/2">
    {note && <p className={`max-w-[90vw] rounded-md px-4 py-2.5 font-medium shadow-lg ${note.isError ? "bg-high-bg text-high"
      : "bg-accent text-on-accent"}`}>{note.text}</p>}</div>;

  if (problem && !profiles) return <Message title="Drive Auditor can't load">{problem}</Message>;
  if (!profiles) return <Message title="Loading…" />;
  if (!profile || adding) return <main className="px-4">
    <AddAccount notify={notify} onCancel={profile ? () => setAdding(false) : undefined}
      onDone={(added) => { void load().then(() => choose(added)); }} />{toast}</main>;

  return <SharedContext.Provider value={shared}><MarksProvider>
    <div className="md:grid md:min-h-dvh md:grid-cols-[14rem_minmax(0,1fr)]">
      <aside className="flex flex-col border-b border-line bg-card p-4 md:sticky md:top-0 md:h-dvh md:overflow-y-auto md:border-b-0 md:border-r">
        <p className="mb-4 text-base font-semibold tracking-tight">Drive Auditor <span className="rounded bg-tint px-1.5 py-0.5 text-xs font-medium text-accent">beta</span></p>
        <ScoreBadge />
        <nav aria-label="Main" className="mb-5 flex flex-wrap gap-1 md:flex-col">
          {Object.entries(PAGES).map(([key, { title, icon: Icon }]) => <a key={key} href={href(key)}
            aria-current={title === current.title ? "page" : undefined} className={`flex items-center gap-2.5 rounded-md px-2.5
              py-1.5 ${title === current.title ? "bg-tint font-medium text-accent" : "hover:bg-hover"}`}>
            <Icon size={16} aria-hidden />{title}</a>)}</nav>
        <div className="space-y-4 border-t border-line pt-4">
          <ProfileSwitcher profiles={profiles} current={profile} onChange={choose} onAdd={() => setAdding(true)} />
          <SyncControl key={profile.slug} profile={profile} notify={notify} onDone={() => { void load(); refresh(); }} />
          {profile.paused_job && !profile.task && <p className="rounded-md bg-mid-bg p-2 text-xs text-mid">A change to Drive is paused.{" "}
            <button type="button" className="font-medium underline" onClick={() => openJob(profile.paused_job!)}>Review it</button></p>}
          <p className="text-xs text-soft">{profile.can_change ? <>Changes are allowed, and each one asks first.{" "}
            <button type="button" className="text-accent hover:underline" onClick={() => void signIn(false)}>Go back to read-only</button></>
            : "Read-only. Google won't let this sign-in change anything."}</p>
        </div>
        <div className="mt-4 space-y-3 md:mt-auto md:pt-6"><LoginStart notify={notify} /><BuildInfo /></div>
      </aside>
      <main className="min-w-0 max-w-7xl p-4 md:p-6"><PageGuard key={`${profile.slug} ${current.title}`}><View /></PageGuard></main>
    </div>
    {params.file && <FileDrawer key={params.file} id={params.file} onClose={() => update({ file: undefined })} />}
    {changing && <ChangeDialog key={JSON.stringify(changing)} {...changing} profile={profile} onAllow={() => signIn(true)}
      onClose={() => setChanging(undefined)} onChanged={() => { void load(); refresh(); }} onEnded={ended} onBusy={() => void load()} />}
    {asking && <AskDialog ids={asking} onClose={() => setAsking(undefined)} />}
    {toast}
  </MarksProvider></SharedContext.Provider>;
}
