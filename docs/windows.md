<!-- Generated from hull-core docs/templates/windows.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Windows Guide (PowerShell)

On Windows, `hull-slate.ps1` manages a shared, dedicated rootless Podman Machine named `hull` via `podman.exe` (auto-starting on first session and stopping when the last active wrapper exits) and runs `hull-slate` inside its WSL distribution (typically `podman-hull`, user `user`), entering the machine's `systemd` PID and mount namespaces via `sudo nsenter` without SSH or Windows Podman API forwarding. Other WSL distributions (such as Ubuntu) can run alongside it untouched. For a quick start, see [README.md](../README.md).

## Prerequisites

- **Windows PowerShell 5.1 or PowerShell 7** with a script policy allowing local scripts (for example `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`). Policies stricter than `RemoteSigned` (such as `AllSigned`) are unsupported.
- **`podman.exe` on `PATH` and WSL installed** (WSL provider with default passwordless `sudo` for `user`; Podman 6.0+ recommended if you enable host CA trust).
- **No conflicting Podman Machine running:** Podman allows only one running Podman Machine at a time. If `podman-machine-default` (or another machine) is running, setup, install, and launches stop and ask you to run `podman machine stop <name>` first — the wrapper never stops an unrelated machine silently.
- **An LF-line-ending checkout** on a Windows drive (`.gitattributes` keeps files LF even with `core.autocrlf=true`; see [docs/setup.md](setup.md) to fix an older CRLF checkout). If you downloaded a ZIP archive, run `Unblock-File` on its files or launch the first install with `powershell -ExecutionPolicy Bypass -File .\hull-slate.ps1 --hull-install`.

## Dedicated Podman Machine (`hull`)

