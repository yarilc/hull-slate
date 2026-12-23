# macos-launcher Specification

## Purpose

Run managed sandbox setup and sessions from Apple Silicon by entering an explicitly selected rootless Podman Machine and using the qualified Linux guest launcher.

## Requirements

### Requirement: Local machine selection
The macOS entry SHALL target the shared dedicated `hull` Podman Machine by default, or the local machine explicitly named by `<P>_MACOS_MACHINE`. Setup and session entry SHALL verify rootless Linux `aarch64` operation and SHALL refuse to start or modify any machine when another Podman Machine (such as `podman-machine-default`) is already running. Ordinary launches SHALL NOT initialize or recreate a missing machine, and help SHALL work without Podman or a running machine.

#### Scenario: Explicit machine
- **WHEN** the default Podman connection points elsewhere and the operator selects another local Podman Machine with `<P>_MACOS_MACHINE`
- **THEN** setup and launch stay bound to the selected machine and its non-root user

#### Scenario: Machine is unavailable or ineligible
- **WHEN** an ordinary launch targets a missing or rootful machine or an unsupported host or guest architecture
- **THEN** the entry reports the failed prerequisite (directing a missing machine to `--hull-setup`) before changing installation state, preparing images or starting a session
- **AND** it does not create, reconfigure or substitute a machine

#### Scenario: Another Podman Machine is running
- **WHEN** another Podman Machine such as `podman-machine-default` is already running during setup or launch
- **THEN** the entry exits with status 1 naming the conflicting machine and asking the operator to stop it
- **AND** it does not stop or modify the conflicting machine

#### Scenario: Help on a fresh Mac
- **WHEN** the operator invokes help without Podman, a running machine or installed release
- **THEN** the entry describes requirements, the default dedicated `hull` machine, `<P>_MACOS_MACHINE`, `<P>_MACOS_INSTALL_DIR` and both setup commands, followed by the common wrapper help of its checkout or installed copy
- **AND** it does not query, initialize or start a machine or create state

#### Scenario: Management command help on the Mac
- **WHEN** the operator runs `--hull-toolchain help`, `--hull-mirror help`, `--hull-acl help`, `--hull-netlog help` or `--hull-cache help`, or the same with `--help`, from the checkout or the managed Mac command
- **THEN** the entry prints that command's detailed help from its checkout or installed copy with status 0
- **AND** it does not query, initialize or start a machine or create state

### Requirement: Protected managed installation in the guest
The macOS entry SHALL run setup and launches as the guest non-root user on the guest-local Podman engine. Releases, `setup.json`, egress assets, images, toolchains, guest caches (`~/.cache/hull/{projects,mirror}/`), and scratch (`~/.local/state/hull/scratch/`) SHALL stay on native guest storage. Wrapper state, `preferences.json`, shared dirs, mirrors, ACLs, recipes, and optional `.agents` SHALL default to host `~/.config/hull/`. Setup guidance SHALL name the Mac entry.

#### Scenario: First setup and ordinary launch
- **WHEN** an eligible machine has no managed release and the operator runs `--hull-setup` from its checkout
- **THEN** the entry reaches guided setup, the accepted release is installed in native guest storage, and wrapper configuration/state defaults to `~/.config/hull/<wrapper>/config`
- **AND** ordinary invocation uses that release from other projects and reports setup guidance if the release is missing

#### Scenario: Machine recreation preserves host sandbox data
- **WHEN** the dedicated `hull` Podman Machine is removed and recreated by rerunning `--hull-setup` on the Mac
- **THEN** wrapper configuration/state under `~/.config/hull/<wrapper>/`, shared directories, mirror profiles under `~/.config/hull/shared/mirrors/`, project ACLs under `~/.config/hull/shared/acl/`, optional global skills under `~/.config/hull/shared/.agents`, portable `preferences.json`, and saved toolchain recipes under `~/.config/hull/shared/toolchains/` remain intact on the Mac
- **AND** guest project caches, trusted mirror cache (`~/.cache/hull/mirror/`), and scratch directories are recreated clean inside the new machine
- **AND** setup seeds defaults from `preferences.json` and offers to restore missing saved toolchains

#### Scenario: Advanced setup from a checkout
- **WHEN** the operator invokes `--hull-advanced-setup` alone in an interactive terminal
- **THEN** the selected guest runs the advanced questionnaire using the same staged setup inputs as basic setup
- **AND** the prompts distinguish guest paths from Mac paths

