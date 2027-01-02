import { ExternalLink, FileLock2, FolderOpen, Globe, PackageCheck, RefreshCw, Wrench, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type FileDetail } from "../api/client";
import { useChange, useData, useShared } from "../lib/data";
import { ago, date, folderOf, pathTitle, kindOf, reasonText, roleText, yourAccess } from "../lib/format";
import { newName } from "../lib/moves";
import { useMark } from "../lib/marks";
import { previewUrl, size } from "../lib/preview";
import { href } from "../lib/route";
import { ActionButton, Planned } from "./Actions";
import { Reasons } from "./Flag";
import { OriginalFile } from "./OriginalFile";
import { SavedCopy } from "./SavedCopy";
import { PhotoFacts } from "./PhotoFacts";
import { Preview } from "./Preview";
import { Sharing } from "./Sharing";
import { Button, Loaded, RiskBadge } from "./ui";

export function FileDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const state = useData<FileDetail>(`/files/${encodeURIComponent(id)}`);
  const { account, profile, refresh, notify, ask } = useShared();
  const change = useChange();
  const panel = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = panel.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  const [checking, setChecking] = useState(false);
  const busy = useRef(false), wentToDrive = useRef(false);
  const check = useCallback(async (quiet: boolean) => {
    if (busy.current) return;
    busy.current = true;
    setChecking(true);
    try {
      await api(`/files/${encodeURIComponent(id)}/refresh`, { profile, method: "POST" });
      if (!quiet) notify("This now matches Drive.");
      refresh();
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      busy.current = false;
      setChecking(false);
    }
  }, [id, profile, notify, refresh]);
  useEffect(() => { wentToDrive.current = false; }, [id]);
  useEffect(() => {
    // Coming back from Drive, where the owner may have changed this file.
    const back = () => { if (wentToDrive.current && document.visibilityState === "visible") void check(true); };
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [check]);
  const file = state.data;
  const mark = useMark(id);
  return <dialog ref={panel} aria-label="File details" onCancel={(event) => { event.preventDefault(); onClose(); }}
    onClick={(event) => event.target === panel.current && onClose()}
    className="ml-auto mr-0 mt-0 h-dvh max-h-dvh w-full max-w-xl border-l border-line bg-card text-ink backdrop:bg-black/40">
    <div className="p-5">
      <div className="mb-3 flex justify-end">
        <Button kind="quiet" aria-label="Close details" className="px-1.5" onClick={onClose}><X size={18} /></Button></div>
      <Loaded state={state}>{file && <>
        <h2 className="text-lg font-semibold [overflow-wrap:anywhere]">{file.name}</h2>
        <p className="mt-1 text-soft [overflow-wrap:anywhere]" title={pathTitle(file.path)}>{folderOf(file.path)}</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button kind={file.on_fix_list ? "plain" : "main"} disabled={file.on_fix_list}
            onClick={() => change("/fix-list", "POST", { items: [{ kind: "file", value: file.id }] }, "Added to your fix list.")}>
            <Wrench size={15} />{file.on_fix_list ? "On your fix list" : "Add to fix list"}</Button>
          {file.link && <a href={file.link} target="_blank" rel="noreferrer noopener" onClick={() => { wentToDrive.current = true; }} className="inline-flex items-center gap-1.5
            rounded-md border border-line px-3 py-1.5 font-medium hover:bg-hover"><ExternalLink size={15} />Open in Drive</a>}
          <a href={href("folders", { folder: file.is_folder ? file.id : file.breadcrumbs.at(-1)?.id })}
            className="inline-flex items-center gap-1.5 rounded-md border border-line px-3 py-1.5 font-medium hover:bg-hover">
            <FolderOpen size={15} />Show folder</a>
          {mark?.finished !== "above" && <Button title="Only a note on your Mac. Nothing changes in Drive." onClick={() => change("/finished", "POST", { ids: [file.id], finished: !mark?.finished },
            mark?.finished ? "No longer marked as finished with." : "Marked as probably finished with. Nothing changed in Drive.")}><PackageCheck size={15} />{mark?.finished ? "Not finished with" : "Mark finished with"}</Button>}
        </div>
        <p className="mt-3 flex flex-wrap items-center gap-2 text-soft"><span aria-live="polite">{checking ? "Checking Drive…" : `Last checked against Drive ${ago(file.checked_at)}.`}</span>
          <Button kind="quiet" className="py-1" disabled={checking} title="Reads this one from Drive again. Changes nothing there." onClick={() => check(false)}>
            <RefreshCw size={14} />Refresh</Button></p>
        {mark?.finished && <p className="mt-2 text-soft">{mark.finished === "self" ? "You marked this" : "It's inside a folder you marked"} as probably finished with. <a className="text-accent hover:underline" href={href("finished")}>See the list</a></p>}
        {mark?.level && <div className={`mt-3 rounded-md p-3 ${mark.level === "high" ? "bg-high-bg text-high" : "bg-mid-bg text-mid"}`}><Reasons mark={mark} /></div>}
        {previewUrl(file, account) && <div className="mt-4"><Preview file={file} className="h-80" grows />
          <p className="mt-1.5 text-xs text-soft">Click the preview to see it larger. It's shown by Google with your browser's sign-in. If it's blank or asks for access,
            use Open in Drive.</p></div>}

        <h3 className="mb-2 mt-6 font-semibold">Actions</h3>
        <div className="flex flex-wrap gap-2">
          {file.can_share && file.permissions.some((p) => p.type === "anyone")
            && <ActionButton action={file.owned_by_me ? "stopLink" : "closeTheirs"} request={{ action: "remove", link: true, file_ids: [file.id] }} />}
          {(file.kept === "self" || (!file.kept && file.permissions.some((p) => p.type === "anyone"))) && <Button
            onClick={() => change("/public-on-purpose", "POST", { ids: [file.id], kept: !file.kept }, file.kept ? "No longer marked as public on purpose."
              : "Marked as public on purpose. Link changes will leave it alone.")}><Globe size={14} />{file.kept ? "Not on purpose" : "Public on purpose"}</Button>}
          {file.is_folder && <Planned action="matchFolder" label="Match everything inside" />}
          {file.owned_by_me ? <><ActionButton action="move" request={{ action: "move", file_ids: [file.id] }} />{!file.is_folder && <Planned action="noCopy" />}</>
            : <>{file.owner_email && <Button onClick={() => ask([file.id])}><FileLock2 size={14} />Request a fix…</Button>}{file.is_folder && <ActionButton action="moveOut" request={{ action: "move", file_ids: [file.id], to_new: newName(file.name) }} />}{!file.copy_id && <ActionButton action="ownCopy" label={file.is_folder ? "Copy everything inside" : undefined} request={{ action: "copy", file_ids: [file.id] }} />}
              {(["copyLeave", "abandon"] as const).map((action) => <ActionButton key={action} action={action} needs="You aren't named on this. It reaches you through a link, a group or a domain."
                request={file.my_access.via === "name" ? { action: action === "abandon" ? "abandon" : "copy_leave", file_ids: [file.id] } : undefined} />)}</>}
        </div>
        {file.copy_id && <SavedCopy id={file.copy_id} path={file.copy_path} folder={file.copy_folder_id} className="mt-3" />}
        {file.original && <OriginalFile original={file.original} />}
        {file.kept && <p className="mt-2 text-soft">{file.kept === "self" ? "You marked this" : "It's inside a folder you marked"} as public on
          purpose, so link changes leave it alone.</p>}

        <h3 className="mb-2 mt-6 font-semibold">Risk <RiskBadge value={file.risk} /></h3>
        {file.reasons.length ? <ul className="list-disc space-y-1 pl-5">{file.reasons.map((reason) =>
          <li key={reason}>{reasonText[reason] ?? reason}</li>)}</ul> : <p className="text-soft">No risk rules matched.</p>}

        <h3 className="mb-2 mt-6 font-semibold">Who can open it</h3>
        {!file.permissions_known && <p className="mb-2 rounded-md bg-mid-bg p-3 text-mid">Google didn't show the sharing list
          for this file. Others may have access.</p>}
        {file.my_access.via !== "name" && <div className="mb-2 flex flex-wrap items-center gap-3 rounded-md bg-paper p-3">
          <span className="min-w-0 flex-1 basis-48">{yourAccess(file.my_access)}. You aren't listed by name.</span>
          {file.my_access.can_add && <ActionButton action="addMe" request={{ action: "add_me", file_ids: [file.id] }} />}</div>}
        <Sharing key={file.id} file={file} />

        <h3 className="mb-2 mt-6 font-semibold">Details</h3>
        <dl className="grid grid-cols-[7rem_1fr] gap-y-1">
          <dt className="text-soft">Type</dt><dd>{kindOf(file.mime_type)}</dd>
          {file.size !== null && <><dt className="text-soft">Size</dt><dd>{size(file.size)}</dd></>}
          <dt className="text-soft">Owner</dt><dd className="[overflow-wrap:anywhere]">{file.owned_by_me ? "You" : file.owner_email ?? "Shared drive"}</dd>
          <dt className="text-soft">Sharing</dt><dd>{file.can_share ? "You can change it" : "You can't change it"}</dd>
          <dt className="text-soft">Changed</dt><dd>{date(file.modified)}</dd>
        </dl>
        <PhotoFacts file={file} />
        {file.filed && <><h3 className="mb-2 mt-6 font-semibold">Before it was filed</h3>
          <dl className="grid grid-cols-[7rem_1fr] gap-y-1 [overflow-wrap:anywhere]">
            <dt className="text-soft">Name</dt><dd>{file.filed.name}</dd>
            <dt className="text-soft">Added to Drive</dt><dd>{date(file.filed.created)}</dd>
            {file.filed.taken && <><dt className="text-soft">Photo taken</dt><dd>{date(`${file.filed.taken}T12:00`)}</dd></>}
            {file.filed.camera && <><dt className="text-soft">Camera</dt><dd>{file.filed.camera}</dd></>}
            <dt className="text-soft">Filed</dt><dd>{date(file.filed.filed_at)}, in {file.filed.folder}</dd>
            {file.filed.removed.length > 0 && <><dt className="text-soft">Taken off</dt><dd>{file.filed.removed.map((one) =>
              `${one.type === "anyone" ? "anyone with the link" : one.who ?? "someone"} (${roleText[one.role]})`).join(", ")}</dd></>}
          </dl><p className="mt-1.5 text-xs text-soft">{file.filed.in_drive ? "Saved on this Mac. The name, dates and camera are also in its description in Drive." : "Saved on this Mac only."}</p></>}
      </>}</Loaded>
    </div>
  </dialog>;
}
