# windows-launcher Specification

## Purpose

Lets Windows users run the sandbox from PowerShell on the local rootless engine
of a Podman machine's WSL distribution, without another distribution and
without the machine's SSH or API connection. Here `<P>` is the profile's
variable prefix, `<name>` the profile name and "the entry" the wrapper's
`<name>.ps1` together with the shared shim it runs.

## Requirements

### Requirement: Ordinary launches run the managed installation in the machine distribution
The entry SHALL run every ordinary launch through the managed installation in
the selected WSL distribution, as the selected user, starting the bootstrap of
that installation's current release. It SHALL use no other WSL distribution and
neither the machine's SSH connection nor its Windows API connection, and SHALL
run no checkout script inside the distribution for an ordinary launch.
Restricted modes SHALL use the distribution's own Unix launch service.

#### Scenario: Another distribution is active
- **WHEN** an Ubuntu distribution is running and the user launches the entry from a project directory
- **THEN** the session starts on the machine distribution's local rootless engine

#### Scenario: Release bootstrap only
- **WHEN** an ordinary launch runs after setup
- **THEN** the distribution executes the bootstrap, the namespace helper and the wrapper from the protected release, not from the Windows checkout
- **AND** the release contains the bootstrap and the helper as protected files

### Requirement: Machine distribution and user selection
The entry SHALL target the dedicated `hull` Podman Machine by default (overrideable via `<P>_WINDOWS_MACHINE`), require `podman.exe` and `wsl.exe`, and resolve the WSL distribution and non-root user via `podman machine inspect`, with `<P>_WSL_DISTRO` and `<P>_WSL_USER` overrides. It SHALL refuse any machine, distro, or user name that does not start with an alphanumeric character, contains `..`, or uses characters outside ASCII letters, digits, `.`, `_`, and `-`.

#### Scenario: Default machine
- **WHEN** neither `<P>_WINDOWS_MACHINE` nor `<P>_WSL_DISTRO` nor `<P>_WSL_USER` is set
- **THEN** the entry targets the dedicated `hull` Podman Machine and resolves its WSL distribution and non-root user from `podman.exe` metadata

#### Scenario: Missing distribution
- **WHEN** the selected dedicated machine is not initialized or its WSL distribution is not registered during an ordinary launch
- **THEN** the entry exits with status 1 naming the machine and `--hull-setup` before running anything in WSL, without initializing a machine

#### Scenario: Missing user
- **WHEN** the selected user does not exist in the distribution
- **THEN** the entry exits with status 1 naming the user and the distribution

#### Scenario: Invalid name
- **WHEN** `<P>_WINDOWS_MACHINE`, `<P>_WSL_DISTRO`, or `<P>_WSL_USER` contains a space, a quote, a leading `-`, or `..`
- **THEN** the entry exits with status 1 before running `podman.exe` or `wsl.exe`

#### Scenario: Missing podman executable
- **WHEN** `podman.exe` is not available on `PATH`
- **THEN** setup, install, and ordinary launches exit with status 1 naming `podman.exe` before running WSL

### Requirement: Machine started by Podman
Setup, install, and ordinary launches SHALL run only in a WSL distribution started by Podman and SHALL refuse to proceed when another Podman Machine (such as `podman-machine-default`) is already running. When the selected dedicated machine exists and is stopped, the entry SHALL acquire a session lock, start it with `podman.exe`, and stop it when the last active wrapper exits. When the distribution runs without the user's runtime directory `/run/user/<uid>`, as after a start by `wsl.exe` alone, setup and the bootstrap SHALL exit with status 1 before any Podman command inside WSL.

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
The entry SHALL locate the installation at `.local/lib/<name>` under the selected user's home or at a validated native Linux distribution path in `<P>_WSL_INSTALLATION` (refusing `..` segments, `/mnt/...` drive paths, and non-native or untrusted directories before executing `bootstrap.sh`). When the installation or its current release is missing, the entry SHALL exit with status 1 naming `<name>.ps1 --hull-setup`, without running setup.

#### Scenario: Machine reset
- **WHEN** the machine was recreated after setup and the user launches the entry
- **THEN** it exits with status 1 asking to rerun `<name>.ps1 --hull-setup`

