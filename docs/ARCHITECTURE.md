# Architecture

One Python process on your Mac serves a web page to your own browser. It reads file details and sharing from Google Drive into
a database on the Mac. Everything on the page comes from that database, except previews, which your browser loads from Google.

```text
 Browser ── page key ──► FastAPI on 127.0.0.1:8765 ──► one SQLite database per Google account
    │                          │        │
    │ previews, straight       │        └──► encrypted backups in your own folder
    ▼ from Google              ▼
 Google Drive ◄───────── Drive API (reads by default; changes only for a confirmed job)
                               ▲
                 sign-ins from the macOS Keychain
```

## Backend, `backend/app/`

| Module | What it owns |
| --- | --- |
| `cli.py` | The `drive-auditor` command: sign-in, sync, backups, checks and starting the page |
| `main.py`, `access.py` | The web service, its security headers and the key each run makes |
| `config.py` | Paths, file permissions and settings in `~/.drive-auditor/` |
| `secret_store.py` | The Keychain. There is no file fallback |
| `auth.py` | Accounts and Google sign-in, read-only or with changes allowed |
| `photo_details.py` | Keeps and reads what Google says about photos and videos |
| `photos.py`, `places.py` | What photos have in common, from plain details only, and the nearest town from a stored list. Neither knows about Drive or the database |
| `drive_client.py` | The only code that calls Drive. `DriveClient` reads. `DriveChanger` can also remove or lower access, add the signed-in account itself, give back access that a move ends, ask Google to copy a file, and move the account's own files |
| `sync.py` | Full and incremental sync, folder paths, where a share starts, and risk scores |
| `db.py` | Tables, migrations and read-only connections |
| `search.py`, `queries.py`, `lookup.py` | Search filters, the lists behind each page, finding people by part of a name, and spotting addresses that are one letter off |
| `collections.py` | Saved sets of related items |
| `remediation.py` | Plans, carries out and records changes. The only module that uses `DriveChanger` |
| `own.py` | Which access is the owner's own, by Google account id, so it's never taken away |
| `held.py` | Access on your files that comes from a folder someone else owns, which Google won't take off one file at a time |
| `private_words.py` | The words in names that suggest something is private, and how they are matched. A new list is applied when the database is next opened, without a sync |
| `marks.py` | Why a row gets a warning flag, and what is marked as finished with. It never changes Drive |
| `todo.py` | The Priority To Do list: finds problems in the local copy, notes when each share was first seen, and names a fix. `shared` sorts what other people own. It never changes Drive |
| `score.py` | The overall risk score, worked out from the Priority To Do list, and how it has moved |
| `plans.py` | Ready-made plans, their steps, and how far each one is |
| `names.py` | The best name for a person across their addresses |
| `copies.py` | Own copies: which files, where they go in the archive folder, and finding a copy again after a crash. Also leaving an original, or a whole folder, once every copy is confirmed. Run by `remediation.py` |
| `dates.py` | Keeping the modified date of each item when its sharing changes or it moves |
| `date_repair.py` | Finding and putting back modified dates that sharing changes altered before `dates.py`. The repair is run by `remediation.py` |
| `moves.py` | Moving your own files: which can go, who gains, keeps and loses access, the private folders made for them, and moving back. Run by `remediation.py` |
| `batches.py` | Suggested groups for files in no folder, from when they were added and taken. Reads only the local database |
| `folder_names.py` | Better names for folders with general ones, and renaming them. The renaming is run by `remediation.py` |
| `filing.py` | The day a photo was taken, and what is kept about a file filed in a suggested group |
| `asks.py` | Requests to an owner and their answers, as locked files people hand over themselves. It never changes Drive or plans a job |
| `notices.py` | What changed between two syncs: other people's files you lost, new public links, and originals that changed after you copied them |
| `dropbox_client.py` | The only code that talks to Dropbox: signing in, and the short list of reading requests it may make |
| `dropbox_check.py` | Reads what a Dropbox account shares into its own database, and sorts it worst first |
| `daily.py` | One read-only sync a day for each account while the service runs. After a failure it waits six hours |
| `backup.py` | Encrypted backups, checking them and restoring them |
| `tasks.py` | Background work, one task at a time for each account |
| `login.py` | Starting when you log in to the Mac: writes or removes one file that macOS reads |
| `restart.py`, `locks.py` | Switching to a new version or stopping. Work holds a lock that a restart needs alone, so neither can interrupt the other |
| `deps.py` | Gives each request its account's database, for reading or for your notes |
| `routers/` | The `/api/` addresses: `asks`, `profiles`, `files`, `people`, `collections`, `dropbox`, `folder_names`, `jobs`, `login`, `loose`, `old_accounts`, `plans`, `todo` and `private_words` |