- **Automatic initialization:** the first sandbox wrapper that runs `--hull-install`, `--hull-setup`, or `--hull-advanced-setup` initializes the shared rootless `hull` machine automatically and persists its machine settings in `%USERPROFILE%\.config\hull\machine.json`.
- **WSL VM capacity:** both setup modes show the online CPUs and total memory visible to the running machine. To change this capacity, set `processors` and `memory` in Windows WSL Settings or in the `[wsl2]` section of `%USERPROFILE%\.wslconfig`. These settings apply to all WSL 2 distributions. Restart WSL to apply them. Running `wsl --shutdown` stops all running distributions. [Microsoft WSL configuration](https://learn.microsoft.com/en-us/windows/wsl/wsl-config#configuration-settings-for-wslconfig)
- **WSL storage:** WSL manages the VM disk and the Windows drive mounts under `/mnt/<letter>`.
- **Automatic start and stop across wrappers:** the first sandbox wrapper launched starts `hull` via `podman.exe`, concurrent sessions across any sandbox wrapper share it, and the last exiting wrapper stops it via `podman.exe`. Session tracking uses kernel-released exclusive file locks under `%LOCALAPPDATA%\hull`, so closing a console window abruptly releases its lock automatically.
- **Restricted startup after a reboot:** the managed command qualifies the new Linux boot inside WSL before opening the session. If the WSL kernel stays running and the report still matches, the launcher reuses it.
- **Help needs no machine:** `hull-slate --hull-help` prints the Windows part and then the common wrapper help of the checkout or installed copy, and `hull-slate --hull-toolchain help` (likewise `--hull-mirror`, `--hull-acl`, `--hull-netlog` and `--hull-cache`, with `help` or `--help`) prints that command's detailed help. The output is the same whether the machine is running, stopped or missing and whether or not `podman.exe` is installed; help runs no `podman.exe` or `wsl.exe` command and reports no machine state.
- **Lost machine recovery:** if `hull` is deleted or reset, ordinary launches stop and ask you to rerun `--hull-setup`. Setup recreates the machine without running automatically on an ordinary launch, seeds wrapper defaults from `%USERPROFILE%\.config\hull\hull-slate\preferences.json`, reuses your host configuration/state and mirror profiles directly, and offers interactively to restore missing saved toolchains from `%USERPROFILE%\.config\hull\shared\toolchains\` (or run `hull-slate --hull-toolchain restore` anytime).

### Host persistence (`%USERPROFILE%\.config\hull\`) & Windows NTFS ACLs

User-owned data persists on the Windows host under `%USERPROFILE%\.config\hull\`:

- `%USERPROFILE%\.config\hull\machine.json` — shared dedicated Podman Machine settings.
- `%USERPROFILE%\.config\hull\hull-slate\config\` — wrapper shared configuration, credentials, and history (default shared state).
- `%USERPROFILE%\.config\hull\hull-slate\state\` — wrapper isolated application home (default when isolated state is selected).
- `%USERPROFILE%\.config\hull\hull-slate\preferences.json` — portable non-secret setup defaults (`schema_version: 1`).
- `%USERPROFILE%\.config\hull\shared\<relative>` — cross-wrapper shared directories that a wrapper profile declares.
- `%USERPROFILE%\.config\hull\shared\.config\hull-toolchain-state\` — persistent [toolchain state](toolchains.md#toolchain-state), kept when a toolchain is removed.
- `%USERPROFILE%\.config\hull\shared\mirrors\` — operator dependency mirror profiles shared across wrappers.
- `%USERPROFILE%\.config\hull\shared\acl\` — read-only project egress ACLs shared across wrappers.
- `%USERPROFILE%\.config\hull\shared\toolchains\` — normalized toolchain recipe snapshots (schema 2, or 3 with `state`) for recovery (`--hull-toolchain restore`).
- `%USERPROFILE%\.config\hull\shared\.agents\` — optional operator-managed global skills directory, mounted strictly read-only at `/hull-home/.agents` only when exact `HULL_SLATE_AGENTS_DIR=1` is set (excluded from writable state mounts, never auto-created, and symlinks/reparse points are rejected).

Guest-native project caches (`${XDG_CACHE_HOME:-~/.cache}/hull/projects/` -> `/hull-cache`, isolated `/hull-home/.cache`/`.npm`, profile `cache_dirs`), the proxy-only trusted dependency mirror cache (`${XDG_CACHE_HOME:-~/.cache}/hull/mirror/` -> proxy `/cache`, never mounted in the agent), and per-session scratch (`${XDG_STATE_HOME:-~/.local/state}/hull/scratch/` -> `/hull-scratch`, ephemeral `/hull-home`, profile `scratch_dirs`) always reside on native Linux ext4 storage inside the WSL Podman Machine (Windows `drvfs`/`9p` shares are refused for guest cache and scratch roots) and reset cleanly if the machine is recreated. Use `hull-slate --hull-cache list` and `hull-slate --hull-cache prune <targets...>` from a Windows project directory to inspect or manually prune guest storage inside WSL without touching container images.

Because WSL `drvfs` does not expose Linux POSIX mode bits by default, the Windows entry verifies strict user-only Windows NTFS permissions and non-reparse-point safety on `%USERPROFILE%\.config\hull` **before** entering WSL:
- When setup creates `%USERPROFILE%\.config\hull`, it disables inheritance and grants `FullControl` only to your Windows user SID, `SYSTEM`, and `Administrators`.
- If `%USERPROFILE%\.config\hull` already exists with inherited permissions or access for another principal (such as `Users`, `Authenticated Users`, or `Everyone`), the entry refuses to proceed without silently modifying existing ACLs. Repair it explicitly with:

```powershell
icacls "%USERPROFILE%\.config\hull" /inheritance:r /grant:r "%USERNAME%:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F"
```

Only paths strictly inside that host-verified root on a confirmed `drvfs`/`9p` mount are admitted without Linux POSIX mode bits; arbitrary `drvfs` paths and native Linux paths remain strictly `0700`. Workspaces still cannot overlap `%USERPROFILE%\.config\hull`, and each wrapper's state mounts stay isolated from `machine.json`, `preferences.json`, `shared\mirrors\`, `shared\acl\`, `shared\toolchains\`, `shared\.agents`, and sibling wrappers.

### Machine lease for host tools

A program that runs on Windows and needs the `hull` machine outside a sandbox session, such as a toolchain kit whose `build.ps1` builds a local image with `podman.exe machine ssh`, joins the same lease as the wrappers. The lease is a stable interface for such tools: a later change to it breaks them, so it changes only together with this description.

- **Location:** `%LOCALAPPDATA%\hull\machines\<machine>\` and its `sessions\` folder, keyed by machine name (`hull` by default) and shared by every wrapper. No folder on the path is a reparse point, and the folders belong to you or to `Administrators`.
- **Lifecycle lock:**
  - Open `lifecycle.lock` with `FileMode.OpenOrCreate`, `FileAccess.ReadWrite` and `FileShare.None` to start or stop the machine.
  - Hold it only for that transition, never while you use the machine: wrappers retry for about 10 seconds, then fail.
- **Session lock:**
  - Each user of the machine holds its own `sessions\<pid>-<guid>.lock` open for as long as it uses the machine. Open it with `FileMode.CreateNew`, `FileAccess.ReadWrite`, `FileShare.None` and `FileOptions.DeleteOnClose`. Any `*.lock` file in `sessions\` counts.
  - A session file that another process can open with `FileShare.None` is stale and is deleted.
- **Joining:**
  1. Open the lifecycle lock.
  2. Run `podman.exe machine list --format json`, stripping a trailing `*` (the default connection mark) from each `Name`.
     - If another machine has `Running` or `Starting` set, stop with an error that names it and asks to stop it. Never stop it yourself.
     - If the machine is missing, stop with an error that points to `--hull-install` or `--hull-setup`.
  3. Create your session file.
  4. Run `podman.exe machine start <machine>` when it is not running. "already running" is not an error.
  5. Close the lifecycle lock.
- **Leaving**, also after a failure or Ctrl+C:
  1. Open the lifecycle lock.
  2. Close your session file, and delete it if it remains.
  3. When no other session file is held, run `podman.exe machine stop <machine>`. "already stopped" and "not running" are not errors; report other failures as a warning.
  4. Close the lifecycle lock.
- **Podman commands:** run every `podman.exe machine` command with standard input closed and without `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `DOCKER_HOST`. With a console on standard input, `podman.exe machine start` can wait for an answer about the default connection.
- **Effect:**
  - While your session file is open, a wrapper that exits leaves the machine running, and setup refuses to toggle its host CA import.
  - If your console is closed, Windows releases the handle and deletes the file, and the next wrapper or tool to leave stops the machine.

## Install as a Managed Command (Recommended)

From an interactive PowerShell window inside the checkout:

```powershell
cd C:\Work\hull-slate
.\hull-slate.ps1 --hull-install
```

The installer:
1. Validates local prerequisites (`podman.exe`, `wsl.exe`, LF line endings, target folder safety, and no conflicting Podman Machine running).
2. Initializes (if absent) and starts the dedicated `hull` machine, configuring `--import-native-ca` if you opt into host CA trust.
3. Copies the entry, shared Windows scripts, and setup inputs into `%LOCALAPPDATA%\Programs\hull-slate` and adds that folder to your user `PATH` (`HKCU\Environment`, no administrator rights, preserving existing `%VAR%` entries and leaving your PowerShell profile untouched).
4. Runs guided setup inside the Podman Machine (`~/.local/lib/hull-slate`) and stops the machine on exit when no other wrapper session is active.

Afterwards you can delete the checkout. Open a **new** PowerShell window or Windows Terminal tab and run from any project folder:

```powershell
cd C:\Work\my-project
hull-slate
hull-slate --hull-shell -c 'git status'
hull-slate --hull-setup
```

- **Choose installation settings:** run `hull-slate --hull-advanced-setup`. Installation paths, state paths and the Podman endpoint in this questionnaire refer to the Linux distribution inside the selected machine.
- **Finish after a failed setup:** if setup fails after the copy, complete it with `hull-slate --hull-setup`.
- **Update:** rerun `.\hull-slate.ps1 --hull-install` from a newer checkout (never while setup is running from the installed copy; the installed command refuses to install itself).
- **Uninstall:** run `hull-slate --hull-uninstall` to remove the `PATH` entry and `%LOCALAPPDATA%\Programs\hull-slate`. Uninstall never initializes, starts, stops, or modifies any Podman Machine or `%USERPROFILE%\.config\hull\machine.json`; the shared `hull` machine and its guest installation stay until removed manually (`podman machine rm hull`). If a WSL process still holds the folder open, run `wsl --shutdown` first.

## Running Directly from a Checkout

If you prefer not to install a managed command:

```powershell
cd C:\Work\hull-slate
.\hull-slate.ps1 --hull-setup

cd C:\Work\my-project
C:\Work\hull-slate\hull-slate.ps1
.\hull-slate.ps1 --hull-shell -c 'git status'
```

## Refusal Conditions

Setup, install, and launches stop before any engine query if:
- `podman.exe` or `wsl.exe` is missing from `PATH`;
- another Podman Machine (such as `podman-machine-default`) is already running (fix: `podman machine stop <name>`);
- the dedicated `hull` machine does not exist on an ordinary launch (fix: rerun `--hull-setup`);
- the machine's WSL distribution was started directly via `wsl.exe` without `/run/user/<uid>` (fix: `wsl --terminate <distro>`, then retry);
- `sudo` prompts for a password inside the machine;
- the current directory is a UNC network share, a path inside a WSL distribution, an unmounted drive, or not a filesystem path;
- the project or worktree parent overlaps the checkout, `%USERPROFILE%\.config\hull`, or `%LOCALAPPDATA%\hull`;
- the project is a refused Windows system or profile folder (see [docs/security.md](security.md#sensitive-workspace-roots)).

## Environment Variables

Set variables with `$env:NAME = 'value'`:

| Variable | Meaning |
| --- | --- |
| `HULL_SLATE_NETWORK` | Override saved network mode for one launch |
| `HULL_SLATE_WINDOWS_MACHINE` | Podman Machine name (default: `hull`) |
| `HULL_SLATE_WSL_DISTRO` | WSL distribution override (default: resolved from the selected machine, e.g. `podman-hull`) |
| `HULL_SLATE_WSL_USER` | User inside the distribution (default: resolved from the machine, typically `user`) |
| `HULL_SLATE_WSL_INSTALLATION` | Absolute installation path in the distribution (if non-default) |

The entry forwards valid `HULL_SLATE_*` variables (including `HULL_SLATE_AGENTS_DIR=1` and `HULL_SLATE_READONLY_STATE`, excluding `HULL_SLATE_WSL_*` and `HULL_SLATE_WINDOWS_*`), `HULL_SLATE_CONFIG_DIR` when it holds a Linux distribution path starting with `/` (Windows paths are skipped with a notice), and names listed in `HULL_SLATE_ENV_VARS`. This profile declares no provider credential variables. No other Windows environment variable is forwarded.

## Trusting a Host CA on Windows

Because setup and sessions run inside the Podman Machine, host CA trust reads the machine's certificate bundle rather than the Windows store directly. During `--hull-install`, `--hull-setup`, or `--hull-advanced-setup`, the Windows entry asks once on the host whether to import Windows CAs into the dedicated `hull` machine:

- When enabled (Podman 6.0+), the entry configures `--import-native-ca` on `hull` before starting it, persists that setting in `%USERPROFILE%\.config\hull\machine.json`, and forwards the choice to guest setup so you are not prompted twice and the imported guest bundle path is selected automatically (see [docs/mirrors.md](mirrors.md#trusting-a-host-ca)).
- Toggling host CA import on an existing machine requires closing other active sandbox wrapper sessions first.

## Toolchains & Mirrors on Windows

Run management commands from any directory outside the checkout and projects:

```powershell
hull-slate --hull-toolchain add C:\Users\me\recipes\x.json
hull-slate --hull-toolchain list
hull-slate --hull-mirror add C:\Users\me\mirrors\profile.json
hull-slate --hull-mirror list
```

- **Library locations & recovery:**
  - **Mirror profiles** live on the Windows host under `%USERPROFILE%\.config\hull\shared\mirrors\` (shared across wrappers) and survive recreation of the Podman Machine.
  - **Extracted toolchain binaries and the `.images` OCI store** live on fast native Linux storage inside the Podman Machine distribution (`~/.local/share/hull-toolchains`, override `HULL_SLATE_TOOLCHAINS_DIR` as a Linux distribution path), shared by all wrappers in that machine. Recreating the machine removes those extracted binaries and images, **while normalized recipe JSON snapshots persist on the Windows host under `%USERPROFILE%\.config\hull\shared\toolchains\`**. After rerunning `--hull-setup`, accept the post-setup restore prompt or run `hull-slate --hull-toolchain restore` to rebuild them automatically.
- **Windows drive paths:** recipe, local archive, and mirror profile paths written as `C:\...` or `C:/...` are translated to their `/mnt/<drive>/...` mounts inside the machine. UNC paths, WSL distribution paths, unmounted drives, symlinks, and files inside writable workspaces are refused.
- **Network:** pulls and downloads run inside the machine (honoring `--import-native-ca` when enabled); Windows HTTP proxy variables are not forwarded automatically.

## Limits on Windows

- **No host Podman delegation:** `HULL_SLATE_PODMAN=1` is refused as on Linux; every session has a private session container engine unless started with `$env:HULL_SLATE_ENGINE='0'`, and container images are added as toolchains (see [docs/toolchains.md](toolchains.md#container-tests--session-container-engine)).
- **Budgets (`cgroupfs`):** the WSL Podman Machine uses `cgroupfs`, so memory and CPU budgets are unenforced and the process budget uses the per-session process rlimit fallback (see [docs/security.md](security.md#hardening-budgets--lifetime)).
- **Pipeline input:** PowerShell pipeline input (`'x' | hull-slate ...`) is refused because PowerShell alters byte streams. Redirect from `cmd.exe` instead: `cmd /c "powershell -File C:\Work\hull-slate\hull-slate.ps1 -c cat < input.txt"`.
- **PowerShell argument parsing:** quote `--` (`'--'`), values containing commas (`'a,b'`), numbers with significant formatting (`'007'`), and `-x:y` arguments. Encoded arguments are limited to 32,766 characters, and empty environment variables count as unset.
- **Lifecycle & filesystem:** `podman machine stop` (`wsl --terminate`) terminates running sessions. The first session folder after machine start may remain held by WSL until `wsl --shutdown`. Projects on Windows drives traverse drvfs (slower on large trees; set `core.autocrlf=false` or `.gitattributes` to avoid CRLF diffs).
- **Antivirus false positives:** some endpoint security products (such as Bitdefender Advanced Threat Control `Atc4.Detection`) have blocked `tools/windows-validate.ps1` or quarantined Linux test fixtures extracted with `tar`. Exclude the validation checkout or pause scanning only as your administrator permits, and restore quarantined files if setup reports missing inputs.
