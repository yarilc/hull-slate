# Spec Delta

## MODIFIED Requirements

### Requirement: Ephemeral home disables image copy-up
When a session mounts an ephemeral `/hull-home` in shared-state or read-only-state mode, the mount SHALL bind a freshly created empty per-session guest scratch directory so the ephemeral home starts completely empty, inherits no image-layer files, caches, or root-owned directories, and never triggers image copy-up below nested state mounts.

#### Scenario: Ephemeral home does not copy image-layer files
- **WHEN** a session starts in shared-state or read-only-state mode with a guest-scratch ephemeral `/hull-home` and a nested mount below `$AGENT_HOME` (such as `$AGENT_HOME/.config/<dir>`)
- **THEN** `/hull-home` starts completely empty with no image-layer files or root-owned caches
- **AND** intermediate mount-point directories created inside that scratch directory are owned by the mapped caller and removed when the session ends

### Requirement: Launch inputs on SELinux hosts
On an enforcing SELinux engine the wrapper SHALL check the labels of mounted wrapper-owned directories before creating a session and fail closed without relabeling when one lacks a container label. It SHALL preserve operator workspace labels, use verified private read-only copies of release files, apply `:Z` to agent-exclusive guest scratch binds (`/hull-home`, `/hull-scratch`, `scratch_dirs`), and give new session, project cache and trusted mirror cache directories `container_file_t:s0`.

#### Scenario: Guard from a release that containers cannot map
- **WHEN** SELinux is enforcing and the release lives where confined containers cannot map or read its files
- **THEN** the session runs a staged copy of the guard whose digest matches the verified guard, with staged copies of the resolver configuration and, in mirror and provider modes, of the relay modules
- **AND** the release files keep their labels and the copies are removed with the session

#### Scenario: Existing directory without a container label
- **WHEN** SELinux is enabled and an existing state directory, toolchain library, toolchain state directory, project cache directory, or trusted mirror cache directory (`~/.cache/hull/mirror`) that the launch mounts has neither the shared container label nor a fixed filesystem context
- **THEN** the launch stops before creating the container, names the directory and directs the operator to rerun setup or to label that directory
- **AND** the launch does not relabel the directory

#### Scenario: Directory created by the launch
- **WHEN** SELinux is enabled and the launch creates a new state directory, toolchain library, project cache directory, or trusted mirror cache directory
- **THEN** it gives that new empty directory the shared container label (`container_file_t:s0`) before mounting it

#### Scenario: Per-session scratch directories receive private container isolation on SELinux
- **WHEN** SELinux is enforcing and a session starts with guest scratch `/hull-home` and `/hull-scratch`
- **THEN** those agent-exclusive scratch bind mounts receive private per-container SELinux MCS labels (`:Z`) while the shared proxy/agent egress session directory and trusted mirror cache keep the shared `container_file_t:s0` label

#### Scenario: Session directory on an SELinux engine
- **WHEN** SELinux is enforcing and a launch creates its private session directory, in the egress runtime directory or the scratch directory
- **THEN** the new empty directory gets the shared container label before any session file is created in it
- **AND** the egress proxy can read its configuration and write its transport and logs, and the agent and the session container engine can read the session files mounted into them
- **AND** a failure to label it stops the launch before any container is created

#### Scenario: Host CA bundle on an SELinux engine
- **WHEN** SELinux is enforcing and a launch runs with host CA trust enabled for a custom bundle file in the operator's home directory
- **THEN** the launch writes a private `0400` copy of the bundle into the labeled session directory and mounts that copy read-only into the agent container (and into the session container engine when active)
- **AND** confined containers read the staged bundle without relabeling the operator's original file, and the staged copy is removed at shutdown

#### Scenario: Image build with host CA bundle on an SELinux engine
- **WHEN** SELinux is enforcing and `--hull-build`, an on-demand build, or setup's guard-toolchain build runs with host CA trust enabled
- **THEN** the build creates a private temporary stage directory, gives the empty directory the shared container label before writing the `0400` bundle copy, passes the staged copy as `id=build-ca`, and removes the stage directory afterwards
- **AND** a failure to label the stage directory stops the build before invoking `podman build` and removes the stage directory

#### Scenario: Engine without SELinux
- **WHEN** the verified engine reports SELinux disabled
- **THEN** no label check or labeling takes place, and launches still mount staged release copies and staged host CA copies

#### Scenario: Operator workspace
- **WHEN** the operator's workspace has a label that confined containers cannot use
- **THEN** the launch neither labels nor checks it, and the engine reports any denial

