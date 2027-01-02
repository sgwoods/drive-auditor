export type Role = "reader" | "commenter" | "writer" | "fileOrganizer" | "organizer" | "owner";
export type AccessType = "anyone" | "user" | "group" | "domain";

export interface Task {
  id: string;
  kind: string;
  status: "running" | "completed" | "failed";
  stage: string;
  count: number;
  total: number;
  job_id: string | null;
  message: string;
  needs_sign_in: boolean;
  result?: { status?: string; notices?: number } | null;
}
export type TrustLevel = "trusted" | "mostly" | "uncertain" | "untrusted";
export interface DropboxAccount {
  slug: string; email: string; name: string; signed_in: boolean; task: Task | null;
  summary: {
    checked_at: string | null; team: boolean; files: number; folders: number; listed: number;
    /** Things asked about one by one, out of how many, and links the full list had left out. */
    asked: number; to_ask: number; every_item: boolean; left_out: number;
    open: number; open_edit: number; shared_mine: number; shared_theirs: number; people: number; hidden: number;
  };
}
export interface DropboxState { app_key: string | null; return_to: string; accounts: DropboxAccount[] }
export interface DropboxPerson {
  key: string; kind: "user" | "group" | "invited"; email: string | null; name: string | null; level: TrustLevel | null;
  places: number; can_edit: number; on_mine: number;
}
export interface DropboxPlace {
  key: string; name: string; path: string | null; is_folder: boolean; mine: boolean; owners: string[]; my_access: string | null;
  shared: boolean; people_known: boolean; inside: number; open_url: string; score: number; reasons: string[];
  links: { audience: "public" | "signed_in" | "team" | "members" | "unknown"; password: boolean; can_edit: boolean; expires: string | null; ended: boolean; created: string | null; left_out: boolean }[];
  people: { kind: "user" | "group" | "invited"; email: string | null; name: string | null; access: string; from_above: boolean; me: boolean; level: TrustLevel | null }[];
}
export interface Profile {
  slug: string;
  email: string;
  label: string;
  auth_status: "signed_in" | "sign_in_needed" | "keychain_unavailable";
  last_sync_at: string | null;
  task: Task | null;
  /** The Google sign-in may change sharing. */
  can_change: boolean;
  backup: { ready: boolean; folder: string; last_at: string | null };
  paused_job: string | null;
  /** Whether it syncs by itself once a day, and why the last try failed. */
  daily_sync: boolean;
  daily_problem: string | null;
}
export type JobAction = "remove" | "change_role" | "copy" | "leave" | "copy_leave" | "abandon" | "add_me" | "move" | "gather" | "file_group" | "move_back" | "rename" | "rename_back" | "restore_dates";
export interface Filed {
  name: string; created: string | null; taken: string | null; camera: string | null; folder: string; filed_at: string;
  /** Also saved in the file's description in Drive. */
  in_drive: boolean;
  /** Access this tool took off it, oldest first. */
  removed: { type: AccessType; who: string | null; role: Role; at: string }[];
}
/** A folder whose name says little, with a better one worked out from what is inside. */
export interface FolderName {
  id: string; name: string; path: string; suggestion: string;
  /** The dates in the suggestion, whether they say when photos were taken or when files were added, and whether a few files fall outside. */
  span: string; dated_by: "taken" | "added" | ""; strays: boolean;
  collection: string; shared_words: string;
  /** Where most of its photos that say so were taken, and how many. */
  place: string; placed: number; files: number; shared_with: number; samples: string[];
}
export interface FolderNames { items: FolderName[]; unclear: number; skipped: number; places: { photos: number; placed: number; unread: number } }
export interface LooseFile {
  id: string; name: string; mime_type: string; size: number | null; owned_by_me: boolean; owner_email: string | null; created: string | null; taken: string | null;
  /** Where a file with the same name and size is. */
  twin: string | null;
  /** Someone else can open it, or Google doesn't say, so it can't be moved yet. */
  stays: boolean;
  people: { type: AccessType; role: Role; email: string | null; domain: string | null; name: string | null }[];
}
/** Files in no folder that seem to belong together. */
export interface LooseGroup { id: string; day: string; dated_by: "taken" | "arrived"; why: "together" | "day"; words: string; size: number; pictures: number; files: LooseFile[];
  /** Where most of its photos that say so were taken, and how many. */
  place: { name: string; full: string } | null; placed: number }
