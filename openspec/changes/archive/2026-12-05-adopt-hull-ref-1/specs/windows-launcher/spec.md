# Spec Delta

## MODIFIED Requirements

### Requirement: Machine distribution and user selection
The entry SHALL target the dedicated `hull` Podman Machine by default (overrideable via `HULL_SLATE_WINDOWS_MACHINE`), require `podman.exe` and `wsl.exe`, and resolve its WSL distribution and non-root user via `podman machine inspect`, with `HULL_SLATE_WSL_DISTRO` and `HULL_SLATE_WSL_USER` overrides. Names outside `[A-Za-z0-9._-]` SHALL be refused. On ordinary launches, a missing machine, distribution, or user SHALL stop with status 1 and setup guidance.

#### Scenario: Default machine
- **WHEN** neither `HULL_SLATE_WINDOWS_MACHINE` nor `HULL_SLATE_WSL_DISTRO` nor `HULL_SLATE_WSL_USER` is set
- **THEN** the entry targets the dedicated `hull` Podman Machine and resolves its WSL distribution and non-root user from `podman.exe` metadata

#### Scenario: Missing distribution
- **WHEN** the selected dedicated machine is not initialized or its WSL distribution is not registered during an ordinary launch
- **THEN** the entry exits with status 1 naming the machine and `--hull-setup` before running anything in WSL, without initializing a machine

#### Scenario: Missing user
- **WHEN** the selected user does not exist in the distribution
- **THEN** the entry exits with status 1 naming the user and the distribution

#### Scenario: Invalid name
- **WHEN** `HULL_SLATE_WINDOWS_MACHINE`, `HULL_SLATE_WSL_DISTRO`, or `HULL_SLATE_WSL_USER` contains a space or a quote
- **THEN** the entry exits with status 1 before running `podman.exe` or `wsl.exe`

#### Scenario: Missing podman executable
- **WHEN** `podman.exe` is not available on `PATH`
- **THEN** setup, install, and ordinary launches exit with status 1 naming `podman.exe` before running WSL

### Requirement: Machine started by Podman
Setup, install, and ordinary launches SHALL run only in a WSL distribution started by Podman and SHALL refuse to proceed when another Podman Machine (such as `podman-machine-default`) is already running. When the dedicated machine exists and is stopped, the entry SHALL acquire a session lock, start it with `podman.exe`, and stop it when the last active wrapper exits. When `/run/user/<uid>` is missing or unwritable, setup and bootstrap SHALL exit with status 1 before any Podman command inside WSL.

#### Scenario: Stopped machine
- **WHEN** the dedicated machine exists and is stopped during an ordinary launch
- **THEN** the entry acquires a session lock, starts the machine with `podman.exe`, runs the session, and stops the machine when no other wrapper session holds a lock

#### Scenario: Another Podman Machine is running
- **WHEN** another Podman Machine such as `podman-machine-default` is already running during setup, install, or an ordinary launch
- **THEN** the entry exits with status 1 naming the running machine and asking the operator to stop it
- **AND** it leaves the conflicting machine running and unchanged

#### Scenario: Distribution started by WSL alone
- **WHEN** the distribution was started by `wsl.exe` and `/run/user/<uid>` is missing or not writable
- **THEN** setup and the launch exit with status 1 before any Podman command inside WSL, asking to run `wsl --terminate <distro>` and retry

#### Scenario: Help with a stopped machine
- **WHEN** `--hull-help` runs while the machine is absent or stopped
- **THEN** the entry prints the Windows part and the machine guidance, exits with status 0, and neither initializes nor starts the machine

### Requirement: Installation location and missing installation
The entry SHALL look for the installation at `.local/lib/<name>` under the selected user's home, or at the absolute distribution path in `<P>_WSL_INSTALLATION`. When the installation or its current release is missing, the entry SHALL exit with status 1 and a message naming `<name>.ps1 --hull-setup`, without running setup.

#### Scenario: Machine reset
- **WHEN** the machine was recreated after setup and the user launches the entry
- **THEN** it exits with status 1 asking to rerun `<name>.ps1 --hull-setup`

#### Scenario: Custom installation directory
- **WHEN** setup installed into `/home/user/sandbox` and `<P>_WSL_INSTALLATION=/home/user/sandbox` is set
- **THEN** the launch uses that installation