#### Scenario: Custom installation directory
- **WHEN** setup installed into `/home/user/sandbox` and `<P>_WSL_INSTALLATION=/home/user/sandbox` is set
- **THEN** the launch uses that installation

#### Scenario: Untrusted or drive-backed installation path refused
- **WHEN** `<P>_WSL_INSTALLATION` contains `..`, starts with `/mnt/`, or resolves to a non-native or group/other-writable directory in WSL
- **THEN** the entry exits with status 1 without executing `bootstrap.sh`

### Requirement: Setup from the Windows checkout
The Windows entry SHALL run basic or advanced setup in the selected dedicated machine's WSL distribution from the checkout or installed copy it was invoked from. Before starting the machine for setup, the entry SHALL prepare and verify `%USERPROFILE%\.config\hull` with strict user-only Windows NTFS ACLs, initialize the dedicated machine if absent, collect the host CA trust choice to configure `--import-native-ca` on the machine, persist shared machine settings in `%USERPROFILE%\.config\hull\machine.json`, forward the host-verified sandbox root into WSL setup, and leave WSL CPU, memory, volumes, and `.wslconfig` unchanged. Each setup option SHALL be used alone and SHALL run interactively. Invalid combinations SHALL fail before `podman.exe` or WSL runs. On success the entry SHALL show how to start sessions from a Windows project directory and stop the machine when no other wrapper session is active.

#### Scenario: First setup on Windows
- **WHEN** the dedicated `hull` machine does not exist and the user runs `<name>.ps1 --hull-setup` in an interactive terminal
- **THEN** the entry prepares `%USERPROFILE%\.config\hull` with user-only NTFS ACLs, collects the host CA trust choice, initializes the rootless `hull` machine (with `--import-native-ca` when opted in), saves `%USERPROFILE%\.config\hull\machine.json`, starts the machine, forwards basic setup and the verified sandbox root into its WSL distribution, and stops the machine on exit if no other wrapper session is active

#### Scenario: Advanced setup on Windows
- **WHEN** the user runs `<name>.ps1 --hull-advanced-setup` in an interactive terminal
- **THEN** the entry verifies `%USERPROFILE%\.config\hull`, applies any host CA import choice to the dedicated machine (refusing mutation while another wrapper session is active), leaves WSL VM CPU, memory, and volume mounts untouched, forwards advanced setup and the verified sandbox root, and identifies configurable machine paths as paths inside the distribution

#### Scenario: Setup with other arguments
- **WHEN** either setup option is combined with the other setup option or a session argument without a help request
- **THEN** the entry exits with status 1 and usage guidance without running `podman.exe` or WSL

#### Scenario: Setup from the installed copy
- **WHEN** the user runs either setup option through the installed command
- **THEN** setup copies its inputs from `%LOCALAPPDATA%\Programs\<name>`

### Requirement: Windows entry help
`--hull-help` SHALL take precedence over every other argument. The entry SHALL print the Windows variables `<P>_WINDOWS_MACHINE`, `<P>_WSL_DISTRO`, `<P>_WSL_USER` and `<P>_WSL_INSTALLATION`, the supported modes, both setup options and the install and uninstall options, then the common wrapper help from its checkout or installed copy. Help SHALL create no state, query no engine or machine, run no `wsl.exe`, and never initialize or start a machine. It SHALL exit with status 0 whether or not Podman, WSL or the machine are available.

#### Scenario: Help with a machine
- **WHEN** the user runs `<name>.ps1 --hull-help` while the machine is already running
- **THEN** the output contains the Windows variables (including `<P>_WINDOWS_MACHINE`), `--hull-install` and `--hull-uninstall`, followed by the common wrapper help, and the status is 0

#### Scenario: Help without a machine
- **WHEN** the dedicated machine is not initialized or stopped, or `podman.exe` or `wsl.exe` is unavailable
- **THEN** the Windows part, both setup options and the common wrapper help are printed, no machine is queried, initialized or started, and the status is 0

#### Scenario: Help from the installed copy
- **WHEN** the user runs `<name> --hull-help` from the copy that `--hull-install` created
- **THEN** the common wrapper help comes from that copy

