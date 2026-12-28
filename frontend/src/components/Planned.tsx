import { Copy, CopyX, FolderInput, FolderSync, Link2Off, ListChecks, LogOut, UserCog, UserMinus, type LucideIcon } from "lucide-react";
import { useId, useRef, useState, type SyntheticEvent } from "react";

/** Changes that aren't built yet. The buttons are a sketch: they have no action behind them. */
const ACTIONS = {
  stopLink: { icon: Link2Off, label: "Stop link sharing",
    text: "Turns off access for anyone who only has the link. People added by name keep theirs." },
  removePerson: { icon: UserMinus, label: "Remove access",
    text: "Takes this access away where it starts, so it also ends for everything below that folder." },
  removeEverywhere: { icon: UserMinus, label: "Remove everywhere",
    text: "Takes away their access to every file you're allowed to change. Files you can't change are listed separately." },
  changeRole: { icon: UserCog, label: "Change access",
    text: "Switches between viewing, commenting and editing, for example from can edit to can view." },
  matchFolder: { icon: FolderSync, label: "Match folder sharing",
    text: "Removes extra access from items inside, so everything has the same sharing as the folder itself." },
  move: { icon: FolderInput, label: "Move",
    text: "Moves this to another folder, after showing who would gain, keep or lose access." },
  noCopy: { icon: CopyX, label: "Block copying",
    text: "Stops viewers and commenters from downloading, printing or copying." },
  leave: { icon: LogOut, label: "Leave this share",
    text: "Removes your own access to something another person owns. They keep the file." },
  ownCopy: { icon: Copy, label: "Make my own copy",
    text: "Saves a private copy in your Drive. The owner's original and its sharing stay as they are." },
  review: { icon: ListChecks, label: "Review changes",
    text: "Goes through this list, lets you choose a fix for each entry, and shows everything that would change." },
} satisfies Record<string, { icon: LucideIcon; label: string; text: string }>;
export type Action = keyof typeof ACTIONS;

export function Planned({ action, label, iconOnly = false }: { action: Action; label?: string; iconOnly?: boolean }) {
  const { icon: Icon, label: usual, text } = ACTIONS[action];
  const name = label ?? usual;
  const tip = useRef<HTMLSpanElement>(null);
  const [at, setAt] = useState({ left: 0, top: 0 });
  const id = useId();
  const show = (event: SyntheticEvent<HTMLButtonElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    setAt({ left: Math.max(8, Math.min(box.left, window.innerWidth - 296)),
      top: box.bottom + 130 > window.innerHeight ? box.top - 124 : box.bottom + 6 });
    // The top layer keeps it above the details panel and outside scrolling lists.
    if (!tip.current?.matches(":popover-open")) tip.current?.showPopover();
  };
  const hide = () => { if (tip.current?.matches(":popover-open")) tip.current.hidePopover(); };
  return <>
    <button type="button" aria-disabled="true" aria-label={iconOnly ? name : undefined} aria-describedby={id}
      onPointerEnter={show} onPointerLeave={hide} onFocus={show} onBlur={hide}
      onClick={(event) => { event.stopPropagation(); show(event); }}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-dashed border-line py-1.5
        font-medium text-soft !cursor-help ${iconOnly ? "px-1.5" : "px-2.5"}`}>
      <Icon size={14} aria-hidden />{!iconOnly && name}</button>
    <span ref={tip} id={id} role="tooltip" {...{ popover: "manual" }} style={{ ...at, right: "auto", bottom: "auto" }}
      className="fixed m-0 w-72 rounded-md border border-line bg-card p-3 text-left text-xs text-ink shadow-xl">
      <strong className="block">{name}</strong>{text}
      <span className="mt-1.5 block text-soft">Not available yet. It will show a preview and ask before changing Drive.</span></span>
  </>;
}
