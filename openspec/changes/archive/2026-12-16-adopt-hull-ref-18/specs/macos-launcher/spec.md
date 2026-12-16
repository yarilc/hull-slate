# Spec Delta

## MODIFIED Requirements

### Requirement: Host data directory handoff on macOS
The macOS entry SHALL verify `~/.config/hull` is caller-owned, non-symlink, and `0700`, forwarding it to the guest. The guest SHALL verify it lies on writable `virtiofs`, admit writable state mounts only inside wrapper/shared subtrees (excluding `shared/acl` and `shared/.agents`) with `0700`, admit `shared/.agents` strictly read-only under `HULL_SLATE_AGENTS_DIR=1`, and require native guest storage for guest project cache, trusted mirror cache, and scratch roots.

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
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` is forwarded on macOS and `~/.config/hull/shared/.agents` exists and is accessible
- **THEN** the guest launcher mounts `~/.config/hull/shared/.agents` read-only at `/hull-home/.agents`

#### Scenario: Guest cache or scratch redirected onto virtiofs refused
- **WHEN** `XDG_CACHE_HOME` or `XDG_STATE_HOME` inside the guest points `~/.cache/hull/projects`, `~/.cache/hull/mirror`, or `~/.local/state/hull/scratch` onto a `virtiofs` host share
- **THEN** the guest launcher refuses the launch before container creation naming the non-native storage path

### Requirement: Local machine selection
The macOS entry SHALL target the shared dedicated `hull` Podman Machine by default, or the local machine explicitly named by `HULL_SLATE_MACOS_MACHINE`. Setup and session entry SHALL verify rootless Linux `aarch64` operation and SHALL refuse to start or modify any machine when another Podman Machine (such as `podman-machine-default`) is already running. Ordinary launches SHALL NOT initialize or recreate a missing machine, and help SHALL work without Podman or a running machine.

#### Scenario: Explicit machine
- **WHEN** the default Podman connection points elsewhere and the operator selects another local Podman Machine with `HULL_SLATE_MACOS_MACHINE`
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
- **THEN** the entry describes requirements, the default dedicated `hull` machine, `HULL_SLATE_MACOS_MACHINE`, `HULL_SLATE_MACOS_INSTALL_DIR` and both setup commands, followed by the common wrapper help of its checkout or installed copy
- **AND** it does not query, initialize or start a machine or create state

#### Scenario: Management command help on the Mac
- **WHEN** the operator runs `--hull-toolchain help`, `--hull-mirror help`, `--hull-acl help`, `--hull-netlog help` or `--hull-cache help`, or the same with `--help`, from the checkout or the managed Mac command
- **THEN** the entry prints that command's detailed help from its checkout or installed copy with status 0
- **AND** it does not query, initialize or start a machine or create state

### Requirement: Protected managed installation in the guest
The macOS entry SHALL run setup and launches as the guest non-root user on its verified rootless engine. Releases, guest settings, images, toolchains, guest caches (`~/.cache/hull/{projects,mirror}/`) and scratch (`~/.local/state/hull/scratch/`) SHALL reside on native guest storage. OpenCode state, preferences, shared directories, mirror profiles, project ACLs, toolchain recipes and optional global skills SHALL default to the verified host sandbox root. Setup guidance SHALL name the macOS entry.

#### Scenario: First setup and ordinary launch
- **WHEN** an eligible machine has no managed release and the operator runs `--hull-setup` from the OpenCode checkout
- **THEN** the entry reaches guided setup, the accepted release is installed in native guest storage, and wrapper configuration/state defaults to `~/.config/hull/hull-slate/config`
- **AND** ordinary invocation uses that release from other projects and reports setup guidance if the release is missing

#### Scenario: Machine recreation preserves host sandbox data
- **WHEN** the dedicated `hull` Podman Machine is removed and recreated by rerunning `--hull-setup` on the Mac
- **THEN** wrapper configuration/state under `~/.config/hull/hull-slate/`, shared directories, mirror profiles under `~/.config/hull/shared/mirrors/`, project ACLs under `~/.config/hull/shared/acl/`, optional global skills under `~/.config/hull/shared/.agents`, portable `preferences.json`, and saved toolchain recipes under `~/.config/hull/shared/toolchains/` remain intact on the Mac
- **AND** guest project caches (including the OpenCode `.cache/opencode` guest cache), trusted mirror cache (`~/.cache/hull/mirror/`), and scratch directories are recreated clean inside the new machine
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
The macOS entry SHALL map the physical workspace and optional worktree parent to identical guest paths on an existing share. The workspace bind SHALL exclude protected guest assets, launch and machine control paths, the host sandbox root and session locks. Writable state binds SHALL stay within their allowed wrapper or shared subtree, away from `machine.json`, `preferences.json`, `shared/{mirrors,toolchains,acl,.agents}` and siblings. Share-probe files SHALL be removed before session start.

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
