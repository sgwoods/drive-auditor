import type { TodoList } from "../api/client";
import { useData } from "../lib/data";
import { plural } from "../lib/format";
import { href } from "../lib/route";
import { Fresh, Level } from "../pages/Todo";
import { Card } from "./ui";

/** The worst few problems, on Overview. */
export function TodoSummary() {
  const entries = useData<TodoList>("/todo", { brief: true }).data?.entries ?? [];
  if (!entries.length) return null;
  return <section className="mb-6"><div className="mb-2 flex items-baseline justify-between gap-4"><h2 className="text-base font-semibold">Priority To Do</h2>
    <a href={href("todo")} className="text-accent hover:underline">See the whole list</a></div>
    <Card className="overflow-hidden"><ul>{entries.slice(0, 4).map((entry) => <li key={entry.key} className="border-b border-line last:border-0"><a href={href("todo")} className="flex flex-wrap items-center gap-2 px-4 py-2.5 hover:bg-hover">
      <span className="font-medium">{entry.title}</span><Level level={entry.level} /><Fresh value={entry.fresh} />
      <span className="ml-auto text-soft">{plural(entry.files, "item")}</span></a></li>)}</ul></Card></section>;
}