### Requirement: Setup from the Windows checkout
The Windows entry SHALL run basic or advanced setup interactively and alone inside the dedicated machine's WSL distribution from the invoked checkout or install. Before starting it SHALL verify `%USERPROFILE%\.config\hull` NTFS ACLs, initialize the machine if absent, capture host CA trust for `--import-native-ca`, persist `machine.json`, forward the host sandbox root, and leave `.wslconfig` and WSL resources untouched. On exit it SHALL print session guidance and stop the machine when idle.

#### Scenario: First setup on Windows
- **WHEN** the dedicated `hull` machine does not exist and the user runs `hull-slate.ps1 --hull-setup` in an interactive terminal
- **THEN** the entry prepares `%USERPROFILE%\.config\hull` with user-only NTFS ACLs, collects the host CA trust choice, initializes the rootless `hull` machine (with `--import-native-ca` when opted in), saves `%USERPROFILE%\.config\hull\machine.json`, starts the machine, forwards basic setup and the verified sandbox root into its WSL distribution, and stops the machine on exit if no other wrapper session is active

#### Scenario: Advanced setup on Windows
- **WHEN** the user runs `hull-slate.ps1 --hull-advanced-setup` in an interactive terminal
- **THEN** the entry verifies `%USERPROFILE%\.config\hull`, applies any host CA import choice to the dedicated machine (refusing mutation while another wrapper session is active), leaves WSL VM CPU, memory, and volume mounts untouched, forwards advanced setup and the verified sandbox root, and identifies configurable machine paths as paths inside the distribution

#### Scenario: Setup with other arguments
- **WHEN** either setup option is combined with the other setup option or a session argument without a help request
- **THEN** the entry exits with status 1 and usage guidance without running `podman.exe` or WSL

#### Scenario: Setup from the installed copy
- **WHEN** the user runs either setup option through the installed command
- **THEN** setup copies its inputs from `%LOCALAPPDATA%\Programs\hull-slate`

### Requirement: Windows entry help
`--hull-help` SHALL take precedence over every other argument and print `HULL_SLATE_WINDOWS_MACHINE`, `HULL_SLATE_WSL_DISTRO`, `HULL_SLATE_WSL_USER`, `HULL_SLATE_WSL_INSTALLATION`, supported modes, both setup options, and install/uninstall options, plus wrapper help when the distribution is already running. Help SHALL create no state, query no engine, and never initialize or start a machine, exiting with status 0 even when the machine is unavailable.

#### Scenario: Help with a machine
- **WHEN** the user runs `hull-slate.ps1 --hull-help` while the machine is already running
- **THEN** the output contains the Windows variables (including `HULL_SLATE_WINDOWS_MACHINE`), `--hull-install` and `--hull-uninstall`, followed by the wrapper help, and the status is 0

#### Scenario: Help without a machine
- **WHEN** the dedicated machine is not initialized or `podman.exe` or `wsl.exe` is unavailable
- **THEN** the Windows part, both setup options and the machine guidance are printed, no machine is initialized or started, and the status is 0

### Requirement: Environment forwarded by name to the distribution

The entry SHALL forward to the launcher in the distribution, with unchanged values: validly named `HULL_SLATE_*` variables except `HULL_SLATE_WSL_*` and `HULL_SLATE_WINDOWS_*`; the profile's configuration-directory variable holding a distribution path; its approval-bypass and credential variables; and the names in `HULL_SLATE_ENV_VARS`. It SHALL forward no other Windows variable, ignore the user's `WSLENV` and discard caller-supplied host sandbox markers, never forward a name the distribution environment depends on, and leave the PowerShell session's environment as it was.

#### Scenario: Launch settings from PowerShell

- **WHEN** `$env:HULL_SLATE_MEMORY_LIMIT='2g'` is set in PowerShell
- **THEN** the launcher in the distribution receives `HULL_SLATE_MEMORY_LIMIT=2g`

#### Scenario: Listed variable

- **WHEN** `HULL_SLATE_ENV_VARS` is `GH_TOKEN` and `GH_TOKEN` is set in PowerShell
- **THEN** the session receives `GH_TOKEN` by name under the launcher's forwarding rules

#### Scenario: Name reserved by the distribution

- **WHEN** `HULL_SLATE_ENV_VARS` lists `PATH`
- **THEN** the entry does not forward it and prints one notice naming it

#### Scenario: Credential variable of an authentication method

- **WHEN** the profile's API method declares `credential_env` `<KEY>`, `<KEY>` is set in PowerShell, and the user launches a provider session that uses that method
- **THEN** the launcher in the distribution receives `<KEY>` with its value, and the session receives it as on Linux

#### Scenario: Credential variable not set

- **WHEN** `<KEY>` is unset or empty in PowerShell
- **THEN** the entry does not forward it

