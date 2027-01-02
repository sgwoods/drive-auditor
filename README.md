# Drive Auditor (beta)

A private tool for your Mac that shows who can open your Google Drive files, points out the risky ones, and helps you fix them.

- **See it:** browse and search by folder, file, person, link or type, with a risk score for each file.
- **Know what to do first:** a Priority To Do list groups the problems, worst first, each with a recommended fix.
- **Fix it:** turn off link sharing, and remove or lower a person's access, one at a time or in bulk. Every change has a preview, a backup and a record.
- **Lose nothing:** save your own copies of files other people own, and never lose your own access by accident.
- **Keep it private:** what it reads stays on your Mac, apart from encrypted backups in a folder you choose. It starts read-only,
  and Google won't let it change anything until you allow that.

It is a beta: in everyday use by its owner, with some parts still to be proven (see [How proven it is](#how-proven-it-is)). The [roadmap](docs/ROADMAP.md) shows what's next and what 1.0 needs, [privacy and safety](docs/PRIVACY-AND-SAFETY.md)
explains what it can see and how to recover, and [architecture](docs/ARCHITECTURE.md) explains how it works. If you want to change
the code, start with [AGENTS.md](AGENTS.md).

**New here?** Follow [Getting started](docs/GETTING-STARTED.md), from nothing to your first safe fix, including the Google part. Then read
[Good patterns](docs/GOOD-PATTERNS.md) for the order to do things in and the mistakes to avoid.

## How proven it is

**Used on a real Drive, for thousands of items:** full and incremental sync, turning off link sharing on files and folders, and removing a person's access. The encrypted
backup before each change is read back every time.

**Used for real once or twice:** making your own copy of a file.

**Tested only with made-up data so far:** the Dropbox check, starting at login, leaving other people's files, **Copy, then remove myself**, **Remove myself**, keeping people on a file when it moves, requests between two accounts, adding your own account by name, and
rebuilding a working setup from a backup. Lowering someone to viewing, and the guided plans from start to end, haven't been confirmed on a real Drive either.

Try any of these on one small, unimportant item first.

## Set up

This is the short version. You also need a [Google client](docs/GETTING-STARTED.md#3-get-a-client-from-google) before you can sign in.

You need macOS, Python 3.12 or newer (`python3 --version`) and Node 20.19 or newer (`node --version`).

```sh
make setup    # install what it needs, inside this folder
make build    # build the web page
make test
make run      # opens the page in your browser
```

If `python3` is too old, use `make setup PYTHON=python3.12`.

### Updating

```sh
make update
```

This gets the newest version, installs anything new, builds it, and switches to it in the background, with a fresh page in your browser. It
waits if a sync, sign-in or change is running. If something fails before the switch, the version you have keeps running. Afterwards
Drive Auditor no longer needs a terminal window: `make stop` ends it, and `make restart` starts it again or opens a fresh page.

### Starting when you log in

Tick **Start when I log in** at the bottom of the left menu, or run `.venv/bin/drive-auditor login on` from `backend/`. From your next login, Drive Auditor starts by
itself and opens its page in your browser. It opens a page each time because every run makes a new key. Untick it, or run `login off`, to stop that. Neither
affects the one that's running now.

The first time, macOS may ask whether it can use your backup folder in iCloud Drive. Allow it. If you don't, a change stops at the backup, before anything in Drive
changes. The setting is one file, `~/Library/LaunchAgents/io.github.sgwoods.drive-auditor.plist`. If you move the Drive Auditor folder, tick it again.

## The web page

| Page | What it shows |
| --- | --- |
| Overview | What changed in Drive since you last looked, totals, and the riskiest public links |
| Priority To Do | Sharing problems worth fixing, worst first, on what you own and on what others share with you |
| Folders | Your folders, with how many items inside are open to anyone with the link |
| Files | Search and filters, as in Drive |
| Types | How many images, PDFs, documents and so on you have, and which folders hold them |
| Collections | Related items gathered from several searches, wherever they are, so you can review them together |
| People | Everyone given access, by person or domain, how far you trust them, and your own groups such as Family |
| Plans | Ready-made steps for common situations, such as an old work account |
| Links | Public and organization-wide links, grouped by where the sharing starts, and the folders that hold public files |
| Fix list | What you want to deal with |
| Finished with | Folders and files you're probably done with, and what of yours is still inside |
| Old accounts | A private checklist for accounts you want to close |
| My copies | Copies you made of other people's files, where each came from, and which originals you left |
| Requests | Fixes you asked someone else to make, and fixes they asked you for |
| Dropbox | What a Dropbox account shares, worst first. It only reads |
| History | Every change made to sharing and every copy, with a download for spreadsheets |

Search understands `with:sam`, `owner:lee`, `in:"folder name"`, `word:art` (a whole word in the name), `type:pdf`, `type:image`, `group:family`, `several:example.com` (two or more people from that domain), `is:public`, `is:public-edit`, `is:external`,
`is:mine`, `is:untrusted`, `is:finished`, `is:locked`, `is:closed` (names an account Google has closed) and `is:unknown`. **Search commands** on the Files page lists more, and the buttons there do the same without typing. Put `-` in front to leave something out.

Only this computer can open the page, and only while Drive Auditor is running. Each run makes a new key, and `make run` opens your
browser with it. To use another browser, open the link shown in the terminal. Each link works once.

A collection can use words, people or both. Type part of a name or address to find people, even if the spelling is off, and add all of their addresses at once. As you add people, it suggests others who are on the same files. Nothing needs a typed command, though the ones above work there too.

**A collection holds files. A group holds people.** Use a group, such as Family, to filter by people on the People and Files pages. If a
collection already lists the people you want, open it and choose **Make a group of these people**. If two
groups overlap, choose one on the People page, then **Merge into…** to move everyone into the other. **Rename**
is beside it.

If someone uses several addresses, tick them on the People page and choose **Combine into one person**. You choose the name to show, and
which trust level and groups count if theirs differ. **Split apart** undoes it.
Open a person to see other addresses that may be theirs, with the reason for each, or type part of a name to find one, such as
a former surname. Nothing is linked until you choose it. Ticks stay when you search again, so you can also tick entries found under different names. With people ticked, you can also set trust or add a group for all of them at once. Trust, groups, filters and collections then treat them as one person.

Each person or domain can be trusted, mostly trusted, uncertain or untrusted. If someone you haven't marked, or marked as uncertain, can
edit a file, its risk score goes up by 20. For someone mostly trusted it goes up by 10, and for someone trusted by nothing. For someone untrusted it goes up by 30, even if
they can only view. A person's own level counts before their domain's. Marking someone changes nothing in Drive. What an untrusted person
can still open is listed first on **Priority To Do**, and `is:untrusted` finds it in Files. Groups only help you filter and don't affect the score.

A flag beside a name means something about its sharing needs a look. Rest the mouse on it, click it, or reach it with the Tab key to see why. A filled flag is about
that item, and an outline is only about something inside the folder. Red means an untrusted owner or person, a link that lets anyone edit, or a private
paper open by link. Amber means any other open link. Items you marked as public on purpose aren't flagged for their link. People you haven't marked never raise a flag by themselves, because
that would flag nearly everything. History and change previews don't show flags.

Rest the mouse on a file for a quick look, or click it for its details and a preview. Google shows the preview in your
browser with your own Google sign-in. Click the preview in the details to fill the window with it, or choose **New tab**. Drive Auditor never receives or stores what's in the file. Previews may count as a view
in Drive. For that reason, files owned by a work or school account only show one when you ask, and previews on hover are off
until you tick **Preview files on hover**. A browser that blocks third-party cookies, such as Safari, may show a sign-in
message instead.

Dashed buttons are a sketch of changes this tool will offer later. They do nothing yet.

## Changing who can open things

Do these once, before the first change:

1. **Set up backups.** From `backend/`, run `.venv/bin/drive-auditor backup setup`. It uses iCloud Drive, or a folder you name.
   Save the recovery code it shows in your password manager. Without it, a backup can't be opened on another Mac.
2. **Allow changes.** Start any change on the page and choose **Allow changes with Google**. Google has no permission for sharing
   alone, so it says the app can see, edit, create and delete all your Drive files. Drive Auditor uses it only to lower or remove
   access, to make copies in your archive folder, to move files you own, and to take you off a share or add you by name if you ask, after you confirm. **Go back to read-only** is in the left menu.

Every change shows a preview first: where the access starts, how many items follow, whose files they are, what can't be changed,
and who to ask. Each place in it names the owner and everyone who keeps access, including a link that stays on. For a folder, it also says when items inside
belong to someone else or are shared with more people. If Google hides who else is on something, the preview says that instead. Sharing on things other people own stays as it is, unless you confirm a reason (see "Things other people own" below). Access that comes from a folder can only be changed at that folder, so the preview says when a change reaches further
than the item you chose. 

Files you own inside **someone else's folder** take on that folder's sharing, and its owner can always edit them. Google won't take that off one file at a
time, so the preview leaves those files out and lists each folder once, with who to ask. The other way out is **Move my files out of this folder**, right there in the
preview.

Sometimes Drive doesn't show you that folder at all. When your last sync can't tell where some access starts, the preview asks Drive, for up to
20 places. What comes from a folder above is left out, and the preview says how to get round it. If Google refuses a change for another reason, **History**
says that the link or access is still there, and gives Google's own code. The next preview for that change warns you first.

If some of it belongs to other people, the preview says whether that is a folder above what you ticked, something inside it, or something you ticked. For a
folder above, confirming a reason changes the whole folder, not just your ticks.

If a sync is running, the preview says so, waits, and opens by itself when the sync ends. The daily sync also starts by itself while Drive Auditor is running.

After you confirm, it saves an encrypted backup, reads each item again from Drive, changes it if it still
needs it, and records the result. You can pause, continue or stop. If Drive Auditor closes in the middle, the change waits for you.

There is no undo button for sharing. History keeps who had what access, so you can share again in Drive. A move can be put back from History.

## Asking someone else to fix something

This is for a person who uses Drive Auditor too, such as someone in your family. They can use it on this Mac with **Add an account…**, or on their own Mac after following
[Getting started](docs/GETTING-STARTED.md). For anyone else, **Ask the owner** on Priority To Do writes a message you can copy.

1. Open something they own, or tick several things on **Files**, and choose **Request a fix…**. For each one, choose to close the link, let someone only view, or remove someone. You can add a note.
2. The request is saved in your downloads as a locked file, with a code. Give them the file one way and the code another. Drive Auditor sends nothing.
3. In their own account, they open the file on **Requests** with the code. They see your note and each fix, and accept or decline. Accepting opens the usual preview, so nothing changes until they confirm it.
4. They can choose **Save an answer file** and give it back to you. Open it on **Requests** to see what they did. It needs no code.

A request only opens in the account it was made for. It can only suggest those three fixes, and only things that account owns can be fixed. Your own list says a fix is done once your next sync sees it, whatever the answer says.

## Moving your own files

Open a folder someone else owns and choose **Move my files out**, or tick files anywhere and choose **Move**. You pick where they go: a new folder that
only you can open, or a folder you already own. Only things you own ever move. A folder of yours that holds other people's files stays where it is, and the preview says so.

**A folder you can't see.** A file of yours can be in someone else's folder that Drive doesn't show you, which lets other people in. Removing them on the file
doesn't work, so the preview offers to move it to a folder of yours, up to 200 files at a time. It asks Drive who gets in through that folder, and names who would lose
access. Afterwards it asks again and tells you whether they're really gone. People added to the file itself stay, and the file can't be put back in that folder.

**A shared file that's in no folder.** Tick it and choose **Move**. If Drive confirms that everyone on it was added to the file itself, it moves like any other, and they keep their access.
The preview names them, who would get in through the new folder, and anyone who could do more or less there than now. Drive is asked again afterwards, and you're told if anyone lost it. If Drive can't confirm it, the file stays until you choose to see who would keep or lose access.

**Dates.** Closing a link, removing someone or moving a file can change its modified date in Drive. Drive Auditor reads the date before each change, compares it afterwards and puts the old one
back, if Google's clock shows that the change altered it. A later date is left alone, because it may be a real edit. An edit in the same few seconds as the change can't be told
apart, and would lose its date, but not its contents. When the old date isn't put back, **History** gives it.
A problem with the date never undoes a sharing change. If the date can't be read first, that change isn't made, **History** says so, and you can make it there without keeping the date.
Versions before 0.9.016 didn't do this for sharing changes, so items they changed may show the day of the change. **History** then offers **Put old dates back**. It finds old dates in a file
made from copies of your backups, in earlier runs, and in Google's version history for Docs, Sheets and Slides. For other files and folders, an edit made between a backup and the change can be missed. Where none is left, the day an item was created is offered separately, as a guess.
If Drive's answer to a change was lost, the date from before it is listed under **Interrupted**, for you to judge. Search by name or folder to find one item, and your ticks stay while you do.
Items edited since aren't listed, and each one is looked at in Drive again before its date changes. Whether Google always accepts an old date hasn't been tried on real Drive yet, so start with one
item that doesn't matter. Every change also removes the oldest backups, so copy those somewhere else before you start.

A file takes on the sharing of the folder it's in, so the preview lists who loses, gains and keeps access to each file before anything moves. People who were added to the
file itself keep it. Google doesn't always show which of the two it is, so someone may keep access the preview says they lose. The result tells you when that happens.

**Keep someone who would lose access.** The preview asks whether anyone should stay. Choose **Keep as viewer** or **Keep as editor** for each person, or for everyone at once, then **Update the preview**.
They are added back by name right after the move, without an email, and never with more than they have now. It works for folders too. Links, whole domains and people whose access has an end date can't be kept this way. If Google refuses to add someone, the result says who.

Drive Auditor records where each file was. To put a move back, open it in **History** and choose **Move back…**. That needs the old folder to
be there and open to you still, and the file takes on that folder's sharing again.

Just before each move, Drive Auditor looks at the new folder in Drive. If it's in the trash, or gives anyone more access than your preview showed, nothing goes into it. If a move is
cut off and you stop it, History says it isn't confirmed until Drive can say how it ended, and then you can put it back.

**Suggested groups.** Under **Folders**, **Not in any folder Drive Auditor can see** suggests folders for files that seem to belong together: added to Drive within a minute of each other, then split by the day
photos were taken. Each card says why, and offers a name that starts with the date, such as `2018-06-02 Lake trip`. Change the name, untick files, then choose **File…** for a preview, or **Skip** to stop seeing it.
The files go into a new folder inside your private **Orphaned** folder. Their names don't change. A file that other people can open stays out unless you choose **File these anyway…** on the card, or tick it. The preview then asks Drive about up to 200 of them, which can take a minute, and names who would lose access.
That works when the access comes from a folder you can't see. If someone was added to the file itself, the preview says so, and you can remove them from the same card.

When and where a photo was taken comes from Google, and needs one **Full sync** after updating from a version before 0.9.027. Without it, the day it was added is used, and the card says so. If most photos in a group say they were taken near one town, its name is offered
after the date. Photos from one day taken far apart become separate groups. Google gives no date or place for videos. Drive Auditor never opens the picture, and finds the town's name in a list on this Mac. Rest the mouse on a photo, or open it, to see when, where and with which camera it was taken.
Each file's name, dates, camera and folder are kept on your Mac, shown under **Before it was filed** in its details, and added to its description in Drive if that's empty. If Drive changes a file's date because of that, Drive Auditor stops adding descriptions.

**Computers and other folders outside My Drive.** Google Drive for desktop keeps what it backs up from your computers and USB drives in folders that aren't in My Drive. Google has no documented way to tell them from other folders like that,
so Drive Auditor never moves or renames any of them, or anything inside. They have their own heading under **Folders**. You can still change who can open them.

**All of them at once.** On the page for files in no folder is a button, **Gather these into one folder**. It moves them straight into the private folder
called **Orphaned** in My Drive, and checks each time that it is shared with nobody. A file other people can open may really be in a folder you can't see, so those are listed and left alone. Tick them and choose **Move** to file them with the people on them. Drive is asked again just before each file moves, in case it was shared since your last sync. The
preview points out a file that has the same name and size as one already in a folder.

## Better folder names

When some of your folders have general names, such as "Video" or "iPhone Photos", the top of **Folders** says so. **See suggested names** lists them, each with a better name and the reason for it:
the dates of what's inside, a word most of the file names share, a collection that holds most of the files, or the town most of the photos were taken near. Folders without enough to go on are only counted.

Change any name, tick the ones you want and choose **Rename…** for a preview, or **Skip** one to stop seeing it. Only folders you own are renamed. Sharing and links stay the same, and **Change names back…** in
**History** restores the old names. If an app saves files into a folder, skip it or check the app afterwards. Dates marked as "added to Drive" may not be when something was made, because Google has no date for most videos.

## Removing someone, and looking back

Open a person on **People** and choose **Remove from what I own**. It covers everything you own and anything inside your folders, for
all of their linked addresses. Files other people own stay as they are, and the preview lists them so you know who to ask.

Afterwards, **Past access** on the same page lists everyone you've removed and what they could open. It covers removals made with
Drive Auditor, not ones made in Drive itself. If Google only gives part of an address as someone's name, open them and type the
name you want to see.

## After changing something in Drive

The panel for a file says how recently it matched Drive. **Refresh** reads that one item again. If you used **Open in Drive** from the panel, it
refreshes by itself when you come back. For anything else you changed in Drive, press **Update**.

## Nearly matching addresses

**People** lists addresses one letter away from yours or from someone you trust, because a typing mistake may have given a stranger access.
**See what they can open** shows their files, where you can remove them. If you know who it is, choose **It's someone I know**.

## Your own access

Drive Auditor never removes or lowers your own access. It recognises you by the id Google gives your account, whichever of your addresses a file
uses, and checks it in Drive again just before each change. If you can change a file but Google doesn't show which person on it is you, nobody
there is removed. It also leaves a link, a group or a domain alone when that could be your only way in.

Lists about other people also show how you get in, such as **You: owner** or **You: only through the link**. If you can edit something only through
a link or a group, **Add me by name** adds your own account, so turning the link off won't lock you out. It can't add anyone else.

**People** lists your own addresses. If you have a second Google account, open its address there and choose **This is one of my own addresses**.

## Finished with

Tick folders or files in a list and choose **Mark finished with** when you probably don't need them any more. The same button is in an item's details. **Finished with** in the left menu
lists them, and `is:finished` finds them in Files, with everything inside marked folders. For each folder it counts what you own inside, at any depth, apart
from what other people own, and how many of their files you have no copy of. Folders with nothing of yours inside come first.

The mark is a note on this Mac. It deletes, moves and shares nothing, and Drive Auditor can't delete anything. For a folder someone else owns, you can choose
**Copy, then remove myself** or **Remove myself** there, with the usual preview.

## Your risk score

The left menu shows one number for your sharing, from 0 to 100. Lower is better, and it changes as you fix things. Click it to open **Priority To Do**, where a
short report shows how many points each problem adds, worst first, and how much fixing it takes off. Click a line to go to its fix. The score is worked out
from that list, so the two always agree.

| Problem | Adds at most |
| --- | --- |
| Anyone with the link can edit | 22 |
| Private papers open by link | 20 |
| People you don't trust can open your things | 18 |
| Addresses no longer in use still have access | 12 |
| Anyone can find these by searching | 8 |
| Other open links | 8 |
| Addresses one letter off someone you trust | 6 |
| People you haven't marked can edit private papers | 6 |

One item adds a third of a problem's most. 10 items add half, 100 add two thirds, 1,000 add five sixths, and 10,000 or more add all of it. So a few serious things
still show beside thousands of harmless ones.

It counts only what you can fix here. What other people own, what you set aside, and what is public on purpose are listed beside it instead. It rests on the last sync,
plus changes made here since. It can go up when you tell the tool more, such as marking someone as untrusted. A zero means nothing on the list is left, not that nothing is shared.

## Priority To Do

**Priority To Do** has two lists: **What I own** and **Shared with me**. The first shows the sharing problems worth fixing, worst first. After every sync it looks for new ones and marks them as new for a week:
anything untrusted people can open, links that let anyone edit, private papers open by link, files anyone can find, addresses one letter off someone you trust, people you haven't marked
as trusted who can edit private papers, old addresses that still have access, and other open links to go through. A new file inside a folder that is
already open counts as new too.

- Each entry says what is wrong and recommends one fix for the whole group. The button only opens a preview, and everything it covers is yours.
- **Close the links** is ready to use. Other fixes are suggestions until you choose **Approve this fix**, and you can take that back.
- **Your own rules** watch a collection you choose, such as "nothing here should open by link".
- Removing an untrusted person by name doesn't close a link, a group or a domain they also get in through. The page says when one is left.
- **Set aside for now** hides something until a sync finds something new in it. **Public on purpose** hides it for good.

Search the list by part of a folder name, file name or address. The button then covers what the search found, or only your ticks if you have any.

"Private" is judged by words in file and folder names, such as "tax", "insurance", "estate" or "passport", so it can miss things or flag harmless
ones. **What counts as private**, at the bottom of the page, shows every word and how many shared items it finds. Add your own words there, or remove
ones that find mostly harmless things. The lists change at once, without a sync. The word "will" is only recognised in phrases such as "last will" or
"will draft", because it is also a name. If your papers are filed another way, add that phrase.

## Things other people own

Drive Auditor leaves other people's sharing alone, unless you confirm one of three reasons for the things you chose: it has something personal of yours
in it, someone in your family shared it by accident, or someone outside your family shared it with only you. It never changes their sharing in a
clean-up that covers everything.

**Shared with me** on Priority To Do sorts what may need you by those reasons, plus what untrusted people share with you and a last list of things strangers can edit or find. They are
guesses from names, folders, your family groups and what Google shows. Google often hides who else is on something, and then it isn't listed as
shared with only you. Tick what you want, then choose:

| Choice | What it does |
| --- | --- |
| Leave alone | Takes it off the list for good. You can put it back |
| Ask the owner | Writes a message for each owner, for you to copy and send. Drive Auditor sends nothing |
| Copy, but stay on it | Saves your own copy and changes nothing else |
| Copy, then remove myself | Saves copies first, then takes you off. For a folder, that means everything in it |
| Remove myself | Takes you off without a copy. You have to tick that you don't need one |
| Close the link for them | Turns off the link where Google lets you, once you've confirmed your reason |

Before you come off a folder, Drive Auditor looks through it in Drive again, including files added since your last sync. If any file has no up-to-date
copy, for example because its owner blocks copying, you stay on the folder. Shortcuts aren't copied, and files of your own inside stay yours.

You can only come off something that names you. If you get in through a folder above, a link, a group or a domain, the preview says so. Only the owner
can let you back in, and **History** keeps the name, owner and address of anything you left without a copy.

Tick which of your groups count as family at the bottom of that list. For family you've marked as trusted, it doesn't suggest copying or leaving.

## Plans

**Plans** has ready-made steps for common situations: an old work or school account, someone who has died, someone you no longer work with, and
immediate family. Choose one for a person, one of their addresses, a group or a whole domain. You can skip any step, and it remembers where you
got to. Steps that change Drive open the usual preview, and starting or deleting a plan changes nothing. A step with a count is done once nothing
is left, and opens again if a later sync finds more. The steps follow the [good patterns](docs/GOOD-PATTERNS.md).

## Acting on several people at once

Open a file or folder and tick people under **Who can open it**. You can remove their access or lower it to viewing in one preview, or set their trust level, which
changes nothing in Drive. If some of the access comes from a folder, it changes on that folder, and the preview shows what else that covers. You, and the owner, have
no tick.

## Acting on several files at once

A run that ends takes the ticks off what it finished. Anything that failed or was left alone stays ticked. If something you ticked isn't in the rows on screen, the bar says so and lets you untick it.

Tick files in any list of files, such as the ones in no folder, and choose **Remove people…** to see everyone who can open them. Tick who to take off, or lower to
viewing. It covers the files you ticked. Where access comes from a folder above, it changes on that folder, so its other files change too. You see a preview first.

Tick rows on Files, on Links, or in the list under an open person or domain. Folders opened in place have ticks too, and ticking a folder includes
everything inside it. **Select all** covers every page of the list, up to 5,000 rows. You can then make your own copies, stop link sharing or remove
that person's access, add the items to a collection, or add them to your fix list. Anything that changes Drive shows one preview first.

Under a person or domain, **Copy what I don't own here** saves every file they own or can open that belongs to someone else. Use it when an old
school or work account may be deleted, because its files can go with it.

When someone has several linked addresses, tick which ones the list and its buttons cover. It starts with the ones marked as no longer used, if
there are any. Copying leaves out files owned by their other addresses, because they still have those.

If a suggested address belongs to someone else, choose **Not them** and it won't be offered for that person again. You can undo it there.

## Cleaning up public links in bulk

On **Links**, search by part of a folder or file name to find a row. A folder also comes up when something inside it matches. Your ticks stay when
you change the search, so you can find several things one after another.

Tick the rows you want, or use **Select all**, then choose **Stop link sharing**. One preview covers everything you
ticked, up to 5,000 at a time.

**Folders with public files** lists folders that are public themselves, and private folders that hold files with their own public
link. Stopping link sharing on a folder covers everything inside it.

If something should stay public, mark it **Public on purpose**. Link changes then leave it alone, along with everything inside it. If
its link comes from a folder above, that folder's link stays too, and the preview says why. The mark is a note on this Mac and
shares nothing by itself.

## Seeing what changed

Each sync compares Drive with the one before. **Overview** then lists other people's files you can't open any more, files a link now opens or lets
people edit, and originals that changed after you copied them. **Clear the list** when you've dealt with it. It finds changes
when you press **Update** or **Full sync**, and once a day by itself.

**The daily sync** runs while Drive Auditor is running and the Mac is awake, when the last sync is more than a day old. It only reads. If your
Google sign-in has ended, it waits, and the left menu asks you to sign in again. To turn it off, add `"daily_sync": false` to the settings file
below and run `make restart`.

## Checking Dropbox

**Dropbox** in the left menu shows what a Dropbox account shares, worst first: open links, shared folders, single files with people added, and everyone on them. It only reads. It
changes nothing in Dropbox and downloads no files. To fix something, choose **Open in Dropbox** beside it and change it there.

The page takes you through connecting it, one step at a time. You make a free Dropbox app of your own, allow it to read, and paste its app key. There is no secret to copy, and
the sign-in lasts until you remove it. Then choose **Check my Dropbox**. The list doesn't update by itself, so check again after changing something.

**What it can miss:**

- Dropbox's own list has been known to leave out newer links that allow editing. An ordinary check also asks one by one about shared folders, files with people added, and up to 500
  things in all. **Check every item** asks about everything, which can take an hour or more in a large Dropbox. You can stop it and keep what it found. The page says how many were asked about, and how many links the
  list had left out.
- Links that other people made to your things may not appear. Only they can see those.

Trust levels come from the Google account you have selected, so set them on **People**. Each Dropbox account has its own list on this Mac. It isn't in the backups, because
checking again rebuilds it. **Disconnect this account** removes the list and the sign-in from this Mac.

Before you unshare a folder in Dropbox, know that it disappears from everyone else's Dropbox unless you let them keep a copy.

## Keeping copies and closing old accounts

**Make my own copy** saves files that other people own into a folder called **Drive Auditor archive** in your Drive. You can start
it from a file, from files you've ticked, from one of your groups on the People page, or from Old accounts. Inside the archive, each
owner has a folder that keeps the folders their files were in. You can rename or move these folders, and later copies still find them.

Google makes the copies, so their contents never pass through this Mac. Open comments come along. Older versions and resolved
comments don't. Copies use your storage. A file that already has a copy isn't copied again unless you delete the copy, and
**History** links each original to its copy.

A new copy shows up straight away, with where it was saved and links to it and its folder. In Files, the original says that you have your
own copy. **My copies** lists every copy, with its original and owner. Once you have a copy, you can leave the original, one file or several
ticked files at a time. Drive Auditor first checks in Drive that your copy is there and that the original hasn't changed since. If
either check fails, you stay on it. Only the owner can let you back in, so stay on anything still in use. The list keeps the
original's address and owner after you leave. To do both in one go, or for a whole folder, use **Copy, then remove myself**.

Click a copy to see its original: who owns it, a link to it, and whether it has changed or gone since you copied it, as of the last sync.

**Old accounts** lists addresses nobody uses any more, such as old work accounts. Mark a single address from the person's row on
**People**, or choose a domain here and tick the former ones. On **Files**, the **Old accounts** filter shows everything they can still
open or own. For each one it shows how many of their files you've copied, how many
files they can still open, and your own mark that the account is closed. Drive Auditor never closes an account itself.

The version and build time are at the bottom of the left menu. The last part of the version goes up by one with each release, and an old
tab says when a newer build has replaced it.

## Command line

Run these from `backend/`.

```sh
.venv/bin/drive-auditor client import ~/Downloads/<downloaded file>.json   # then delete that file
.venv/bin/drive-auditor auth add personal        # opens the browser
.venv/bin/drive-auditor sync full personal       # reads file details and sharing, not contents
.venv/bin/drive-auditor summary personal --top 20
```

| Command | What it does |
| --- | --- |
| `sync incremental <profile>` | Reads only what changed since the last sync |
| `auth status` | Checks every sign-in |
| `auth add <profile> --allow-changes` or `--read-only` | Signs in again with or without permission to change sharing |
| `backup setup [folder]` | Creates the recovery code and makes the first backup |
| `backup now` | Backs up every account |
| `backup check [file]` | Restores the newest backup into a temporary folder, to prove it works |
| `backup restore <file>` | Replaces an account's database with a backup. Add `--type-code` to type the recovery code |
| `login on`, `login off` or `login status` | Whether it starts when you log in to the Mac |
| `check` | Checks file permissions and that secrets are in the Keychain |

## Where things are kept

- **macOS Keychain**, service `drive-auditor`: the OAuth client, one sign-in for each Google or Dropbox account, your Dropbox app key, and the backup recovery code.
- **`~/.drive-auditor/`**: one database for each Google or Dropbox account, your trust levels, groups, collections and fix list, and settings. Only your user can open it.
- **Your backup folder**: one encrypted file per backup. For each account it keeps the newest 30, and the last one of each day for 60 days. The older daily ones go sooner if an account's backups pass 2 GB. They hold file names, people's addresses and your notes, but no file contents or sign-ins.
- **This repository**: code and documents only. Never add secrets or real Drive data.

Settings are optional, in `~/.drive-auditor/config.json` (make it private with `chmod 600`): `sensitive_words`,
`private_words_added`, `private_words_removed`, `read_requests_per_second`, `write_requests_per_second`, `gemini_model`, `backup_folder`, `daily_sync`.

## Safety standard

Follow the Project Safety And Recovery Standard in sgwoods/public.
Latest: https://github.com/sgwoods/public/blob/main/PROJECT-SAFETY-AND-RECOVERY.md
Reviewed edition: version 1.0.0, https://github.com/sgwoods/public/blob/8cd76a561cb25a5024aa438af52f2d809b13e711/PROJECT-SAFETY-AND-RECOVERY.md
Keep the filled adoption record and operational evidence in approved private storage.
Linking the standard does not mean every requirement is met.

## Licence

[MIT](LICENSE). Place names come from [GeoNames](https://www.geonames.org/), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), shortened to what the tool needs
