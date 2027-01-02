# Design Document: Drive Auditor & Remediation Console

> This is the original design, kept as the plan. The build differs in places, and [OPEN-CHANGES.md](OPEN-CHANGES.md) says where and
> why. For what exists today, read [ARCHITECTURE.md](ARCHITECTURE.md). For progress, read [ROADMAP.md](ROADMAP.md).

## 1. Objective
Build a local-first, multi-account Google Drive governance application that:
1. Syncs Google Drive metadata and permissions into per-account SQLite databases.
2. Provides a private localhost web UI to inspect folder trees, sharing status, external collaborators, owners, and anonymous links.
3. Executes safe, resumable bulk remediations (recursive folder edits, global user/domain removal, role downgrades, anonymous link revocation, download/copy restrictions) with mandatory dry-run previews and audit logging.
4. Integrates Gemini via read-only SQL tool-calling for natural-language auditing and remediation planning.

## 2. Tech Stack
- **Backend:** Python 3.12+, `fastapi`, `uvicorn`, `pydantic`, `sqlite3` (stdlib, WAL mode), `google-api-python-client`, `google-auth-oauthlib`, `google-genai`, `keyring` (macOS Keychain), `tenacity`, `pytest`, `httpx`.
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, `@tanstack/react-table`, `lucide-react`.
- **Single-Process Serving:** In production (`make run`), FastAPI serves the built React bundle from `backend/static/` on `http://127.0.0.1:8765`.

## 3. Directory Layout
```text
drive-auditor/
├── CLAUDE.md
├── README.md
├── Makefile                      # targets: setup, dev, build, test, run
├── .env.example                  # GEMINI_MODEL=gemini-2.5-flash (no secrets; the API key is in the Keychain)
├── docs/
│   └── DESIGN.md
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py               # FastAPI app, CORS (127.0.0.1/localhost only), static mount
│   │   ├── cli.py                # CLI for auth & sync testing
│   │   ├── config.py             # ~/.drive-auditor paths, file perms, risk rules
│   │   ├── secret_store.py       # macOS Keychain access for the OAuth client, tokens and Gemini key
│   │   ├── db.py                 # SQLite init, migrations, read-only URI helper
│   │   ├── auth.py               # Multi-profile Desktop OAuth manager
│   │   ├── drive_client.py       # Thin wrapper over Drive v3 API (mockable)
│   │   ├── sync.py               # Full + incremental sync, path/depth builder, risk scorer
│   │   ├── remediation.py        # Dry-run planner, top-down executor, SSE stream, snapshots
│   │   ├── gemini_agent.py       # google-genai tool-calling loop + read-only SQL
│   │   └── routers/
│   │       ├── profiles.py
│   │       ├── files.py
│   │       ├── people.py
│   │       ├── jobs.py
│   │       └── ai.py
│   └── tests/
│       ├── test_sync.py
│       ├── test_remediation.py
│       └── test_gemini_sql.py
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── api/client.ts
        ├── components/           # ProfileSwitcher, FolderTree, DryRunModal, GeminiDrawer, RiskBadge
        └── pages/                # Dashboard, Explorer, People, Links, AuditLog
```

## 4. Runtime State and Database Schema
Secrets are in the macOS Keychain under the service name `drive-auditor`: the OAuth client, one token per profile, and the Gemini API key.

```text
~/.drive-auditor/                 # chmod 700
  config.json                     # Risk regex rules, rate-limit settings, default Gemini model
  profiles/
    <profile_slug>/
      meta.json                   # { slug, email, label, created_at }
      drive.db                    # SQLite DB (chmod 600)
      snapshots/                  # Pre-job DB backups: pre_<job_id>.db
```