#### Scenario: Unrelated Windows variable

- **WHEN** `USERPROFILE` is set and not listed
- **THEN** the distribution does not receive it

#### Scenario: Session environment restored

- **WHEN** the launch ends, successfully or not
- **THEN** `WSLENV` and every variable the entry set have their previous values in the PowerShell session

#### Scenario: Name that would split WSLENV

- **WHEN** a Windows variable named `HULL_SLATE_X:BASH_ENV/u` is set
- **THEN** the entry does not forward it, prints a notice naming it, and `BASH_ENV` does not reach the distribution

#### Scenario: Windows path in the configuration-directory variable

- **WHEN** the profile's configuration-directory variable holds a Windows path, such as one set for the native agent
- **THEN** the entry does not forward it and prints a notice, so the configuration directory saved by setup applies

### Requirement: Checkout line endings checked before setup
Before running setup or an install, the entry SHALL refuse a checkout whose Bash entry, launcher core or agent launcher part contains a carriage return, with status 1 and a message explaining that the checkout must have LF line endings and how to renormalize it.

#### Scenario: Checkout converted to CRLF
- **WHEN** the checkout was cloned with `core.autocrlf=true` before `.gitattributes` existed
- **THEN** `--hull-setup` exits with status 1 naming the first affected file and the renormalization step

#### Scenario: Install from a CRLF checkout
- **WHEN** the same checkout runs `--hull-install`
- **THEN** the entry exits with status 1 naming the first affected file, before copying anything

### Requirement: Install and uninstall options used alone
`--hull-install` and `--hull-uninstall` SHALL each be refused with status 1 and usage guidance, before running WSL or changing any file, when combined with any other argument. `--hull-uninstall` SHALL act on the per-user installation whether the entry runs from it or from a checkout.

#### Scenario: Install with other arguments
- **WHEN** the user runs `<name>.ps1 --hull-install -c true`
- **THEN** the entry exits with status 1 naming `--hull-install` alone, and nothing is copied

#### Scenario: Uninstall from a checkout
- **WHEN** the installed copy is damaged and the user runs `.\<name>.ps1 --hull-uninstall` from a checkout
- **THEN** the per-user installation and its `PATH` entry are removed as from the installed command

### Requirement: Sessions and setup in the machine's systemd namespaces
Sessions and setup that the entry starts SHALL run as the selected user in the PID and mount namespaces of the machine's systemd, as the machine's login shells do, with the environment, working directory, standard streams and exit status unchanged and `XDG_RUNTIME_DIR=/run/user/<uid>`. When systemd is the distribution's PID 1, they SHALL run directly. When `sudo` needs a password, the entry SHALL exit with status 1 before any Podman command.

#### Scenario: One engine for sessions and the machine
- **WHEN** a session started by the entry runs its container
- **THEN** the machine's launch service can run a command in that container and remove it
- **AND** the session's podman and the service use one rootless user namespace

#### Scenario: Setup probe
- **WHEN** the machine that Podman started serves its rootless API at `/run/user/<uid>/podman/podman.sock` and the user runs either setup option
- **THEN** both workflows find that service, basic setup selects its profile default, and advanced setup offers every mode that the profile allows

#### Scenario: Socket of another distribution
- **WHEN** another WSL distribution serves a Podman socket under `/mnt/wslg/runtime-dir/podman/`
- **THEN** neither setup nor a launch from the entry uses it

#### Scenario: Password required
- **WHEN** `sudo` in the distribution asks the user for a password
- **THEN** setup and the launch exit with status 1 naming passwordless `sudo` as a machine requirement, before any Podman command
- **AND** `hull-slate.ps1 --hull-help`, which queries no engine, still prints the help without `sudo`

#### Scenario: Environment kept
- **WHEN** a launch forwards `HULL_SLATE_NETWORK`, a configuration directory and a 30000-character argument
- **THEN** the wrapper receives them unchanged inside the namespaces, and no file of the transport remains

### Requirement: Network modes from setup, without delegation
On Windows the entry SHALL pass `HULL_SLATE_NETWORK` unset, `unrestricted`, `offline`, `mirror` or `provider` to the launcher, and SHALL accept `--hull-qualify`. It SHALL exit with status 1 before running WSL when `HULL_SLATE_PODMAN` is `1`, stating that host Podman delegation was removed and image toolchains replace it. Restricted launches SHALL run the managed bootstrap and per-launch checks.

#### Scenario: Offline session
- **WHEN** setup prepared offline networking in the machine and the user launches the entry from a project directory
- **THEN** the session starts with `network mode=offline` through the machine's launch service and has no network access

