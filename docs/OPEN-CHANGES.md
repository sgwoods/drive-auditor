# Differences from the design, and open questions

Where the build differs from `DESIGN.md`, and design questions for later phases. Each table describes its phase as it was built, so a
later table wins where two disagree.

## How Phase 1 differs from DESIGN.md

| Area | Design | Phase 1 build | Why |
| --- | --- | --- | --- |
| OAuth scope | `drive` (full read and write) | `drive.metadata.readonly` | Phase 1 only reads metadata, so Google itself blocks content downloads and writes. Wider access is now a separate choice (see Phase 3). |
| Shared drives | Fetch permissions if `shared=True` | Also fetch them for every shared drive item | Drive leaves `shared` and `permissions` empty on shared drive items. |
| Unreadable permissions | Not covered | `files.permissions_known = 0`, reason `permissions_unknown` | An unreadable sharing list must not look like "not shared". |
| Incremental sync | Update changed files | Also sets `sync_state.needs_full_sync` when a folder's sharing, or its place in or out of the trash, changes | Drive may not report every file below that folder. |
| Sensitive words | Plain match | Whole-word match, plurals allowed | A plain match finds `nda` in "Monday" and `sin` in "using". |
| Shared drive paths | Not covered | `[Shared Drive]/<name>` | The metadata scope can't list shared drive names. |

## How Phase 2 differs from DESIGN.md

| Area | Design | Phase 2 build | Why |
| --- | --- | --- | --- |
| Where a share starts | Not covered | `permissions.source_file_id`: the topmost folder with the same permission and role | One shared folder is one row instead of hundreds. Drive doesn't report this for My Drive, so it is worked out from the folders and can be wrong if an item was also shared separately. |
| Fix list | Not covered | `fix_list` table and page, for files, folders, people and domains | A private, local shortlist that Phase 3 actions can start from. It stores no action and changes nothing in Drive. |
| Links | Flat list | Grouped by where the share starts | Same reason as above. The flat list is on the Files page with `is:public`. |
| Search | Name only | Adds `with:`, `owner:`, `several:`, `in:`, `type:`, `is:` and `-` | The owner wants to look by folder, file and person, as in Drive. |
| Closed accounts | Not covered | Shown and searchable, labelled as closed, and left out of risk scores | They still name who a file was shared with, but can no longer open it. |
| Previews | Not covered | Google's own preview page in a frame, on hover (optional) and in the details panel | The browser loads it from Google, so the app itself downloads and stores no contents. Drive's own thumbnails need a scope that can read contents, so they aren't used. |
| Coming actions | Not covered | Dashed buttons with a hover explanation, and nothing behind them | They show where later actions will start, so the owner can comment on them first. Those built since are now working buttons. |
| Extra endpoints | | `GET /api/files/{id}`, `GET /api/types`, `GET /api/shares`, and `/api/fix-list` | They support the pages above. |
| CORS | Allow localhost | No CORS headers. Requests with a foreign `Host`, `Origin` or `Sec-Fetch-Site` are refused | The page and the service share one address, so nothing else needs access. |
| Trust | One mark with a label (`family`, `work`) | `trusted_identities.level`: trusted, mostly, uncertain or untrusted. Mostly trusted editors add 10 points instead of 20. Untrusted people add 30, even for viewing | The owner wants shades of trust. |
| Groups | Not covered | `people_groups` and `group_members`, with `/api/groups` and the `group:` filter | Who someone is and how far to trust them are separate questions, and Phase 3 actions can start from a group. |
| Collections | Not covered | `collections` and `collection_files`, with `/api/collections` and a `collection` filter on `/api/files` | Old related items can be reviewed together. A collection is a saved list of searches plus choices made by hand, so it changes nothing in Drive. |
| Finding people | Not covered | `GET /api/people/suggest` finds people from part of a name, allowing for misspellings, and `POST /api/collections/preview` counts matches before saving and suggests others on the same files | The owner rarely remembers a full address or spelling. The preview saves nothing. |
| Several addresses | Not covered | `linked_addresses`, with `/api/people/links`. Trust and groups are saved for each address | One person can have several accounts. Likely matches are suggested, and only the owner links them. `/api/people/combine` joins several ticked people with a stated name, level and groups, and `/api/people/many` sets trust or a group for several. |
| Trusting a domain | Any domain | Refuses public mail domains such as `gmail.com` | It would mark every stranger there as trusted. |

## How Phase 3 differs from DESIGN.md

So far this covers turning off link sharing, removing or lowering a person's or domain's access, own copies, and moving the owner's own files.