### Requirement: Environment forwarded by name to the distribution
The entry SHALL forward to the launcher in the distribution, with unchanged values: valid `<P>_*` variables except `<P>_WSL_*` and `<P>_WINDOWS_*`; the profile's configuration-directory variable holding a distribution path; its approval-bypass, credential, and `native.forwarded_env` variables; and `<P>_ENV_VARS`. It SHALL forward no other Windows variable, ignore `WSLENV`, block reserved/Podman control names (`CONTAINERS_*`, `PODMAN_*`), and restore the PowerShell environment afterward.

#### Scenario: Launch settings from PowerShell
- **WHEN** `$env:<P>_MEMORY_LIMIT='2g'` is set in PowerShell
- **THEN** the launcher in the distribution receives `<P>_MEMORY_LIMIT=2g`

#### Scenario: Listed variable
- **WHEN** `<P>_ENV_VARS` is `GH_TOKEN` and `GH_TOKEN` is set in PowerShell
- **THEN** the session receives `GH_TOKEN` by name under the launcher's forwarding rules

#### Scenario: Profile-declared forwarded variable
- **WHEN** `agent/profile.json` declares `native.forwarded_env` containing `OPENCODE_` and `$env:OPENCODE_CONFIG_CONTENT` is set in PowerShell
- **THEN** the launcher in the distribution receives `OPENCODE_CONFIG_CONTENT` with its value unchanged

#### Scenario: Name reserved by the distribution
- **WHEN** `<P>_ENV_VARS` lists `PATH`, `CONTAINERS_CONF`, or `PODMAN_CONNECTIONS_CONF`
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
- **WHEN** a Windows variable named `<P>_X:BASH_ENV/u` is set
- **THEN** the entry does not forward it, prints a notice naming it, and `BASH_ENV` does not reach the distribution

#### Scenario: Windows path in the configuration-directory variable
- **WHEN** the profile's configuration-directory variable holds a Windows path, such as one set for the native agent
- **THEN** the entry does not forward it and prints a notice, so the configuration directory saved by setup applies

### Requirement: Empty Windows variables count as unset
The entry SHALL treat a variable with an empty value as unset and SHALL NOT forward it, on both PowerShell versions.

#### Scenario: Empty value in PowerShell 7
- **WHEN** PowerShell 7 holds `<P>_MEMORY_LIMIT` with an empty value
- **THEN** the launcher in the distribution does not receive `<P>_MEMORY_LIMIT`, as with Windows PowerShell 5.1, where assigning an empty value removes the variable

### Requirement: Windows working directory translation
The entry SHALL use PowerShell's current file system location as the launch directory, translated to its drive mount in the distribution. It SHALL refuse with status 1 and a specific message, before any engine query, a location that is not a file system path, a UNC path, a path inside a WSL distribution and a drive not mounted in the distribution.

#### Scenario: Drive path with spaces
- **WHEN** the location is `C:\Work\my project`
- **THEN** the session's working directory is `/mnt/c/Work/my project`

#### Scenario: Network share
- **WHEN** the location is `\\server\share\project`
- **THEN** the entry refuses network paths

#### Scenario: Path inside a WSL distribution
- **WHEN** the location is `\\wsl.localhost\Ubuntu\home\me\project`
- **THEN** the entry refuses it and suggests a project on a Windows drive

#### Scenario: Drive not mounted
- **WHEN** the location is on a mapped network drive that the distribution does not mount
- **THEN** the entry refuses it naming the drive

#### Scenario: Registry location
- **WHEN** the location is `HKCU:\Software`
- **THEN** the entry refuses it as not a file system path

### Requirement: Exit status, terminal and interruption through the entry
The entry SHALL return the launch's exit status. An interactive console SHALL give the session a terminal, and Ctrl+C SHALL reach the session as one interrupt followed by the bounded shutdown. Closing the console window SHALL also end the session with the bounded shutdown, which continues in the distribution after `wsl.exe` has ended.

#### Scenario: Exit status
- **WHEN** the session runs `exit 7`
- **THEN** the entry's exit code is 7

