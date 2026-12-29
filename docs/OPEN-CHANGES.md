# Differences from the design, and open questions

Where the build differs from `DESIGN.md`, and design questions for later phases.

## How Phase 1 differs from DESIGN.md

| Area | Design | Phase 1 build | Why |
| --- | --- | --- | --- |
| OAuth scope | `drive` (full read and write) | `drive.metadata.readonly` | Phase 1 only reads metadata, so Google itself blocks content downloads and writes. Phase 3 needs the wider scope and one new sign-in per account. |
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
| Closed accounts | Not covered | Shown and searchable, labelled as closed, and left out of risk scores | They still name who a file was shared with, but can no longer open it. Phase 3 can offer to clear them. |
| Previews | Not covered | Google's own preview page in a frame, on hover (optional) and in the details panel | The browser loads it from Google, so the app itself downloads and stores no contents. Drive's own thumbnails need a scope that can read contents, so they aren't used. |
| Coming actions | Not covered | Dashed buttons with a hover explanation, and nothing behind them | They show where Phase 3 actions will start, so the owner can comment on them first. Moving, matching a folder's sharing, leaving a share and making a copy are not in the design yet. |
| Extra endpoints | | `GET /api/files/{id}`, `GET /api/types`, `GET /api/shares`, and `/api/fix-list` | They support the pages above. |
| CORS | Allow localhost | No CORS headers. Requests with a foreign `Host`, `Origin` or `Sec-Fetch-Site` are refused | The page and the service share one address, so nothing else needs access. |
| Trust | One mark with a label (`family`, `work`) | `trusted_identities.level`: trusted, mostly or uncertain. Mostly trusted editors add 10 points instead of 20 | The owner wants shades of trust. |
| Groups | Not covered | `people_groups` and `group_members`, with `/api/groups` and the `group:` filter | Who someone is and how far to trust them are separate questions, and Phase 3 actions can start from a group. |
| Collections | Not covered | `collections` and `collection_files`, with `/api/collections` and a `collection` filter on `/api/files` | Old related items can be reviewed together. A collection is a saved list of searches plus choices made by hand, so it changes nothing in Drive. |
| Finding people | Not covered | `GET /api/people/suggest` finds people from part of a name, allowing for misspellings, and `POST /api/collections/preview` counts matches before saving and suggests others on the same files | The owner rarely remembers a full address or spelling. The preview saves nothing. |
| Several addresses | Not covered | `linked_addresses`, with `/api/people/links`. Trust and groups are saved for each address | One person can have several accounts. Likely matches are suggested, and only the owner links them. |
| Trusting a domain | Any domain | Refuses public mail domains such as `gmail.com` | It would mark every stranger there as trusted. |

## Known limits

- Any program or person using this Mac while Drive Auditor runs can open its page. Phase 3 should add a sign-in key before it can change Drive.

- The file listing uses Drive's default search. Shared drive files the account has never opened may be missing.
- Only the account's own address is trusted at first, so every other person counts as external until they are marked as trusted on the People page.

## Open design questions

1. Phase 3 writes to `drive.db`, which holds the only audit log. An encrypted backup and restore command should come first.
2. Phase 3, HTTP 404 on delete: re-read the permissions before recording `removed_via_parent`, since 404 also means lost access or a deleted file.
3. Phase 3 has pause and cancel endpoints but no resume endpoint.
4. Phase 3 safety: record an item as started before calling Drive, so a crash can't leave a change unlogged.
5. Files shared with the owner by other people: whether to offer leaving the share or making an own copy. A copy reads file contents on Google's side, so check it against invariant 1.
6. Phase 4: recommend a paid Gemini key, because Google's unpaid terms say not to submit personal information. Decide whether `privacy_mode` is on by default. It hides email addresses but not file names or people's names.
