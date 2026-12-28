import { File, FileImage, FileSpreadsheet, FileText, Film, Folder, Map, Presentation } from "lucide-react";
import { kindOf } from "../lib/format";

const ICONS = { Folder, Document: FileText, PDF: FileText, Spreadsheet: FileSpreadsheet, Slides: Presentation,
  Image: FileImage, Video: Film, Map } as const;

export function FileIcon({ mime }: { mime: string }) {
  const kind = kindOf(mime);
  const Icon = ICONS[kind as keyof typeof ICONS] ?? File;
  return <Icon size={16} aria-label={kind} className={`shrink-0 ${kind === "Folder" ? "text-accent" : "text-soft"}`} />;
}
