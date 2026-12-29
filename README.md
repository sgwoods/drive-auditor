# Drive Auditor

A local tool that reads who can open your Google Drive files and scores the risky ones.
Everything it reads stays on your Mac. It is being built in phases (see `docs/DESIGN.md`).

**Phases 1 and 2 are built:** sign-in, sync, risk scores, and a private web page for browsing it all. This version can only
read file names, details and sharing. It can't open file contents or change anything in Drive.

## Set up

You need macOS, Python 3.12 or newer (`python3 --version`) and Node 20.19 or newer (`node --version`).

```sh
make setup    # install what it needs, inside this folder
make build    # build the web page
make test
make run      # open http://127.0.0.1:8765
```

Run `make setup` and `make build` again after each update. If `python3` is too old, use `make setup PYTHON=python3.12`.

## Create the Google OAuth client (once)

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project.
2. Enable the [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com).
3. Set up the [Google Auth Platform](https://console.cloud.google.com/auth/overview) with audience "External", and add each account you will audit as a test user.
4. Under [Clients](https://console.cloud.google.com/auth/clients), create a client of type "Desktop app" and download its JSON file.

While the app's publishing status is "Testing", Google ends each sign-in after 7 days. Run `auth add` again to renew it.

## The web page

| Page | What it shows |
| --- | --- |
| Overview | Totals, and the riskiest public links |
| Folders | Your folders, with how many items inside are open to anyone with the link |
| Files | Search and filters, as in Drive |
| Types | How many images, PDFs, documents and so on you have, and which folders hold them |
| Collections | Related items gathered from several searches, wherever they are, so you can review them together |
| People | Everyone given access, by person or domain, how far you trust them, and your own groups such as Family |
| Links | Public and organization-wide links, grouped by where the sharing starts |
| Fix list | What you want to deal with once this tool can make changes |

Search understands `with:sam`, `owner:lee`, `in:"folder name"`, `word:art` (a whole word in the name), `type:pdf`, `type:image`, `group:family`, `several:example.com` (two or more people from that domain), `is:public`, `is:public-edit`, `is:external`,
`is:mine`, `is:locked`, `is:closed` (names an account Google has closed) and `is:unknown`. Put `-` in front to leave something out.

Only this computer can open the page, and only while `make run` is running.

A collection can use words, people or both. Type part of a name or address to find people, even if the spelling is off, and add all of their addresses at once. As you add people, it suggests others who are on the same files. Nothing needs a typed command, though the ones above work there too.

If someone uses several addresses, open them on the People page and link the addresses. Trust, groups, filters and collections then treat them as one person.

Each person or domain can be trusted, mostly trusted or uncertain. If someone you haven't marked, or marked as uncertain, can
edit a file, its risk score goes up by 20. For someone mostly trusted it goes up by 10, and for someone trusted by nothing. A
person's own level counts before their domain's. Groups only help you filter and don't affect the score.

Rest the mouse on a file for a quick look, or click it for its details and a preview. Google shows the preview in your
browser with your own Google sign-in, so Drive Auditor never receives or stores what's in the file. Previews may count as a view
in Drive. For that reason, files owned by a work or school account only show one when you ask, and previews on hover are off
until you tick **Preview files on hover**. A browser that blocks third-party cookies, such as Safari, may show a sign-in
message instead.

Dashed buttons are a sketch of changes this tool will offer later. They do nothing yet.

The version and build time are at the bottom of the left menu. The last part of the version is the number of commits, and an old
tab says when a newer build has replaced it.

## Command line

Run these from `backend/`.

```sh
.venv/bin/drive-auditor client import ~/Downloads/<downloaded file>.json   # then delete that file
.venv/bin/drive-auditor auth add personal        # opens the browser
.venv/bin/drive-auditor sync full personal       # reads metadata only
.venv/bin/drive-auditor summary personal --top 20
```

| Command | What it does |
| --- | --- |
| `sync incremental <profile>` | Reads only what changed since the last sync |
| `auth status` | Checks every sign-in |
| `check` | Checks file permissions and that secrets are in the Keychain |

## Where things are kept

- **macOS Keychain**, service `drive-auditor`: the OAuth client and one sign-in per account.
- **`~/.drive-auditor/`**: one database per account, your trust levels, groups, collections and fix list, and settings. Only your user can open it. It is not backed up by this tool yet.
- **This repository**: code and documents only. Never add secrets or real Drive data.

Settings are optional, in `~/.drive-auditor/config.json` (make it private with `chmod 600`): `sensitive_words`,
`read_requests_per_second`, `write_requests_per_second`, `gemini_model`.

## Safety standard

Follow the Project Safety And Recovery Standard in sgwoods/public.
Latest: https://github.com/sgwoods/public/blob/main/PROJECT-SAFETY-AND-RECOVERY.md
Reviewed edition: version 1.0.0, https://github.com/sgwoods/public/blob/8cd76a561cb25a5024aa438af52f2d809b13e711/PROJECT-SAFETY-AND-RECOVERY.md
Keep the filled adoption record and operational evidence in approved private storage.
Linking the standard does not mean every requirement is met.

## Licence

[MIT](LICENSE)