### Requirement: Private persistent state preflight
Before image operations the wrapper SHALL privately create missing OpenCode config/data/state directories at the selected native or verified desktop paths, physically resolve each, and verify caller ownership, read/write/traverse access, and no group/other permission bits. It MUST reject insecure existing paths without chmod/chown or credential copying. Creation MUST NOT change the caller's umask.

#### Scenario: Missing directories
- **WHEN** one or more writable OpenCode XDG directories do not exist
- **THEN** they are created with private permissions under a scoped creation umask and validated before image inspection or building
- **AND** no host `.cache/opencode` directory is created or mounted

#### Scenario: Existing state fails validation
- **WHEN** a resolved directory is inaccessible, belongs to another user, has group/other permissions, is a broken symlink, or is not a directory
- **THEN** startup stops before image operations with a path-specific diagnostic
- **AND** existing permissions, ownership, and credentials remain unchanged

### Requirement: Consistent effective HOME and XDG layout
Sessions SHALL use `HOME=/hull-home` with the four XDG bases below it. Without `HULL_SLATE_STATE_DIR`, `/hull-home` SHALL be per-session guest scratch with the caller's validated OpenCode config, data and state directories (native or verified desktop paths) mounted at fixed paths; host `XDG_*_HOME` SHALL NOT relocate them. `.cache/opencode` SHALL use guest cache and `.local/share/opencode/log` guest scratch. Other host HOME content MUST NOT become writable or be mounted implicitly.

#### Scenario: Default layout with host state
- **WHEN** a native Linux session starts without `HULL_SLATE_STATE_DIR`
- **THEN** `HOME` is `/hull-home`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` are `/hull-home/.config`, `/hull-home/.local/share`, `/hull-home/.cache` and `/hull-home/.local/state`
- **AND** the caller's fixed host OpenCode directories are mounted read/write at the `opencode` subdirectory of the configuration, data and state bases
- **AND** `/hull-home/.cache/opencode` is an executable bind from the project's guest cache that persists across the project's sessions, and `/hull-home/.local/share/opencode/log` is per-session guest scratch
- **AND** files written elsewhere below `/hull-home` do not survive the session

#### Scenario: Nonstandard HOME and symlinked XDG base
- **WHEN** the native Linux HOME is nonstandard and a fixed host OpenCode directory resolves through a symlink
- **THEN** the physical validated OpenCode directories are mounted at the fixed destinations under `/hull-home`

#### Scenario: Host XDG variables are set
- **WHEN** the native Linux host sets `XDG_CONFIG_HOME=/srv/config` and `XDG_DATA_HOME=/srv/data`
- **THEN** the session still mounts `~/.config/opencode`, `~/.local/share/opencode` and `~/.local/state/opencode` below the caller's home, and nothing below `/srv` is created or mounted

#### Scenario: Configuration directory override
- **WHEN** `HULL_SLATE_CONFIG_DIR` names a private absolute directory
- **THEN** that directory is validated like the other state and mounted at `/hull-home/.config/opencode`, while the data and state directories keep their fixed paths
- **AND** a relative value fails before engine queries, naming the variable

#### Scenario: Session names the effective configuration directory
- **WHEN** any session starts, with or without a host `HULL_SLATE_CONFIG_DIR`
- **THEN** the session has `HULL_SLATE_CONFIG_DIR=/hull-home/.config/opencode` and the host value is not forwarded

#### Scenario: Shared state under the verified desktop root
- **WHEN** a managed macOS or Windows session uses shared state and a verified host sandbox root
- **THEN** the default configuration source is `<host_root>/hull-slate/config` and the OpenCode data and state directories come from their existing XDG-relative paths under `<host_root>/shared`
- **AND** the mount destinations retain the OpenCode XDG paths under `/hull-home`, and `.cache/opencode` comes from guest cache inside the machine, never from `<host_root>`

### Requirement: Physical bind paths and integration boundaries
The wrapper SHALL preserve physical absolute workspace and state bind sources, support spaces and commas without argument splitting, and start in the original physical working directory. Only the workspace, the three host OpenCode directories (configuration, data and state), and explicitly enabled service socket SHALL be host-writable. Opted-in `.agents` and `/etc/opencode` mounts MUST be read-only.

#### Scenario: Paths contain delimiters
- **WHEN** workspace, XDG, opted-in integration, or reported socket paths contain spaces or commas
- **THEN** the intended complete paths are mounted with the specified access mode

#### Scenario: Optional integrations
- **WHEN** integration directories are opted in and exist
- **THEN** they are mounted read-only at their intended destinations
- **AND** the host home, `.claude`, SSH/AWS/Docker directories, global Git configuration, and Podman configuration are not implicitly mounted

### Requirement: Explicit ephemeral storage
The root filesystem SHALL remain read-only. Automatic read-only tmpfs provisioning SHALL add no writable path beyond the explicit temporary and device mounts. `/tmp`, `/var/tmp` and `/run` MUST have explicit tmpfs mounts with size limits and nosuid/nodev; the shared-state home SHALL be guest scratch. `/tmp` and `/var/tmp` SHALL have mode 1777; `/run` SHALL NOT be writable by the session user. `/tmp` and the home MUST remain executable for OpenTUI, because the profile declares executable temporary storage.

#### Scenario: Effective mount flags
- **WHEN** a real session inspects its mounts
- **THEN** `/tmp` is executable, nosuid/nodev, mode 1777, and limited to 128 MiB
- **AND** `/var/tmp` is noexec, nosuid/nodev, mode 1777, and limited to 64 MiB
- **AND** `/run` is noexec, nosuid/nodev, limited to 32 MiB and not writable by the session user
- **AND** in shared-state mode `/hull-home` is an executable, nosuid/nodev per-session guest scratch directory, not a tmpfs
- **AND** `/hull-scratch` is executable and `/hull-cache` is noexec

#### Scenario: Temporary lifetime and renderer startup
- **WHEN** files are written to temporary mounts and the session ends
- **THEN** a subsequent session does not retain those files
- **AND** interactive OpenTUI startup can extract and load its shared library from `/tmp`

### Requirement: Optional integrations require exact opt-in
The shared core SHALL mount `$HOME/.agents` (or `<host_root>/shared/.agents`) at `/hull-home/.agents` with `ro,nosuid,nodev` only for exact `HULL_SLATE_AGENTS_DIR=1`; the agent part SHALL mount `/etc/opencode` read-only only for exact `HULL_SLATE_SYSTEM_CONFIG=1`. Any other value, including empty, `true` or `yes`, SHALL leave the directory unmounted. An opt-in whose directory does not exist SHALL stop with status 1 and name the variable and the path, before any engine query or state creation.

#### Scenario: Integration directories exist without opt-in
- **WHEN** `$HOME/.agents` and `/etc/opencode` exist and neither variable is set
- **THEN** neither directory is mounted

#### Scenario: Exact opt-in
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` and `HULL_SLATE_SYSTEM_CONFIG=1` are set and both directories exist
- **THEN** both are mounted read-only from their physical sources, at `/hull-home/.agents` (`ro,nosuid,nodev`) and `/etc/opencode`
- **AND** a write attempt inside the session fails

