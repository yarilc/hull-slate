<!-- Generated from sandbox-container docs/templates/windows.md.tmpl. Put wrapper-specific notes in agent/readme-notes.md. -->
# Windows Guide (PowerShell)

On Windows, `opencode-container.ps1` manages a shared, dedicated rootless Podman Machine named `sandboxes` via `podman.exe` (auto-starting on first session and stopping when the last active wrapper exits) and runs `opencode-container` inside its WSL distribution (typically `podman-sandboxes`, user `user`), entering the machine's `systemd` PID and mount namespaces via `sudo nsenter` without SSH or Windows Podman API forwarding. Other WSL distributions (such as Ubuntu) can run alongside it untouched. For a quick start, see [README.md](../README.md).

## Prerequisites

- **Windows PowerShell 5.1 or PowerShell 7** with a script policy allowing local scripts (for example `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`). Policies stricter than `RemoteSigned` (such as `AllSigned`) are unsupported.
- **`podman.exe` on `PATH` and WSL installed** (WSL provider with default passwordless `sudo` for `user`; Podman 6.0+ recommended if you enable host CA trust).
- **No conflicting Podman Machine running:** Podman allows only one running Podman Machine at a time. If `podman-machine-default` (or another machine) is running, setup, install, and launches stop and ask you to run `podman machine stop <name>` first — the wrapper never stops an unrelated machine silently.
- **An LF-line-ending checkout** on a Windows drive (`.gitattributes` keeps files LF even with `core.autocrlf=true`; see [docs/setup.md](setup.md) to fix an older CRLF checkout). If you downloaded a ZIP archive, run `Unblock-File` on its files or launch the first install with `powershell -ExecutionPolicy Bypass -File .\opencode-container.ps1 --container-install`.

## Dedicated Podman Machine (`sandboxes`)