#### Scenario: Provider session
- **WHEN** OpenCode setup prepared provider networking in the machine
- **THEN** the session starts with `network mode=provider` and reaches approved OpenAI hosts through CONNECT and active dependency repositories through the read-only mirror

#### Scenario: Restricted mode without a prepared installation
- **WHEN** `$env:HULL_SLATE_NETWORK='offline'` is set but setup prepared only unrestricted networking
- **THEN** the launch exits with status 1 and the launcher's setup guidance, before any engine query
- **AND** the guidance names `hull-slate.ps1 --hull-setup` from Windows, not the wrapper path in the distribution

#### Scenario: Qualification
- **WHEN** the user runs `hull-slate.ps1 --hull-qualify` after an offline setup
- **THEN** the fixed qualification runs in the machine and reports its status

#### Scenario: Delegation requested
- **WHEN** `$env:HULL_SLATE_PODMAN='1'` is set
- **THEN** the entry exits with status 1 stating that delegation was removed and pointing to image toolchains, and WSL runs nothing

#### Scenario: Session with library images
- **WHEN** the library in the machine holds an image toolchain and the user launches an offline session from Windows
- **THEN** the session has its container engine in the machine and runs the image offline

#### Scenario: Mirror session and qualification
- **WHEN** setup in the machine prepares mirror networking and the operator invokes the entry to qualify or launch it
- **THEN** qualification runs through the machine's normal restricted path and the launched session reports `network mode=mirror`
- **AND** `--hull-mirror` arguments reach the host management command in the same machine

#### Scenario: Mirror mode requested before preparation
- **WHEN** a Windows invocation explicitly selects mirror mode without a compatible protected installation
- **THEN** it returns setup guidance for the Windows entry before application execution

#### Scenario: Managed launch on a new WSL kernel boot
- **WHEN** a managed Windows invocation starts a prepared machine whose current Linux boot has no matching evidence for the selected restricted mode
- **THEN** the guest bootstrap runs the fixed qualification before launching OpenCode, under the same machine session lease
- **AND** if the WSL kernel and all other identity fields still match a reusable report, the bootstrap reuses it

### Requirement: Saved delegation refused
The bootstrap SHALL exit with status 1, before running the managed command, when the release's saved preferences enable Podman delegation, and SHALL ask to rerun setup from Windows, which removes the setting. Saved unrestricted, offline, mirror and provider networking SHALL be accepted.

#### Scenario: Saved delegation
- **WHEN** a release saved delegation, for example because setup ran from a Linux shell in the machine
- **THEN** every launch through the entry exits with status 1 before any Podman command, asking to rerun `<name>.ps1 --hull-setup`

#### Scenario: Saved offline networking
- **WHEN** setup from Windows saved offline networking
- **THEN** the bootstrap runs the managed command

### Requirement: Shared Windows machine start and stop across sessions
The Windows entry SHALL coordinate dedicated Podman Machine startup and shutdown across all sandbox wrappers using kernel-released exclusive per-session file locks under `%LOCALAPPDATA%\hull`. The first active wrapper SHALL start the dedicated machine via `podman.exe`, concurrent sessions across any wrapper SHALL share it, and the last active wrapper to exit SHALL stop it via `podman.exe`. Host-side Podman Machine commands SHALL run without reading launcher stdin.

#### Scenario: Terminal launch with a different default Podman connection
- **WHEN** an operator invokes `--hull-setup`, `--hull-advanced-setup`, `--hull-install` or an ordinary launch from a terminal with `hull` stopped, no conflicting machine running and another Podman connection set as the default
- **THEN** the entry starts `hull` without waiting for a Podman connection-selection response
- **AND** the existing default Podman connection stays selected and caller input is available to the setup questionnaire or WSL session

#### Scenario: Concurrent sessions across wrappers share one running machine
- **WHEN** two sandbox wrapper sessions run concurrently on Windows and the first session exits
- **THEN** the second session shares the running dedicated machine without restarting it
- **AND** the first exit releases its lock and leaves the machine running until the second session exits

#### Scenario: Last exiting wrapper stops the dedicated machine
- **WHEN** the last running sandbox wrapper session on Windows exits
- **THEN** it releases its session lock, observes no remaining active locks, and stops the dedicated Podman Machine via `podman.exe`

#### Scenario: Terminated console window releases its session lock
- **WHEN** a wrapper's PowerShell process is terminated abruptly while another wrapper session is active
- **THEN** Windows closes and releases the terminated process's exclusive lock handle automatically
- **AND** when the remaining wrapper exits, it detects no active locks and stops the dedicated machine

