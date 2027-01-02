# CLAUDE.md — Drive Auditor & Remediation Console

Read `docs/DESIGN.md` in full before planning or writing any code. `docs/ARCHITECTURE.md` describes what is built, and `AGENTS.md` lists every document.

## Non-Negotiable Invariants
1. **Contents Stay Between Google and This Mac:** Sync only metadata and permissions. Google may copy a file on its side into the owner's own archive folder. File contents may be shown on this Mac straight from Google over a secure connection, but must never go anywhere else, including Gemini, logs, tests and this repository. Tell the owner before asking Google for wider access. Dropbox is read-only: only `dropbox_client.py` talks to it, only through the requests in its `READS` list, which hold no download and no change.
2. **Localhost Only:** Bind FastAPI strictly to `127.0.0.1` (default port `8765`). Never bind to `0.0.0.0`.
3. **Runtime State Outside Repo, Secrets in Keychain:** Store the OAuth client, OAuth tokens, the backup recovery code and `GEMINI_API_KEY` only in the macOS Keychain, never in files, `.env` or environment templates. Store SQLite DBs, snapshots and settings in `~/.drive-auditor/` (never inside the git repo or iCloud-synced folders). Enforce `0700` on every directory and `0600` on every file under `~/.drive-auditor/`, including snapshots and SQLite `-wal`/`-shm` files.
4. **Multi-Account Isolation:** Each Google account gets its own directory under `~/.drive-auditor/profiles/<slug>/` with its own `drive.db`, and its own Keychain token entry. Each Dropbox account has its own under `~/.drive-auditor/dropbox/<slug>/`. Never mix accounts in one database.
5. **Dry-Run Before Every Write:** Every Google Drive mutation MUST go through `Plan (dry_run) -> Confirm -> Execute (job queue) -> Audit Log`. Never expose a direct mutating endpoint that bypasses dry-run planning.
   Only `remediation.py` may use `DriveChanger` (it runs `copies.py` for own copies and leaving files, `moves.py` for moving the owner's own files, and `folder_names.py` for renaming the owner's own folders), and only for a job the owner confirmed after an encrypted backup.
6. **Top-Down Recursive Deletion:** Process folder subtree permission deletions in `depth ASC` order. Treat HTTP `404` on child permissions as `status = 'removed_via_parent'`, not an error.
7. **Ownership Guardrails:** Never attempt to revoke/modify permissions on files where `can_share = 0`, whoever owns them. Files other people own stay as they are unless the owner of this account confirms one of the `others_reason` values for chosen files, `can_share = 1`, and the preview names their owners. Leaving without a copy (`abandon`) needs its own explicit choice. Never remove access this account itself depends on. Separate these into `skipped` items with an explicit `skip_reason`.
8. **Gemini Read-Only SQL:** Open SQLite via `file:<path>?mode=ro` URI mode, reject any query not starting with `SELECT` or `WITH`, enforce a 200-row cap and 5-second timeout, and never let Gemini execute Drive writes directly (only return a proposed remediation plan for user confirmation).
9. **Mocked Tests Only for Writes:** All unit/integration tests for sync and remediation must mock `drive_client.py`. Never run automated write tests against a live Google account.
10. **Quiet Changes:** Nobody is notified about a sharing change. Every request that adds someone sends `sendNotificationEmail=false`, and ownership is never transferred, because Google always emails about that. `check_quiet` in `drive_client.py` refuses anything else. If a step can't be made quiet, its preview must say so before the owner confirms.

## Workflow Rules
- Work strictly **one phase at a time** as defined in `docs/DESIGN.md` Section 9.
- Before writing code for a phase, present a brief file-by-file plan and wait for confirmation if anything is ambiguous; otherwise proceed cleanly.
- After completing each phase, run `pytest` (and `npm run build` for frontend phases) and verify all tests pass before reporting completion.
- Update `README.md` with exact setup and run commands as features are added, and the documents listed in `AGENTS.md` that the change affects.
- Follow `docs/RELEASING.md` for every version: tests, a scan for private details, documents, push, public hub, then a short report. Do this before the Mac is restarted into it.
- Read `docs/OPEN-CHANGES.md` before each phase. It lists where the build differs from the design and what is still open.

## Shared Standard
Follow the Project Safety And Recovery Standard in sgwoods/public.
- Latest: https://github.com/sgwoods/public/blob/main/PROJECT-SAFETY-AND-RECOVERY.md
- Reviewed edition: version 1.0.0, https://github.com/sgwoods/public/blob/8cd76a561cb25a5024aa438af52f2d809b13e711/PROJECT-SAFETY-AND-RECOVERY.md
- Keep the filled adoption record and operational evidence in private storage, never in this repository.
- Never put real Drive data (file names, people, addresses, IDs) in code, tests, docs, screenshots or commit messages.