## Web page, `frontend/src/`

`pages/` has one file for each item in the left menu. `components/` holds the shared parts: `ChangeDialog.tsx` is the preview
and progress of a change, and `Actions.tsx` holds every action button, including the dashed ones that do nothing yet.
`api/client.ts` lists every call to the backend. `make build` writes the page to `backend/static/`.

## What is stored for each account

| Tables | Contents |
| --- | --- |
| `sync_state`, `files`, `file_parents`, `permissions` | The last sync. A new full sync can rebuild these |
| `trusted_identities`, `linked_addresses`, `people_groups`, `group_members` | Your notes about people |
| `collections`, `collection_files`, `fix_list` | Your notes about files |
| `copies` | Which copy came from which original, where the original was, and when you left it |
| `notices` | What syncs found and you haven't cleared yet |
| `old_accounts` | Your checklist of accounts to close |
| `access_seen` | When a sync first saw each share, so new ones can be marked |
| `todo_aside`, `todo_fixes`, `todo_rules` | What you set aside, which fixes you approved, and your rules for collections |
| `score_history` | The score after each sync. If it can't be saved, the sync or change goes on without it |
| `plans`, `plan_steps` | Plans you started, and the steps you ticked or skipped |
| `not_same` | Addresses you said belong to different people |
| `person_names` | Names you chose, and names of people whose access was removed |
| `kept_public`, `finished` | What you marked as public on purpose, or as probably finished with |
| `jobs`, `job_items`, `audit_log` | Every planned and completed change |
| `asks`, `ask_items` | Requests you made or were given, and what was answered |
| `job_moves` | Where each moved file was, and where it went |
| `kept_dates` | The modified date each item had before a sharing change, and whether it was put back |
| `old_dates` | Older modified dates found in copies of backups or in Google's version history |
| `job_renames` | The old and new name of each renamed folder |
| `loose_skipped`, `name_skipped` | Suggested groups and folder names you skipped |
| `filed` | The name, dates, camera and folder of each file filed in a suggested group |

A Dropbox account has a separate database with `items`, `links`, `shares`, `people` and `state`. Each check replaces it in one step, so a failed check keeps the last list.

Your notes and the change history can't be read again from Google, which is why they are backed up.

## How a sync works

A full sync lists every file with its sharing, then works out folder paths, where each share starts, and risk scores. An
incremental sync asks Drive only for what changed. If Drive won't show who can open a file, it is marked as unknown rather than
private.

Drive doesn't say which folder a My Drive share comes from. The tool looks for the topmost folder with the same permission and
role, so it can be wrong when an item was also shared separately. A change therefore reads each item again before touching it.

## How a change works

1. **Plan.** `POST /api/jobs/plan` saves a dry run: what would change, what would follow it, and what can't be changed and why.
2. **Confirm.** `POST /api/jobs/{id}/execute` must repeat the number of items shown, so an outdated preview can't run.
3. **Back up.** A local snapshot and an encrypted backup are made, and the backup is read back. If that fails, nothing changes.
4. **Carry out.** Items run from the top folder down. Each is read again from Drive, marked as started, changed if it still needs
   it, and written to the audit log.
5. **Recover.** If Google can't be reached, or the tool closes, the job waits as paused. Continuing checks the unfinished item first.

Own copies follow the same steps. Each copy carries a hidden note of its original's id, which only this tool can read. If Google's
answer is lost, the job pauses, and continuing looks for that note before copying again.

Leaving a file needs that note too. Drive must show a copy that this account owns, isn't in the trash and names this original.
Files with a fingerprint must match, and others must not have changed after the copy was made. For a folder, `DriveChanger.inside` lists what is in it
at that moment, at every depth, and one file without a good copy keeps the account on it. Leaving always runs last in a job.

No other address in the API can change Drive. A test lists the ones that can, and fails if another appears.

## Tests

`backend/tests/` covers sync, the API and changes. `fake_drive.py` stands in for Google, and `fake_dropbox.py` for Dropbox. Google's includes folder inheritance, delays and
errors. No test uses the network or a real account, so each new kind of change also gets a careful first try by the owner.
