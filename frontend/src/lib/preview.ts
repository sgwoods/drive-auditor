import type { DriveFile } from "../api/client";
import { kindOf } from "./format";

const EDITORS: Record<string, string> = {
  "application/vnd.google-apps.document": "document", "application/vnd.google-apps.spreadsheet": "spreadsheets",
  "application/vnd.google-apps.presentation": "presentation",
};
const PERSONAL = new Set(["gmail.com", "googlemail.com"]);

export type Shown = Pick<DriveFile, "id" | "name" | "mime_type" | "owned_by_me" | "owner_email">;

/** Google's own preview page. The browser loads it with your Google sign-in; Drive Auditor never sees the contents. */
export function previewUrl(file: Shown, account: string): string | null {
  const id = encodeURIComponent(file.id);
  const user = `authuser=${encodeURIComponent(account)}`;
  const editor = EDITORS[file.mime_type];
  if (editor) return `https://docs.google.com/${editor}/d/${id}/preview?${user}`;
  // Folders, maps, forms, sites and shortcuts have no preview page.
  if (file.mime_type.startsWith("application/vnd.google-apps.")) return null;
  return `https://drive.google.com/file/d/${id}/preview?${user}`;
}

/** Work and school owners may be able to see who viewed a file, so theirs are never opened unasked. */
export function opensQuietly(file: Shown): boolean {
  return file.owned_by_me || PERSONAL.has(file.owner_email?.split("@")[1] ?? "");
}

export function size(bytes: number | null): string {
  if (bytes === null) return "";
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let value = bytes, unit = 0;
  while (value >= 1000 && unit < units.length - 1) { value /= 1000; unit += 1; }
  return `${value.toLocaleString(undefined, { maximumFractionDigits: value < 10 && unit ? 1 : 0 })} ${units[unit]}`;
}

export const typeAndSize = (file: DriveFile) => [kindOf(file.mime_type), size(file.size)].filter(Boolean).join(", ");