#### Scenario: Interrupt
- **WHEN** the user presses Ctrl+C during an interactive session
- **THEN** the application receives one interrupt and no container of the session remains

#### Scenario: Window closed
- **WHEN** the user closes the console window during a session
- **THEN** no container of the session remains

### Requirement: Pipeline input refused, redirected input unchanged
The entry SHALL refuse PowerShell pipeline input with status 1, because PowerShell alters it. Input redirected at the process level SHALL reach the session unchanged.

#### Scenario: Pipeline input
- **WHEN** the user runs `'text' | .\<name>.ps1 -c cat`
- **THEN** the entry exits with status 1 explaining that pipeline input is unsupported, before running WSL
- **AND** the reason is that Windows PowerShell 5.1 adds a byte order mark and replaces non-ASCII characters, and both versions append a CRLF line ending

#### Scenario: Redirected input
- **WHEN** the user runs `cmd /c "powershell -File <name>.ps1 -c cat < input.bin"`
- **THEN** the session reads the bytes of `input.bin` unchanged, NUL and CR included

### Requirement: Checkout line endings checked before setup
Before running setup or an install, the entry SHALL refuse a checkout whose Bash entry, launcher core or agent launcher part contains a carriage return, with status 1 and a message explaining that the checkout must have LF line endings and how to renormalize it.

#### Scenario: Checkout converted to CRLF
- **WHEN** the checkout was cloned with `core.autocrlf=true` before `.gitattributes` existed
- **THEN** `--hull-setup` exits with status 1 naming the first affected file and the renormalization step

#### Scenario: Install from a CRLF checkout
- **WHEN** the same checkout runs `--hull-install`
- **THEN** the entry exits with status 1 naming the first affected file, before copying anything

### Requirement: Supported PowerShell versions
The entry SHALL run on Windows PowerShell 5.1 and PowerShell 7 with only built-in modules, and SHALL need no administrator rights. Its files SHALL contain only ASCII characters.

#### Scenario: Windows 11 Home default shell
- **WHEN** the entry runs in Windows PowerShell 5.1 with a policy that allows local scripts
- **THEN** setup, help and launches behave as in PowerShell 7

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
- **AND** `<name>.ps1 --hull-help`, which queries no engine, still prints the help without `sudo`

#### Scenario: Environment kept
- **WHEN** a launch forwards `<P>_NETWORK`, a configuration directory and a 30000-character argument
- **THEN** the wrapper receives them unchanged inside the namespaces, and no file of the transport remains

### Requirement: Network modes from setup, without delegation
On Windows the entry SHALL pass `<P>_NETWORK` unset, `unrestricted`, `offline`, `mirror` or, when the profile declares authentication methods, `provider` to the launcher, and SHALL accept `--hull-qualify`. It SHALL exit with status 1, before running WSL, when `<P>_PODMAN` is exactly `1`, with the launcher's message that host Podman delegation was removed and image toolchains replace it. Restricted launches SHALL run the managed bootstrap and per-launch checks.

#### Scenario: Offline session
- **WHEN** setup prepared offline networking in the machine and the user launches the entry from a project directory
- **THEN** the session starts with `network mode=offline` through the machine's launch service and has no network access

#### Scenario: Provider session
- **WHEN** an agent wrapper's setup prepared provider networking in the machine
- **THEN** the session starts with `network mode=provider` and reaches approved provider hosts through CONNECT and active dependency repositories through the read-only mirror

#### Scenario: Restricted mode without a prepared installation
- **WHEN** `$env:<P>_NETWORK='offline'` is set but setup prepared only unrestricted networking
- **THEN** the launch exits with status 1 and the launcher's setup guidance, before any engine query
- **AND** the guidance names `<name>.ps1 --hull-setup` from Windows, not the wrapper path in the distribution

#### Scenario: Qualification
- **WHEN** the user runs `<name>.ps1 --hull-qualify` after an offline setup
- **THEN** the fixed qualification runs in the machine and reports its status

#### Scenario: Delegation requested
- **WHEN** `$env:<P>_PODMAN='1'` is set
- **THEN** the entry exits with status 1 stating that delegation was removed and pointing to image toolchains, and WSL runs nothing