#### Scenario: Non-exact opt-in value
- **WHEN** either variable is set to a value other than `1`
- **THEN** the corresponding directory is not mounted and startup continues

#### Scenario: Opt-in for a missing directory
- **WHEN** `HULL_SLATE_AGENTS_DIR=1` is set and `$HOME/.agents` does not exist
- **THEN** the wrapper exits with status 1, printing `HULL_SLATE_AGENTS_DIR=1 requires an existing directory:` followed by the path
- **AND** no engine query, state directory or image operation occurs

### Requirement: Isolated persistent state option
`HULL_SLATE_STATE_DIR` SHALL select a private host directory mounted read/write as the persistent `/hull-home`, replacing the shared state, or with `HULL_SLATE_READONLY_STATE` read-only below an ephemeral home. The wrapper SHALL check it lexically (absolute, no colon, CR or LF) before engine queries, then create and validate it like shared state before image operations, without repairing permissions or importing credentials. Every child the launcher uses below it, and the CA mount parent, SHALL be resolved before creation, SHALL stay inside it and SHALL be private. It SHALL NOT overlap the workspace mount and SHALL conflict with a nonempty `HULL_SLATE_CONFIG_DIR`; an empty value selects shared state.

#### Scenario: Isolated state selected
- **WHEN** `HULL_SLATE_STATE_DIR` names a missing absolute directory
- **THEN** the directory and its `.config/opencode`, `.local/share/opencode` and `.local/state/opencode` subdirectories are created privately and the directory is mounted at `/hull-home`
- **AND** `/hull-home/.npm`, `/hull-home/.cache` and the executable `/hull-home/.cache/opencode` come from the project's guest cache for that state scope, and `/hull-home/.local/share/opencode/log` from per-session guest scratch, never from the state directory
- **AND** the host XDG OpenCode directories are not mounted