#### Scenario: Setup option combined with another argument
- **WHEN** either setup option is combined with another setup or session argument without a help request
- **THEN** the entry rejects the invocation before contacting the machine

#### Scenario: Interrupted update or declined setup
- **WHEN** a refresh fails, is cancelled or is declined before activation
- **THEN** a previously working release stays selectable and the launcher reports the result

#### Scenario: Guest service unavailable
- **WHEN** the saved restricted mode cannot use a verified guest-local rootless Unix service
- **THEN** ordinary launch fails with setup guidance and starts no session
- **AND** no host Podman socket or forwarded engine endpoint reaches the session

#### Scenario: Setup guidance names the macOS entry
- **WHEN** a launch from the macOS entry stops with setup guidance, for example because a restricted mode has no protected installation or a state directory has no container label on an SELinux guest
- **THEN** the guidance names the wrapper's `--hull-setup` from its checkout on the Mac
- **AND** it names neither the release path in the guest nor the guest's managed launcher
- **AND** a label refusal says to run its `chcon` command inside the machine

### Requirement: Workspace mapping and entry protection
The macOS entry SHALL map the canonical project at the same absolute guest path (honoring worktree scope) while excluding protected guest assets, launch/machine control files, `~/.config/hull`, and session locks from workspace binds. Writable state binds under `~/.config/hull` SHALL exclude `machine.json`, `preferences.json`, `shared/{mirrors,toolchains,acl,.agents}`, and siblings. Share-probe files SHALL be removed before session start.

#### Scenario: Shared project and Git worktree
- **WHEN** setup or launch runs from a shared project path containing spaces or Unicode and the required worktree parent is also shared
- **THEN** the guest receives the corresponding directory and the session retains the requested Git worktree access
- **AND** ordinary writes in the project are visible on the Mac and keep caller ownership

#### Scenario: Unsupported or ambiguous workspace
- **WHEN** the requested workspace or its worktree parent is outside a mapped share, resolves ambiguously or is read-only
- **THEN** launch fails with workspace guidance before session creation

#### Scenario: Writable mount reaches the entry or control files
- **WHEN** any workspace bind would expose the host entry, an entry alias or its writable ancestor, machine connection state, `~/.config/hull`, shared session-lock state, or protected guest assets, or when a writable state bind would expose `machine.json`, `preferences.json`, `shared/mirrors/`, `shared/toolchains/`, `shared/acl/`, `shared/.agents`, or another wrapper's directory
- **THEN** the entry or guest launcher refuses the launch, including when overlap is reached through a path alias or case-folded spelling

#### Scenario: Share probe removed before agent starts
- **WHEN** the macOS entry verifies a workspace share using a `.hull-macos-share-<token>` probe file
- **THEN** the guest removes the probe file immediately after verifying the mount, before launching the agent container
- **AND** the running session does not see an active `.hull-macos-share-*` file in the workspace root

### Requirement: Transparent terminal and argument transfer
The macOS entry SHALL preserve the managed launcher's arguments, stdin, stdout, stderr, terminal selection, signals and exit status across the guest transport. Only `--hull-*` options SHALL be the entry's own; every other argument, including a bare `--help`, SHALL reach the session command as on the Linux and Windows entries.

#### Scenario: Pipeline with literal arguments
- **WHEN** the operator pipes input and supplies empty arguments, quotes, whitespace, Unicode or metacharacters
- **THEN** the guest sees the exact arguments and stdin bytes, with separate stdout and stderr and no allocated pseudo-terminal
- **AND** the wrapper returns the session exit status

#### Scenario: Interactive setup or session
- **WHEN** stdin and stdout are terminals
- **THEN** the operator can interact with prompts and the running session and receives terminal resize and interrupt behavior

#### Scenario: Interrupted or disconnected transport
- **WHEN** the operator interrupts launch or the transport disconnects
- **THEN** owned launch resources are cleaned up under the shared lifecycle contract

#### Scenario: Bare --help reaches the session command
- **WHEN** the operator runs `<name> --help` from the macOS entry
- **THEN** the entry does not print the wrapper help and the guest request carries `--help` unchanged to the session command
- **AND** `<name> --hull-help` remains the way to print the wrapper help

### Requirement: Bounded environment forwarding
The macOS entry SHALL forward only wrapper settings, profile `native.forwarded_env` entries, and contract-permitted names, blocking shell, loader, temp-dir, and Podman control variables (`SHELLOPTS`, `BASHOPTS`, `PS4`, `CDPATH`, `GLOBIGNORE`, `CONTAINERS_*`, `PODMAN_*`, `TMPDIR`, `LD_*`, `DYLD_*`) on both host and guest sides. Credentials SHALL travel privately without appearing in command arguments, workspace files, or diagnostics.