#### Scenario: Session with library images
- **WHEN** the library in the machine holds an image toolchain and the user launches an offline session from Windows
- **THEN** the session has its container engine in the machine and runs the image offline

#### Scenario: Mirror session and qualification
- **WHEN** a wrapper setup in the machine prepares mirror networking and the operator invokes the entry to qualify or launch it
- **THEN** qualification runs through the machine's normal restricted path and the launched session reports `network mode=mirror`
- **AND** `--hull-mirror` arguments reach the host management command in the same machine

#### Scenario: Mirror mode requested before preparation
- **WHEN** a Windows invocation explicitly selects mirror mode without a compatible protected installation
- **THEN** it returns setup guidance for the Windows entry before application execution

#### Scenario: Managed launch on a new WSL kernel boot
- **WHEN** a managed Windows invocation starts a prepared machine whose current Linux boot has no matching evidence for the selected restricted mode
- **THEN** the guest bootstrap runs the fixed qualification before launching the application, under the same machine session lease
- **AND** if the WSL kernel and all other identity fields still match a reusable report, the bootstrap reuses it

### Requirement: Saved delegation refused
The bootstrap SHALL exit with status 1, before running the managed command, when the release's saved preferences enable Podman delegation, and SHALL ask to rerun setup from Windows, which removes the setting. Saved unrestricted, offline, mirror and provider networking SHALL be accepted.

#### Scenario: Saved delegation
- **WHEN** a release saved delegation, for example because setup ran from a Linux session in the machine
- **THEN** every launch through the entry exits with status 1 before any Podman command, asking to rerun `<name>.ps1 --hull-setup`

#### Scenario: Saved offline networking
- **WHEN** setup from Windows saved offline networking
- **THEN** the bootstrap runs the managed command

### Requirement: Windows setup reports WSL machine capacity
Both setup modes SHALL display the online logical CPUs and total memory visible inside the selected running WSL 2 machine. They SHALL explain where to configure `processors` and `memory` globally for WSL 2 and how to restart WSL for the changes to take effect. Setup SHALL read the values without changing WSL settings or invoking a WSL shutdown.

#### Scenario: Either Windows setup reports machine resources
- **WHEN** basic or advanced setup runs in the selected WSL 2 machine
- **THEN** setup reports that machine's guest-visible CPU count and memory with units, separately from the per-sandbox budgets
- **AND** it points to WSL Settings or `%USERPROFILE%\.wslconfig` and explains that the settings apply to all WSL 2 distributions
- **AND** any restart guidance explains that `wsl --shutdown` stops all running WSL distributions

#### Scenario: Resource readings are unavailable
- **WHEN** setup cannot determine one or both guest resource values
- **THEN** it identifies each unavailable value and still shows the WSL configuration guidance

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
Before entering WSL, the Windows entry SHALL verify `%USERPROFILE%\.config\hull` has no reparse points, is owned by the current user or `Administrators`, and uses a non-inherited NTFS DACL allowing only the user SID, `SYSTEM`, and `Administrators`, then forward it for `drvfs` admission (including `shared/acl/` and read-only `shared/.agents`). Guest caches (`~/.cache/hull/{projects,mirror}/`) and scratch roots SHALL stay on native WSL Linux storage, refusing `drvfs`/`9p`.

#### Scenario: New Windows sandbox root created with user-only NTFS ACL
- **WHEN** `%USERPROFILE%\.config\hull` does not yet exist and the operator runs `--hull-setup` or `--hull-install` on Windows
- **THEN** the Windows entry creates the directory with inheritance disabled and an explicit NTFS DACL permitting only the current user SID, `SYSTEM`, and `Administrators`
- **AND** it forwards the trusted host sandbox root into WSL so wrapper config, state, shared directories, mirror profiles, project ACLs, preferences, toolchain recipes, and optional read-only global skills persist on the Windows host

#### Scenario: Existing Windows sandbox root with foreign principal or inherited ACL refused
- **WHEN** `%USERPROFILE%\.config\hull` already exists on Windows with inherited permissions or an access rule granting access to a principal outside the current user SID, `SYSTEM`, and `Administrators` (such as `Users`, `Authenticated Users`, or `Everyone`)
- **THEN** the Windows entry exits with status 1 naming the directory and an explicit repair command before running WSL
- **AND** it does not silently alter existing ACLs on an unsafe directory