```sql
CREATE TABLE sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account_email TEXT NOT NULL,
    root_folder_id TEXT,
    start_page_token TEXT,
    last_full_sync_at TEXT,
    last_incremental_sync_at TEXT,
    total_files INTEGER DEFAULT 0
);

CREATE TABLE files (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    is_folder INTEGER NOT NULL DEFAULT 0,
    drive_id TEXT,
    owned_by_me INTEGER NOT NULL DEFAULT 0,
    owner_email TEXT,
    owner_display_name TEXT,
    shared INTEGER NOT NULL DEFAULT 0,
    trashed INTEGER NOT NULL DEFAULT 0,
    can_share INTEGER NOT NULL DEFAULT 0,
    copy_requires_writer_permission INTEGER NOT NULL DEFAULT 0,
    size_bytes INTEGER,
    created_time TEXT,
    modified_time TEXT,
    web_view_link TEXT,
    full_path TEXT,
    depth INTEGER DEFAULT 0,
    risk_score INTEGER DEFAULT 0,
    risk_reasons TEXT,            -- JSON array of matched rule names
    synced_at TEXT NOT NULL
);

CREATE TABLE file_parents (
    file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    parent_id TEXT NOT NULL,
    PRIMARY KEY (file_id, parent_id)
);

CREATE TABLE permissions (
    file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    permission_id TEXT NOT NULL,
    type TEXT NOT NULL,           -- user | group | domain | anyone
    role TEXT NOT NULL,           -- owner | organizer | fileOrganizer | writer | commenter | reader
    email_address TEXT,           -- lowercased
    domain TEXT,                  -- lowercased
    display_name TEXT,
    allow_file_discovery INTEGER DEFAULT 0,
    deleted INTEGER DEFAULT 0,
    expiration_time TEXT,
    inherited INTEGER DEFAULT 0,
    inherited_from TEXT,
    PRIMARY KEY (file_id, permission_id)
);

CREATE TABLE trusted_identities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_type TEXT NOT NULL CHECK (match_type IN ('email', 'domain')),
    value TEXT NOT NULL UNIQUE,   -- lowercased
    label TEXT NOT NULL,          -- self | family | work | trusted_external
    notes TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,          -- UUID
    job_type TEXT NOT NULL,       -- revoke_anyone | remove_user | remove_domain | change_role | folder_lockdown | set_copy_restriction
    status TEXT NOT NULL,         -- dry_run | running | paused | completed | failed | cancelled
    parameters_json TEXT NOT NULL,
    total_items INTEGER DEFAULT 0,
    actionable_items INTEGER DEFAULT 0,
    skipped_items INTEGER DEFAULT 0,
    succeeded_items INTEGER DEFAULT 0,
    failed_items INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);

CREATE TABLE job_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT,
    depth INTEGER DEFAULT 0,
    permission_id TEXT,
    target_type TEXT,
    target_email TEXT,
    old_role TEXT,
    new_role TEXT,
    action TEXT NOT NULL,         -- delete_permission | update_permission | update_file | skip
    skip_reason TEXT,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | succeeded | removed_via_parent | skipped | failed
    error_message TEXT,
    executed_at TEXT
);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    file_id TEXT NOT NULL,
    file_name TEXT,
    file_path TEXT,
    permission_id TEXT,
    target_type TEXT,
    target_email TEXT,
    old_role TEXT,
    new_role TEXT,
    status TEXT NOT NULL,
    error_message TEXT
);

CREATE INDEX idx_files_owned ON files(owned_by_me, trashed);
CREATE INDEX idx_files_risk ON files(risk_score DESC);
CREATE INDEX idx_files_path ON files(full_path);
CREATE INDEX idx_file_parents_parent ON file_parents(parent_id);
CREATE INDEX idx_perms_type_role ON permissions(type, role);
CREATE INDEX idx_perms_email ON permissions(email_address);
CREATE INDEX idx_perms_domain ON permissions(domain);
CREATE INDEX idx_job_items_job_status ON job_items(job_id, status, depth);
```

