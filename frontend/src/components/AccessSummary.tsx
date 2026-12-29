import type { DriveFile } from "../api/client";
import { plural, roleText } from "../lib/format";

/** One line on who can open a file besides its owner. */
export function AccessSummary({ file, domain }: { file: DriveFile; domain?: string | null }) {
  if (!file.permissions_known) return <span className="text-mid">Google doesn't show this</span>;
  const others = file.permissions.filter((p) => p.role !== "owner" && !p.closed);
  const closed = file.permissions.filter((p) => p.closed);
  const link = others.filter((p) => p.type === "anyone");
  const people = others.filter((p) => p.type !== "anyone");
  const colleagues = domain ? file.permissions.filter((p) => (p.type === "user" || p.type === "group") && p.domain === domain) : [];
  const distinct = new Set(people.map((p) => p.person ?? p.domain)).size;
  if (!others.length && !closed.length) return <span className="text-soft">{file.owned_by_me ? "Only you" : "Only the owner"}</span>;
  return <span className="flex flex-col">
    {domain && colleagues.length > 0 && <span className="font-medium" title={colleagues.map((p) => p.email).join("\n")}>
      {new Set(colleagues.map((p) => p.person)).size} at {domain}</span>}
    {link.map((p) => <span key={p.permission_id} className={p.role === "writer" ? "font-medium text-high" : "text-mid"}>
      Anyone with the link {roleText[p.role]}</span>)}
    {people.length > 0 && <span title={people.map((p) => p.email ?? p.domain).join("\n")}>
      {distinct === 1 ? people[0]!.person ?? people[0]!.domain : plural(distinct, "person or group", "people or groups")}{colleagues.length > 0 && " in all"}
    </span>}
    {people.some((p) => p.old) && <span className="text-xs text-mid" title={people.filter((p) => p.old).map((p) => p.email).join("\n")}>
      {plural(people.filter((p) => p.old).length, "address", "addresses")} no longer used</span>}
    {closed.length > 0 && <span className="text-soft" title={closed.map((p) => p.email ?? p.name).join("\n")}>
      {plural(closed.length, "closed account")}</span>}
  </span>;
}