#### Scenario: Reparse point in Windows sandbox root path refused
- **WHEN** `%USERPROFILE%\.config\hull` or one of its existing ancestors is a NTFS junction or symbolic link (reparse point)
- **THEN** the Windows entry exits with status 1 naming the link before running WSL

#### Scenario: Trusted host sandbox root forwarded into WSL for setup and ordinary launches
- **WHEN** the Windows sandbox root passes host NTFS ACL and reparse-point checks during setup, install, or ordinary launch
- **THEN** the Windows entry forwards the reserved host-verified sandbox markers into WSL (stripping any caller-supplied `WRAPPER_WINDOWS_*` or `WRAPPER_HOST_*` variables)
- **AND** the WSL side translates the path via `wslpath` and admits `drvfs` privacy only for paths strictly inside that root on a confirmed `drvfs`/`9p` mount

#### Scenario: Read-only global skills admitted on Windows host root
- **WHEN** `$env:<P>_AGENTS_DIR='1'` is set in PowerShell and `%USERPROFILE%\.config\hull\shared\.agents` exists as a non-symlink directory
- **THEN** the Windows entry forwards `<P>_AGENTS_DIR=1` and the guest launcher mounts `<host_root>/shared/.agents` read-only at `/hull-home/.agents`

#### Scenario: Guest cache or scratch redirected onto drvfs refused
- **WHEN** `XDG_CACHE_HOME` or `XDG_STATE_HOME` inside WSL points `~/.cache/hull/projects`, `~/.cache/hull/mirror`, or `~/.local/state/hull/scratch` onto `/mnt/...` (`drvfs`/`9p`)
- **THEN** the guest launcher refuses the launch before container creation naming the non-native storage path

### Requirement: Entry directory stays outside the writable mounts
The entry SHALL refuse a launch with status 1, before any engine query, when the workspace mount, after worktree parent selection from the argument or the saved preference, contains or lies inside the entry's directory, `%USERPROFILE%\.config\hull` or `%LOCALAPPDATA%\hull`. Paths on drive mounts SHALL be compared case-insensitively.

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
- **WHEN** the location is `c:\WORK\Hull-Slate` and the checkout is `C:\Work\hull-slate`
- **THEN** the launch is refused

#### Scenario: Writable mount reaches shared machine configuration
- **WHEN** the workspace or its worktree parent overlaps `%USERPROFILE%\.config\hull` or `%LOCALAPPDATA%\hull`
- **THEN** the launch is refused before any engine query

### Requirement: Windows management command help
The Windows entry SHALL print the detailed help of `--hull-toolchain`, `--hull-mirror`, `--hull-acl`, `--hull-netlog` and `--hull-cache` from its checkout or installed copy when the only argument after the command is `help` or `--help`. It SHALL do so with status 0, without running `wsl.exe`, querying or starting a machine, or creating state.

#### Scenario: Toolchain help with the machine stopped
- **WHEN** the user runs `<name>.ps1 --hull-toolchain help` while the dedicated machine is stopped
- **THEN** the toolchain help is printed, the machine stays stopped and the status is 0

#### Scenario: Cache help with the machine stopped
- **WHEN** the user runs `<name>.ps1 --hull-cache help` or `<name>.ps1 --hull-cache --help` while the dedicated machine is absent or stopped
- **THEN** the cache help is printed, no `wsl.exe` or `podman.exe` command runs, the machine stays untouched, and the status is 0

#### Scenario: Help form with extra arguments
- **WHEN** the user runs `<name>.ps1 --hull-mirror help npm`
- **THEN** the entry does not print local help and handles the arguments as an ordinary management command invocation

### Requirement: Arguments reach the session unchanged
Each argument given to the entry SHALL reach the session application as the same string, in the same order, including empty values, spaces, quotes, backslashes and non-ASCII text. No argument value SHALL appear on the `wsl.exe` command line. Arguments whose encoded form exceeds 32766 characters, the largest value one Windows environment variable carries through WSL on both PowerShell versions, SHALL fail with status 1 before WSL runs. An argument that is a PowerShell array SHALL be refused.