#### Scenario: Approved variables and reserved names
- **WHEN** the operator configures a supported credential, a variable matching `native.forwarded_env`, or an explicitly listed variable alongside guest transport variables
- **THEN** the guest wrapper receives only eligible overrides and continues to apply the selected mode's credential rules
- **AND** the session receives no SSH agent forwarding, connection identity material or host Podman control socket

#### Scenario: Shell and Podman hijack variables blocked
- **WHEN** `<P>_ENV_VARS` lists `SHELLOPTS`, `PS4`, `CONTAINERS_CONF`, or `TMPDIR` on macOS
- **THEN** neither the macOS entry nor the guest launcher forwards those variables into the guest session or `podman` environment

### Requirement: macOS validation instructions
`README.md` (Quick Start) and the linked `docs/macos.md` guide SHALL describe Apple Silicon rootless Podman Machine (`libkrun`) prerequisites, Homebrew installation, wrapper-managed provisioning and automatic start/stop of the dedicated `hull` machine (with default 4 CPUs, 8 GiB memory, 100 GiB disk, `/Users` and `/Volumes` mounts, and CPU and memory choices in both setup modes), conflict handling when `podman-machine-default` is running, preliminary `~/.local/bin` PATH setup in `~/.zshrc`, protected guest installation, the `~/.config/hull/` host persistence layout and machine recovery workflow (including `--hull-toolchain restore`), the managed Mac command, network modes, and validation checks, stating that mount root directories must deny group write.

#### Scenario: Working session has no Apple Silicon machine
- **WHEN** synthetic launcher tests and Linux or Windows regressions run without the target macOS host
- **THEN** the validation record distinguishes that evidence from pending real terminal, shared filesystem, restricted mode, mirror and nested systemd checks

#### Scenario: Homebrew installation and default machine volumes
- **WHEN** an operator follows the macOS Quick Start in `README.md` or `docs/macos.md`
- **THEN** the instructions recommend installing Podman with `brew update && brew install podman` rather than the desktop/app installer
- **AND** they explain that `--hull-setup` initializes and manages the dedicated `hull` machine automatically with `/Users` and `/Volumes` mounted (without editing `~/.config/containers/containers.conf`), plus adding `~/.local/bin` to `~/.zshrc` before running `--hull-setup`

#### Scenario: Workspace on an external Mac volume
- **WHEN** an operator prepares a Podman Machine for a checkout or projects on an external volume or custom mount set
- **THEN** `docs/macos.md` explains that `/Users` and `/Volumes` are mounted by default and how `--hull-advanced-setup` offers extra machine volumes and disk size
- **AND** it distinguishes a read/write share for the operator from group write permissions on the Mac
- **AND** it explains that machine control paths, `~/.config/hull`, and their ancestors are rejected if writable by the group or by others

#### Scenario: Machine CPU and memory guidance
- **WHEN** an operator reads the machine sizing instructions
- **THEN** the documentation distinguishes the shared VM capacity from the per-sandbox limits and explains how both setup modes ask for CPU and memory
- **AND** it describes manual removal, the loss of guest-resident data, and rerunning setup to choose different CPU or memory

#### Scenario: Operator reads how to start sessions on the Mac
- **WHEN** an operator reads the macOS Quick Start in `README.md` and `docs/macos.md`
- **THEN** they show sessions started with the managed command from a shared project, automatic machine start/stop across concurrent sessions, stopping `podman-machine-default` if it is running, how to add `~/.local/bin` to `~/.zshrc`, where the installed copy and `~/.config/hull/` host data live, and how to remove the command and copy by hand

#### Scenario: Operator reads host persistence and machine recovery guidance
- **WHEN** an operator reads `docs/macos.md`
- **THEN** it documents the `~/.config/hull/` layout (per-wrapper `config/`, `state/`, `preferences.json`, and `shared/` mirrors, toolchains, and shared directories), what stays inside the guest machine, and how recreating the dedicated machine preserves host data and restores toolchains via `--hull-toolchain restore` or the post-setup prompt

