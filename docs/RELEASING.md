# Releasing a version

Drive Auditor changes often while it is in use, so every version follows the same steps **before** the Mac is switched to it. Each
commit on `main` is a version, numbered by its series and the commits since that series began, such as `0.9.001 beta`.
`tools/version.json` sets the series, how many commits came before it, and the label. The page, `tools/release.py` and `tools/hub.py` all read it. To begin a new
series, change all three in the first commit of that series, with `commits_before` set to the number of commits already on `main`. Versions up to `0.1.036` counted every commit.

## Every version

1. **Finish the change.** Update the README, the [roadmap](ROADMAP.md) and any other document it affects, in the same commit. If what
   the public page says should change, edit `tools/hub-status.json` and `tools/hub-page.html` too.
2. **Try it** in a browser with made-up data.
3. **Commit** on `main`. If no document needs to change, put `Docs: no change needed` in the message.
4. **Check and publish:**

   ```sh
   python3 tools/release.py check      # Changes and publishes nothing
   python3 tools/release.py publish    # Runs the same checks first
   ```

5. **Confirm** that the hub's **Render Public Index** and Pages runs passed. A push alone isn't live.
6. **Report** the version, the commit, and a line or two on what changed.
7. **Switch the Mac** with `make update`.

## What the command does

It stops at the first problem, and pushes nothing unless every check passes:

- Confirms that everything is committed on `main`, and that GitHub has nothing newer.
- Reads each new commit's message, file names and added lines for home folders, sign-ins, Drive links, addresses that aren't made up,
  and your own private words. It says where it found something, but never repeats it.
- Asks for a document change, or a note that none is needed.
- Scans the whole history for secrets with [gitleaks](https://github.com/gitleaks/gitleaks).
- Installs, builds and tests a clean copy.
- Pushes, then publishes the release status and the activity report to the [public hub](PUBLIC-HUB.md).

You need `gitleaks`, and the GitHub CLI signed in to an account that may push to both repositories.

**Private words** are names of people, files and places that must never be public. Keep them in
`~/.drive-auditor/private-words.txt`, one on each line, or set `DRIVE_AUDITOR_PRIVATE_WORDS` to another file outside this repository. Each
line is a search pattern, so `\bart\b` finds only the whole word. The command won't run without this list.

## Every week

The owner approved a review every Friday morning. It runs in the owner's own Claude project, not from this repository, and never opens a real
Google Drive account:

1. Read all the documents and the public page against what the tool does, and fix what has drifted.
2. Repeat the privacy scan on the whole history.
3. Look for outdated or unsafe software in `backend/requirements.lock` and `frontend/package-lock.json`.
4. Check that the public hub shows the newest version.

Anything it fixes is released as a normal version, by the steps above. Any other schedule needs the owner's approval.
