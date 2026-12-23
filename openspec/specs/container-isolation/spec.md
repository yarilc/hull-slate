# container-isolation Specification

## Purpose

Define the outer container's filesystem and authority boundaries and require evidence that distinguishes container isolation from native agent approvals and internal sandbox execution.

## Requirements

### Requirement: Other agents' state is never mounted
The wrapper SHALL NOT mount another agent's configuration or state directory, or any path below it, into a session. No setting SHALL change this.

#### Scenario: Another agent's state exists on the host
- **WHEN** another agent's state directory exists on the host and a session starts
- **THEN** the generated engine arguments contain no mount whose source or destination lies in that directory
- **AND** the directory does not exist inside the session

### Requirement: Resource budgets are verified, not assumed
Before starting the application, each launch SHALL inspect the created agent container and require each cgroup-enforced budget to equal its selected value and each budget whose controller is not delegated to have no cgroup limit. Setup smoke and restricted qualification SHALL verify the effective cgroup v2 limits inside the agent container in the same way. A mismatch SHALL stop startup or setup with an actionable diagnostic, without a retry using weaker limits.

#### Scenario: Engine ignores a budget
- **WHEN** the created container reports no limit or a different limit for a budget whose controller the engine delegates
- **THEN** the wrapper removes only its own container and exits non-zero before the application starts
- **AND** the diagnostic names rootless cgroup v2 controller delegation

#### Scenario: Effective limits are measured
- **WHEN** setup smoke or the restricted qualification probe runs inside the agent container
- **THEN** it reads the container's cgroup v2 `memory.max`, `pids.max` and `cpu.max` for every cgroup-enforced budget and requires them to match the selected budgets
- **AND** for every budget whose controller is not delegated it requires the controller interface to be absent or unlimited

#### Scenario: Budgets do not bound persistent storage
- **WHEN** the operator reads `docs/security.md` (linked from `README.md`) or wrapper help
- **THEN** it states that the budgets and tmpfs sizes do not limit workspace or state storage growth

### Requirement: Engine default secrets mount is masked
Every agent container, every provider proxy and every qualification gate container SHALL be created with an empty read-only tmpfs at `/run/secrets`, so that an engine default mount there (such as RHEL subscription secrets from `mounts.conf`) is neither visible nor writable. The sandbox SHALL NOT require host configuration changes to achieve this.

#### Scenario: Host with a default secrets mount
- **WHEN** the engine's `mounts.conf` maps `/usr/share/rhel/secrets` to `/run/secrets`
- **THEN** the agent container has exactly one mount at `/run/secrets`, an empty tmpfs mounted read-only
- **AND** no host subscription file is readable inside the container

#### Scenario: Host without a default secrets mount
- **WHEN** the engine adds no mount at `/run/secrets`
- **THEN** the agent container still has the empty read-only tmpfs there, and the session behaves as before

### Requirement: Engine-provided device mounts allow pseudo-terminals
Every agent container SHALL keep automatic read-only tmpfs provisioning enabled and SHALL NOT mount its own `/dev` or `devpts`, so that the engine provides `/dev` and a `devpts` that allows pseudo-terminals. It SHALL mask `/dev/shm` with an empty read-only tmpfs. Automatic provisioning SHALL add no writable path beyond the explicit temporary mounts and the engine's `/dev`.

#### Scenario: Terminal attaches on an engine that mounts /dev read-only
- **WHEN** an interactive session starts with a terminal on Podman 5 with crun 1.27
- **THEN** the terminal attaches and the session starts without any host configuration change
- **AND** `/dev/pts` is present and `/dev/shm` is read-only and empty

#### Scenario: Pseudo-terminals are available to tools
- **WHEN** a process inside the session opens a pseudo-terminal, as an interactive tool run in the session does
- **THEN** the allocation succeeds through `/dev/ptmx` and returns a terminal under `/dev/pts`

#### Scenario: Device masks stay empty and read-only
- **WHEN** a process inside the session lists or writes `/dev/shm` or `/run/secrets`
- **THEN** both are empty and the write fails

### Requirement: Only the systemd cgroup manager delegates controllers
A reported cgroup v2 controller SHALL count as delegated only when the verified rootless engine also reports the `systemd` cgroup manager. With `cgroupfs` or any other manager, no controller SHALL count as delegated, whatever the engine reports. An unverifiable cgroup manager response SHALL stop startup before image operations.

