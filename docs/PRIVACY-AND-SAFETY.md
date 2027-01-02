# Privacy and safety

## What the tool can see

- **By default,** file details and sharing: names, folders, owners, sizes, dates, who has access, when, where and with which camera a photo was taken, and Google's fingerprint of each file's contents, which shows whether two files are the same. Places stay in the database on this Mac and its encrypted backup.
  Their names come from a list stored with the tool, so no coordinates are sent anywhere. A place can be part of a folder name you confirm, and anyone who can open that folder sees it. It asks Google for
  `drive.metadata.readonly`, which can't open files or change anything.
- **If you allow changes,** Google's only suitable permission is `drive`, which covers seeing, editing, creating and deleting all
  your Drive files. Drive Auditor uses it only to remove or lower access, make copies in your archive
  folder, move files you own between folders, rename folders you own, fill in an empty description on files it files in a suggested group, take you off other people's files when you ask, add your own account by name, and give people back access that a move ends if you choose to, for a change you have confirmed. **Go back to read-only** in the left menu gives you a read-only sign-in again.
- **Previews** are Google's own pages, loaded by your browser with your browser's sign-in. That includes the large view and **New tab**. The tool never receives them.
- **Dropbox, if you connect it:** names, folders, sizes, dates, fingerprints and sharing. It asks for `account_info.read`, `files.metadata.read` and `sharing.read`, and refuses a
  sign-in that allows more. Dropbox's sharing permission would also allow downloading a file through its link. Drive Auditor never does that: it can send only a fixed list of
  reading requests, and tests check that list.

## Where information goes

| Information | Where it is kept |
| --- | --- |
| Google and Dropbox sign-ins, the OAuth client and the backup recovery code | The macOS Keychain, never a file |
| File details, sharing, your notes and the change history | `~/.drive-auditor/`, which only your user can open |
| Encrypted copies of the same databases | The backup folder you choose, iCloud Drive by default |
| What your Dropbox shares | A separate database in `~/.drive-auditor/dropbox/`. It isn't in the encrypted backups, because a new check rebuilds it |
| People you removed | Their name, address and what they could open stay in the database on this Mac, so you can look back |
| Requests you save for someone, or answers to them | Your browser's downloads, encrypted. You hand them over yourself. The code for a request is shown once and kept nowhere |
| File contents | Nowhere on this Mac. The tool doesn't download them. Copies you ask for are made by Google, inside your Drive |

Apart from Google, Dropbox if you connect it, and the encrypted files in your backup folder, nothing is sent anywhere. There are no analytics. The planned
Gemini questions (Phase 4) aren't built, and file contents will never go to Gemini.

## Who can use the page

The service listens only on `127.0.0.1`. Each run makes a new key, and the page works only in a browser opened with that run's
link, which works once. Requests from other websites are refused.

## What protects you from a wrong change

- Every change starts with a preview, and nothing runs until you confirm it.
- An encrypted backup must succeed first.
- Each item is read from Drive again just before it changes.
- Access can be lowered or removed, never raised, with three exceptions. You can add your own account by name to something you can already edit
  through a link or a group. The address comes from Google's sign-in, not from the page, so you can't add anyone else this way. In a move, you can choose people to keep who would otherwise lose access. Each one is added back by name right after it, with no more than they had just before. And moving a file into
  a folder you share gives it that folder's sharing, which the preview lists by name first.
- Nobody is emailed about your changes. Drive Auditor tells Google not to, and refuses to send a request that could. People can still notice by looking in Drive, for example in a file's sharing or activity.
- Only things you own are ever moved, never a folder that holds someone else's files. Where each one was is recorded, so you can move it back. Nothing goes
  into a folder that's in the trash, or that gives anyone more access than the preview showed.
- A folder is only renamed if you own it and its name in Drive is still the one you saw. The old name is recorded, so you can change it back.
- A description in Drive is only added where there is none. It holds the file's name, dates, camera and folder. A file or folder name with an address, or the full name of someone in your Drive, is left out, and so are coordinates and any folder name that holds the town, region or country. A name it doesn't know can't be recognised. Your previous date for the file is sent with it, and if Drive
  still changes the date, no more descriptions are added.
- A file in no folder may really be in someone else's folder that you can't see. So just before such a file moves, and before it gets a description, Drive is asked who can open it. If anyone else can, or Google won't say, it stays where it is, unless you chose to move it to end their access, or Drive says they were all added to the file itself. Then it moves only if Drive shows nobody your preview left out.
- A preview only reads. When the last sync can't tell where some access starts, it asks Drive who can open those items.
- The owner's access is never touched. Your own access is recognised by your Google account's id, under any of its addresses, and is never removed or lowered. On other people's files, the tool won't remove a link, group or domain that your own access
  depends on.
- Sharing on things other people own is left alone, unless you confirm a reason for the things you chose.
- You are only taken off someone else's file if Drive confirms, just before, that you own a copy and that the original hasn't
  changed since. For a folder, that goes for every file in it that isn't yours. The exception is **Remove myself**, which saves no copy and makes you confirm that you don't need one. Only the owner can let you back in.
- There is no undo button for sharing. **History** shows who had what access, so you can share again in Drive.

## Requests from other people

A request file holds names of files and people's addresses, so it is encrypted with AES-256-GCM and a random code. Keep the code and the file apart, and delete the file when you are done with it.

A file someone gives you is treated as a suggestion from a stranger. It opens only in the account it names, and is refused if anything in it isn't expected. It can only suggest closing a link,
lowering someone to viewing or removing someone. It never starts or approves a change: each fix opens the usual preview, and Drive is read again before anything happens. The sender's address comes from the file, so if you weren't
expecting a request, ask them.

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
[Google Account's connections](https://myaccount.google.com/connections). That ends its access. For Dropbox, remove it under **Settings**, then **Connected apps**, on dropbox.com.

## Reporting a problem

Please report a security problem privately through the repository's **Security** tab if it offers that. Otherwise open an issue that
only asks for a private way to talk. Never put file names, addresses, sign-ins or screenshots of your Drive in an issue.
