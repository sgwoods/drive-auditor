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

## Known limits

- The file listing uses Drive's default search. Shared drive files the account has never opened may be missing.
- Only the account's own address is trusted at first, so every other writer counts as external until Phase 2 adds the trusted list.

## Open design questions

1. Phase 3 writes to `drive.db`, which holds the only audit log. An encrypted backup and restore command should come first.
2. Phase 3, HTTP 404 on delete: re-read the permissions before recording `removed_via_parent`, since 404 also means lost access or a deleted file.
3. Phase 3 has pause and cancel endpoints but no resume endpoint.
4. Phase 3 safety: record an item as started before calling Drive, so a crash can't leave a change unlogged; and reject requests with a foreign `Host` or `Origin`, since CORS alone doesn't stop another web page from posting to localhost.
5. Phase 4: recommend a paid Gemini key, because Google's unpaid terms say not to submit personal information. Decide whether `privacy_mode` is on by default. It hides email addresses but not file names or people's names.