#### Scenario: cgroupfs engine reporting every controller
- **WHEN** a session starts on a rootless engine with the `cgroupfs` manager that reports `cpu`, `memory` and `pids`
- **THEN** the container is created without memory, CPU or cgroup process limits
- **AND** the session prints notices that the memory and CPU budgets are not enforced, naming the `cgroupfs` cgroup manager
- **AND** the process budget follows the process rlimit fallback

#### Scenario: systemd engine
- **WHEN** a session starts on a rootless engine with the `systemd` manager that reports `cpu`, `memory` and `pids`
- **THEN** the memory, CPU and cgroup process limits are applied as before

#### Scenario: Unverifiable cgroup manager
- **WHEN** the engine's cgroup manager response is empty, malformed or has more than one record
- **THEN** the wrapper exits non-zero before image operations or container creation

### Requirement: Process budget falls back to the process rlimit
When the verified engine does not delegate the `pids` controller and the engine host counts the process rlimit per container, the agent container's first process SHALL set its soft and hard process rlimit to the selected process budget before the container's program runs. The engine SHALL apply no process rlimit for the budget: one applied at creation counts every container of the user. Otherwise the process budget SHALL stay unenforced. Memory and CPU SHALL have no fallback.

#### Scenario: Process controller missing on a per-container host
- **WHEN** a session starts with the default budgets on an engine delegating `cpu` and `memory` but not `pids`, on a host that counts the process rlimit per container
- **THEN** the container's first process sets a soft and hard process rlimit of 1024 before the application, or the guard in restricted modes, runs
- **AND** the container is created without a cgroup process limit and without a process rlimit requested from the engine
- **AND** the memory and CPU limits are applied as before

#### Scenario: Process controller delegated
- **WHEN** the engine delegates the `pids` controller
- **THEN** the process budget is enforced only by the cgroup process limit
- **AND** the wrapper sets no process rlimit

#### Scenario: Per-container counting not established
- **WHEN** the engine does not delegate `pids` and the host is not known to count the process rlimit per container
- **THEN** the wrapper requests neither a cgroup process limit nor a process rlimit for the container
- **AND** the session continues with a notice that names the unenforced process budget and why the fallback was not applied

#### Scenario: Memory controller missing
- **WHEN** the engine does not delegate the `memory` controller
- **THEN** the memory budget stays unenforced and no substitute memory limit is set

#### Scenario: The session cannot raise its process rlimit
- **WHEN** a process in a session on the fallback tries to raise its soft or hard process rlimit above the selected budget
- **THEN** the attempt fails, because the session has no capabilities and no-new-privileges is set

#### Scenario: Concurrent sessions have independent limits
- **WHEN** two sessions on the fallback run at the same time and the first holds processes up to its limit
- **THEN** the second session can still create processes up to its own limit

#### Scenario: Other containers do not consume the session's budget
- **WHEN** other containers of the same user, such as proxies, engines or their nested containers, together hold more processes than the session's budget
- **THEN** the session starts, and can create processes up to its own budget

#### Scenario: The limit cannot be set
- **WHEN** the container's first process cannot set the process rlimit to the selected budget
- **THEN** the container stops before the application or the guard runs, and the launch exits non-zero

### Requirement: Process rlimit fallback is verified
When the process budget uses the rlimit fallback, each launch SHALL require the created agent container to start with the step that sets the selected budget, and to carry no process rlimit requested by the wrapper. Setup smoke and restricted qualification SHALL measure the effective limit inside the agent container. A mismatch SHALL stop startup or setup with an actionable diagnostic, without a retry using weaker limits.

#### Scenario: Engine drops the process rlimit
- **WHEN** the created container does not start with the step that sets the selected budget, for example because the engine dropped or replaced its entry command, or the step sets another value, or the container carries a process rlimit requested by the wrapper
- **THEN** the wrapper removes only its own container and exits non-zero before the application starts
- **AND** the diagnostic names the process rlimit fallback

#### Scenario: Effective rlimit is measured
- **WHEN** setup smoke or the restricted qualification probe runs inside an agent container on the fallback
- **THEN** it reads the effective soft and hard process rlimit and requires both to equal the selected budget
- **AND** it requires the cgroup process interface to be absent or unlimited

### Requirement: Launch inputs on SELinux hosts
Restricted launches SHALL mount staged release files with `:Z`, and host CA trust SHALL stage a `0400` copy from a labeled directory. On SELinux engines, launches SHALL apply `:Z` to agent-exclusive scratch binds (`/hull-home`, `/hull-scratch`, `scratch_dirs`), label newly created session, project cache, and trusted mirror cache directories with `container_file_t:s0`, and fail closed without relabeling when any mounted existing wrapper-owned directory lacks a container label.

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