### Requirement: Host-verified Windows NTFS sandbox data directory
Before setup or launch enters WSL, the Windows entry SHALL ensure `%USERPROFILE%\.config\hull` has no reparse-point ancestors, is not a reparse point, is owned by the current user or `Administrators`, and uses an NTFS DACL with inheritance disabled granting access only to the current user SID, `SYSTEM`, and `Administrators`. Only after passing this check SHALL it forward the trusted host sandbox root into WSL for `drvfs` admission.

#### Scenario: New Windows sandbox root created with user-only NTFS ACL
- **WHEN** `%USERPROFILE%\.config\hull` does not yet exist and the operator runs `--hull-setup` or `--hull-install` on Windows
- **THEN** the Windows entry creates the directory with inheritance disabled and an explicit NTFS DACL permitting only the current user SID, `SYSTEM`, and `Administrators`
- **AND** it forwards the trusted host sandbox root into WSL so OpenCode config, state, mirror profiles, preferences, and toolchain recipes persist on the Windows host

#### Scenario: Existing Windows sandbox root with foreign principal or inherited ACL refused
- **WHEN** `%USERPROFILE%\.config\hull` already exists on Windows with inherited permissions or an access rule granting access to a principal outside the current user SID, `SYSTEM`, and `Administrators`
- **THEN** the Windows entry exits with status 1 naming the directory and an explicit repair command before running WSL
- **AND** it does not silently alter existing ACLs on an unsafe directory

#### Scenario: Reparse point in Windows sandbox root path refused
- **WHEN** `%USERPROFILE%\.config\hull` or one of its existing ancestors is an NTFS junction or symbolic link (reparse point)
- **THEN** the Windows entry exits with status 1 naming the link before running WSL

#### Scenario: Trusted host sandbox root forwarded into WSL for setup and ordinary launches
- **WHEN** the Windows sandbox root passes host NTFS ACL and reparse-point checks during setup, install, or ordinary launch
- **THEN** the Windows entry forwards the reserved host-verified sandbox markers into WSL (stripping any caller-supplied `WRAPPER_WINDOWS_*` or `WRAPPER_HOST_*` variables)
- **AND** the WSL side translates the path via `wslpath` and admits `drvfs` privacy only for paths strictly inside that root on a confirmed `drvfs`/`9p` mount

## ADDED Requirements

### Requirement: Entry directory stays outside the writable mounts
A launch through the entry SHALL be refused with status 1 before any engine query when the effective workspace or worktree mount overlaps the entry's directory, `%USERPROFILE%\.config\hull`, or `%LOCALAPPDATA%\hull`, or when any writable state mount overlaps the entry's directory, `%LOCALAPPDATA%\hull`, `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, or another wrapper's subtree under `%USERPROFILE%\.config\hull`. Drive paths SHALL be compared case-insensitively.

#### Scenario: Launch from the checkout
- **WHEN** the user launches the entry from its own checkout directory or a subdirectory
- **THEN** the launch is refused naming the entry's directory

#### Scenario: Saved worktree scope
- **WHEN** setup saved the worktree scope and the checkout is a sibling of the current project
- **THEN** the launch is refused, because the mounted parent contains the checkout

#### Scenario: Sibling without worktree scope
- **WHEN** the checkout is a sibling of the current project and worktree scope is off
- **THEN** the launch proceeds

#### Scenario: Different letter case
- **WHEN** the location is `c:\WORK\OpenCode-Container` and the checkout is `C:\Work\hull-slate`
- **THEN** the launch is refused

#### Scenario: Writable mount reaches shared machine configuration
- **WHEN** the workspace or its worktree parent overlaps `%USERPROFILE%\.config\hull` or `%LOCALAPPDATA%\hull`
- **THEN** the launch is refused before any engine query

#### Scenario: Wrapper state mount reaches control or sibling paths under %USERPROFILE%\.config\hull
- **WHEN** a state mount targets `%USERPROFILE%\.config\hull`, `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, or another wrapper's directory (in any letter case)
- **THEN** the launch is refused before any engine query

## REMOVED Requirements

### Requirement: Entry directory stays outside writable mounts

**Reason**: Its name or one of its scenario titles names an identifier from before the hull rename, and a MODIFIED requirement cannot rename either; the requirement returns under a new name with the renamed content.

**Migration**: None. The added requirement "Entry directory stays outside the writable mounts" keeps the same behavior under the hull names.
