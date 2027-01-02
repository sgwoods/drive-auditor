# Working on Drive Auditor

Start here, whether you are a person or an agent.

1. Read [CLAUDE.md](CLAUDE.md). Its ten invariants apply to everyone, not only to Claude.
2. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the parts fit together today.
3. Read [docs/OPEN-CHANGES.md](docs/OPEN-CHANGES.md) before changing anything the design covers.

| Document | What it is for |
| --- | --- |
| [README.md](README.md) | Setting up and using the tool |
| [docs/GETTING-STARTED.md](docs/GETTING-STARTED.md) | From nothing to a first safe fix, for someone new |
| [docs/GOOD-PATTERNS.md](docs/GOOD-PATTERNS.md) | Numbered patterns for cleaning up sharing safely |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | What is built, and which module owns what |
| [docs/PRIVACY-AND-SAFETY.md](docs/PRIVACY-AND-SAFETY.md) | What the tool can see, keep and change, and how to recover |
| [docs/ROADMAP.md](docs/ROADMAP.md) | What is done, what is next, and what is only an idea |
| [docs/CATALOGUE.md](docs/CATALOGUE.md) | A design for later: one catalogue of files from every source, and what today's work should keep to |
| [docs/RELEASING.md](docs/RELEASING.md) | The steps for every version, and the command that checks and publishes it |
| [docs/PUBLIC-HUB.md](docs/PUBLIC-HUB.md) | Publishing this project's status and activity to the public hub |
| [docs/DESIGN.md](docs/DESIGN.md) | The original design. Where it differs from the build, OPEN-CHANGES.md explains why |

## Before each commit

- `make build` and `make test` pass.
- Tests use the stand-in for Google in `backend/tests/fake_drive.py`, never a real account. `fake_dropbox.py` does the same for Dropbox.
- `backend/tests/test_drive_contract.py` compares the stand-ins with the real connection. When code calls something new on Drive, add it to the real
  class first, and extend that test if another module starts talking to Drive.
- Nothing real from anyone's Drive is included: no file names, people, addresses, IDs or screenshots.
- A secret scan of the whole history is clean, for example `gitleaks git .`.
- Documents match the change. A new route that can change Drive must be added on purpose to
  `test_only_a_confirmed_or_resumed_job_can_change_drive`.

## Releases

Each commit on `main` is a release. Its version, such as `0.9.001 beta`, comes from `tools/version.json` and the number of commits, which the page shows at the bottom of the
left menu.

**Follow [docs/RELEASING.md](docs/RELEASING.md) for every version, before the Mac is switched to it.** `python3 tools/release.py publish`
runs the checks, pushes, and updates the public hub.

Publish the status and activity on the [public project hub](https://github.com/sgwoods/public) only with `tools/hub.py`, as
[docs/PUBLIC-HUB.md](docs/PUBLIC-HUB.md) describes. Follow the hub's
[status contract](https://github.com/sgwoods/public/blob/main/PROJECT-STATUS-CONTRACT.md), and change no other project's files.

## Safety standard

Follow the Project Safety And Recovery Standard in sgwoods/public.
Latest: https://github.com/sgwoods/public/blob/main/PROJECT-SAFETY-AND-RECOVERY.md
Reviewed edition: version 1.0.0, https://github.com/sgwoods/public/blob/8cd76a561cb25a5024aa438af52f2d809b13e711/PROJECT-SAFETY-AND-RECOVERY.md
Keep the filled adoption record and operational evidence in approved private storage.
Linking the standard does not mean every requirement is met.