## 5. Sync & Risk Scoring Engine
- **OAuth:** Scope `https://www.googleapis.com/auth/drive`. Use `InstalledAppFlow.run_local_server(port=0)`. Handle `RefreshError` (7-day Testing-mode expiry) gracefully so offline browsing and Gemini Q&A still work while surfacing a "Re-authenticate" status.
- **Full Sync:**
  1. Call `changes.getStartPageToken(supportsAllDrives=True)` before listing.
  2. Fetch `root` folder ID via `files.get(fileId='root', fields='id')`.
  3. Paginate `files.list` (`pageSize=1000`, `q="trashed = false"`, `supportsAllDrives=True`, `includeItemsFromAllDrives=True`) requesting only:
     `nextPageToken, files(id, name, mimeType, driveId, parents, ownedByMe, owners(emailAddress, displayName), shared, trashed, capabilities(canShare), copyRequiresWriterPermission, size, createdTime, modifiedTime, webViewLink, permissions(id, type, role, emailAddress, domain, displayName, allowFileDiscovery, deleted, expirationTime, permissionDetails))`
  4. If `shared=True` and `permissions` is missing or `len(permissions) >= 100`, call `permissions.list(fileId=file.id)` to fetch all permissions.
  5. Compute `full_path` and `depth` via BFS from `root_folder_id`. Label unparented items `[Shared with Me]/<name>` (if `owned_by_me=0`) or `[Orphaned]/<name>`.
- **Incremental Sync:** Use `changes.list(pageToken=start_page_token)` to upsert/delete changed files, update `start_page_token`, and recompute paths/risks.
- **Local Risk Scorer (0–100):**
  - `+50` if `type='anyone'` and `role='writer'`
  - `+35` if `type='anyone'` and `allow_file_discovery=1`
  - `+20` if `type='anyone'` and `role in ('reader', 'commenter')`
  - `+20` if shared with untrusted external `writer`
  - `+25` if `full_path` or `name` matches configurable sensitive regexes (`tax|bank|passport|ssn|sin|trust|legal|medical|statement|password|nda|board|payroll|invoice`) AND `shared=1`
  - Cap at `100`; store matched rule names in `risk_reasons`.

## 6. Bulk Remediation Engine
- **Supported `job_type`s:**
  - `revoke_anyone`: Delete `type='anyone'` permissions (global or folder subtree, optional `exclude_file_ids`).
  - `remove_user`: Delete permissions for `target_email` (global or folder subtree).
  - `remove_domain`: Delete permissions for `target_domain` (global or folder subtree).
  - `change_role`: Update `role` to `new_role` for `target_email` / `target_domain` / `type='anyone'` (global or folder subtree).
  - `folder_lockdown`: Delete all non-owner permissions in a folder subtree except `keep_emails`.
  - `set_copy_restriction`: Set `copyRequiresWriterPermission=True` on owned files in a folder subtree.
- **Execution Rules:**
  - Snapshot `drive.db` to `snapshots/pre_<job_id>.db` before starting.
  - Process `job_items` ordered by `depth ASC` at a configurable rate limit (default 5 req/sec) with `tenacity` exponential backoff on HTTP 403 rate-limit and 429.
  - On `delete_permission`, HTTP 404 => mark `removed_via_parent` and delete local permission row.
  - Update local SQLite (`permissions` / `files`) and append to `audit_log` immediately after each item.
  - Support `pause`, `resume`, and `cancel` without double-executing completed items.

**Quiet changes.** People are never notified about the owner's sharing changes. Adding an account sends `sendNotificationEmail=false`. Ownership is never transferred, because Google always emails about that. Google's API has no email setting for removing
someone, changing what they can do, or moving, renaming and copying files. `check_quiet` in `drive_client.py` looks at every request and refuses one that could send an email. If a later feature can't be made quiet, its preview must say so before the owner confirms. Messages
the owner writes and sends, such as asking someone for a fix, aren't covered.

**Keeping people in a move.** A move can end access that came from the old folder. The owner can choose, per person or for everyone, to keep them as a viewer or an editor (`keep` on `move` and `file_group`). Nobody is kept by default.
Right after the move, `add_back` adds them by name with the lower of that choice and the access Drive showed just before the move, so nobody gains anything and someone removed since the preview stays off. Links, domains and access with an end date can't be kept this way, because adding someone back would make it permanent.
Drive is read again first. Someone who still has that much access isn't added, and someone whose access was lowered after the run began stays lower.
A change counts as later only if it differs from what the move left them with, what the new folder gives and what the file itself gave. When Drive doesn't say enough to tell, they are left as they are and named in the result.
`test_everyone_ends_up_as_the_preview_said` covers every mix of those three, with and without interruptions.
Each answer is saved before the next, the modified date is put back, and the result names anyone Google refused.