export interface LooseGroups { groups: LooseGroup[]; alone: number; skipped: number; dates_missing: boolean }
export type Wish = "close" | "view" | "remove";
export type AskState = "open" | "done" | "declined" | "missing" | "not_yours" | "hidden";
/** Something another person owns, and what they could be asked to fix on it. */
export interface AskChoice {
  id: string; name: string; mime_type: string; is_folder: boolean; path: string | null; owner: string; owner_name: string | null; permissions_known: boolean;
  /** What anyone with the link can do. */
  link: Role | null;
  people: { email: string; name: string | null; role: Role }[];
}
export interface AskItem {
  n: number; file_id: string; name: string; mime_type: string | null; is_folder: boolean; path: string | null;
  /** Whether this account can see it. If not, the name is what the other person called it. */
  known: boolean;
  wish: Wish; who: string | null; state: AskState; answer: AskState | null;
}
export interface Ask {
  id: string; direction: "in" | "out"; person: string; note: string; made_at: string; added_at: string; answer: string | null; answered_at: string | null; items: AskItem[];
}
export type OthersReason = "personal" | "family" | "direct";
/** Whose access to change, and where. No files means everywhere. */
/** Who can open the ticked items, or anything inside them. */
export interface TickedPeople {
  people: { type: "user" | "group" | "domain" | "anyone"; value: string; name: string | null; items: number; can_lower: boolean; /** Some of it starts on a folder above. */ above: boolean; closed: boolean }[];
  not_yours: number; inside: boolean;
}
export interface ChangeRequest {
  /** `copy` makes own copies of files that other people own, chosen by owner, by group or by file. */
  action: JobAction;
  /** Why sharing on other people's things may change. The owner of this account says so for the chosen files. */
  others_reason?: OthersReason;
  group?: string;
  /** With `copy` and a person or domain: everything they can open, not only what they own. */
  reach?: boolean;
  /** With `copy`: leave out what these addresses own, unless it was ticked itself. */
  skip_owners?: string[];
  new_role?: "reader" | "commenter";
  link?: boolean;
  emails?: string[];
  domain?: string;
  permission_id?: string;
  file_ids?: string[];
  /** With `move`: who gets back the access it ends, by permission id, and up to what. */
  keep?: Record<string, "reader" | "writer">;
  /** With `move`: a folder of this account's own, or the name for a new private one. */
  to_folder?: string;
  to_new?: string;
  /** With `move`: also files that may be in a folder you can't see, to end the access that folder gives. */
  end_hidden?: boolean;
  any_date?: boolean;
  /** With `restore_dates`: only dates you have to judge yourself: a guess, or one from before an interrupted change. */
  guesses?: boolean;
  /** With `rename`: the new name for each folder. */
  names?: Record<string, string>;
  /** With `move_back` and `rename_back`: the run to put back. */
  undo_job?: string;
  /** Only where the access starts on something this account owns. */
  owned_only?: boolean;
}
export type DateSource = "backup" | "run" | "history" | "created" | "unclear";
/** Something that still shows the time of one of Drive Auditor's own changes as its modified date. */
export interface AlteredDate { id: string; name: string; path: string; kind: "folder" | "google" | "file"; altered: string; old: string | null; source: DateSource | null; /** The date seen before the second try, after a lost answer. */ later: string | null; /** Google gave no version history for this document. */ no_history: boolean }
export interface AlteredDates { items: AlteredDate[]; looked: boolean; /** Changed since the last sync. */ unsynced: number; /** Owned by someone else. */ others: number }
export interface JobSummary {
  id: string;
  type: "revoke_anyone" | "remove_user" | "remove_domain" | "change_role" | "copy_files" | "leave_files" | "copy_leave" | "abandon" | "add_me" | "move" | "gather" | "file_group" | "move_back" | "rename" | "rename_back" | "restore_dates";
  status: "dry_run" | "running" | "paused" | "completed" | "cancelled";
  message: string;
  action: JobAction;
  others_reason: OthersReason | null;
  new_role: Role | null;
  link: boolean;
  who: string[];
  /** For moves: the new folder's name, or the name of the one that was chosen. */
  target: { new?: string; name?: string; back?: boolean; /** The folder inside it, for a suggested group. */ group?: string };
  everywhere: boolean;
  owned_only: boolean;
  total: number;
  skipped_count: number;
  succeeded: number;
  failed: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}
