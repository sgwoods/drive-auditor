# Updating the public hub

This project has three files of its own on the [public project hub](https://github.com/sgwoods/public). `tools/hub.py` makes and
publishes them, in two exports that never depend on each other.

| Export | Files it may write | What it says |
| --- | --- | --- |
| `release` | `data/projects/drive-auditor.json`, `drive-auditor.html` | Which version is released, from which commit |
| `activity` | `data/activity/drive-auditor.json` | How many commits were made each day for 28 days |

The hub builds everything else, including its home page. Never edit that, another project's files or the hub's shared tools from here.

## Commands

You need Python 3.12, `git`, and the [GitHub CLI](https://cli.github.com) signed in to an account that may push to the hub. Run
these from the top of this repository:

```sh
python3 tools/hub.py release check       # Shows what would change on the hub. Publishes nothing
python3 tools/hub.py release publish     # Pushes the two files
python3 tools/hub.py activity check
python3 tools/hub.py activity publish    # Pushes the one file
python3 tools/hub.py verify              # Reads the live site and checks both
```

`python3 tools/hub.py release prepare --out <folder>` writes the files to a folder outside this repository, for reading first.

## When to run them

Both run as part of [every version](RELEASING.md), through `tools/release.py publish`. To run one by itself:

- **Release:** after a push to `main`. Update the wording in `tools/hub-status.json` and
  `tools/hub-page.html` first, in the same commit as the change.
- **Activity:** at a daily or natural stopping point. The hub marks a report as old after 48 hours.

These commands don't run on a schedule. The owner's weekly review (see [Releasing a version](RELEASING.md)) checks that they were run. Adding a
schedule needs the owner's approval.

## What each export checks

**Release** needs a full checkout with nothing uncommitted, sitting on the same commit as GitHub's public `main` branch. The dates
come from that commit. If any of this can't be confirmed, it stops.

**Activity** reads this project's public GitHub history and nothing else. It confirms the repository's identity and that it is
public, notes where every branch stands, reads every page, counts each commit once, and puts it on the day it was committed in
Toronto. Today is counted up to the moment of the check. Work that isn't pushed isn't counted.

Every commit is counted as unclassified, because the owner hasn't approved a way to sort them. The numbers show volume. They say
nothing about hours, effort, quality or releases, and mustn't be added to the hub's public charts.

**Both** refuse anything that looks like an address, a home folder, a Drive link or a sign-in. They work in a fresh temporary
clone of the hub, stage only their own files by name, and push normally. If someone else pushed first, they start again from the
new state, and never force.

## If something fails

The public files stay as they were, with their old check time. Fix what the message says and run it again.

- **A push was refused:** check `gh auth status`, and that the account may push to the hub.
- **The push worked but the site didn't change:** look at the hub's **Render Public Index** workflow, then its Pages deployment.
  A push alone doesn't mean the change is live. Use `verify`.
- **A wrong release was published:** fix it on `main` here, then publish again. An older commit can't replace a newer one.
