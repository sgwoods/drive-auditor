import type { Original } from "../api/client";
import { useShared } from "../lib/data";
import { date, folderOf } from "../lib/format";
import { inDrive } from "./SavedCopy";

/** Shown on your own copy: the file it came from, and what the last sync says about it. */
export function OriginalFile({ original }: { original: Original }) {
  const { openFile } = useShared();
  const { state, owner, owner_name } = original;
  const here = state === "same" || state === "changed";
  return <div className="mt-3 rounded-md border border-line p-3">
    <p className="font-medium">This is your own copy, made {date(original.copied_at)}</p>
    <p className="mt-1 text-soft [overflow-wrap:anywhere]">The original is <strong className="font-medium text-ink">{original.name}</strong>, owned
      by {owner_name ? `${owner_name} (${owner})` : owner ?? "someone else"}{original.path && `. It was in ${folderOf(original.path)}`}.</p>
    <p className={`mt-1 ${state === "changed" || state === "gone" ? "text-mid" : "text-soft"}`}>{{
      same: "It hasn't changed since you copied it.",
      changed: `It changed on ${date(original.modified)}, after you copied it. Your copy doesn't have those changes.`,
      gone: "It's gone, or you can't open it any more. Your copy isn't affected.",
      left: "You left the original, so changes to it can't be seen from here.",
    }[state]}{here && <span className="text-soft"> That's as of the last sync.</span>}</p>
    <p className="mt-1.5 flex flex-wrap gap-x-3">
      {here && <button type="button" className="text-accent hover:underline" onClick={() => openFile(original.id)}>See the original here</button>}
      <a className="text-accent hover:underline" href={inDrive(original.id)} target="_blank" rel="noreferrer noopener">{here ? "Open the original in Drive" : "Try its address in Drive"}</a></p>
  </div>;
}