/** Someone, or a link, that this change leaves as they are. `items` counts items inside a folder that they can open. */
export interface JobPerson { id: string; type: AccessType; role: Role; email: string | null; domain: string | null; name: string | null; me: boolean; items: number; /** For moves: what they could do before, if that changes. */ was?: Role; /** The move ends it, and then it is given back. */ kept?: boolean }
export interface JobPlace {
  id: number;
  file_id: string;
  name: string;
  path: string;
  mime_type: string | null;
  is_folder: boolean;
  /** A folder of someone else that still gives less access after the change. */
  /** Google refused this same change last time. */
  refused: boolean;
  remains: { name: string; owner: string | null; role: Role } | null;
  /** This account comes off it. */
  leaving: number;
  type: AccessType;
  who: string | null;
  old_role: Role;
  new_role: Role | null;
  status: string;
  message: string | null;
  /** Items inside that lose or change this access with it. */
  below: number;
  below_others: number;
  reach: "chosen" | "inside" | "above";
  copy_id: string | null;
  copy_path: string | null;
  copy_folder_id: string | null;
  owner: string | null;
  owned_by_me: number;
  /** For moves: who gains, keeps and loses access, and a file with the same name and size elsewhere. */
  move?: { to: string | null; inside: string; folder: string | null; gains: JobPerson[]; keeps: JobPerson[]; loses: JobPerson[]; known: boolean; twin?: string | null; /** It leaves a folder this account can't see, so that the access from there ends. */ ending?: boolean; /** Drive doesn't say where some of the access comes from. */ unclear?: boolean; /** It was in no folder before. */ loose?: boolean };
  rename?: { old: string; new: string };
  /** For `restore_dates`: what Drive shows now, and the date to put back. */
  date?: { altered: string; old: string; source: DateSource; no_history: boolean };
  /** Only on a preview. */
  owner_name?: string | null;
  /** False when Google hides who is on it. */
  people_known?: boolean;
  people?: JobPerson[];
  /** On something inside, but not on the folder itself. */
  people_inside?: JobPerson[];
  /** Where the owner isn't the folder's owner. */
  owners_inside?: { owner: string | null; mine: boolean; count: number }[];
}
export interface Job extends JobSummary {
  /** For a move's preview: everyone by name whose access it would end or lower, before you keep anybody. `to` is what the new folder still gives them.
   * `temporary` is on how many of the items their access has an end date, which can't be kept. */
  losing: (JobPerson & { to: Role | null; expires: string | null; temporary: number })[];
  /** What was ticked for it and is done, so it needs no tick any more. */
  done_with: string[];
  places: JobPlace[];
  place_count: number;
  /** One for each place that can't be changed, with how many items it covers. */
  /** `reach` is where it is, compared with what was ticked. `picked` is how many of the ticked items it holds back. */
  skipped: { reason: string; file_id: string; name: string; owner: string | null; owned_by_me: number; count: number; picked: number; reach: JobPlace["reach"] | null }[];
  /** Items that would change but belong to someone else. */
  others: { owner: string; count: number }[];
  results: Record<string, number>;
  /** For copies: bytes in all, how many files already had one, and the folder they go in. */
  size: number;
  already: number;
  copy_count: number;
  /** Files in folders you'd come off: other people's without a copy, and your own. */
  inside: number;
  mine_inside: number;
  /** The same change for what was left alone because its modified date couldn't be read first. */ undated: ChangeRequest | null;
  archive: string;
  problems: { file_id: string; name: string; path: string; status: string; message: string | null }[];
  last_sync_at: string | null;
}
/** Someone whose access this tool removed. `still` counts files they can open today. */
export interface PastPerson { value: string; name: string | null; addresses: string[]; removed: number; still: number; last: string }
export interface PastAccess {
  file_id: string;
  name: string;
  path: string | null;
  email: string;
  role: Role;
  ended: string;
  job_id: string;
  mime_type: string | null;
  exists_now: boolean;
  owned_by_me: boolean;
  owner_email: string | null;
  has_again: boolean;
}
/** Something a sync found that the owner may want to know. */
export interface Notice {
  kind: "lost" | "public" | "public_edit" | "original";
  id: string;
  name: string;
  path: string | null;
  owner: string | null;
  inside: number;
  found_at: string;
  there: boolean;
  copy_id: string | null;
}
/** The file a copy came from. */
export interface Original {
  id: string;
  name: string;
  owner: string | null;
  owner_name: string | null;
  path: string | null;
  copied_at: string;
  modified: string | null;
  state: "same" | "changed" | "gone" | "left";
}
/** A copy this tool made. It stays on the list after you leave the original. */
export interface OwnCopy {
  id: string;
  copy_id: string;
  copy_path: string | null;
  copy_folder_id: string | null;
  name: string;
  path: string | null;
  owner: string | null;
  owner_name: string | null;
  copied_at: string;
  mime_type: string | null;
  left_at: string | null;
  copy_there: boolean;
  original_there: boolean;
  /** The original has changed since the copy was made. */
  changed: boolean;
  owned_by_me: boolean;
  can_leave: boolean;
}
/** An account the owner wants to close, with what is left to do first. */
export interface OldAccount {
  email: string;
  name: string | null;
  note: string;
  closed_at: string | null;
  owned: number;
  copied: number;
  can_open: number;
  /** Of `can_open`, how many Google won't let this account change. */
  stuck: number;
  /** At a public mail service, so the person or their family can close it. Otherwise an organization runs it. */
  personal: boolean;
}
export interface AtDomain { email: string; name: string | null; file_count: number; listed: boolean }
export interface Dashboard {
  last_full_sync_at: string | null;
  needs_full_sync: boolean;
  total_files: number;
  anyone_count: number;
  anyone_writer_count: number;
  findable_count: number;
  external_people: number;
  external_writers: number;
  high_risk_files: number;
  non_owned_files: number;
  unknown_files: number;
  fix_list_count: number;
}
export interface Folder {
  id: string;
  name: string;
  item_count?: number;
  descendant_count?: number;
  anyone_count?: number;
  external_user_count?: number;
  max_risk?: number;
  has_folders?: boolean;
  is_public?: boolean;
}
export interface Permission {
  permission_id: string;
  type: AccessType;
  role: Role;
  email: string | null;
  domain: string | null;
  name: string | null;
  findable: boolean;
  expires: string | null;
  external: boolean;
  /** The main address of whoever this is, when several are linked. */
  person: string | null;
  /** Google has closed this account, so it can no longer open the file. */
  closed: boolean;
  /** The address is on the old accounts list. */
  old: boolean;
  /** One of your own addresses. */
  mine: boolean;
  /** This is the signed-in account, not just another address of the owner. */
  this_account: boolean;
  source_id: string | null;
  source_name: string | null;
  source_path: string | null;
}
export interface DriveFile {
  id: string;
  name: string;
  /** Missing for a moment after a move. */ path: string | null;
  is_folder: boolean;
  mime_type: string;
  owned_by_me: boolean;
  owner_email: string | null;
  owner_name: string | null;
  can_share: boolean;
  permissions_known: boolean;
  size: number | null;
  modified: string | null;
  link: string | null;
  risk: number;
  reasons: string[];
  on_fix_list: boolean;
  /** Marked as public on purpose, itself or through a folder above. */
  kept: "self" | "above" | null;
  /** Your own copy in Drive, if this tool made one. */
  copy_id: string | null;
  /** Set on a copy this tool made: who owns the original, or empty if that isn't known. */
  copy_of: string | null;
  permissions: Permission[];
  /** Only when listing one folder: how this item's access differs from that folder's. */
  differs?: Difference | null;
}
export interface Difference { extra: Permission[]; missing: Permission[] }
export interface PhotoDetails {
  /** As the camera wrote it, such as 2018:06:02 10:00:00, without a time zone. */
  taken: string | null; camera: string | null;
  /** The nearest town, worked out on this Mac. */
  place: string | null;
  latitude: number | null; longitude: number | null; width: number | null; height: number | null; seconds: number | null;
  /** Whether Google has been asked where it was taken. */
  place_read: boolean;
}
export interface FileDetail extends DriveFile {
  original: Original | null;
  /** What was kept about it when it was filed with a suggested group. */
  filed: Filed | null;
  /** What Google says about a photo or video. Nothing for other files, or before it was asked. */
  photo: PhotoDetails | null;
  copy_path: string | null;
  copy_folder_id: string | null;
  my_access: MyAccess;
  /** When this was last known to match Drive. */
  checked_at: string;
  breadcrumbs: { id: string; name: string }[];
}
/** What the signed-in account can do, and whether that is by name or through a link, a domain or a group. */
export interface MyAccess { role: Role | null; via: "name" | AccessType | null; can_add: boolean }
export interface Share {
  /** Only something it covers matches the search. */
  inside: boolean;
  my_access: MyAccess;
  source_id: string;
  permission_id: string;
  type: AccessType;
  role: Role;
  email: string | null;
  domain: string | null;
  person: string | null;
  findable: boolean;
  name: string;
  path: string;
  is_folder: boolean;
  mime_type: string;
  owned_by_me: boolean;
  can_share: boolean;
  owner_email: string | null;
  link: string | null;
  item_count: number;
  closed: boolean;
  max_risk: number;
  on_fix_list: boolean;
  /** The address is on the old accounts list. */
  old: boolean;
  kept: boolean;
}
/** A folder where public access starts, or that directly holds files with links of their own. */
export interface PublicFolder {
  /** Only something it covers matches the search. */
  inside: boolean;
  id: string;
  name: string;
  path: string;
  mime_type: string;
  owned_by_me: boolean;
  owner_email: string | null;
  can_share: boolean;
  starts_here: boolean;
  own_links: number;
  public_files: number;
  editable: number;
}
/** Things you own that someone could still open after losing their own access, by how they'd get in. */
export interface Ways { link: number; group: number; domain: number }
export interface Person {
  value: string;
  kind: "email" | "domain";
  name: string | null;
  file_count: number;
  source_count: number;
  people_count: number;
  highest_role: Role;
  max_risk: number;
  is_group: boolean;
  closed: boolean;
  trust: { id: number; level: "trusted" | "mostly" | "uncertain" | "untrusted"; match_type: string } | null;
  groups: { id: number; name: string }[];
  on_fix_list: boolean;
  /** Every address linked as this person, the main one first. */
  addresses: string[];
  /** Which of them you marked as no longer used. */
  old_addresses: string[];
  /** Addresses that look like the same person. */
  suggested: string[];
  near_miss: NearMiss | null;
  /** Only for someone untrusted. */
  ways: Ways | null;
}
/** The address this one may be a typing mistake for. */
export interface NearMiss { email: string; mine: boolean; name?: string | null }
/** Someone on the files of the people already in a collection. */
export interface Companion extends Omit<Suggestion, "likely"> { shared_count: number }
export interface CollectionPreview extends CollectionDetail { alongside: Companion[] }
/** Someone found from part of a name or address. */
export interface Suggestion {
  value: string;
  name: string | null;
  is_group: boolean;
  addresses: string[];
  file_count: number;
  /** Everything typed matches, allowing for misspellings. */
  likely: boolean;
  /** Why this may be the same person, when that was the question. */
  reason?: string;
  typo?: boolean;
  near_miss?: NearMiss | null;
}
export interface Group {
  id: number;
  name: string;
  /** Everyone in it counts as family on Priority To Do. */
  family: number;
  member_count: number;
}
export interface Collection {
  id: number;
  name: string;
  terms: string[];
  people: string[];
  match: "both" | "either";
  include_inside: boolean;
  /** Set when a search in it no longer works. */
  error: string | null;
  item_count: number;
  size: number;
  not_mine_count: number;
  anyone_count: number;
  oldest: string | null;
  newest: string | null;
}
export interface CollectionDetail extends Collection {
  matches: { term: string; kind: "search" | "person"; count: number }[];
  added: { id: string; name: string; path: string }[];
  removed: { id: string; name: string; path: string }[];
}
export interface TypeCount {
  kind: string;
  file_count: number;
  size: number | null;
  anyone_count: number;
}
export interface TypeFolder {
  folder_id: string;
  name: string;
  path: string | null;
  file_count: number;
  size: number | null;
}
export interface FixEntry {
  id: number;
  kind: "file" | "email" | "domain";
  value: string;
  note: string;
  file?: FileDetail | null;
  file_count?: number;
}
export interface Page<T> {
  total: number;
  items: T[];
}
export type Params = Record<string, string | number | boolean | null | undefined>;

