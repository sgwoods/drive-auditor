# Roadmap

| Phase | State |
| --- | --- |
| 1. Sign-in, sync and risk scores | Done |
| 2. Private web page for browsing | Done |
| 3. Changes to sharing | Partly done |
| 4. Questions in plain language, using Gemini | Not started |
| 5. Packaging | Mostly done: one-command setup, run and update, and exports of the change history |

## What 1.0 needs

Drive Auditor is a beta, from version 0.9.001. The owner agreed on 30 December 2026 that 1.0 needs all of these:

- [ ] Every action that changes Drive has been tried on a real Drive at least once.
- [ ] A backup has been restored into a working setup on a real Mac.
- [ ] Two weeks of normal use, with no lost access and no unexplained errors.
- [ ] It starts by itself when you log in, if you choose that.
- [ ] Someone else has set it up using only the [guide](GETTING-STARTED.md).
- [ ] A security review has left no serious problem open.

Starting at login is built and waiting for its first real login. So is moving your own files out of someone else's folder. The [README](../README.md#how-proven-it-is) says
which actions have been used for real. The holding folder and email can wait until after 1.0.

## Phase 3

**Works now:** turn off link sharing, and remove or lower a person's or domain's access, on what you own, and on other
people's things when you confirm a reason. Clean up public links and folders in bulk, and mark what should stay public. Save own
copies of files other people own into one archive folder, see whether each original has changed, then leave the originals, whole folders included. Sort what others share
with you, and ask an owner to fix something. See what changed in
Drive since the last sync, which runs by itself once a day. Keep a private checklist of old
accounts to close. Follow ready-made plans for a person, a group or a domain. Your own access is recognised under any of your addresses, and is never
removed. Refresh one file after changing it in Drive, and check addresses one letter away from someone you trust. Add your own account by
name to a file you can already edit. Work through a Priority To Do list that each sync adds to, with a recommended fix for each group.
Say who is untrusted, and see what they can still open. See who keeps access before any change. Choose the words that count as private.
See a warning flag with its reasons on rows in most lists, and mark folders you are probably finished with, to see what of yours is inside. Follow one risk score as you work through the list. Start by itself when you log in. Move your own files
to another folder of yours, with a preview of who gains, keeps and loses access, a choice of who stays and a way back, gather files that are in no folder, and file the ones that belong together in dated folders. Give folders with general names better ones, from the dates and places of the photos inside. Ask
another Drive Auditor user to fix something they own, with a locked file they accept or decline item by item. Check what a Dropbox account shares, without changing it.

**Planned:**

- Make everything inside a folder match the folder's sharing.
- Give each collection a home folder, and suggest what to file there. It will use the same moves and preview.
- A holding folder instead of deleting. Only you empty it, by hand and with warnings.
- Block downloading and copying.
- A live log for following a sync, copy or change while it runs, and seeing when it ends or hits a problem. It stays on this Mac and leaves out file names
  and addresses.

## After Drive and Dropbox

- **One catalogue for all files.** A private database on the Mac that knows every file and photo, where each copy lives and what is known about it,
  across Drive, Dropbox, the Mac, connected drives, iCloud Photos and Google Photos. It only reads, and it comes in steps: first what is in
  Dropbox but not in Drive, then drives, then photos, and only then duplicates and names across all of them. See the [design](CATALOGUE.md).
  The owner chose the order on 2 January 2027. Nothing is built, and the owner will be asked before each new source is read.

## Ideas

- Fix Dropbox sharing from here, and find which Dropbox files are already in Drive. Both would need the owner's agreement and, for fixing, a wider Dropbox permission.
- Turn the [good patterns](GOOD-PATTERNS.md) into checks the tool can run. Several now feed the Priority To Do list, and four common situations are guided plans.
- Use collections to label and tidy email as well.
- One Workspace Auditor that covers Drive and Gmail.

None of these is started. The last two would need new permission from Google, and the owner would be asked first.
