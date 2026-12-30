import { Flag as FlagIcon } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import type { Mark } from "../api/client";
import { count, plural } from "../lib/format";
import { useMark } from "../lib/marks";

const named = ({ who, name }: { who: string; name: string | null }) => name ? `${name} (${who})` : who;
const more = (shown: number, total: number) => total > shown ? ` and ${count(total - shown)} more` : "";

/** The reasons on the item itself, then the ones inside it. */
function reasons({ here, inside }: Mark): [string[], string[]] {
  const own: string[] = [], below: string[] = [];
  if (here?.owner) own.push(`Owned by ${named(here.owner)}, marked as untrusted`);
  if (here?.people.length) own.push(`Untrusted, and on it: ${here.people.map((one) => `${named(one)} ${one.edits ? "can edit" : "can open it"}`).join(", ")}${more(here.people.length, here.people_total)}`);
  if (here?.link) own.push(`Anyone with the link can ${here.link}${here.private ? ", and it looks private" : ""}`);
  if (here?.unmarked) own.push(`Also, ${plural(here.unmarked, "person", "people")} you haven't marked as trusted can edit`);
  if (inside?.owned) below.push(`${plural(inside.owned, "item")} owned by untrusted people: ${inside.owners.map((one) => `${named(one)} ${count(one.count)}`).join(", ")}${more(inside.owners.length, inside.owners_total)}`);
  if (inside?.reached) below.push(`${plural(inside.reached, "item")} untrusted people can open${inside.edited ? `, ${count(inside.edited)} with editing` : ""}: ${inside.people.map((one) => `${named(one)} ${count(one.count)}`).join(", ")}${more(inside.people.length, inside.people_total)}`);
  if (inside?.links) below.push(`${plural(inside.links, "item")} open to anyone with the link${inside.link_edits ? `, ${count(inside.link_edits)} with editing` : ""}${inside.private ? `, ${count(inside.private)} that look private` : ""}`);
  return [own, below];
}

export function Reasons({ mark }: { mark: Mark }) {
  const [own, below] = reasons(mark);
  return <>{own.length > 0 && <><strong className="block">On this item</strong><ul className="list-disc pl-4">{own.map((text) => <li key={text}>{text}</li>)}</ul></>}
    {below.length > 0 && <><strong className={`block ${own.length ? "mt-1.5" : ""}`}>Inside this folder</strong><ul className="list-disc pl-4">{below.map((text) => <li key={text}>{text}</li>)}</ul></>}</>;
}

/** A warning beside a name, with its reasons on hover, focus or click. Filled when it's about the item itself, an outline when it's only about what's inside. */
export function Flag({ id }: { id: string }) {
  const mark = useMark(id);
  const tip = useRef<HTMLSpanElement>(null), button = useRef<HTMLButtonElement>(null), pinned = useRef(false);
  const [open, setOpen] = useState(false);
  const label = useId();
  const show = () => setOpen(true);
  const hide = () => { pinned.current = false; setOpen(false); };
  useEffect(() => {
    if (!open || !tip.current || !button.current) return;
    const box = button.current.getBoundingClientRect(), card = tip.current;
    card.style.left = `${Math.max(8, Math.min(box.left, window.innerWidth - 336))}px`;
    // Above the flag when there isn't room below. Either way it never covers the flag.
    const above = box.bottom + 230 > window.innerHeight;
    card.style.top = above ? "auto" : `${box.bottom + 6}px`;
    card.style.bottom = above ? `${window.innerHeight - box.top + 6}px` : "auto";
    card.showPopover();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); hide(); } };
    const onDown = (event: Event) => { if (!button.current?.contains(event.target as Node)) hide(); };
    window.addEventListener("pointerdown", onDown, true);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("keydown", onKey, true);
    return () => { window.removeEventListener("pointerdown", onDown, true); window.removeEventListener("scroll", hide, true); window.removeEventListener("keydown", onKey, true); };
  }, [open]);
  if (!mark?.level) return null;
  const high = mark.level === "high";
  return <><button ref={button} type="button" data-no-card aria-label={`${high ? "Serious warning" : "Warning"}${mark.here ? "" : " about something inside"}`} aria-expanded={open} aria-describedby={open ? label : undefined}
    onPointerEnter={(event) => event.pointerType === "mouse" && show()} onPointerLeave={() => !pinned.current && hide()} onFocus={(event) => event.currentTarget.matches(":focus-visible") && show()} onBlur={hide}
    onClick={(event) => { event.stopPropagation(); if (pinned.current) hide(); else { pinned.current = true; show(); } }}
    className={`shrink-0 rounded p-1 hover:bg-hover ${high ? "text-high" : "text-mid"}`}><FlagIcon size={14} fill={mark.here ? "currentColor" : "none"} aria-hidden /></button>
    {open && <span ref={tip} id={label} role="tooltip" {...{ popover: "manual" }} style={{ right: "auto" }}
      className="pointer-events-none fixed m-0 w-80 rounded-md border border-line bg-card p-3 text-left text-xs font-normal text-ink shadow-xl [overflow-wrap:anywhere]"><Reasons mark={mark} /></span>}</>;
}

/** Shows that you're probably finished with something, or with a folder it's in. */
export function FinishedTag({ id }: { id: string }) {
  const mark = useMark(id);
  if (!mark?.finished) return null;
  return <span className="shrink-0 whitespace-nowrap rounded bg-low-bg px-1.5 py-0.5 text-xs font-normal text-low" title={mark.finished === "self" ? "You marked this as probably finished with" : "It's inside something you marked as probably finished with"}>
    {mark.finished === "self" ? "Finished with" : "In a finished folder"}</span>;
}
