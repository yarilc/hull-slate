# windows-installation Specification

## Purpose

Lets Windows users install the PowerShell entry once per user, run it as a
command from any project directory, update it from a newer source and remove
it, without administrator rights and without keeping the checkout. Here
`<P>` is the profile's variable prefix and `<name>` the profile name.

## Requirements

### Requirement: Self-contained installed copy
`opencode-container.ps1 --container-install` SHALL copy into `%LOCALAPPDATA%\Programs\<name>` the thin entry, the shared Windows scripts and every input that setup copies into a release, taken from the source the entry runs from. The installed copy SHALL be enough to run both setup commands, help and launches after the source is deleted.

#### Scenario: Install from a checkout
- **WHEN** the user runs `.\opencode-container.ps1 --container-install` from a checkout
- **THEN** `%LOCALAPPDATA%\Programs\<name>` holds `opencode-container.ps1`, the shared Windows scripts and every setup input, with the same bytes as the source

#### Scenario: Source deleted after install
- **WHEN** the checkout is deleted after a successful install
- **THEN** `<name> --container-setup`, `<name> --container-advanced-setup`, `<name> --container-help` and launches still work from the installed copy

### Requirement: Setup runs from the installed copy
After copying, the install SHALL run basic setup from the installed copy in the running dedicated Podman Machine, in the same terminal and with the same checks as `--container-setup`, reusing the host-captured CA selection. When setup fails, the installed copy and the `PATH` entry SHALL stay, and the message SHALL say to rerun `opencode-container --container-setup`. On exit, install SHALL release its session lock and stop the dedicated machine when no other wrapper session is active.

#### Scenario: First install
- **WHEN** the user completes the host and guest setup questions during `--container-install`
- **THEN** the dedicated machine is initialized and started if needed, the machine installation is created from the installed copy, the machine stops when no other wrapper session is active, and the entry says to open a new PowerShell window and run `opencode-container` from a project directory

#### Scenario: Setup declined after the copy
- **WHEN** the user declines the first acknowledgement for the selected mode during basic setup
- **THEN** the install exits with status 1, the installed copy and the `PATH` entry remain, the dedicated machine stops if no other wrapper session is active, and the message names `opencode-container --container-setup`

### Requirement: Command on the user PATH
The install SHALL add the install folder to the user's `PATH`, once, keeping every other entry and its unexpanded `%VAR%` references, and SHALL announce the change before making it. It SHALL need no administrator rights and SHALL change no system-wide setting and no PowerShell profile.

#### Scenario: Command in a new window
- **WHEN** the user opens a new PowerShell window after the install and runs `<name> -c true` from a project directory
- **THEN** the session starts from that directory

#### Scenario: Existing PATH entries
- **WHEN** the user's `PATH` holds `%USERPROFILE%\AppData\Local\Microsoft\WindowsApps` and the install folder is already listed
- **THEN** after the install the reference is still unexpanded and the install folder is listed exactly once

### Requirement: Update from a newer source
Running `--container-install` again from another source SHALL replace the installed copy with that source's files, remove installed files that the source no longer has, and rerun setup. Running it from the installed copy itself SHALL be refused with status 1 before any change.

#### Scenario: Newer checkout
- **WHEN** the user runs `--container-install` from a checkout with a newer shim
- **THEN** the installed copy matches the new checkout and setup runs again

#### Scenario: Install from the installed copy
- **WHEN** the user runs `<name> --container-install` through the `PATH`
- **THEN** the entry exits with status 1 asking to run the install from a checkout or downloaded copy

### Requirement: Interrupted or concurrent install
An install that stops before it completes SHALL leave a state that the next install repairs, and the installed entry SHALL refuse to start sessions from an incomplete copy. A second install SHALL be refused with status 1 while one is running.

#### Scenario: Copy interrupted
- **WHEN** an install is interrupted while it copies files
- **THEN** `<name>` refuses to launch, naming the incomplete installation, and the next `--container-install` completes it

#### Scenario: Two installs at once
- **WHEN** a second `--container-install` starts while the first one is copying
- **THEN** the second exits with status 1 and the first completes

### Requirement: Checks before an install
Before changing the install folder or user `PATH`, the install SHALL refuse with status 1: missing `podman.exe` or `wsl.exe`, another Podman Machine already running (such as `podman-machine-default`), a dedicated machine distribution started by `wsl.exe` alone without `/run/user/<uid>`, a CRLF source, a source inside the install folder, or a reparse-point or non-user-owned install folder. An absent or stopped dedicated `sandboxes` machine SHALL be initialized and started after local checks pass.

#### Scenario: CRLF source
- **WHEN** the source was cloned with `core.autocrlf=true` without the repository's `.gitattributes`
- **THEN** the install exits with status 1 naming the first affected file and the renormalization step, and nothing is copied or started

#### Scenario: Junction as install folder
- **WHEN** `%LOCALAPPDATA%\Programs\opencode-container` is a junction to another folder
- **THEN** the install exits with status 1 naming it, and writes nothing through it

#### Scenario: Stopped machine
- **WHEN** the dedicated `sandboxes` machine is absent or stopped and no other Podman Machine is running
- **THEN** after local source and target checks pass, the install initializes the dedicated machine if absent, starts it via `podman.exe`, reads the manifest, copies the files, and runs basic setup

#### Scenario: Another Podman Machine is running
- **WHEN** `podman-machine-default` or another Podman Machine is running during `--container-install`
- **THEN** the install exits with status 1 naming the conflicting machine and asking the operator to stop it, before copying anything or modifying any machine

#### Scenario: Missing podman executable
- **WHEN** `podman.exe` is not available on `PATH` during `--container-install`
- **THEN** the install exits with status 1 naming `podman.exe` before copying anything

### Requirement: Uninstall
`opencode-container --container-uninstall`, given alone, SHALL remove the install folder's `PATH` entry and the installed copy without initializing, starting, modifying, or stopping any Podman Machine, and SHALL state that the shared dedicated machine and the installation inside it stay until reset or removed. When a file or folder is in use, it SHALL report what remains and how to remove it, with status 1.

#### Scenario: Uninstall
- **WHEN** the user runs `opencode-container --container-uninstall`
- **THEN** the `PATH` no longer lists the install folder, the folder is gone, and the message names the machine installation that remains

#### Scenario: Folder in use
- **WHEN** a WSL process keeps a folder of the installed copy as its current directory
- **THEN** the uninstall removes the `PATH` entry, exits with status 1, and names the folder with `wsl --shutdown` as the way to release it

#### Scenario: Uninstall leaves the dedicated machine untouched
- **WHEN** the dedicated machine is stopped or running and the user runs `opencode-container --container-uninstall`
- **THEN** uninstall does not start, stop, or remove the dedicated machine or `%USERPROFILE%\.config\sandboxes\machine.json`

### Requirement: Unsigned scripts and the Mark of the Web
The installed copy SHALL run under the `RemoteSigned` execution policy without unblocking, because the install writes new local files. The documentation SHALL state that the scripts are unsigned and that a downloaded source needs one `-ExecutionPolicy Bypass` run or `Unblock-File` before its first install.

#### Scenario: Downloaded source
- **WHEN** the source folder came from a downloaded zip and the policy is `RemoteSigned`
- **THEN** `powershell -ExecutionPolicy Bypass -File .\<name>.ps1 --container-install` installs it, and later `<name>` runs without a policy override