/** `busy` says what is running, when that is the only reason something has to wait. */
export class ApiError extends Error {
  constructor(message: string, readonly busy?: string) { super(message); }
}

export async function api<T>(path: string, options: {
  profile?: string; params?: Params; method?: string; body?: unknown; signal?: AbortSignal;
} = {}): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(options.params ?? {})) {
    if (value !== undefined && value !== null && value !== "" && value !== false) query.set(key, String(value));
    // `descending` is on unless it is turned off.
    if (key === "descending" && value === false) query.set(key, "false");
  }
  const headers: Record<string, string> = {};
  if (options.profile) headers["X-Profile-Slug"] = options.profile;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}${query.size ? `?${query}` : ""}`, {
    method: options.method ?? "GET", headers, signal: options.signal,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  }).catch((error: unknown) => {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new Error("Drive Auditor isn't running. Start it again from the terminal.");
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(typeof data?.detail === "string" ? data.detail : "That didn't work. Check the value and try again.", data?.busy);
  }
  return data as T;
}

export function watchTask(id: string, onUpdate: (task: Task) => void, onLost: () => void): () => void {
  const source = new EventSource(`/api/sync/${id}/stream`);
  source.onmessage = (event) => {
    const task = JSON.parse(event.data) as Task;
    if (task.status !== "running") source.close();
    onUpdate(task);
  };
  source.onerror = () => {
    source.close();
    onLost();
  };
  return () => source.close();
}

/** Where a sharing problem starts: a folder, a file or an address. */
export interface TodoPlace {
  id: string;
  name: string;
  path: string | null;
  mime_type: string | null;
  is_folder: boolean;
  mine: boolean;
  owner: string | null;
  /** How many items the problem covers, and how many of those look private or are new this week. */
  files: number;
  private: number;
  fresh: number;
  emails: string[];
  /** Found by the search, itself or through something it covers. `inside` means only the latter. */
  match: boolean;
  inside: boolean;
  /** The trusted address this one resembles. */
  near?: string;
  /** Items outside the rule's collection that the same change would cover. */
  others?: number;
  /** For someone untrusted. */
  ways?: Ways;
}
export interface TodoEntry {
  key: string;
  title: string;
  why: string;
  level: "urgent" | "soon" | "later";
  patterns: string[];
  /** Has to be ticked one by one, because some are probably fine. */
  choose: boolean;
  rule: number | null;
  fix: { id: "close" | "view" | "remove" | "retire" | "untrusted"; title: string; text: string; approved: boolean };
  total: number;
  files: number;
  fresh: number;
  stuck: number;
  places: TodoPlace[];
  aside: TodoPlace[];
  to_copy?: number;
  /** The share with a whole domain that this entry is about. */
  permission_id?: string;
}
export type SharedCase = "untrusted" | "personal" | "family" | "direct" | "other";
/** Something other people own. */
export interface SharedPlace extends TodoPlace {
  link: boolean;
  edits: boolean;
  findable: boolean;
  can_close: boolean;
  has_copy: boolean;
  owner_name: string | null;
  url: string | null;
  /** Why you can't take yourself off it, if you can't. */
  stay: string | null;
  /** Owned by family you trust fully, so copying or leaving isn't suggested. */
  household: boolean;
}
export interface SharedEntry { key: SharedCase; title: string; why: string; level: TodoEntry["level"]; total: number; files: number; fresh: number; places: SharedPlace[]; aside: SharedPlace[] }
export interface TodoList { entries: TodoEntry[]; rules: { id: number; title: string }[] }
export interface PlanTemplate { id: string; title: string; text: string; steps: string[] }
export interface PlanStep {
  key: string;
  title: string;
  text: string;
  /** Numbers in docs/GOOD-PATTERNS.md. */
  patterns: string[];
  state: "open" | "done" | "skipped";
  /** Done by itself once nothing is left to do. */
  settles: boolean;
}
export interface Plan {
  id: number;
  template: string;
  title: string;
  kind: "person" | "address" | "group" | "domain";
  value: string;
  /** Null when its group was deleted. */
  name: string | null;
  addresses: string[];
  address_count: number;
  reach: boolean;
  everywhere: boolean;
  whole_domains: string[];
  facts: { to_copy?: number; copied?: number; open?: number; stuck?: number; not_marked?: number; not_trusted?: number };
  steps: PlanStep[];
  finished: boolean;
}

/** What to warn about on a row, and whether you're probably finished with it. */
export interface Mark {
  finished: "self" | "above" | null;
  level: "high" | "mid" | null;
  here: { owner: Named | null; people: (Named & { edits: boolean })[]; people_total: number; link: "edit" | "view" | null; private: boolean; unmarked: number } | null;
  inside: { owned: number; owners: (Named & { count: number })[]; owners_total: number; reached: number; edited: number; people: (Named & { count: number })[]; people_total: number;
    links: number; link_edits: number; private: number } | null;
}
interface Named { who: string; name: string | null }

export interface FinishedItem {
  id: string; name: string; path: string; mime_type: string; is_folder: boolean; owned_by_me: boolean; owner_email: string | null;
  /** Items inside, at any depth. */
  mine: number; mine_size: number; others: number; to_copy: number;
  in_marked: string | null; household: boolean; has_copy: boolean; inside_match: boolean;
}

/** One number for the sharing risk left on Priority To Do. `score` is null before the first sync. */
export interface RiskScore {
  score: number | null; synced_at: string;
  parts: { key: string; title: string; most: number; items: number; points: number; /** The first group on the list about it. */ entry: string | null }[];
  weights: { title: string; most: number }[];
  since: { at: string; score: number } | null; history: { at: string; score: number }[];
  left_out: { stuck: number; aside: number; others: number; on_purpose: number; unknown: number };
}
