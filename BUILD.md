# Release Build Guide

How to package a new release and publish it so friends can grab
`isle-overlay-vX.Y.Z.zip` from GitHub Releases and run it without
installing Python.

## Prerequisites

1. `run.bat` has been run at least once so `.venv/` exists with all
   runtime deps installed.
2. [`gh`](https://cli.github.com/) (GitHub CLI) is installed and
   authenticated (`gh auth login`) so we can publish the release from
   the command line. A release can also be drafted via the GitHub web
   UI if preferred.

## Cut a release — the short version

```bat
REM 1. Bump the version in isle-overlay.spec:
REM    APP_VERSION = "1.1.0"
REM
REM 2. Double-click build.bat (or run it from a terminal).
REM    Produces:
REM      dist\isle-overlay\               <- test this locally first
REM      dist\isle-overlay-v1.1.0.zip    <- the release asset
REM    Build also prints the SHA256 of the zip — copy it for release notes.
REM
REM 3. Tag + push.
git add isle-overlay.spec
git commit -m "release: v1.1.0"
git tag v1.1.0
git push origin main --tags

REM 4. Publish the release with the zip attached.
gh release create v1.1.0 ^
    dist\isle-overlay-v1.1.0.zip ^
    --title "v1.1.0" ^
    --notes-file RELEASE_NOTES.md
```

The release appears at
<https://github.com/aguirretim/isle-overlay/releases/tag/v1.1.0> and
the asset URL is auto-generated.

## Verify the build locally before publishing

1. **Launch test** — double-click `dist\isle-overlay\isle-overlay.exe`.
   Confirm: basemap renders, POIs render, hotkeys register (Ctrl+Alt+M
   toggle), Group Sync connects if you're in a saved room.
2. **Properties check** — right-click the exe → *Properties* →
   *Details* tab. FileDescription, ProductName, CompanyName,
   FileVersion should match what you set in `isle-overlay.spec`.
3. **SmartScreen walkthrough** — copy the zip to a second Windows
   machine (or a VM). Extract it. Double-click the exe. Confirm:
   - SmartScreen warning appears with the real FileDescription
     (*not* "n/a" — that would mean the version info didn't embed).
   - *More info → Run anyway* launches the app cleanly.
   - Second launch has no prompt.

## Release-notes template

Copy this into `RELEASE_NOTES.md` before running `gh release create`:

```markdown
## What's new in v1.1.0

- Short bullet 1
- Short bullet 2

## Download

**File:** `isle-overlay-v1.1.0.zip`
**Size:** ~42 MB
**SHA256:** `<paste-from-build.bat-output>`

## How to run (non-technical friends)

1. Download the ZIP above.
2. Right-click the ZIP → **Properties** → tick **Unblock** → **OK**.
3. Extract the ZIP wherever you want (Desktop, a new folder, etc.).
4. Open the extracted folder and double-click **isle-overlay.exe**.
5. First launch only: Windows will show
   *"Windows protected your PC"*. Click **More info** → **Run anyway**.
   That's a one-time prompt for any unsigned app — after the first
   Run anyway, Windows remembers your choice.

## Why does Windows warn me?

This app is a free passion project shared by a friend. It isn't
signed by a paid certificate authority, so Windows doesn't recognize
the publisher yet. The full source code is in this repo — you can
read every line. The warning goes away after you click *Run anyway*
on your first launch.
```

---

## Stretch: free code-signing via SignPath.io

Right now the release is unsigned, so every recipient sees the
*Unknown publisher* SmartScreen warning at least once. We can
eliminate that via the SignPath Foundation's free OSS program.

### Prerequisites for SignPath approval

- Public GitHub repo with a **permissive OSI-approved license** —
  MIT, Apache-2.0, BSD-3-Clause, etc.
- Active maintenance (commits in the last 90 days).
- No dual licensing.
- Project uses GitHub Actions or another supported CI system.

**Before applying:** add a `LICENSE` file (MIT is simplest) to the
repo root.

### Apply

1. Visit <https://signpath.io/solutions/open-source-community> and
   fill the application form. Link this repo.
2. Approval takes 3–7 business days. If approved, you get an
   organization in SignPath's portal and a signing policy.

### Sign a release

1. Push a release candidate build to a GitHub Actions artifact (a
   `.github/workflows/release.yml` that runs `build.bat` and uploads
   `dist/isle-overlay-vX.Y.Z.zip` as an artifact).
2. Request signing via SignPath's GitHub Action. Each request is
   manually reviewed (3–5 business days).
3. SignPath signs the **exe inside the zip** (not the zip itself)
   and returns a signed copy. Re-zip and publish the signed folder
   to the GitHub Release.

### What recipients see after signing

- **Publisher**: "Open Source Developer — SignPath Foundation"
  (instead of "Unknown publisher").
- **SmartScreen** still shows a warning on the first ~15,000 downloads
  until reputation accumulates, but the warning language is softer
  ("This file isn't commonly downloaded" rather than "Your PC has
  been protected").
- **Properties → Digital Signatures tab** shows a valid cert chain.

### What signing does NOT do

- It doesn't guarantee Defender won't quarantine the exe. Signing
  helps reputation build; it doesn't override Defender's heuristics
  day-1.
- It doesn't bypass the one-time *Run anyway* click until enough
  downloads have accrued.

The onedir + zip setup we ship today covers 90% of the friction for
non-technical friends. SignPath is the polish step for when you want
the publisher field to look legit.