## 7. FastAPI Endpoint Contract (`/api/...`)
All profile-scoped endpoints accept `?profile=<slug>` (or header `X-Profile-Slug`).
- **Profiles & Sync:**
  - `GET /api/profiles` — List profiles, auth status, last sync timestamp.
  - `POST /api/profiles/auth` — Launch Desktop OAuth flow for a new or existing profile.
  - `POST /api/sync/full` | `POST /api/sync/incremental` — Start background sync; return `sync_id`.
  - `GET /api/sync/{sync_id}/stream` — SSE progress stream.
- **Read Views:**
  - `GET /api/dashboard` — KPI counts (`anyone_count`, `anyone_writer_count`, `external_writers`, `high_risk_files`, `non_owned_files`, `total_files`).
  - `GET /api/folders/tree?parent_id=...` — Lazy-loaded folder children with rolled-up counts (`descendant_count`, `anyone_count`, `external_user_count`, `max_risk`).
  - `GET /api/files?parent_id=&search=&risk_min=&anyone_only=&owned_only=&limit=&offset=` — Paginated file listing with permissions.
  - `GET /api/people?group_by=email|domain&untrusted_only=false` — Aggregated collaborators, file counts, highest role, trust label.
  - `GET /api/links?type=anyone|domain&role=&owned_only=` — Dedicated anonymous/domain link triage list.
  - `GET /api/trusted` | `POST /api/trusted` | `DELETE /api/trusted/{id}` — Manage `trusted_identities`.
- **Remediation & Audit:**
  - `POST /api/jobs/plan` — Create dry-run job and return preview summary + sample items.
  - `GET /api/jobs` | `GET /api/jobs/{job_id}` — Job status and paginated `job_items`.
  - `POST /api/jobs/{job_id}/execute` | `POST /api/jobs/{job_id}/pause` | `POST /api/jobs/{job_id}/cancel`
  - `GET /api/jobs/{job_id}/stream` — SSE live progress.
  - `GET /api/audit-log?format=json|csv` — Filterable audit log + export.
- **Gemini AI:**
  - `POST /api/ai/chat` — Body: `{ messages, model?, privacy_mode? }`. Returns `{ reply, sql_queries_executed: [{ sql, row_count }], proposed_plan? }`.

## 8. Gemini SQL Agent
- Use `google-genai` SDK with the API key read from the macOS Keychain and passed to the client directly, not through the environment.
- System prompt includes the exact SQLite schema and instructions to answer concisely with clickable `web_view_link`s when relevant.
- Tools:
  1. `run_readonly_sql(sql: str)` — Validates `SELECT`/`WITH` only, opens `file:<db>?mode=ro`, applies 5s timeout and `LIMIT 200` cap. If `privacy_mode=true`, deterministically aliases email addresses before returning rows to Gemini and restores them in the final response.
  2. `propose_remediation_plan(job_type: str, parameters: dict, summary: str)` — Calls the dry-run planner (`status='dry_run'`) and returns the `job_id` + preview counts so the UI renders an "Open Dry-Run Preview" button.

## 9. Phased Build Plan
- **Phase 1 — Foundation, Auth & Sync Engine:** `config.py`, `secret_store.py`, `db.py`, `auth.py`, `drive_client.py`, `sync.py`, `cli.py`, and `test_sync.py`.
- **Phase 2 — Read-Only API & Core Web UI:** Read routers (`profiles`, `files`, `people`, `dashboard`, `links`, `trusted`) + React UI (Dashboard, Folder Explorer, People & Domains, Links Triage).
- **Phase 3 — Bulk Remediation Engine & Audit UI:** `remediation.py`, `jobs` router, `DryRunModal`, `AuditLog` page, SSE progress, and `test_remediation.py`.
- **Phase 4 — Gemini SQL Q&A Drawer:** `gemini_agent.py`, `ai` router, `GeminiDrawer` UI (with SQL disclosure + proposed plan cards), and `test_gemini_sql.py`.
- **Phase 5 — Packaging & Polish:** `Makefile` single-command build/run (`make run`), CSV/JSON exports, and `README.md` with Google Cloud Console OAuth setup instructions.
