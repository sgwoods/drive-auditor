# Getting started

Drive Auditor is a beta. [How proven it is](../README.md#how-proven-it-is) says which parts have been used on a real Drive.

This takes you from nothing to your first safe fix. Allow about an hour, plus the time the first sync takes. The Google part is the
fiddliest, and you only do it once.

Nothing in Drive can change until step 7. Until then, Google itself only lets the tool look at file details and sharing.

1. [Check your Mac](#1-check-your-mac)
2. [Install Drive Auditor](#2-install-drive-auditor)
3. [Get a client from Google](#3-get-a-client-from-google)
4. [Sign in and read your Drive](#4-sign-in-and-read-your-drive)
5. [Look around, and tell it who you trust](#5-look-around-and-tell-it-who-you-trust)
6. [Set up backups](#6-set-up-backups)
7. [Make your first fix](#7-make-your-first-fix)

## 1. Check your Mac

Open **Terminal** and run each line:

```sh
git --version
python3 --version    # 3.12 or newer
node --version       # 20.19 or newer
```

- If `git` is missing, macOS offers to install it. Accept, then try again.
- If Python is missing or older, install it from [python.org](https://www.python.org/downloads/).
- If Node is missing or older, install the LTS version from [nodejs.org](https://nodejs.org/).

Open a new Terminal window after installing anything.

## 2. Install Drive Auditor

Choose a folder that **isn't** synced by iCloud, Dropbox or Google Drive. Your home folder is fine.

```sh
cd ~
git clone https://github.com/sgwoods/drive-auditor.git
cd drive-auditor
make setup
make build
make test
```

`make test` should end with a line that says how many tests passed. They use made-up data and never contact Google.

## 3. Get a client from Google

Google needs to know which app is asking to see your Drive. You make a small registration of your own, called a client, so nobody else's app or server
is involved. Google renames these pages now and then, so a label may differ a little.

**Which kind?** Google offers a choice of who may use it. It can't be changed later for the same project.

| | Personal | External, in testing |
| --- | --- | --- |
| Good for | One Google account | Several accounts of yours |
| Who can sign in | Only the account that made it | Accounts you list as test users |
| How long a sign-in lasts | No 7-day limit | 7 days, then you sign in again |
| Google's "not verified" warning | No | Yes |

These come from Google's pages on [getting started](https://support.google.com/cloud/answer/15544987) and
[audiences](https://support.google.com/cloud/answer/15549945). Drive Auditor has been used with External. Personal is newer and hasn't been tried with it yet. If
it doesn't work for you, use External.

### Personal

1. Sign in to Google with the account you want to audit, and open [Personal mode](https://console.cloud.google.com/auth/overview/personal).
2. Create a project, or accept the one it offers.
3. For the application type, choose **Desktop app**. Accept the terms and continue.
4. Choose **Download JSON** before you close the window. Google shows the full secret only once.
5. Open the [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com), check that the same project is selected at the top, and
   choose **Enable** if it isn't on yet.

### External, in testing

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project. Any name will do.
2. Open the [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com), check that your project is selected at the top, and
   choose **Enable**.
3. Open the [Google Auth Platform](https://console.cloud.google.com/auth/overview) and choose **Get started**. Give the app a name such as "My sharing
   check", choose your own address for support and contact, and choose **External** for the audience.
4. Under [Audience](https://console.cloud.google.com/auth/audience), add every account you will audit as a **test user**. Leave the status as
   **Testing**.
5. Under [Clients](https://console.cloud.google.com/auth/clients), choose **Create client**, then **Desktop app**.
6. Choose **Download JSON** before you close the window. Google shows the full secret only once.

### Give it to Drive Auditor

From the `drive-auditor` folder, with the name of the file you downloaded:

```sh
cd backend
.venv/bin/drive-auditor client import ~/Downloads/YOUR_FILE.json
```

It's now in your Mac's Keychain, so delete the downloaded file. Never put it in an email, a chat or this folder.

## 4. Sign in and read your Drive

```sh
cd ~/drive-auditor
make run
```

Your browser opens the page. Use that tab: the link has a key that works once.

1. Type a name for the account, such as "Personal", and choose **Sign in with Google**.
2. Choose the account. With an External client, Google warns that the app isn't verified. That's expected, because the app is your own. Check that
   the name is the one you chose, then continue.
3. Google should say the app can **see information about your Drive files**. If it asks for more than that, stop.
4. Back on the page, choose **Full sync**. Tens of thousands of files can take many minutes. You can leave it running.

**If it doesn't work**

| What you see | What to do |
| --- | --- |
| "Access blocked", or the app is only for testers | Add the account as a test user (External), or use the account that made the client (Personal) |
| The Drive API is off, or "has not been used in project" | Enable the Drive API in the **same** project as the client, wait a few minutes, and try again |
| "This is not a Desktop app OAuth client" | Create a client of type **Desktop app** and import that file |
| The page won't open, or says it needs a key | Go to the `drive-auditor` folder and run `make restart` for a fresh page |
| **Sign in again** appears after a week | Normal for External clients. Your data stays, and you can keep browsing |

## 5. Look around, and tell it who you trust

This changes nothing in Drive. It makes the risk scores mean something.

1. **Overview** shows how much is open to anyone with a link.
2. On **Links**, look at the top of the list. Each row is where the sharing starts, so one folder can explain hundreds of files.
3. On **People**, find your family and close colleagues, and set how far you trust them. If someone has several addresses, tick them and choose **Combine
   into one person**. Mark anyone you don't want on your things as **Untrusted**.
4. If something is meant to be public, mark it **Public on purpose**.
5. Open **Priority To Do**. It sorts what's left into groups, worst first, with a recommended fix for each. That is your list to work through after step 7.

A flag beside a name means its sharing needs a look, and resting the mouse on it says why. To read a file first, click its name, then click the preview.

## 6. Set up backups

A backup must succeed before every change. It holds the tool's own list of files, access and notes. It doesn't hold the files themselves.

```sh
cd ~/drive-auditor/backend
.venv/bin/drive-auditor backup setup
```

It uses iCloud Drive unless you name another folder. macOS may ask whether to allow access. It then shows a **recovery code**. Save it in your
password manager now, because it's the only way to open the backups on another Mac.

Then prove that a backup can be opened:

```sh
.venv/bin/drive-auditor backup check
```

## 7. Make your first fix

Choose **one file you own** that is open to anyone with the link and that nobody needs through that link.

1. Click it, and choose **Stop link sharing**.
2. The first time, choose **Allow changes with Google**. Google has no permission for sharing alone, so it says the app can see, edit, create and delete
   all your Drive files. [Privacy and safety](PRIVACY-AND-SAFETY.md) says what the tool uses it for.
3. Read the preview. Check how many items change, whose they are, and whether the sharing starts at a folder.
4. Confirm. When it finishes, open the file in Google Drive, choose **Share**, and check that general access is **Restricted**.

People you added by name keep their access. If you change your mind, share the file again in Drive. **History** shows what it was.

Done for now? Choose **Go back to read-only** in the left menu.

## What next

- Follow the [good patterns](GOOD-PATTERNS.md), which set out a safe order for the rest.
- Work down **Priority To Do**, one group at a time, and watch the risk score in the left menu fall.
- Mark old folders as **Finished with**, and check what you own inside before you let them go.
- Drive Auditor syncs once a day while it's running, or when you press **Update**. **Overview** then lists what changed in Drive since last time.
- Run `make update` in the `drive-auditor` folder to get the newest version.
- To have it start by itself, tick **Start when I log in** at the bottom of the left menu.
- To stop using it, untick that, run `make stop`, then remove the app from your [Google Account's connections](https://myaccount.google.com/connections).