### Requirement: Managed command on the Mac
After setup from the macOS entry activates the guest release, the entry SHALL install a private copy of the setup inputs on the Mac and a managed command `~/.local/bin/<name>` that runs it. The setup plan SHALL list the command before applying in either workflow. An unrelated file at that path SHALL stop setup before the guest is contacted. Shell startup files SHALL stay unchanged, and a failed setup SHALL keep the previous command and copy.

#### Scenario: First setup on a Mac
- **WHEN** the operator runs `--hull-setup` from a checkout and the guest setup completes
- **THEN** the Mac has `~/.local/lib/<name>/current` pointing at a private copy of the setup inputs, and an executable `~/.local/bin/<name>` marked as managed by setup
- **AND** the setup plan listed the command before applying, and the last step names it
- **AND** running the command from a shared project starts a session through the installed copy, also after the checkout is moved or removed

#### Scenario: Command directory not on PATH
- **WHEN** setup completes and `~/.local/bin` is not on the Mac `PATH`
- **THEN** the entry prints the `export PATH="$HOME/.local/bin:$PATH"` line and says to add it to `~/.zshrc`
- **AND** it changes no shell startup file

#### Scenario: Unrelated file at the command path
- **WHEN** `~/.local/bin/<name>` exists, or is a symlink, and is not the managed command
- **THEN** setup stops before contacting the guest, names the path and changes nothing

#### Scenario: Setup fails, is declined or is interrupted
- **WHEN** the guest setup exits with a failure, the operator declines consent or interrupts setup
- **THEN** no copy, `current` link or command changes on the Mac

#### Scenario: Update from a newer checkout
- **WHEN** setup runs again from a newer checkout and completes
- **THEN** a new private copy is installed and `current` moves to it atomically, while the command stays the same
- **AND** setup run from the installed copy keeps the current copy

#### Scenario: Mac installation fails after guest activation
- **WHEN** the guest release was activated but the Mac copy or command cannot be written
- **THEN** the entry exits non-zero, says that the guest is updated but the macOS command is not, and keeps the previous command and copy

#### Scenario: Installed copy and command are protected
- **WHEN** a launch would make the installed copy, its `current` link or the command reachable through a writable bind
- **THEN** the entry refuses the launch, as for the checkout entry

### Requirement: Dedicated macOS machine provisioning in setup
During `--hull-setup` or `--hull-advanced-setup`, the macOS entry SHALL initialize the dedicated rootless machine if absent, persist shared settings in `~/.config/hull/machine.json`, and configure `/Users:/Users`, `/Volumes:/Volumes`, and host CA import before guest setup starts. Both modes SHALL ask for CPU and memory, offering inspected values for an existing machine and saved values or first-run defaults for a missing machine. Advanced setup SHALL also offer disk size and extra volumes.

#### Scenario: First basic setup initializes the dedicated machine
- **GIVEN** the dedicated `hull` machine and its saved settings are absent
- **WHEN** the operator runs `--hull-setup` in an interactive terminal
- **THEN** the entry asks for CPU and memory with defaults of 4 CPUs and 8 GiB capped for host RAM, and asks whether to import the macOS host CA certificates
- **AND** it initializes the rootless `hull` machine with the selected CPU and memory, 100 GiB disk, the baseline `/Users:/Users` and `/Volumes:/Volumes` mounts, and `--import-native-ca` when opted in
- **AND** it saves the machine configuration in `~/.config/hull/machine.json` before starting the machine and running guest setup

#### Scenario: First advanced setup initializes the dedicated machine
- **GIVEN** the dedicated `hull` machine and its saved settings are absent
- **WHEN** the operator runs `--hull-advanced-setup` in an interactive terminal
- **THEN** the entry offers the same CPU and memory defaults as basic setup alongside the advanced machine choices
- **AND** it initializes the rootless machine with the selected settings, saves them, and runs advanced guest setup

#### Scenario: Home directory outside /Users and /Volumes
- **WHEN** the operator's `$HOME` lies outside `/Users` and `/Volumes` during machine initialization
- **THEN** setup also mounts `~/.config/hull` at the same absolute path inside the machine
- **AND** when `$HOME` is already under `/Users`, no overlapping nested mount is added

#### Scenario: Existing machine keeps its sizing
- **WHEN** the operator accepts the inspected CPU and memory values in either setup mode
- **THEN** the entry proceeds with the remaining setup steps using that machine

#### Scenario: Existing machine requires manual replacement to resize
- **WHEN** the operator chooses a CPU or memory value different from the inspected value in either setup mode
- **THEN** the entry reports the change, tells the operator to stop the selected machine if running, remove it manually, and rerun the same setup command
- **AND** it warns that removal deletes guest-resident data and exits with a nonzero status before performing any machine lifecycle action, saving the new settings, or starting guest setup