#### Scenario: Quotes and empty values
- **WHEN** the user runs `<name>.ps1 -c 'printf "<%s>" "$@"' x '' 'a "b" c\'`
- **THEN** the session application receives `-c`, the script, `x`, an empty string and `a "b" c\` as separate arguments

#### Scenario: Non-ASCII argument
- **WHEN** an argument contains `è` and an emoji
- **THEN** the session application receives the same UTF-8 text

#### Scenario: Oversized arguments
- **WHEN** the encoded arguments exceed 32766 characters
- **THEN** the entry exits with status 1 naming the limit, and WSL runs nothing

#### Scenario: Unquoted comma
- **WHEN** the user passes `a,b` unquoted, which PowerShell turns into an array
- **THEN** the entry exits with status 1 asking to quote the argument

### Requirement: Machine lease contract on Windows
The Windows machine lease SHALL be a published contract that host tools may join. Its folder SHALL be `%LOCALAPPDATA%\hull\machines\<machine>\`: start and stop transitions hold `lifecycle.lock` open without sharing, and each user of the machine holds its own file in `sessions\` open without sharing, deleted on close, for as long as it uses the machine. Wrappers SHALL treat every such held file as a live user, whichever program holds it.

#### Scenario: Host tool lease keeps the machine running
- **WHEN** a host tool holds its own file in `sessions\` open and the last wrapper session exits
- **THEN** the wrapper releases its own session lock and leaves the dedicated machine running

#### Scenario: Host tool console closed abruptly
- **WHEN** the console of a host tool holding a session lock is closed abruptly, and a wrapper session later exits
- **THEN** the operating system has released the tool's file, and the wrapper stops the dedicated machine when no other session lock is held

#### Scenario: Host tool lease blocks in-place machine changes
- **WHEN** a host tool holds a session lock and advanced setup would toggle the dedicated machine's host CA import
- **THEN** setup refuses as it does for another wrapper session and leaves the machine unchanged

### Requirement: Machine lease documented for host tools on Windows
The Windows guide SHALL document the machine lease for host tools: the folder, the lock files and how they are opened, the steps to join (lifecycle lock, refusal of another running machine, own session lock, start with `podman.exe` when stopped, lifecycle lock released) and to leave (lifecycle lock, own session lock released, stop when no session lock is held), and that `podman.exe machine` commands run with standard input closed.

#### Scenario: Kit author reads the Windows guide
- **WHEN** the author of a toolchain kit that builds a local image reads `docs/windows.md`
- **THEN** it names the lease folder and lock files, the join and leave steps, and the refusals for another running machine and for a missing dedicated machine
- **AND** it states that a lease held by the tool keeps the machine running for the wrappers, and that the last user to leave stops it

### Requirement: Native Windows --hull-version reporting
The Windows shim `launcher/windows/core.ps1` SHALL handle `--hull-version` locally on Windows by reading `VERSION` and printing `<name> <version>` without invoking `wsl.exe` or starting the Podman Machine.

#### Scenario: Report version on Windows without starting WSL
- **WHEN** the operator runs `.\<name>.ps1 --hull-version` or the installed Windows command `<name> --hull-version`
- **THEN** `core.ps1` prints `<name> <version>` and exits 0 without calling `wsl.exe` or `podman.exe`

### Requirement: State mounts stay clear of machine and shared data
The entry SHALL refuse a launch with status 1, before any engine query, when any writable state mount overlaps the entry's directory, `%LOCALAPPDATA%\hull`, `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, `shared/acl/`, `shared/.agents`, or another wrapper's subtree under `%USERPROFILE%\.config\hull`. Paths on drive mounts SHALL be compared case-insensitively.

#### Scenario: Wrapper state mount reaches control or sibling paths under %USERPROFILE%\.config\hull
- **WHEN** a writable state mount targets `%USERPROFILE%\.config\hull`, `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, `shared/acl/`, `shared/.agents`, or another wrapper's directory (in any letter case)
- **THEN** the launch is refused before any engine query
