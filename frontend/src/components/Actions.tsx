import type { ChangeRequest } from "../api/client";
import { useShared } from "../lib/data";
import { Copy, CopyX, FolderInput, FolderSync, Link2Off, LogOut, UserCog, UserMinus, UserPlus, UserX, type LucideIcon } from "lucide-react";
import { useId, useRef, useState, type SyntheticEvent } from "react";

const ACTIONS = {
  stopLink: { icon: Link2Off, label: "Stop link sharing",
    text: "Turns off access for anyone who only has the link. People added by name keep theirs." },
  removePerson: { icon: UserMinus, label: "Remove access",
    text: "Takes this access away where it starts, so it also ends for everything below that folder." },
  addMe: { icon: UserPlus, label: "Add me by name",
    text: "Adds your own account to this, so your access no longer depends on a link or a group. It can't add anyone else." },
  removeEverywhere: { icon: UserMinus, label: "Remove from what I own",
    text: "Takes away their access to everything you own, and to anything inside your folders. Other people's files stay as they are, and are listed so you know who to ask." },
  changeRole: { icon: UserCog, label: "Change access",
    text: "Switches between viewing, commenting and editing, for example from can edit to can view." },
  matchFolder: { icon: FolderSync, label: "Match folder sharing",
    text: "Removes extra access from items inside, so everything has the same sharing as the folder itself." },
  move: { icon: FolderInput, label: "Move",
    text: "Moves what you own to a new private folder, or to a folder of yours you choose. The preview shows who would gain, keep and lose access." },
  moveOut: { icon: FolderInput, label: "Move my files out",
    text: "Moves only the files you own in this folder to a folder of yours. People who only had them through this folder lose access." },
  gather: { icon: FolderInput, label: "Gather these into one folder",
    text: "Moves files you own that aren't in any folder into one private folder called Orphaned, in My Drive." },
  noCopy: { icon: CopyX, label: "Block copying",
    text: "Stops viewers and commenters from downloading, printing or copying." },
  leave: { icon: LogOut, label: "Leave this share",
    text: "Takes you off a file someone else owns, once Drive confirms you have your own copy. Only the owner can let you back in." },
  copyLeave: { icon: LogOut, label: "Copy, then remove myself",
    text: "Saves your own copies first. For a folder, that's everything inside. You only come off it once Drive confirms every copy is there and up to date." },
  abandon: { icon: UserX, label: "Remove myself",
    text: "Takes you off this without saving a copy. Only the owner can let you back in." },
  closeTheirs: { icon: Link2Off, label: "Close the link for them",
    text: "Turns off link sharing on something someone else owns, where Google lets you. You'll be asked why, because their sharing is normally left alone." },
  ownCopy: { icon: Copy, label: "Make my own copy",
    text: "Saves a copy you own in your archive folder in Drive. The original and its sharing stay as they are." },
  copyAll: { icon: Copy, label: "Copy what I don't own here",
    text: "Saves your own copy of every file they own or can open that belongs to someone else, before it can disappear. Files you've already copied are left out." },
} satisfies Record<string, { icon: LucideIcon; label: string; text: string }>;
export type Action = keyof typeof ACTIONS;

/** Starts a change by opening its preview. Without a request it's a sketch of something not built yet. */
export function ActionButton({ action, label, iconOnly = false, request, needs }: {
  action: Action; label?: string; iconOnly?: boolean; request?: ChangeRequest; needs?: string;
}) {
  const { propose } = useShared();
  const { icon: Icon, label: usual, text } = ACTIONS[action];
  const name = label ?? usual;
  const tip = useRef<HTMLSpanElement>(null);
  const [at, setAt] = useState<{ left: number; top: number | "auto"; bottom: number | "auto" }>({ left: 0, top: 0, bottom: "auto" });
  const id = useId();
  const show = (event: SyntheticEvent<HTMLButtonElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    setAt({ left: Math.max(8, Math.min(box.left, window.innerWidth - 296)),
      // Anchored by its nearest edge, so a long text never covers the button and swallows the click.
      ...(box.bottom + 170 > window.innerHeight ? { top: "auto", bottom: window.innerHeight - box.top + 6 } : { top: box.bottom + 6, bottom: "auto" }) });
    // The top layer keeps it above the details panel and outside scrolling lists.
    if (!tip.current?.matches(":popover-open")) tip.current?.showPopover();
  };
  const hide = () => { if (tip.current?.matches(":popover-open")) tip.current.hidePopover(); };
  return <>
    <button type="button" aria-disabled={request ? undefined : "true"} aria-label={iconOnly ? name : undefined} aria-describedby={id}
      onPointerEnter={show} onPointerLeave={hide} onFocus={show} onBlur={hide}
      onClick={(event) => { event.stopPropagation(); if (request) { hide(); propose(request); } else show(event); }}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border py-1.5 font-medium
        ${request ? "border-line bg-card hover:bg-hover" : "border-dashed border-line text-soft !cursor-help"} ${iconOnly ? "px-1.5" : "px-2.5"}`}>
      <Icon size={14} aria-hidden />{!iconOnly && name}</button>
    <span ref={tip} id={id} role="tooltip" {...{ popover: "manual" }} style={{ ...at, right: "auto" }}
      className="pointer-events-none fixed m-0 w-72 rounded-md border border-line bg-card p-3 text-left text-xs text-ink shadow-xl">
      <strong className="block">{name}</strong>{text}
      <span className="mt-1.5 block text-soft">{request ? "You'll see everything it would change, and nothing happens until you confirm."
        : needs ?? "Not available yet."}</span></span>
  </>;
}

export const Planned = (props: { action: Action; label?: string; iconOnly?: boolean }) => <ActionButton {...props} />;