#### Scenario: Insecure or overlapping state directory
- **WHEN** the selected directory is relative, belongs to another user, has group or other permissions, or equals, contains or lies inside the workspace mount
- **THEN** the wrapper exits with status 1 before any image operation and changes nothing, naming the variable for a relative or overlapping value and the directory for an ownership or permission refusal
- **AND** a relative or overlapping path fails before any engine query

#### Scenario: Escaping or shared child
- **WHEN** `.config/opencode` or another child in the isolated home is a symlink leaving it, or grants group or other permissions
- **THEN** the wrapper exits with status 1 naming the path before any image operation

#### Scenario: State persists
- **WHEN** a file is written below `/hull-home` in one session with the same state directory
- **THEN** the next session with that directory sees it

#### Scenario: Isolated state with a configuration override
- **WHEN** both `HULL_SLATE_STATE_DIR` and a nonempty `HULL_SLATE_CONFIG_DIR` are set
- **THEN** the wrapper exits with status 1 naming both variables, before any engine query or state creation

#### Scenario: Empty value selects shared state
- **WHEN** `HULL_SLATE_STATE_DIR` is set to an empty value
- **THEN** the session uses the shared state layout, as with an unset variable

#### Scenario: Engine query fails
- **WHEN** a missing isolated state directory is selected and the engine query fails
- **THEN** the wrapper exits without creating the directory

#### Scenario: Default isolated state under the verified desktop root
- **WHEN** managed macOS or Windows setup selects isolated state with the default path
- **THEN** setup resolves it as `<host_root>/hull-slate/state` and the launcher applies the existing private-child and workspace-overlap checks

### Requirement: Engine-provided device mounts allow pseudo-terminals
Every OpenCode and shell container SHALL keep automatic read-only tmpfs provisioning enabled and SHALL NOT mount its own `/dev` or `devpts`, so that the engine provides `/dev` and a `devpts` that allows pseudo-terminals. It SHALL mask `/dev/shm` with an empty read-only tmpfs. Automatic provisioning SHALL add no writable path beyond the explicit temporary mounts and the engine's `/dev`. When a session joins its container engine's network namespace, Podman's read-only bind-mount of host `/sys` SHALL be documented without weakening the network namespace boundary.

#### Scenario: Terminal attaches on an engine that mounts /dev read-only
- **WHEN** an interactive session starts with a terminal on Podman 5 with crun 1.27
- **THEN** the terminal attaches and OpenCode starts without any host configuration change
- **AND** `/dev/pts` is present and `/dev/shm` is read-only and empty

#### Scenario: Pseudo-terminals are available to tools
- **WHEN** a process inside the session opens a pseudo-terminal, as an interactive tool run by OpenCode or in the shell does
- **THEN** the allocation succeeds through `/dev/ptmx` and returns a terminal under `/dev/pts`

#### Scenario: Device masks stay empty and read-only
- **WHEN** a process inside the session lists or writes `/dev/shm` or `/run/secrets`
- **THEN** both are empty and the write fails

#### Scenario: Temporary mounts keep their OpenCode policy
- **WHEN** a session starts
- **THEN** `/tmp` keeps its executable 128 MiB policy for OpenTUI, `/var/tmp` its `noexec` 64 MiB policy and `/run` its `noexec` 32 MiB policy
- **AND** no writable `/var/log` tmpfs or writable `/dev/shm` is introduced by automatic provisioning

### Requirement: Read-only persistent state
With `HULL_SLATE_READONLY_STATE` enabled (`1`, `true` or `yes`, any case), the configuration, data and state directories (shared or isolated) SHALL be mounted read-only below the ephemeral home after physical-path, read and traverse checks, with `.cache/opencode` on fresh scratch. This mode SHALL NOT create state, require write permission or copy credentials. The isolated home itself SHALL NOT be mounted, and the read-only directories SHALL NOT be writable inputs of restricted preparation.

#### Scenario: Readable state without write access
- **WHEN** read-only state is enabled and every state source is readable and traversable
- **THEN** startup accepts them without writable-state ownership or privacy requirements, and session writes to each mount fail

#### Scenario: Missing read-only state
- **WHEN** read-only state is enabled but a state source is absent or unreadable
- **THEN** startup fails before image operations and does not create or modify the source

#### Scenario: Invalid switch value
- **WHEN** `HULL_SLATE_READONLY_STATE` is set to a value such as `2`
- **THEN** the wrapper exits with status 1 naming the variable before engine queries

#### Scenario: Guest cache and log under read-only state
- **WHEN** a read-only-state session writes to `/hull-home/.cache/opencode` and to an existing `/hull-home/.local/share/opencode/log`
- **THEN** both writes land on per-session guest scratch, the host directories stay unchanged, and the next session starts with an empty `.cache/opencode`