#### Scenario: Advanced setup updates in-place machine resources
- **WHEN** the operator changes host CA import in advanced setup, the resource choices match the existing machine, and no other sandbox wrapper session is active
- **THEN** the entry applies the CA setting to the stopped dedicated machine, updates `~/.config/hull/machine.json`, starts the machine, and runs the requested guest setup
- **AND** if another sandbox wrapper session is active, the entry stops with an actionable busy message without mutating the machine

#### Scenario: Advanced setup confirms recreation for disk or volume changes
- **WHEN** the operator changes disk size or machine volume mounts in `--hull-advanced-setup` on `libkrun` with CPU and memory matching the inspected values
- **THEN** the entry explains that applying those changes recreates the dedicated machine and removes guest-resident installations and state, and requires explicit confirmation while no other wrapper session is active
- **AND** on confirmation it removes and recreates the machine with the new settings, clears stale `known_hosts` for that machine, and saves `~/.config/hull/machine.json`
- **AND** if the operator declines confirmation, the existing machine and configuration stay unchanged

#### Scenario: Recreating a lost dedicated machine from saved configuration
- **WHEN** `~/.config/hull/machine.json` exists, the dedicated machine was removed, and the operator runs `--hull-setup`
- **THEN** the entry offers the saved CPU and memory values, recreates the dedicated machine using the answers and remaining saved settings, clears stale `known_hosts` for that machine, and proceeds with guest setup

### Requirement: Shared macOS machine start and stop across sessions
The macOS entry SHALL coordinate dedicated Podman Machine startup and shutdown across all sandbox wrappers using kernel-released per-session host locks. The first active wrapper SHALL start the dedicated machine when stopped, concurrent sessions across any wrapper SHALL share the running machine without restarting it, and the last active wrapper to exit SHALL stop the dedicated machine. Host-side Podman Machine commands SHALL run without reading launcher stdin.

#### Scenario: First wrapper starts a stopped dedicated machine
- **WHEN** the dedicated `hull` machine exists and is stopped and an operator launches any sandbox wrapper
- **THEN** the entry acquires a session lock, starts the dedicated machine, runs the guest session, releases its lock on exit, and stops the machine when no other wrapper lock remains

#### Scenario: Terminal launch with a different default Podman connection
- **WHEN** an operator starts setup or a session from a terminal with `hull` stopped, no conflicting machine running and another Podman connection set as the default
- **THEN** the entry starts `hull` without waiting for a Podman connection-selection response
- **AND** the existing default Podman connection stays selected and terminal input is available to guest setup or the session

#### Scenario: Concurrent sessions across wrappers share one running machine
- **WHEN** two sandbox wrapper sessions run concurrently against the dedicated machine and the first session exits
- **THEN** the second session shares the running machine without restarting it
- **AND** the first exit releases its lock and leaves the machine running until the second session exits

#### Scenario: Crashed session does not block shutdown
- **WHEN** a wrapper process terminates abruptly while another wrapper session is active
- **THEN** the operating system releases the crashed process's lock automatically
- **AND** when the remaining wrapper exits, it detects no live session locks and stops the dedicated machine

### Requirement: Managed macOS bootstrap qualifies a new guest boot
The managed macOS launcher SHALL hold its machine session lease from guest startup through any required restricted qualification and application execution. Qualification SHALL use the verified guest engine and the active protected release.

#### Scenario: First cold launch after mirror setup
- **WHEN** mirror setup succeeds, the dedicated machine stops, and the next invocation starts it with a new boot ID
- **THEN** the launch qualifies the new boot and enters the mirror sandbox in that invocation
- **AND** the machine follows the existing last-session shutdown rule

#### Scenario: Qualification runs before application input is read
- **WHEN** a managed restricted launch needs new evidence and the caller supplies terminal or piped input
- **THEN** qualification uses its own fixed fixture input and the application receives the original input after the gate succeeds

### Requirement: Host data directory handoff on macOS
The macOS entry SHALL verify `~/.config/hull` is caller-owned, non-symlink, and `0700`, forwarding it to the guest. The guest SHALL verify it lies on writable `virtiofs`, admit writable state mounts only inside wrapper/shared subtrees (excluding `shared/acl` and `shared/.agents`) with `0700`, admit `shared/.agents` strictly read-only under `<P>_AGENTS_DIR=1`, and require native guest storage for guest project cache, trusted mirror cache, and scratch roots.