- **Automatic initialization:** the first sandbox wrapper that runs `--container-install`, `--container-setup`, or `--container-advanced-setup` initializes the shared rootless `sandboxes` machine automatically and persists its machine settings in `%USERPROFILE%\.config\sandboxes\machine.json`.
- **WSL VM capacity:** both setup modes show the online CPUs and total memory visible to the running machine. To change this capacity, set `processors` and `memory` in Windows WSL Settings or in the `[wsl2]` section of `%USERPROFILE%\.wslconfig`. These settings apply to all WSL 2 distributions. Restart WSL to apply them. Running `wsl --shutdown` stops all running distributions. [Microsoft WSL configuration](https://learn.microsoft.com/en-us/windows/wsl/wsl-config#configuration-settings-for-wslconfig)
- **WSL storage:** WSL manages the VM disk and the Windows drive mounts under `/mnt/<letter>`.
- **Automatic start and stop across wrappers:** the first sandbox wrapper launched starts `sandboxes` via `podman.exe`, concurrent sessions across any sandbox wrapper share it, and the last exiting wrapper stops it via `podman.exe`. Session tracking uses kernel-released exclusive file locks under `%LOCALAPPDATA%\sandboxes`, so closing a console window abruptly releases its lock automatically.
- **Restricted startup after a reboot:** the managed command qualifies the new Linux boot inside WSL before opening the session. If the WSL kernel stays running and the report still matches, the launcher reuses it.
- **Lost machine recovery:** if `sandboxes` is deleted or reset, ordinary launches stop and ask you to rerun `--container-setup`. Setup recreates the machine without running automatically on an ordinary launch, seeds wrapper defaults from `%USERPROFILE%\.config\sandboxes\opencode-container\preferences.json`, reuses your host configuration/state and mirror profiles directly, and offers interactively to restore missing saved toolchains from `%USERPROFILE%\.config\sandboxes\shared\toolchains\` (or run `opencode-container --container-toolchain restore` anytime).

### Host persistence (`%USERPROFILE%\.config\sandboxes\`) & Windows NTFS ACLs

User-owned data persists on the Windows host under `%USERPROFILE%\.config\sandboxes\`:

- `%USERPROFILE%\.config\sandboxes\machine.json` — shared dedicated Podman Machine settings.
- `%USERPROFILE%\.config\sandboxes\opencode-container\config\` — wrapper shared configuration, credentials, and history (default shared state).
- `%USERPROFILE%\.config\sandboxes\opencode-container\state\` — wrapper isolated application home (default when isolated state is selected).
- `%USERPROFILE%\.config\sandboxes\opencode-container\preferences.json` — portable non-secret setup defaults (`schema_version: 1`).
- `%USERPROFILE%\.config\sandboxes\shared\<relative>` — cross-wrapper shared directories (such as `.config\openspec`).
- `%USERPROFILE%\.config\sandboxes\shared\mirrors\` — operator dependency mirror profiles shared across wrappers.
- `%USERPROFILE%\.config\sandboxes\shared\toolchains\` — normalized schema-2 toolchain recipe snapshots for recovery (`--container-toolchain restore`).

Because WSL `drvfs` does not expose Linux POSIX mode bits by default, the Windows entry verifies strict user-only Windows NTFS permissions and non-reparse-point safety on `%USERPROFILE%\.config\sandboxes` **before** entering WSL:
- When setup creates `%USERPROFILE%\.config\sandboxes`, it disables inheritance and grants `FullControl` only to your Windows user SID, `SYSTEM`, and `Administrators`.
- If `%USERPROFILE%\.config\sandboxes` already exists with inherited permissions or access for another principal (such as `Users`, `Authenticated Users`, or `Everyone`), the entry refuses to proceed without silently modifying existing ACLs. Repair it explicitly with:

```powershell
icacls "%USERPROFILE%\.config\sandboxes" /inheritance:r /grant:r "%USERNAME%:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F"
```

Only paths strictly inside that host-verified root on a confirmed `drvfs`/`9p` mount are admitted without Linux POSIX mode bits; arbitrary `drvfs` paths and native Linux paths remain strictly `0700`. Workspaces still cannot overlap `%USERPROFILE%\.config\sandboxes`, and each wrapper's state mounts stay isolated from `machine.json`, `preferences.json`, `shared\mirrors\`, `shared\toolchains\`, and sibling wrappers.

## Install as a Managed Command (Recommended)

From an interactive PowerShell window inside the checkout:

```powershell
cd C:\Work\opencode-container
.\opencode-container.ps1 --container-install
```

The installer:
1. Validates local prerequisites (`podman.exe`, `wsl.exe`, LF line endings, target folder safety, and no conflicting Podman Machine running).
2. Initializes (if absent) and starts the dedicated `sandboxes` machine, configuring `--import-native-ca` if you opt into host CA trust.
3. Copies the entry, shared Windows scripts, and setup inputs into `%LOCALAPPDATA%\Programs\opencode-container` and adds that folder to your user `PATH` (`HKCU\Environment`, no administrator rights, preserving existing `%VAR%` entries and leaving your PowerShell profile untouched).
4. Runs guided setup inside the Podman Machine (`~/.local/lib/opencode-container`) and stops the machine on exit when no other wrapper session is active.

Afterwards you can delete the checkout. Open a **new** PowerShell window or Windows Terminal tab and run from any project folder:

```powershell
cd C:\Work\my-project
opencode-container
opencode-container --container-shell -c 'git status'
opencode-container --container-setup
```

- **Choose installation settings:** run `opencode-container --container-advanced-setup`. Installation paths, state paths and the Podman endpoint in this questionnaire refer to the Linux distribution inside the selected machine.
- **Finish after a failed setup:** if setup fails after the copy, complete it with `opencode-container --container-setup`.
- **Update:** rerun `.\opencode-container.ps1 --container-install` from a newer checkout (never while setup is running from the installed copy; the installed command refuses to install itself).
- **Uninstall:** run `opencode-container --container-uninstall` to remove the `PATH` entry and `%LOCALAPPDATA%\Programs\opencode-container`. Uninstall never initializes, starts, stops, or modifies any Podman Machine or `%USERPROFILE%\.config\sandboxes\machine.json`; the shared `sandboxes` machine and its guest installation stay until removed manually (`podman machine rm sandboxes`). If a WSL process still holds the folder open, run `wsl --shutdown` first.

## Running Directly from a Checkout

If you prefer not to install a managed command:

```powershell
cd C:\Work\opencode-container
.\opencode-container.ps1 --container-setup

cd C:\Work\my-project
C:\Work\opencode-container\opencode-container.ps1
.\opencode-container.ps1 --container-shell -c 'git status'
```

## Refusal Conditions

Setup, install, and launches stop before any engine query if:
- `podman.exe` or `wsl.exe` is missing from `PATH`;
- another Podman Machine (such as `podman-machine-default`) is already running (fix: `podman machine stop <name>`);
- the dedicated `sandboxes` machine does not exist on an ordinary launch (fix: rerun `--container-setup`);
- the machine's WSL distribution was started directly via `wsl.exe` without `/run/user/<uid>` (fix: `wsl --terminate <distro>`, then retry);
- `sudo` prompts for a password inside the machine;
- the current directory is a UNC network share, a path inside a WSL distribution, an unmounted drive, or not a filesystem path;
- the project or worktree parent overlaps the checkout, `%USERPROFILE%\.config\sandboxes`, or `%LOCALAPPDATA%\sandboxes`;
- the project is a refused Windows system or profile folder (see [docs/security.md](security.md#sensitive-workspace-roots)).

## Environment Variables

Set variables with `$env:NAME = 'value'`:

| Variable | Meaning |
| --- | --- |
| `OPENCODE_CONTAINER_NETWORK` | Override saved network mode for one launch |
| `OPENCODE_CONTAINER_WINDOWS_MACHINE` | Podman Machine name (default: `sandboxes`) |
| `OPENCODE_CONTAINER_WSL_DISTRO` | WSL distribution override (default: resolved from the selected machine, e.g. `podman-sandboxes`) |
| `OPENCODE_CONTAINER_WSL_USER` | User inside the distribution (default: resolved from the machine, typically `user`) |
| `OPENCODE_CONTAINER_WSL_INSTALLATION` | Absolute installation path in the distribution (if non-default) |

The entry forwards valid `OPENCODE_CONTAINER_*` variables (except `OPENCODE_CONTAINER_WSL_*` and `OPENCODE_CONTAINER_WINDOWS_*`), `OPENCODE_CONTAINER_CONFIG_DIR` when it holds a Linux distribution path starting with `/` (Windows paths are skipped with a notice), and names listed in `OPENCODE_CONTAINER_ENV_VARS`. It also forwards the declared credential variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `OPENCODE_API_KEY`) when set in PowerShell (for example `$env:ANTHROPIC_API_KEY = '...'`). No other Windows environment variable is forwarded.

## Trusting a Host CA on Windows

Because setup and sessions run inside the Podman Machine, host CA trust reads the machine's certificate bundle rather than the Windows store directly. During `--container-install`, `--container-setup`, or `--container-advanced-setup`, the Windows entry asks once on the host whether to import Windows CAs into the dedicated `sandboxes` machine:

- When enabled (Podman 6.0+), the entry configures `--import-native-ca` on `sandboxes` before starting it, persists that setting in `%USERPROFILE%\.config\sandboxes\machine.json`, and forwards the choice to guest setup so you are not prompted twice and the imported guest bundle path is selected automatically (see [docs/mirrors.md](mirrors.md#trusting-a-host-ca)).
- Toggling host CA import on an existing machine requires closing other active sandbox wrapper sessions first.

## Toolchains & Mirrors on Windows

Run management commands from any directory outside the checkout and projects:

```powershell
opencode-container --container-toolchain add C:\Users\me\recipes\x.json
opencode-container --container-toolchain list
opencode-container --container-mirror add C:\Users\me\mirrors\profile.json
opencode-container --container-mirror list
```

- **Library locations & recovery:**
  - **Mirror profiles** live on the Windows host under `%USERPROFILE%\.config\sandboxes\shared\mirrors\` (shared across wrappers) and survive recreation of the Podman Machine.
  - **Extracted toolchain binaries and the `.images` OCI store** live on fast native Linux storage inside the Podman Machine distribution (`~/.local/share/sandbox-toolchains`, override `OPENCODE_CONTAINER_TOOLCHAINS_DIR` as a Linux distribution path), shared by all wrappers in that machine. Recreating the machine removes those extracted binaries and images, **while normalized recipe JSON snapshots persist on the Windows host under `%USERPROFILE%\.config\sandboxes\shared\toolchains\`**. After rerunning `--container-setup`, accept the post-setup restore prompt or run `opencode-container --container-toolchain restore` to rebuild them automatically.
- **Windows drive paths:** recipe, local archive, and mirror profile paths written as `C:\...` or `C:/...` are translated to their `/mnt/<drive>/...` mounts inside the machine. UNC paths, WSL distribution paths, unmounted drives, symlinks, and files inside writable workspaces are refused.
- **Network:** pulls and downloads run inside the machine (honoring `--import-native-ca` when enabled); Windows HTTP proxy variables are not forwarded automatically.

## Limits on Windows

- **No host Podman delegation:** `OPENCODE_CONTAINER_PODMAN=1` is refused as on Linux; add container images as toolchains for a private session container engine (see [docs/toolchains.md](toolchains.md#container-tests--session-container-engine)).
- **Budgets (`cgroupfs`):** the WSL Podman Machine uses `cgroupfs`, so memory and CPU budgets are unenforced and the process budget uses the per-session process rlimit fallback (see [docs/security.md](security.md#hardening-budgets--lifetime)).
- **Pipeline input:** PowerShell pipeline input (`'x' | opencode-container ...`) is refused because PowerShell alters byte streams. Redirect from `cmd.exe` instead: `cmd /c "powershell -File C:\Work\opencode-container\opencode-container.ps1 -c cat < input.txt"`.
- **PowerShell argument parsing:** quote `--` (`'--'`), values containing commas (`'a,b'`), numbers with significant formatting (`'007'`), and `-x:y` arguments. Encoded arguments are limited to 32,766 characters, and empty environment variables count as unset.
- **Lifecycle & filesystem:** `podman machine stop` (`wsl --terminate`) terminates running sessions. The first session folder after machine start may remain held by WSL until `wsl --shutdown`. Projects on Windows drives traverse drvfs (slower on large trees; set `core.autocrlf=false` or `.gitattributes` to avoid CRLF diffs).
- **Antivirus false positives:** some endpoint security products (such as Bitdefender Advanced Threat Control `Atc4.Detection`) have blocked `tools/windows-validate.ps1` or quarantined Linux test fixtures extracted with `tar`. Exclude the validation checkout or pause scanning only as your administrator permits, and restore quarantined files if setup reports missing inputs.
