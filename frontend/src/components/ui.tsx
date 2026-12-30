import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { count } from "../lib/format";

export function Button({ kind = "plain", className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  kind?: "plain" | "main" | "quiet";
}) {
  const look = {
    plain: "border border-line bg-card hover:bg-hover",
    main: "bg-accent text-on-accent hover:opacity-90",
    quiet: "text-accent hover:bg-hover",
  }[kind];
  return <button type="button" className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-3 py-1.5
    font-medium disabled:opacity-50 ${look} ${className}`} {...rest} />;
}

export function RiskBadge({ value }: { value: number }) {
  if (!value) return <span className="text-soft" title="No risk rules matched">0</span>;
  const [look, word] = value >= 50 ? ["bg-high-bg text-high", "High"] : value >= 25 ? ["bg-mid-bg text-mid", "Medium"]
    : ["bg-low-bg text-low", "Low"];
  return <span title={`${word} risk`} className={`inline-block min-w-9 rounded px-1.5 py-0.5 text-center font-semibold
    tabular-nums ${look}`}>{value}</span>;
}

export function Heading({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="mb-4">
    <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
    {children && <p className="mt-1 max-w-[70ch] text-soft">{children}</p>}
  </div>;
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-lg border border-line bg-card ${className}`}>{children}</div>;
}

export function Message({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="px-6 py-12 text-center">
    <p className="font-medium">{title}</p>
    {children && <div className="mx-auto mt-1 max-w-[60ch] text-soft">{children}</div>}
  </div>;
}

export function Loaded({ state, children }: {
  state: { data?: unknown; error?: string; loading: boolean }; children: ReactNode;
}) {
  if (state.error) return <Message title="This couldn't be shown">{state.error}</Message>;
  if (!state.data) return <Message title="Loading…" />;
  return <div aria-busy={state.loading} className={state.loading ? "opacity-60 transition-opacity" : ""}>{children}</div>;
}

export function Toggle({ on, onChange, children }: { on: boolean; onChange: (on: boolean) => void; children: ReactNode }) {
  return <button type="button" aria-pressed={on} onClick={() => onChange(!on)}
    className={`whitespace-nowrap rounded-full border px-3 py-1 ${on ? "border-accent bg-tint font-medium text-accent"
      : "border-line bg-card text-soft hover:bg-hover"}`}>{children}</button>;
}

export function Tabs<T extends string>({ value, options, onChange, label }: {
  value: T; options: [T, string][]; onChange: (value: T) => void; label: string;
}) {
  return <div role="group" aria-label={label} className="inline-flex max-w-full flex-wrap rounded-md border border-line bg-card p-0.5">
    {options.map(([option, text]) => <button key={option} type="button" aria-pressed={option === value}
      onClick={() => onChange(option)} className={`rounded px-3 py-1 ${option === value ? "bg-tint font-medium text-accent"
        : "text-soft hover:text-ink"}`}>{text}</button>)}
  </div>;
}

/** Waits for a pause in typing before searching. */
export function SearchBox({ value, onSearch, placeholder }: {
  value: string; onSearch: (value: string) => void; placeholder: string;
}) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onSearch(text), 300);
    return () => clearTimeout(timer);
  }, [text]);
  return <label className="relative block min-w-0 flex-1">
    <span className="sr-only">{placeholder}</span>
    <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-soft" aria-hidden />
    <input type="search" value={text} onChange={(event) => setText(event.target.value)} placeholder={placeholder}
      onKeyDown={(event) => event.key === "Enter" && onSearch(text)} spellCheck={false}
      className="w-full rounded-md border border-line bg-card py-2 pl-9 pr-3 placeholder:text-soft" />
  </label>;
}

export const PAGE_SIZE = 50;

export function Pager({ total, offset, onChange }: { total: number; offset: number; onChange: (offset: number) => void }) {
  if (total <= PAGE_SIZE) return null;
  return <nav aria-label="Pages" className="flex items-center justify-end gap-2 border-t border-line px-3 py-2 text-soft">
    <span className="tabular-nums">{count(offset + 1)}–{count(Math.min(offset + PAGE_SIZE, total))} of {count(total)}</span>
    <Button aria-label="Previous page" disabled={!offset} className="px-1.5"
      onClick={() => onChange(Math.max(0, offset - PAGE_SIZE))}><ChevronLeft size={16} /></Button>
    <Button aria-label="Next page" disabled={offset + PAGE_SIZE >= total} className="px-1.5"
      onClick={() => onChange(offset + PAGE_SIZE)}><ChevronRight size={16} /></Button>
  </nav>;
}
