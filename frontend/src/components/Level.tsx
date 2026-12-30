import type { TodoEntry } from "../api/client";
import { count } from "../lib/format";

const LEVEL = { urgent: ["Do first", "bg-high-bg text-high"], soon: ["Do soon", "bg-mid-bg text-mid"], later: ["When you have time", "bg-tint text-accent"] } as const;
export const Level = ({ level }: { level: TodoEntry["level"] }) => <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${LEVEL[level][1]}`}>{LEVEL[level][0]}</span>;
export const Fresh = ({ value }: { value: number }) => value ? <span className="rounded bg-accent px-1.5 py-0.5 text-xs font-medium text-on-accent">{count(value)} new</span> : null;
