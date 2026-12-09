# Tasks

## 1. Adopt the reviewed plan

- [x] 1.1 Dry-run `python3 -I tools/propagate.py ../hull-slate hull-ref-12 hull-ref-13`, review the plan's `review:` lines, then apply it to create `adopt-hull-ref-13`.
- [x] 1.2 Move the verbatim `agent_help` text to `agent/help.txt`, delete the hook, render and check `help/` at `hull-ref-13`.
- [x] 1.3 Remove the bundled OpenSpec pin, npm install, version check and npm-only CA export from `Containerfile`; update the image pins, image smoke and runtime suites to require `openspec` to be absent.
- [x] 1.4 Keep the hand-written lists coherent: exempt `setup/family-paths.json` from the identifier scan and update `AGENTS.md` hooks/toolset description; leave `.containerignore` and the parity table as reviewed.

## 2. Verify in the working session

- [x] 2.1 Run the unit triad, legacy-name scan, render check, `git diff --check`, `bash -n` over all tracked shell scripts and strict OpenSpec validation; record counts and the pre-existing long-requirement warnings.
- [x] 2.2 Run the credential-free image-pin, OpenCode-profile, alignment, reference-copy, wrapper and setup-wrapper suites; compare failures with `main` and record the runner modes as unavailable without the images and same-host Podman socket.
- [x] 2.3 Append the dated adoption entry with the checklist map digest to `docs/validation.md`.

## 3. Close the change

- [x] 3.1 Validate `adopt-hull-ref-13 --strict`, archive it with `--yes` so the main specs are synchronized, and record the archive directory.
- [x] 3.2 Commit on `adopt-hull-ref-13` and merge `--no-ff` into `main`, leaving a clean `main`; no push.

## Follow-up after closure

- On WSL or the native Linux host, from `hull-core`: `bash tools/adoption-run.sh /Volumes/SSD1/Workspace/sandboxes/hull-slate hull-ref-12 hull-ref-13`.
- Copy the Darwin dispatch from the reference Bash entry into the wrapper Bash entry, then verify setup and launch on Apple Silicon with rootless `libkrun` using the `docs/macos.md` checklist.
- On a Windows host, from `hull-core`: `.\tools\windows-validate.ps1 -Checkout <the Windows checkout>`, on Windows PowerShell 5.1.