#### Scenario: Host sandbox root forwarded and verified on virtiofs
- **WHEN** the macOS entry runs `--hull-setup`, `--hull-advanced-setup`, or an ordinary launch
- **THEN** it verifies `~/.config/hull` on the Mac and forwards its absolute path to the guest in the private launch payload
- **AND** the guest launcher verifies the path resides on a writable `virtiofs` share before admitting host-backed wrapper state mounts

#### Scenario: Unsafe host sandbox root permissions refused on macOS
- **WHEN** `~/.config/hull` on the Mac is a symlink, belongs to another user, or grants group/other permissions
- **THEN** the macOS entry stops before contacting the guest with a path-specific error and does not modify existing permissions

#### Scenario: Cross-wrapper or control path overlap under ~/.config/hull refused
- **WHEN** a macOS launch or setup attempts to mount `~/.config/hull`, `~/.config/hull/machine.json`, `shared/mirrors/`, `shared/toolchains/`, `shared/acl/`, `shared/.agents`, `preferences.json`, or another wrapper's directory as writable state
- **THEN** the guest launcher refuses the launch before container creation

#### Scenario: Read-only global skills admitted under ~/.config/hull
- **WHEN** `<P>_AGENTS_DIR=1` is forwarded on macOS and `~/.config/hull/shared/.agents` exists and is accessible
- **THEN** the guest launcher mounts `~/.config/hull/shared/.agents` read-only at `/hull-home/.agents`

#### Scenario: Guest cache or scratch redirected onto virtiofs refused
- **WHEN** `XDG_CACHE_HOME` or `XDG_STATE_HOME` inside the guest points `~/.cache/hull/projects`, `~/.cache/hull/mirror`, or `~/.local/state/hull/scratch` onto a `virtiofs` host share
- **THEN** the guest launcher refuses the launch before container creation naming the non-native storage path

### Requirement: Machine lease contract on macOS
The macOS machine lease SHALL be a published contract that host tools may join. Its directory SHALL be `~/.local/state/hull/machines/<machine>/`: start and stop transitions hold an exclusive `flock` on `lifecycle.lock`, and each user of the machine holds an exclusive `flock` on its own private file in `sessions/` for as long as it uses the machine. Wrappers SHALL treat every held session lock as a live user, whichever program holds it.

#### Scenario: Host tool lease keeps the machine running
- **WHEN** a host tool holds an exclusive `flock` on its own file in `sessions/` and the last wrapper session exits
- **THEN** the wrapper removes its own session lock and leaves the dedicated machine running

#### Scenario: Host tool ends without removing its lock
- **WHEN** a host tool process ends while its file in `sessions/` remains, and a wrapper session later exits
- **THEN** the wrapper removes the unlocked file as stale and stops the dedicated machine when no other session lock is held

#### Scenario: Host tool lease blocks machine changes in setup
- **WHEN** a host tool holds a session lock and setup would change the dedicated machine's host CA import, or recreate it for a disk or volume change
- **THEN** setup refuses as it does for another wrapper session and leaves the machine unchanged

### Requirement: Machine lease documented for host tools on macOS
The macOS guide SHALL document the machine lease for host tools: the directory with its private `0700` modes, the lock files, the steps to join (lifecycle lock, refusal of another running machine, own session lock, start when stopped, lifecycle lock released) and to leave (lifecycle lock, own session lock removed, stop when no session lock is held), and that `podman machine` commands run with standard input closed.

#### Scenario: Kit author reads the macOS guide
- **WHEN** the author of a toolchain kit that builds a local image reads `docs/macos.md`
- **THEN** it names the lease directory and lock files, the join and leave steps, and the refusals for another running machine and for a missing dedicated machine
- **AND** it states that a lease held by the tool keeps the machine running for the wrappers, and that the last user to leave stops it

### Requirement: Native macOS --hull-version reporting
The macOS entry `launcher/macos/entry.py` SHALL handle `--hull-version` locally on macOS by reading `VERSION` and printing `<name> <version>` without initializing, starting, or querying the Podman Machine.

#### Scenario: Report version on macOS without a running Podman Machine
- **WHEN** the operator runs `<name>.sh --hull-version` or `~/.local/bin/<name> --hull-version` on macOS
- **THEN** `entry.py` prints `<name> <version>` and exits 0 without invoking `podman` or starting the `hull` machine
