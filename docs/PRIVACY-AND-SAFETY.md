# Privacy and safety

## What the tool can see

- **By default,** file details and sharing: names, folders, owners, sizes, dates and who has access. It asks Google for
  `drive.metadata.readonly`, which can't open files or change anything.
- **If you allow changes,** Google's only suitable permission is `drive`, which covers seeing, editing, creating and deleting all
  your Drive files. Drive Auditor uses it only to remove or lower access, make copies in your archive
  folder, move files you own between folders, take you off other people's files when you ask, and add your own account by name, for a change you have confirmed. **Go back to read-only** in the left menu gives you a read-only sign-in again.
- **Previews** are Google's own pages, loaded by your browser with your browser's sign-in. That includes the large view and **New tab**. The tool never receives them.

## Where information goes

| Information | Where it is kept |
| --- | --- |
| Google sign-ins, the OAuth client and the backup recovery code | The macOS Keychain, never a file |
| File details, sharing, your notes and the change history | `~/.drive-auditor/`, which only your user can open |
| Encrypted copies of the same databases | The backup folder you choose, iCloud Drive by default |
| People you removed | Their name, address and what they could open stay in the database on this Mac, so you can look back |
| File contents | Nowhere on this Mac. The tool doesn't download them. Copies you ask for are made by Google, inside your Drive |

Apart from Google, and the encrypted files in your backup folder, nothing is sent anywhere. There are no analytics. The planned
Gemini questions (Phase 4) aren't built, and file contents will never go to Gemini.

## Who can use the page

The service listens only on `127.0.0.1`. Each run makes a new key, and the page works only in a browser opened with that run's
link, which works once. Requests from other websites are refused.

## What protects you from a wrong change

- Every change starts with a preview, and nothing runs until you confirm it.
- An encrypted backup must succeed first.
- Each item is read from Drive again just before it changes.
- Access can be lowered or removed, never raised, with two exceptions. You can add your own account by name to something you can already edit
  through a link or a group. The address comes from Google's sign-in, not from the page, so nobody else can be added. And moving a file into
  a folder you share gives it that folder's sharing, which the preview lists by name first.
- Only things you own are ever moved, never a folder that holds someone else's files. Where each one was is recorded, so you can move it back. Nothing goes
  into a folder that's in the trash, or that gives anyone more access than the preview showed.
- The owner's access is never touched. Your own access is recognised by your Google account's id, under any of its addresses, and is never removed or lowered. On other people's files, the tool won't remove a link, group or domain that your own access
  depends on.
- Sharing on things other people own is left alone, unless you confirm a reason for the things you chose.
- You are only taken off someone else's file if Drive confirms, just before, that you own a copy and that the original hasn't
  changed since. For a folder, that goes for every file in it that isn't yours. The exception is **Remove myself**, which saves no copy and makes you confirm that you don't need one. Only the owner can let you back in.
- There is no undo button for sharing. **History** shows who had what access, so you can share again in Drive.

## Recovering

Backups are encrypted with AES-256-GCM. The recovery code is the only key, so keep a copy in a password manager.

**To check a backup,** run this from `backend/`. It restores the newest one into a temporary folder and changes nothing:

```sh
.venv/bin/drive-auditor backup check
```

**To recover on a new Mac:**

1. Install Drive Auditor by following the [README](../README.md).
2. Find the newest `.dabackup` file in your backup folder.
3. Restore it, and type the recovery code when asked:

   ```sh
   .venv/bin/drive-auditor backup restore <file> --type-code
   ```

4. Import an OAuth client and sign in again. Backups never hold sign-ins.
5. Run a full sync, so the file list matches Drive today.

**If you think someone else has your sign-in,** remove Drive Auditor in your
[Google Account's connections](https://myaccount.google.com/connections). That ends its access.

## Reporting a problem

Please report a security problem privately through the repository's **Security** tab if it offers that. Otherwise open an issue that
only asks for a private way to talk. Never put file names, addresses, sign-ins or screenshots of your Drive in an issue.