### Requirement: Ephemeral home disables image copy-up
When a session mounts an ephemeral `/hull-home` in shared-state or read-only-state mode, the mount SHALL bind a freshly created empty per-session guest scratch directory so the ephemeral home starts completely empty, inherits no image-layer files, caches, or root-owned directories, and never triggers image copy-up below nested state mounts.

#### Scenario: Ephemeral home does not copy image-layer files
- **WHEN** a session starts in shared-state or read-only-state mode with a guest-scratch ephemeral `/hull-home` and a nested mount below `$AGENT_HOME` (such as `$AGENT_HOME/.config/<dir>`)
- **THEN** `/hull-home` starts completely empty with no image-layer files or root-owned caches
- **AND** intermediate mount-point directories created inside that scratch directory are owned by the mapped caller and removed when the session ends

### Requirement: Agent containers drop all capabilities and privilege gains
Every agent container SHALL drop all Linux capabilities and enable container-level no-new-privileges, in all network modes and when the session has a container engine. The wrapper SHALL NOT add a capability back to resolve an incompatibility. A tool that needs a capability SHALL be documented as unsupported.

#### Scenario: Unrestricted session starts
- **WHEN** an explicitly unrestricted session starts with shared or isolated state
- **THEN** its container has zero inheritable, permitted, effective, bounding and ambient capabilities and no-new-privileges set
- **AND** The session application and Git run with caller-owned persistence

#### Scenario: Engine client works without capabilities
- **WHEN** a session with a container engine runs `podman info` and creates a child container through its `CONTAINER_HOST`
- **THEN** the client succeeds without capabilities in the agent container
- **AND** the documentation states the engine container's own hardening exceptions

#### Scenario: Incompatible tool is documented, not re-privileged
- **WHEN** a tool inside the session fails only because capabilities or privilege gains are unavailable
- **THEN** the wrapper adds no capability and does not disable no-new-privileges
- **AND** the limitation is recorded in the validation record

### Requirement: Agent containers have explicit resource budgets
Every agent container SHALL be created with a memory limit, a CPU limit and a process limit for each budget whose cgroup v2 controller (`memory`, `cpu`, `pids`) the verified rootless engine delegates. The defaults are 6 GiB memory, 4 CPUs and 1024 processes. `HULL_SLATE_MEMORY_LIMIT`, `HULL_SLATE_CPU_LIMIT` and `HULL_SLATE_PIDS_LIMIT` SHALL override them. No value SHALL disable a budget; only a missing controller leaves it unenforced.

#### Scenario: Default budgets
- **WHEN** a session starts with none of the budget variables set on an engine delegating the `cpu`, `memory` and `pids` controllers
- **THEN** the container is created with 6 GiB memory, 4 CPUs and 1024 processes

#### Scenario: Operator overrides budgets
- **WHEN** the operator sets `HULL_SLATE_MEMORY_LIMIT=8g`, `HULL_SLATE_CPU_LIMIT=1.5` and `HULL_SLATE_PIDS_LIMIT=1024` on an engine delegating all three controllers
- **THEN** the container is created with exactly those limits

#### Scenario: Invalid or unbounded budget value
- **WHEN** a budget variable is empty-but-set with whitespace, zero, negative, `-1`, `max`, non-numeric, or has an unsupported unit
- **THEN** the wrapper exits with status 1 and names the variable before any engine query, state creation or image operation

#### Scenario: Controller not delegated
- **WHEN** the verified engine does not delegate the `cpu` controller
- **THEN** the container is created without a CPU limit, while the memory and process limits are still applied when their controllers are delegated
- **AND** the session continues and prints a notice naming the unenforced CPU budget and why it is unenforced

### Requirement: Ephemeral constrained temporary storage
Sessions SHALL provide `tmpfs` mounts with `rw,nosuid,nodev,noexec` at `/tmp` (128 MiB, mode `1777`), `/var/tmp` (64 MiB, mode `1777`), and `/run` (32 MiB), leaving `hull-egress-guard` unchanged. Shared and read-only modes SHALL back ephemeral `/hull-home` on empty guest scratch (`noexec`). Every session SHALL mount executable `/hull-scratch` and `noexec` `/hull-cache`. `native.exec_tmp` drops `noexec` only from `/tmp` and ephemeral `/hull-home`.

