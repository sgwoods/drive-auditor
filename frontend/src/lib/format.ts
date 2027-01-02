import type { AccessType, DateSource, MyAccess, Role, Ways } from "../api/client";

export const count = (value: number) => value.toLocaleString();
export const plural = (value: number, one: string, many = `${one}s`) => `${count(value)} ${value === 1 ? one : many}`;

export const roleText: Record<Role, string> = {
  reader: "can view", commenter: "can comment", writer: "can edit",
  fileOrganizer: "can organize", organizer: "can manage", owner: "owns it",
};

export const reasonText: Record<string, string> = {
  anyone_writer: "Anyone with the link can edit it",
  anyone_discoverable: "People can find it by searching",
  anyone_reader: "Anyone with the link can view it",
  untrusted_external_writer: "Someone you haven't marked as trusted can edit it",
  untrusted_person: "Someone you marked as untrusted can open it",
  mostly_trusted_writer: "Someone you mostly trust can edit it",
  sensitive_name: "The name or folder suggests private content, and it's shared",
  permissions_unknown: "Google didn't show who has access",
};

export function date(value: string | null): string {
  return value ? new Date(value).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "";
}

export function ago(value: string | null): string {
  if (!value) return "never";
  const minutes = Math.round((Date.now() - new Date(value).getTime()) / 60000);
  if (minutes < 1) return "just now";
  const format = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  if (minutes < 60) return format.format(-minutes, "minute");
  if (minutes < 1440) return format.format(-Math.round(minutes / 60), "hour");
  return format.format(-Math.round(minutes / 1440), "day");
}

export function who(share: { type: AccessType; email: string | null; domain: string | null }): string {
  if (share.type === "anyone") return "Anyone with the link";
  if (share.type === "domain") return `Everyone at ${share.domain}`;
  return share.email ?? "Someone without a visible address";
}

/** What would still let an untrusted person in once their own access is gone, or nothing. */
export function waysText({ link, group, domain }: Ways): string {
  const found = [link && `${count(link)} open to anyone with the link`, domain && `${count(domain)} shared with everyone at their domain`,
    group && `${count(group)} shared with a Google group they may be in`].filter(Boolean);
  return found.length ? `Removing them isn't enough on some things you own: ${found.join(", ")}.` : "";
}

const KINDS: [RegExp, string][] = [
  [/folder$/, "Folder"], [/google-apps\.document|msword|wordprocessing/, "Document"],
  [/spreadsheet|ms-excel|csv/, "Spreadsheet"], [/presentation|powerpoint/, "Slides"], [/pdf$/, "PDF"],
  [/^image/, "Image"], [/^video/, "Video"], [/^audio/, "Audio"], [/google-apps\.map/, "Map"],
  [/google-apps\.form/, "Form"], [/shortcut/, "Shortcut"],
];
export const kindOf = (mime: string) => KINDS.find(([pattern]) => pattern.test(mime))?.[1] ?? "File";

export const NO_FOLDER = "Not in any folder Drive Auditor can see";
export const OUTSIDE = "Computers and other folders outside My Drive";
export const OUTSIDE_WHY = "Google Drive keeps what it backs up from your computers and USB drives in folders like these. Google doesn't say which ones are backups, so Drive Auditor never moves or renames any of them, or anything inside, because that could upset the backup. You can still change who can open them.";
export const NO_FOLDER_WHY = "You own this, but it isn't in My Drive or any folder Drive Auditor can see. That can happen when the folder it was in was deleted, or belongs to someone who no longer shares it with you. You can still find it by searching in Drive.";

/** What to show on hover: the whole path, or why there isn't one. */
/** A path is missing for a moment after something moved, until the lists are worked out again. */
export function pathTitle(path: string | null): string {
  if (path === null) return "Being updated";
  return path.startsWith("[Orphaned]") && path.split("/").length > 2 ? `${OUTSIDE}${path.slice("[Orphaned]".length)}` : path.startsWith("[Orphaned]") ? `${path.slice("[Orphaned]/".length)}: ${NO_FOLDER_WHY}` : path;
}

export function folderOf(path: string | null): string {
  if (path === null) return "Being updated";
  const folder = path.slice(0, path.lastIndexOf("/"));
  if (folder.startsWith("[Orphaned]")) return (folder === "[Orphaned]" ? NO_FOLDER : OUTSIDE) + folder.slice("[Orphaned]".length);
  return folder.startsWith("[") ? folder.replace(/^\[(.*?)\]/, "$1") : `My Drive${folder}`;
}

/** The domain in a `several:` filter, if the search has one. */
export function severalDomain(search: unknown): string | null {
  const found = /(?:^|[\s"'“‘])several:\s*["“]?@?([^\s"'”’]+)/i.exec(String(search ?? ""));
  return found ? found[1]!.toLowerCase() : null;
}

/** How the signed-in account gets into something, for example "You: only through the link, can edit". */
export function yourAccess({ role, via }: MyAccess): string {
  if (!role) return "You: Google doesn't show how";
  if (role === "owner") return "You: owner";
  const how = via === "anyone" ? "only through the link, " : via === "domain" ? "only through a whole domain, " : via === "group" ? "only through a group, " : "";
  return `You: ${how}${roleText[role]}`;
}

/** Where an old modified date was found. */
export const DATE_FROM: Record<DateSource, string> = { backup: "from a backup", run: "from before an earlier change", history: "from Google's version history", created: "a guess: the day it was created", unclear: "from before an interrupted change" };
export const NO_HISTORY = "Google gave no version history, so a later edit could be missed";

const fold = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
/** Whether every word of a search is somewhere in these. */
export function matches(search: string, ...values: (string | null | undefined)[]): boolean {
  const all = fold(values.filter(Boolean).join(" "));
  return fold(search).split(/\s+/).every((word) => all.includes(word));
}
