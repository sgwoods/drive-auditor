# Drive Auditor

A local tool that reads who can open your Google Drive files and scores the risky ones.
Everything it reads stays on your Mac. It is being built in phases (see `docs/DESIGN.md`).

**Phase 1 is built:** sign-in, sync, risk scores and a command line. This version can only read
file names, details and sharing. It can't open file contents or change anything in Drive.

## Set up

You need macOS and Python 3.12 or newer (`python3 --version`).

```sh
cd backend
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.lock
.venv/bin/pip install --no-deps -e .
.venv/bin/python -m pytest
```

## Create the Google OAuth client (once)

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project.
2. Enable the [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com).
3. Set up the [Google Auth Platform](https://console.cloud.google.com/auth/overview) with audience "External", and add each account you will audit as a test user.
4. Under [Clients](https://console.cloud.google.com/auth/clients), create a client of type "Desktop app" and download its JSON file.

While the app's publishing status is "Testing", Google ends each sign-in after 7 days. Run `auth add` again to renew it.

## Use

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
- **`~/.drive-auditor/`**: one database per account, and settings. Only your user can open it. It is not backed up by this tool yet.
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