#### Scenario: Temporary file lifecycle
- **WHEN** a session writes temporary files in `/tmp`, `/var/tmp`, `/hull-scratch`, and ephemeral `/hull-home`, and a new container starts after its removal
- **THEN** all four paths accept caller writes and the previous files are absent
- **AND** `/tmp` (128 MiB), `/var/tmp` (64 MiB), and `/run` (32 MiB) remain `tmpfs` with `nosuid,nodev,noexec` (unless `exec_tmp` drops `noexec` on `/tmp`)

#### Scenario: Temporary mounts are explicit
- **WHEN** a session is created in shared or isolated state mode
- **THEN** `/tmp`, `/run`, `/var/tmp`, `/dev/shm`, `/hull-scratch`, and `/hull-cache` are explicitly provisioned, and `/dev` with its `devpts` is left to the engine
- **AND** no writable `/var/log` tmpfs or writable `/dev/shm` is introduced by automatic read-only provisioning

#### Scenario: Execution restrictions apply to both temporary directories
- **WHEN** a session without `native.exec_tmp` attempts to execute a copied executable directly from `/tmp`, `/var/tmp`, ephemeral `/hull-home`, or `/hull-cache`
- **THEN** the mount policy prevents direct execution from those directories
- **AND** ordinary temporary file writes remain possible

#### Scenario: Dedicated executable scratch and noexec cache
- **WHEN** a session writes and runs a compiled binary under `/hull-scratch` and attempts to execute a binary under `/hull-cache`
- **THEN** execution succeeds in `/hull-scratch` (on an executable native guest filesystem) and is denied in `/hull-cache`
- **AND** `hull-egress-guard` continues granting Landlock `MAKE_SOCK` exclusively to `/tmp`, `/run`, and `/var/tmp` `tmpfs`

#### Scenario: Profile declares executable temporary storage
- **WHEN** a profile sets `native.exec_tmp` to true
- **THEN** `/tmp` and the guest-backed ephemeral `/hull-home` allow execution while `/var/tmp`, `/run`, and `/hull-cache` keep `noexec`

### Requirement: Evidence-based isolation documentation
Documentation SHALL distinguish internal sandboxing, filesystem isolation, network egress enforcement, and socket authority. A validation record SHALL identify environment and versions and label checks as passed, failed, or unavailable. A sandboxed tool operation and its expected output SHALL be verified before claiming internal sandbox compatibility; executable availability or exit status alone SHALL NOT establish it.

#### Scenario: Synthetic runtime checks
- **WHEN** automated boundary checks run
- **THEN** they use synthetic state without real credentials and check external sentinels, ownership, state persistence, and temporary storage

#### Scenario: Sandbox operation unavailable or unsuccessful
- **WHEN** an internal sandbox check cannot run or fails to produce the expected result
- **THEN** the validation record reports unavailable or failed rather than passed, even if `bwrap` probes succeed or the command exits zero

#### Scenario: User reviews access boundaries
- **WHEN** the user reads `README.md` and the linked `docs/security.md` guide
- **THEN** they explain shared-state write access, parent/worktree expansion, and absence of host Podman socket access, and identify offline enforcement, explicit unrestricted networking, and which modes the wrapper supports

### Requirement: Host Git configuration is never mounted
The wrapper SHALL NOT mount the caller's `~/.gitconfig` or any other host Git configuration file, and a setting naming one SHALL have no effect. A repository's Git identity SHALL come from its own `.git/config` in the workspace.

#### Scenario: Host Git configuration exists
- **WHEN** a session starts and the host has `~/.gitconfig`
- **THEN** the generated engine arguments contain no mount of it, and `/hull-home/.gitconfig` does not exist in the session

#### Scenario: Repository identity stays in the workspace
- **WHEN** a repository declares a Git identity in its `.git/config`
- **THEN** Git inside the session reads that identity from the workspace

### Requirement: Read-only system and caller identity
Sessions SHALL use a read-only container root, `--userns=keep-id`, and the caller's UID/GID. Writable persistent binds SHALL be limited to the selected workspace and state mode. No Podman socket SHALL be mounted into a session. The host CA exception SHALL remain a read-only single-file mount governed by `host-ca-trust`.

#### Scenario: Ordinary session boundaries
- **WHEN** a session writes to its workspace and attempts to change `/usr`
- **THEN** workspace files belong to the caller and the system write fails
- **AND** a host sentinel outside all selected mounts is inaccessible, also through containers started by the session's container engine

