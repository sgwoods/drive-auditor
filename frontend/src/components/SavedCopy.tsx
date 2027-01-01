import { ExternalLink } from "lucide-react";
import { folderOf } from "../lib/format";

const link = "text-accent hover:underline";
export const inDrive = (id: string) => `https://drive.google.com/open?id=${encodeURIComponent(id)}`;

/** A name that opens the file or folder in Drive, in a new tab. */
export function DriveName({ id, name, className = "font-medium" }: { id: string; name: string; className?: string }) {
  return <a className={`${className} hover:underline`} href={inDrive(id)} target="_blank" rel="noreferrer noopener" title="Open in Drive">{name}
    <ExternalLink size={12} aria-hidden className="ml-1 inline align-baseline text-soft" /><span className="sr-only"> (opens in Drive)</span></a>;
}

/** Where your own copy of a file is, with ways to get there. */
export function SavedCopy({ id, path, folder, className = "text-xs" }: { id: string; path: string | null; folder: string | null; className?: string }) {
  return <div className={className}>
    <p className="text-soft [overflow-wrap:anywhere]">{path ? <>Your copy is in <strong className="font-medium text-ink">{folderOf(path).replaceAll("/", " / ")}</strong></>
      : "Your copy is in the Drive Auditor archive folder in My Drive. Press Update to see exactly where."}</p>
    <p className="mt-0.5 flex flex-wrap gap-x-3"><a className={link} href={inDrive(id)} target="_blank" rel="noreferrer noopener">Open your copy</a>
      {folder && <a className={link} href={inDrive(folder)} target="_blank" rel="noreferrer noopener">Open its folder in Drive</a>}</p>
  </div>;
}
