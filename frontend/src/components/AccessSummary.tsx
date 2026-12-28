import type { DriveFile } from "../api/client";
import { plural, roleText } from "../lib/format";

/** One line on who can open a file besides its owner. */
export function AccessSummary({ file }: { file: DriveFile }) {
  if (!file.permissions_known) return <span className="text-mid">Google doesn't show this</span>;
  const others = file.permissions.filter((p) => p.role !== "owner");
  const link = others.filter((p) => p.type === "anyone");
  const people = others.filter((p) => p.type !== "anyone");
  if (!others.length) return <span className="text-soft">{file.owned_by_me ? "Only you" : "Only the owner"}</span>;
  return <span className="flex flex-col">
    {link.map((p) => <span key={p.permission_id} className={p.role === "writer" ? "font-medium text-high" : "text-mid"}>
      Anyone with the link {roleText[p.role]}</span>)}
    {people.length > 0 && <span title={people.map((p) => p.email ?? p.domain).join("\n")}>
      {people.length === 1 ? people[0]!.email ?? people[0]!.domain : plural(people.length, "person or group", "people or groups")}
    </span>}
  </span>;
}