#### Scenario: Worktree expansion
- **WHEN** `--hull-git-worktree` selects the immediate physical parent
- **THEN** the entire selected parent is writable as specified by `workspace-mounts`, with no additional inferred Git mounts

### Requirement: Restricted containers have no capabilities or privilege gains
Offline/provider session containers and session egress proxy containers SHALL drop all Linux capabilities and enable container-level no-new-privileges. Required hardening SHALL preserve caller identity, standard OCI seccomp, active host security policy and existing mount restrictions. Failure to apply it SHALL stop startup without a weaker retry.

#### Scenario: Restricted agent starts in either state mode
- **WHEN** an offline session starts with shared or isolated state
- **THEN** its container drops all capabilities and enables no-new-privileges before the bootstrap executes
- **AND** caller-owned persistence, guard enforcement and allowed local IPC continue to work

#### Scenario: Provider proxy starts without capabilities
- **WHEN** the shared session helper starts a session proxy for a profile that declares authentication methods, as the shared tests do with the fixture profile
- **THEN** it has no capabilities and cannot gain privileges across execution
- **AND** its caller-owned transport socket, protected configuration, readiness identity and bounded diagnostic writes remain usable

#### Scenario: Engine or host policy rejects hardening
- **WHEN** required hardening cannot be applied or prevents a required startup operation
- **THEN** startup fails with an actionable diagnostic and removes only owned resources
- **AND** it adds no capabilities, disables no security policy and never retries unrestricted

#### Scenario: Unrestricted behavior is preserved
- **WHEN** the operator explicitly selects unrestricted networking
- **THEN** the agent container receives the same capability, no-new-privileges and resource-budget settings as restricted sessions
- **AND** no egress proxy, guard or network restriction is added to that session

### Requirement: Shell options do not weaken the network boundary
A session container engine SHALL NOT widen the session's network boundary, independently of state mode, worktree scope and any option or command passed to the wrapper. A leftover exact `HULL_SLATE_PODMAN=1` SHALL stop startup in every mode. Any approval preference SHALL affect only the application's own approvals.

#### Scenario: Delegation combinations in either state mode
- **WHEN** unrestricted mode is selected with and without a leftover exact Podman opt-in, in shared and isolated modes
- **THEN** the opt-in stops startup with migration guidance in both modes, and no session receives a Podman socket or a delegation variable

#### Scenario: Session commands cannot change egress
- **WHEN** an offline session runs a command passed to the wrapper or an interactive session
- **THEN** offline restriction still applies
- **AND** a leftover exact `HULL_SLATE_PODMAN=1` stops startup in either state mode, and containers started by the session's engine reach no external service

#### Scenario: Approval preference has no effect on the boundary
- **WHEN** an agent's approval-bypass variable is set in the caller environment
- **THEN** any permission-bypass argument affects only the session application's approvals, and the network boundary, mounts and hardening are unchanged

### Requirement: Standard runtime security policy
The wrapper SHALL NOT add privileged execution, extra capabilities, replacement or weakened OCI seccomp profiles, disabled SELinux labels, or automatic host bind relabeling. Restricted sessions SHALL additionally apply unprivileged Landlock filesystem confinement and an additional restrictive in-process seccomp filter through a protected bootstrap while preserving those standard runtime policies. Policy failures SHALL remain visible with actionable guidance rather than triggering an automatic security-policy bypass.

#### Scenario: SELinux denial
- **WHEN** host policy denies a workspace or socket bind
- **THEN** startup reports the engine failure without adding relabel options or disabling labels
- **AND** a wrapper-owned state or toolchain directory without a container-accessible label is refused before container creation, as the launch input requirement for SELinux hosts states

#### Scenario: Internal sandbox denied by policy
- **WHEN** a Bubblewrap sandbox started inside the session cannot execute under the standard container policy
- **THEN** the failure is recorded without automatically broadening container privileges or weakening either seccomp layer or tmpfs policy

#### Scenario: Required enforcement is unavailable under the standard policy
- **WHEN** the kernel lacks the required ABI-3 filesystem features or the existing seccomp/SELinux policy blocks either enforcement layer
- **THEN** restricted startup fails before session-controlled code executes
- **AND** no replacement seccomp profile, disabled label, added privilege, or automatic host policy change is used to make it work

#### Scenario: Confinement persists across execution modes
- **WHEN** a restricted session starts its application, a session command, or descendant tools
- **THEN** inherited Landlock and additive seccomp restrictions cover them before their initialization
- **AND** live writable workspace/state binds grant ordinary file access without granting external Unix services or new Unix listeners or unconnected Unix sockets