| Area | Design | Phase 3 build | Why |
| --- | --- | --- | --- |
| Wider access | `drive` scope from the start | Asked for separately, after an explanation, and can be given up again | Google has no narrower scope that can change sharing. |
| Page key | Not covered | `make run` opens a link that works once and sets a cookie for that run | The page can now change Drive, so being on this Mac isn't enough. |
| Backup | Local snapshot | Also an encrypted copy in the owner's backup folder, read back before the job starts. No backup, no change | The database holds the only history. |
| Items below a folder | Delete each one | One change where the access starts. Every item below is read again, and changed only if it was also shared by itself | Drive can't remove inherited access from an item, and an old sync can't tell the two apart. |
| 404 | `removed_via_parent` | Recorded only after reading the item again | 404 also means lost access or a deleted file. |
| Drive lagging behind | Not covered | Items that still show the old access are read again for about a minute, then reported | Changes to a folder take time to reach everything inside. |
| Files inside someone else's folder | Not covered | Access that folder gives, its owner's included, is left out of the job as `held_above` and listed once per folder | Google refuses to change it on the file, so every run would fail the same way. |
| Emails about sharing changes | Not covered | `check_quiet` refuses a request that could send one. Removing, lowering and moving have no such setting in Google's API | The owner wants every change to be quiet. |
| A folder Drive doesn't show | Not covered | A preview reads up to 20 doubtful places live (`remediation.look`), and a run that meets hidden access saves that in `permissions.inherited`. A place left out for that reason is asked about again in every preview | The synced list may not say that access is inherited, so the change was tried on the file, where it can't work. |
| Access from a folder Drive doesn't show | Not covered | `move` or `file_group` with `end_hidden`: everyone on up to 200 files is read live for the preview, again before each move, and again after it. A plain `move` of a loose file goes ahead only if every entry has `permissionDetails` and none is inherited | Only leaving that folder ends the access, and access given on the file itself survives a move. |
| The modified date after a move | Not covered | Compared after each move, and once more at the end for Google's own formats, then set back with `keep_date`, only if the new date falls within seconds of the move by the `Date` header of Google's answer | Google doesn't document it. In the first real moves, PDFs kept theirs and a Google Doc seems not to have. |
| A sync in the way | Not covered | The preview gets a 409 that says what is running, waits, and tries again | A sync holds the database until it ends. |
| Trouble reaching Google | Retry | After the retries, the job pauses and can be continued | Better than marking everything after it as failed. |
| Crash | Not covered | An item is marked `started` before Drive is asked. Unfinished jobs open as paused and check that item first | A change can't go unrecorded. |
| Files others own | Changed if shareable | Left alone, unless the request names the files and carries `others_reason`: `personal`, `family` or `direct`. The preview asks for it and names the owners | The owner's rule. The tool can suggest which reason fits, but only the owner knows. |
| Own access | Not covered | On someone else's file, a link, group or domain is left alone if this account isn't also named itself | Turning it off could lock the account out. |
| `change_role` | Any role | Can only lower access. `add_me` adds the signed-in account by name where it can already edit | Raising access isn't a fix, but the owner must not depend on a link they want to turn off. |
| Endpoints | execute, pause, cancel, `jobs/{id}/stream` | Adds `resume`. Progress uses `GET /api/sync/{id}/stream` | One kind of background task. |
| Own copies | Not covered | Job type `copy_files`, through the same plan, confirm, backup and history. Copies keep their folders under one archive folder | The owner wants to keep files that sit in accounts nobody uses, and not lose track of them. |
| Change notices | Not covered | Each sync compares Drive with the one before | Google's push notifications need a web server with a trusted certificate, and this tool only listens on this Mac. |
| Daily sync | Not covered | One incremental sync a day while the service runs. It never makes the first sync and never changes Drive | The owner approved it, so changes are noticed without pressing **Update**. |
| Leaving | Not covered | Job types `leave_files` for copied files, `copy_leave` for files and whole folders, and `abandon` without a copy. A folder is read again in Drive, and left only when every file in it has an up-to-date copy | The owner wants nothing left dangling, and never to lose access by accident. Google doesn't document whether someone who can only view may leave, so a refusal is reported and nothing changes. |
| Lost answers | Retry | A copy or a new folder is never asked for twice. The job pauses, and looks for the first one before going on | A retry could leave two copies. |
| Whose files | Everywhere, or a folder | Also `owned_only`: only where the access starts on something the owner owns | Other people's files can be left as they are. |
| Past access | `audit_log` | Also listed by person, with names kept in `person_names` | The owner wants to know later who was on what. |
| Public on purpose | Not covered | `kept_public`. Plans that change links skip marked items, everything inside them, and any folder link they depend on | Bulk clean-up needs a way to leave some things public. |
| Finished with | Not covered | `finished`, with `/api/finished`. A local mark, with counts of what the owner has inside each folder | The owner wants to find old folders to clear without losing anything of their own in them. |
| Warning flags | Not covered | `marks.py` and `POST /api/marks`, which only reads. The page asks for all rows on screen at once | Lists open without waiting for the flags. Unmarked people don't raise one, because nearly every item would have it. |
| Overall score | Only a score for each file | `score.py`, `GET /api/todo/score` and `score_history`. Points come from the Priority To Do list and grow with each tenfold of items. `FORMULA` goes up when the weights change | The owner wants one number. Two separate lists could disagree, and a plain count would bury a few serious things. |
| Starting at login | Not covered | Off until chosen. A launch agent runs `serve --background` once at login, and never starts it again after `make stop` | The owner found it off after a shutdown. |
| Old backups | Not covered | The newest 30, and the last of each day for 60 days, within 2 GB for each account | A busy day of changes would push out every older one. |
| Moves | Not covered | Job types `move`, `gather` and `move_back`, in `moves.py`. Only the owner's things, one at a time, each read again first. `job_moves` keeps the old folder. The folder it goes to is read first: not in the trash, and giving nobody more than the preview showed. A move that was cut off and then stopped is settled by reading Drive, at once or after the next sync | Google won't take a folder's sharing off a file inside, so moving it out is the only fix. |
| Photo places | Not covered | `photo_details` keeps what Google gives, unchanged, apart from `files`. `places.py` names the nearest town from `data/places.tsv.gz`, a shortened GeoNames list. A group is split when its photos are more than 50 km apart, and a place is used when at least three photos, and 60% of those with one, agree | Nothing may leave the Mac. Google gives no date or place for videos. |
| People kept in a move | Not covered | `keep` on a move, by permission id: `reader` or `writer`. Added by name after the move, never above the access read just before it, logged as `keep_access` | The owner asked to do it in one step. Google may refuse an address with no Google account unless it sends an email, so that person isn't added and is named in the result. |
| Modified dates | Not covered | `dates.py`: the date is read before each sharing change and kept in `kept_dates`. It goes back with `keep_date` only if the new one falls within seconds of one of the run's changes to that item by Google's clock. If a change got no answer and the date differs when it is tried again, both dates are saved, the file's date is left alone and History shows both | On real Drive, items got the day of the change as their modified date after access was removed. Google's documentation doesn't mention it. |
| Dates altered earlier | Not covered | Job type `restore_dates`, `date_repair.py`, `/api/dates`, `old_dates`. An item counts only while its date is within 15 seconds of one of the tool's own changes to it, or to the folder that gave the access. Sources in order: `old-dates.json` in the account's folder, `kept_dates`, the newest entry of `revisions.list` for Google's own formats (used instead when it is more than a minute later), and `createdTime` as a separate guess. A date saved before a change whose answer was lost is also offered separately, as `unclear`. A document without a version history is marked, because a later edit couldn't be noticed | Google's history gave wrong dates for uploaded files, and has none for folders. The run stops trying a kind when its first item is refused, because a failed try could replace the date with today's |
| Folders outside My Drive | Not covered | `moves.outside`: a folder of the owner's in no known folder, and anything inside one, is never moved or renamed. Checked for the preview, putting things back included, and again in Drive just before each move or rename (`moves.Outside`) | Google Drive for desktop keeps backups of computers there, and the API has no documented way to recognise them. |
| Suggested groups | Not covered | Job type `file_group`, `batches.py`, `filing.py`, `/api/loose`. Files added within 60 seconds of each other, split by `imageMediaMetadata.time`, at least three. It uses the same move, into a new folder inside Orphaned. Details are kept in `filed`, and in Drive's description if empty. Google doesn't say whether a new description changes `modifiedTime`, so the old value is sent along and the answer compared; if it differs, `sync_state.no_descriptions` ends it. Anything with no known folder is checked live with `current_access` just before it moves, because moving it can't be undone | Photos often arrive in batches, and a date is a good start for a name. |
| Folder names | Not covered | Job types `rename` and `rename_back`, `folder_names.py`, `/api/folder-names`, `job_renames`. A name is general when it holds only words for kinds of files or where they came from. Suggestions use dates, shared words in file names and collections, read from the local database | General names say nothing in a search or a list. |
| Requests | Not covered | `asks.py`, `/api/asks`, `asks` and `ask_items`. A file locked with a random 120-bit code, read with a strict schema, and only local notes until the owner plans an ordinary job. Whether a fix is done comes from the local copy of Drive, not from the answer. The request carries a key that only locks its answer, which each side keeps in its own database | The owner wants to ask family to fix things in their own accounts. |
| Dropbox | Not covered | A read-only check: `dropbox_client.py`, `dropbox_check.py`, `/api/dropbox` and a database for each account. Sign-in uses PKCE without a secret and comes back to `http://localhost:8765/dropbox/done`, which needs no page key but accepts only a random value handed out moments before, once. Trust levels are looked up from the selected Google account and never copied | The owner wants to clean up Dropbox before leaving it. Fixing Dropbox from here isn't agreed. |
| Old accounts | Not covered | `old_accounts`, with `/api/old-accounts` | A private checklist. Whether an account is closed is the owner's own mark, because Google doesn't say. |
| Not built yet | | `folder_lockdown`, `set_copy_restriction` | |

## Known limits

- The file listing uses Drive's default search. Shared drive files the account has never opened may be missing.
- Only the account's own addresses are trusted at first, so every other person counts as external until they are marked as trusted on the People page.
- Dropbox's full list of links may leave out some that allow editing, and links other people made. The Dropbox page says so, and how much was asked about one by one. For a team account, things in the shared team space may not be listed.

## Open design questions

1. Phase 4: recommend a paid Gemini key, because Google's unpaid terms say not to submit personal information. Decide whether `privacy_mode` is on by default. It hides email addresses but not file names or people's names.
