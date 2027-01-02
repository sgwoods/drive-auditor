# One catalogue for all files

A design for later. Nothing here is built. It is written down now so that work on Drive and Dropbox doesn't get in its way.

## Goal

One private database on the Mac that knows every file and photo the owner has, where each copy lives, and what is known about it,
whichever service or drive holds it. It only reads. Anything that changes a file goes through the usual preview, confirmation and history.

## What it holds

| Part | Contents |
| --- | --- |
| Source | An account, a Mac, a connected drive, a photo library or an export |
| Item | One photo or document, with its fingerprint when there is one |
| Copy | Source, the source's own id, folder, name, size, dates, when it was last seen, and whether it can be reached now |
| Details | Date taken, place, camera, pixel size, album, description. Each value names the source that gave it |
| Notes | What the owner chose. These win over every source and survive reading a source again |
| History | Copies that appeared, moved or went away |

Each account keeps its own database, as now. The catalogue is a separate one that reads from them, and it needs the encrypted backup,
because notes and history can't be read again. This changes the rule that accounts are never mixed in one database, so the owner must agree first.

## Sources

From published documentation. Only Drive has been tried for real.

| Source | Way in | Limits |
| --- | --- | --- |
| Google Drive | The existing sync. `sha256Checksum`, `imageMediaMetadata` | No fingerprint for Google's own formats |
| Dropbox | The existing read-only check. `content_hash` | Equals SHA-256 of Drive's SHA-256 bytes up to 4 MB only. `media_info` comes from `get_metadata`, one file at a time, not from listing |
| Mac and connected drives | Read each file once. Work out SHA-256 and Dropbox's hash in the same pass, which links large files across both services | Slow for large drives. Skip files that are only in the cloud, because reading them downloads them |
| iCloud Photos | The Photos library on the Mac, through PhotoKit or osxphotos | Originals may not be on the Mac, so some have no fingerprint |
| Google Photos | A Takeout export | The Library API reads only what an app created itself since 2025. The Picker API allows 2,000 items at a time and leaves out places |

## Rules

1. Only an identical fingerprint makes a duplicate. The same moment, camera and place only suggests another version of a photo.
2. A copy counts as safe only if the owner owns it, it was seen recently and it can be reached now.
3. A synced folder on the Mac and its online original are one copy, because deleting one deletes the other.
4. Extra copies go to the holding folder, never straight to deletion.
5. Live Photos, and raw and JPEG pairs, stay together.
6. An unplugged drive's files stay listed, marked as out of reach.
7. Nothing leaves the Mac. Place names come from a list stored on it.

## What today's work should keep to

- Keep what is known about a photo apart from where the copy lives.
- Save each value as the source gave it, with the source. Keep anything worked out from it, such as a place name, separately.
- Save fingerprints and pixel sizes when a source offers them.
- Code that groups and names photos takes plain details, not Drive rows.
- A full sync never clears notes or history.

## Order

Finish Drive. Then Dropbox, with a first small catalogue that shows what isn't in Drive yet. Then one connected drive, the other
drives and the Mac, iCloud Photos, and Google Photos. Tidying across sources comes last.
