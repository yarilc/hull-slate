# session-container-engine Specification

## Purpose

Give every wrapper's sessions a private, rootless container engine that runs the operator's library images inside the session's own network and filesystem boundaries, so agents can run container-based tests without host Podman authority.

## Requirements

### Requirement: Engine in every session
A session SHALL get a private container engine in every network mode, to application and `--hull-shell` sessions alike, whether or not the toolchain library is mounted or holds images. `HULL_SLATE_ENGINE` set to `0`, `false` or `no` SHALL start the session without an engine, and `CONTAINER_HOST` and `DOCKER_HOST` SHALL then be absent from it. An unset or empty value SHALL start the engine, and any other value SHALL stop the launch before engine queries.

#### Scenario: Library with an image
- **GIVEN** the operator added a toolchain with an image
- **WHEN** an offline session starts
- **THEN** the session has a running engine and `CONTAINER_HOST` names it

#### Scenario: Library without images
- **WHEN** a session starts and the library holds only file toolchains, or no toolchains
- **THEN** the session has a running engine, `CONTAINER_HOST` and `DOCKER_HOST` name it, and the engine lists no library image

#### Scenario: Engine disabled for one launch
- **WHEN** a session starts with `HULL_SLATE_ENGINE=0`
- **THEN** no engine container exists for it, even if the library holds images, and `CONTAINER_HOST` and `DOCKER_HOST` are absent

#### Scenario: Invalid engine setting
- **WHEN** a launch sets `HULL_SLATE_ENGINE=maybe`
- **THEN** it exits with status 1 naming `HULL_SLATE_ENGINE` and its accepted values, before any engine query

#### Scenario: Library mount disabled
- **WHEN** a session starts with `HULL_SLATE_TOOLCHAINS=0`
- **THEN** the session has a running engine that mounts no library path, and the engine lists no library image, even if the library holds images

#### Scenario: First image added during a session
- **GIVEN** a session started while the library held no image
- **WHEN** the operator adds the first image toolchain
- **THEN** that session's engine lists and runs the new image without a restart

#### Scenario: Store written for fuse-overlayfs
- **GIVEN** the library's image store holds images and was written by an earlier Hull's store helper
- **WHEN** a session starts
- **THEN** its engine runs without the library's image store, the launcher warns with the rebuild guidance, and the application starts with the library's file toolchains

### Requirement: Loopback endpoint for the session
The session SHALL reach its engine only through a loopback TCP endpoint in the session's own network namespace. The endpoint SHALL be given as `CONTAINER_HOST=tcp://127.0.0.1:<port>` and, for Docker-API clients, as `DOCKER_HOST` with the same value. No engine or host Unix socket SHALL be mounted into the session. The endpoint SHALL serve only that session's engine.

#### Scenario: Client in the session
- **WHEN** a process in the session runs `podman info` with the provided `CONTAINER_HOST`
- **THEN** the engine answers and reports rootless operation

#### Scenario: Docker-API client
- **WHEN** a test framework in the session reads `DOCKER_HOST` and starts a container through the Docker-compatible API
- **THEN** the container runs in the session's engine

#### Scenario: Two sessions
- **WHEN** two sessions with engines run at the same time
- **THEN** each session's endpoint reaches only its own engine, and neither sees the other's containers

### Requirement: Engine shares the session network boundary
The engine and every container it runs SHALL have no network path other than the session's:
- an offline session's engine SHALL reach no external service;
- a mirror session's engine SHALL reach only the dependency mirror within the session's network boundary;
- a provider session's engine SHALL reach the dependency mirror and the approved CONNECT destinations through their respective trusted frontends;
- an unrestricted session's engine SHALL have the session's network.

#### Scenario: Offline nested container
- **WHEN** a container started by an offline session's engine tries direct DNS, TCP or UDP to an external address, or the engine tries to pull an image
- **THEN** every attempt fails, and no network path appears that the session lacks

#### Scenario: Interfaces of a restricted session with an engine
- **WHEN** a restricted session with an engine lists the interfaces of its network namespace (`/proc/net/dev`)
- **THEN** only loopback is present, although the host's `/sys`, which Podman bind-mounts read-only into a container that joins another network namespace, lists the host's interfaces

#### Scenario: Unrestricted pull
- **WHEN** an unrestricted session's engine pulls an image that is not in the library
- **THEN** the pull uses the session's network and the image stays in the session's storage

#### Scenario: Dependency download from a nested container or build
- **WHEN** a nested container or a build `RUN` joins the engine's network namespace with `--network=host` in a restricted session with an active mirror profile
- **THEN** the child can fetch an approved dependency from the session's loopback mirror
- **AND** access uses the same approved routes as the session and gives the child no host networking, external DNS or direct upstream connection

#### Scenario: Networking disabled for a nested operation
- **WHEN** a nested container or build step runs with `--network=none`
- **THEN** it cannot reach the session's mirror endpoint

### Requirement: Engine mounts only the workspace and the image store
The engine container SHALL mount these host paths and no other:
- the session workspace, and the worktree parent when selected, at the same absolute paths;
- the library's image store, read-only, when the library is mounted and its store is in the current format;
- the host CA bundle, read-only, when host CA trust is enabled.

It SHALL NOT mount state, configuration, credentials, the installation or any host Podman socket.

#### Scenario: Workspace bind from a nested container
- **WHEN** a process in the session runs a container that bind-mounts `$PWD` from inside the workspace
- **THEN** the nested container sees the workspace files at that path
- **AND** files that the nested container's root creates there belong to the caller

#### Scenario: Host path outside the workspace
- **WHEN** a nested container bind-mounts a path outside the workspace, such as `/home` or `/etc`
- **THEN** it sees the engine image's own files, never the host's, and no state or credential directory is reachable

#### Scenario: Engine without the library
- **WHEN** the engine container of a session started with `HULL_SLATE_TOOLCHAINS=0` is inspected
- **THEN** it mounts the workspace and, when host CA trust is enabled, the CA bundle, and no path of the toolchain library

### Requirement: Engine carries no secrets
The engine container SHALL receive no credential, agent variable or proxy credential. It SHALL keep `/run/secrets` masked by an empty read-only mount. It SHALL pass no host mounts to nested containers, so nested containers receive no engine-host secret either.

#### Scenario: Nested secrets directory
- **WHEN** a nested container lists `/run/secrets`
- **THEN** the directory is absent or empty

#### Scenario: Engine environment
- **WHEN** the engine container's environment is inspected
- **THEN** it contains only fixed engine settings, and no variable forwarded from the caller

### Requirement: Session-owned engine storage
The engine's writable storage SHALL belong to the session: containers, volumes, and images built, pulled or loaded during the session. It SHALL be removed with the engine when the session ends, including after failure, interruption or a stale session that a later launch cleans up. Only the library's image store SHALL persist between sessions.

#### Scenario: Image built in a session
- **WHEN** a session builds an image with its engine and a later session lists its engine's images
- **THEN** the built image is absent, and the library images are present

#### Scenario: Interrupted session
- **WHEN** a session with an engine ends abnormally
- **THEN** its engine container and storage are removed by the session-owned cleanup that applies to the session's other resources

### Requirement: Library images run offline from a read-only store
The engine SHALL resolve library images by their recorded references, including digest references, without network and without copying them into session storage. It SHALL NOT be able to change the store. An image added to the library during a session SHALL be usable by that session's engine without restart.

#### Scenario: Offline run by digest
- **WHEN** an offline session runs a library image by its `@sha256:` reference
- **THEN** the container starts without a pull

#### Scenario: Store is read-only to the engine
- **WHEN** the session asks its engine to remove a library image
- **THEN** the engine refuses, and the library is unchanged

#### Scenario: Image added during a session
- **WHEN** the operator adds an image toolchain while a session with an engine runs
- **THEN** that session's engine lists and runs the new image without a restart

### Requirement: Nested containers have private process and host-name views
Every nested container SHALL have its own procfs, showing only its own PID namespace. It SHALL have its own UTS namespace whose host name defaults to its container ID, as with a host engine.

#### Scenario: Process view
- **WHEN** a nested container started with a private PID namespace lists `/proc`
- **THEN** its PID 1 is its own process, and no process of the engine or of another nested container is visible

#### Scenario: Host name
- **WHEN** a nested container prints its host name
- **THEN** it is the container's short ID

### Requirement: Engine budgets
At launch the private engine SHALL use the effective sandbox CPU limit, the sandbox memory limit minus 2 GiB, and 90% of the task limit rounded down. Memory SHALL have a minimum of 512 MiB, capped at the sandbox memory limit. The task limit SHALL be at least 128. Enforcement, fallback, verification and reporting SHALL follow the agent's rules. Enforced cgroup budgets SHALL bound the engine and its nested containers together.

#### Scenario: Delegated controllers
- **WHEN** the outer rootless Podman uses the systemd cgroup manager and delegates `memory`, `cpu`, and `pids`
- **THEN** the launch applies and verifies the derived limits on the engine container while applying the full selected sandbox limits to the agent container

#### Scenario: Default engine budgets
- **WHEN** a private engine starts with the default sandbox limits and all three controllers are delegated
- **THEN** the engine receives 4 CPUs, 4 GiB, and 921 tasks
- **AND** these limits cover all its nested containers together

#### Scenario: Larger sandbox budgets
- **WHEN** the effective sandbox limits are 8 CPUs, 12 GiB, and 2048 tasks, and all three controllers are delegated
- **THEN** the engine receives 8 CPUs, 10 GiB, and 1843 tasks

#### Scenario: Engine CPU budget equals the agent's
- **WHEN** a private engine starts with a sandbox CPU limit of 3 CPUs and the `cpu` controller is delegated
- **THEN** the agent container and the engine container each receive 3 CPUs
- **AND** neither container is given a CPU weight other than the outer Podman's default, so the two share the CPU equally when both are busy

#### Scenario: Minimum budgets warn
- **WHEN** a private engine starts with 2.5 CPUs, 2 GiB, and 100 tasks configured for the sandbox
- **THEN** the selected engine budgets are 2.5 CPUs, 512 MiB, and 128 tasks
- **AND** launch emits a `WARNING` for each adjustment that names the engine resource, the sandbox limit, the result of the formula, and the selected engine budget
- **AND** launch emits no CPU budget adjustment warning

#### Scenario: CPU and memory minima respect smaller sandbox limits
- **WHEN** the effective sandbox limits are 0.5 CPU and 256 MiB
- **THEN** the selected engine CPU and memory budgets are 0.5 CPU and 256 MiB respectively
- **AND** the launcher warns about the memory adjustment only

#### Scenario: Result equal to a minimum
- **WHEN** the result of a formula already equals that resource's minimum
- **THEN** the launcher issues no adjustment warning for that resource

#### Scenario: Cgroupfs engine
- **WHEN** the outer rootless Podman uses the cgroupfs cgroup manager
- **THEN** the launcher announces the engine's unenforced budgets with the same reasons as the agent's
- **AND** it applies and verifies the derived engine task budget through the engine's startup rlimit where the fallback is supported

#### Scenario: Derived limits fail verification
- **WHEN** the engine container omits or changes a required budget, applies a budget required to be absent, or its PID 1 process limit differs from the derived value on the fallback path
- **THEN** the launcher reports an engine budget mismatch and stops before starting the agent

### Requirement: Fixed engine hardening exceptions
The engine container SHALL run as an unprivileged user after its startup step. Over the standard policy it SHALL relax only what nested containers and image operations need:
- the user-namespace helper capabilities;
- the chroot capability, for layer extraction and builds;
- the TUN device;
- an unmasked procfs;
- disabled SELinux labelling, including explicit `label = false` in the engine image's `containers.conf`;
- `sethostname` and `setdomainname` over the host's default seccomp profile;
- the startup step that delegates its cgroup subtree.

The wrapper SHALL NOT widen these for a nested tool.

#### Scenario: Engine container inspected
- **WHEN** an engine container is inspected
- **THEN** its configured user, capabilities, devices, masks, labels and seccomp profile match exactly the documented exceptions, and its running processes run as the engine user with the ownership-change capability only in their bounding set

#### Scenario: Engine container configuration disables nested SELinux labeling
- **WHEN** the session engine image's `containers.conf` is inspected
- **THEN** it sets `label = false` under `[containers]` alongside `log_driver = "k8s-file"`, while keeping rootless private namespace defaults

#### Scenario: Image operations in a session
- **WHEN** a session builds an image with a `RUN` step, or loads an image whose layers its engine does not have
- **THEN** the operation succeeds within these exceptions

#### Scenario: Tool needs more
- **WHEN** a nested tool fails because it needs a privilege outside these exceptions
- **THEN** the wrapper adds nothing, and the limitation is recorded in the validation record

#### Scenario: No FUSE device
- **WHEN** an engine container or a store helper container is inspected
- **THEN** its devices are exactly the TUN device for the engine and none for the helper, and `/dev/fuse` is not among them

### Requirement: Engine lifecycle follows the session
The launcher SHALL start the engine before the application runs and verify that it answers as a rootless engine. A failure SHALL stop the launch before the application starts, naming the engine. The engine SHALL be stopped and removed when the session ends, and it SHALL never serve another session.

#### Scenario: Engine fails to start
- **WHEN** the engine container cannot start or does not answer within its timeout
- **THEN** the launch exits nonzero before the application runs, and no engine or session resource remains

#### Scenario: Session ends
- **WHEN** the application exits
- **THEN** the engine container and its storage are removed before the wrapper returns the application's status

### Requirement: Engine containment is qualified
Restricted local qualification SHALL include engine containment checks:
- no route outside the session;
- private procfs and UTS for nested containers;
- a read-only image store;
- no secrets;
- workspace-only mounts;
- unwritable limit files of the engine's cgroup root;
- on an eligible engine, nested cgroups below the engine's.

A restricted session SHALL NOT start an engine on an installation whose current qualification lacks them.

#### Scenario: Qualified installation
- **WHEN** qualification runs on an installation with the engine image
- **THEN** the report records the engine containment results and the engine's eligibility, bound to the engine image identity

#### Scenario: Qualification without engine checks
- **WHEN** a restricted session would start an engine and the installation's qualification predates the engine checks or failed them
- **THEN** the launch stops before the application with requalification guidance

#### Scenario: Ineligible engine host
- **WHEN** qualification runs where the engine is ineligible
- **THEN** the report records the engine as ineligible, the delegation check is not required, and the other engine checks still apply

### Requirement: Measured eligibility for cgroup delegation
Each engine start SHALL measure whether the engine is eligible for cgroup delegation: its cgroup namespace is private, and its root is a cgroup v2 directory mounted read-write with `nsdelegate` and owned by the root of the engine's user namespace. Eligibility SHALL NOT be inferred from the engine host's cgroup manager, and it SHALL NOT require a host change.

#### Scenario: Native Linux with the systemd cgroup manager
- **WHEN** an engine starts on a native Linux host whose rootless Podman uses the `systemd` cgroup manager with cgroup v2
- **THEN** the engine is eligible

#### Scenario: Windows Podman machine
- **WHEN** an engine starts in a Windows Podman machine whose rootless Podman uses the `cgroupfs` cgroup manager with cgroup v2 and delegates no controller
- **THEN** the engine is eligible

#### Scenario: Engine without a suitable cgroup v2 root
- **WHEN** an engine starts on a host with cgroup v1, or its cgroup root is not owned by the root of its user namespace, or is mounted without `nsdelegate`
- **THEN** the engine is ineligible, and nothing is delegated

### Requirement: Delegated engine cgroup subtree
On every eligible engine, the engine user SHALL own the engine's cgroup subtree as the kernel's delegation model defines it. Every engine process SHALL run in a leaf below the subtree's root, and every controller available to the engine SHALL be enabled for nested containers. The files of the subtree's root that hold limits SHALL stay unwritable from the engine and from nested containers.

#### Scenario: Nested container cgroup
- **WHEN** a nested container starts on an eligible engine
- **THEN** it runs in its own cgroup below the engine's cgroup

#### Scenario: Engine limits from inside the engine
- **WHEN** a process of the engine user, or the root of a nested container that mounts the engine's cgroup namespace read-write, writes any limit file of the engine's cgroup root
- **THEN** the write fails, and the session budgets are unchanged

#### Scenario: Delegation fails
- **WHEN** an eligible engine cannot complete the delegation
- **THEN** the engine does not start, and the launch stops before the application, naming the engine

### Requirement: Engine startup step
Only the engine's startup step SHALL run as the root of the engine's user namespace and hold the ownership-change capability, which it SHALL use only to delegate the engine's cgroup subtree. It SHALL then run the engine as the engine user. Afterwards the capability SHALL stay only in the bounding set, which no-new-privileges keeps unreachable. The launcher's own commands in the engine SHALL run as the engine user.

#### Scenario: Running engine processes
- **WHEN** the processes of a running engine are listed
- **THEN** none runs as the root of the engine's user namespace, the engine's init included, and none holds the ownership-change capability in its permitted, effective or ambient set in the engine's user namespace

#### Scenario: Launcher commands in the engine
- **WHEN** the launcher runs its readiness, process limit or eligibility checks in the engine
- **THEN** they run as the engine user

### Requirement: Systemd in nested containers
On an eligible engine, a nested container started in systemd mode with a systemd image SHALL boot systemd as its PID 1 to the `running` or `degraded` state. Systemd SHALL start units and keep their journal.

#### Scenario: Rocky Linux 9 target
- **WHEN** a session runs a Rocky Linux 9 image that starts `/sbin/init` with `podman run --systemd=always` on an eligible engine
- **THEN** once boot completes, `systemctl is-system-running` reports `running` or `degraded`

#### Scenario: Amazon Linux 2023 target
- **WHEN** a session runs an Amazon Linux 2023 image that starts `/sbin/init` with `podman run --systemd=always` on an eligible engine
- **THEN** once boot completes, `systemctl is-system-running` reports `running` or `degraded`

#### Scenario: Unit and journal
- **WHEN** a test starts a unit in a running nested systemd container
- **THEN** the unit becomes active, and `journalctl` shows its output

### Requirement: Explicit limits for nested containers
On an eligible engine, explicit limits requested for a nested container SHALL apply for every controller the engine has. A request that needs a controller the engine lacks, or any request on an ineligible engine, SHALL fail without starting the container.

#### Scenario: Engine with memory and pids controllers
- **WHEN** a nested container on an eligible engine with the `memory` and `pids` controllers is started with `--memory=64m --pids-limit=32`
- **THEN** its cgroup has `memory.max` 67108864 and `pids.max` 32

#### Scenario: Engine without the controller
- **WHEN** a nested container is started with `--memory=64m` on an engine without the `memory` controller, such as an engine in the Windows Podman machine
- **THEN** the container does not start, and the run reports an error

### Requirement: Ineligible engines are announced
When an engine is ineligible, the launch SHALL announce that systemd containers and explicit nested limits are unavailable in the session, with the reason. The session SHALL otherwise start as on an eligible engine.

#### Scenario: Ineligible engine
- **WHEN** a session starts with an ineligible engine
- **THEN** the launch prints the notice with the reason before the application starts, and the application runs

#### Scenario: Eligible engine
- **WHEN** a session starts with an eligible engine
- **THEN** no such notice is printed

### Requirement: Engine documentation
`docs/toolchains.md` (linked from `README.md`) SHALL describe:
- that every session has an engine unless `HULL_SLATE_ENGINE=0`, its endpoint and how images reach it;
- its storage lifecycle and driver, budgets and hardening exceptions;
- that a session with an engine sees the host's `/sys` read-only;
- systemd containers and explicit nested limits: the engines where they work, the delegation exception, and what a test cannot exercise on an engine without controllers.

#### Scenario: Operator reads the documentation
- **WHEN** an operator reads the container-tests section of `docs/toolchains.md`
- **THEN** it shows how to add an image toolchain and run it from a session, and lists the engine's limits and exceptions

#### Scenario: Operator opts out of the engine
- **WHEN** an operator reads the container-tests section of `docs/toolchains.md`
- **THEN** it names `HULL_SLATE_ENGINE=0`, states that the engine is started by default, and states what a session without an engine lacks: `CONTAINER_HOST`, `DOCKER_HOST` and the engine's startup time, hardening exceptions and read-only host `/sys`

#### Scenario: Systemd containers documented
- **WHEN** an operator reads the container-tests section of `docs/toolchains.md`
- **THEN** it shows how to run a systemd image from a session, names the platforms where it works, and states that resource-control unit settings have no effect on an engine without controllers

#### Scenario: Storage driver and keep-id cost documented
- **WHEN** an operator reads the container-tests section of `docs/toolchains.md`
- **THEN** it states that nested containers run on kernel overlay without FUSE, and that `--userns=keep-id` adds about 1.5 s to each nested container start on the measured host, while the default user namespace does not

### Requirement: Engine image declares its capabilities
The engine image SHALL declare in its `io.containers.capabilities` label exactly the capabilities that the engine container is started with: `SETUID`, `SETGID`, `SYS_CHROOT` and `CHOWN`. Starting an engine SHALL therefore report no capability error. The label SHALL NOT add a capability to the engine: its capabilities stay the fixed hardening exceptions.

#### Scenario: Engine started by a session
- **WHEN** a session starts its engine through a Podman engine that reads the image's capability label
- **THEN** Podman reports no `Capabilities requested by user or image are not allowed by default` error, and the engine's bounding set is `SETUID`, `SETGID`, `SYS_CHROOT` and `CHOWN`

#### Scenario: Label and options drift apart
- **WHEN** the engine recipe's capability label differs from the capabilities of the engine container options
- **THEN** the shared engine recipe check fails, naming the difference

### Requirement: Nested engine defaults and PID-namespace-safe reconciliation
The session container engine's `containers.conf` SHALL keep the rootless private namespace defaults and keep `--systemd=always` and `--network=host`/`--network=none` functional. `engine_reconcile()` SHALL inspect both running and stopped engines (`ps --all`) and SHALL only remove engines whose owner label matches the caller's PID namespace and whose launcher process has exited.

#### Scenario: Stopped orphaned engine is reclaimed
- **WHEN** a previous launcher crashes leaving a stopped session engine container in the same PID namespace
- **THEN** a subsequent launch's `engine_reconcile()` detects it via `ps --all` and removes the container with its anonymous volumes

#### Scenario: Engine owned by another PID namespace is left untouched
- **WHEN** an engine container carries an owner label with a different PID namespace inode than the current launcher
- **THEN** `engine_reconcile()` skips it without killing or removing it

### Requirement: Engine storage on kernel overlay
The engine SHALL mount the root file systems of nested containers and image builds with the kernel's overlay file system, with no mount program, both on its session storage and over the library's image store. It SHALL get no FUSE device. Any host that meets Hull's kernel requirement (Landlock ABI 3, which arrived in Linux 6.2) SHALL be able to run it, so no host check is added.

#### Scenario: Engine storage inspected
- **WHEN** a session engine that mounts the library's store reports its storage configuration
- **THEN** it uses the overlay driver with no mount program and native diffs, and keeps the library's store as an additional read-only image store

#### Scenario: Systemd target on the engine
- **WHEN** a session runs a library systemd image, such as `al2023-systemd`, on its engine
- **THEN** the container boots, with its root file system on kernel overlay and no FUSE process

#### Scenario: Engine without a FUSE device
- **WHEN** a process in the engine container looks for `/dev/fuse`
- **THEN** the device does not exist

### Requirement: Empty image store at launch
When the library is mounted for a session with an engine and its image store is missing or not initialized, the launch SHALL initialize an empty store in the current format, private to the caller, before the engine starts, so that an image the operator adds during the session reaches the running engine. The launch SHALL change no existing file of the store, and SHALL refuse a store path that is a symbolic link or belongs to another user. A launch without an engine SHALL not use the store.

#### Scenario: New library
- **GIVEN** a library that the launch creates, or one that holds only file toolchains
- **WHEN** a session starts
- **THEN** the library holds an empty image store that `--hull-toolchain add` accepts as a current-format store, and the engine mounts it read-only

#### Scenario: Store directory left by a failed add
- **GIVEN** a library whose store directory exists but holds no initialized store
- **WHEN** a session starts
- **THEN** the launch initializes the empty store, and the engine starts on it

#### Scenario: Existing store left unchanged
- **WHEN** a session starts on a library whose store already holds images
- **THEN** the launch changes no file in the store

#### Scenario: Unsafe store path
- **WHEN** the library's store path is a symbolic link, or belongs to another user
- **THEN** the launch fails before any engine or session container is created, naming the store path, `HULL_SLATE_TOOLCHAINS=0` and `HULL_SLATE_ENGINE=0`

#### Scenario: Session without an engine
- **WHEN** a session starts with `HULL_SLATE_ENGINE=0` on a library whose store path is a symbolic link, or whose store is in the old format
- **THEN** the session starts, and the launch neither checks, initializes nor warns about the store

### Requirement: Engine errors name the opt-out
Every launch error caused by the engine SHALL name `HULL_SLATE_ENGINE=0` as the way to start without one: a missing engine image, an engine that does not start or answer, and a restricted installation whose qualification lacks the engine checks. A restricted session started with `HULL_SLATE_ENGINE=0` SHALL need no engine results in its qualification.

#### Scenario: Engine fails to start
- **WHEN** the engine container cannot start or does not answer within its timeout
- **THEN** the launch exits nonzero before the application runs, naming the engine and `HULL_SLATE_ENGINE=0`

#### Scenario: Engine image missing
- **WHEN** a session would start an engine and the installation has no engine image
- **THEN** the launch exits with status 1 before the application runs, naming the image, `--hull-setup` and `HULL_SLATE_ENGINE=0`

#### Scenario: Qualification without engine checks
- **WHEN** a restricted session would start an engine and the installation's qualification predates the engine checks or failed them
- **THEN** the launch stops before the application with requalification guidance that also names `HULL_SLATE_ENGINE=0`

#### Scenario: Restricted session without an engine
- **WHEN** a restricted session starts with `HULL_SLATE_ENGINE=0` on an installation whose qualification lacks the engine checks but is otherwise current
- **THEN** the qualification check requires no engine results, and the session starts without an engine

### Requirement: Engine setting in wrapper help
`--hull-help` SHALL list `HULL_SLATE_ENGINE` with its default and the values that start a session without an engine.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output lists `HULL_SLATE_ENGINE`, states that the engine starts by default, and states that `0`, `false` or `no` start the session without an engine
- **AND** no engine query or state creation occurs

### Requirement: Prompt cleanup of finished exec sessions
The engine SHALL clean up an exec session started through its API 15 seconds after the exec process ends, instead of after Podman's default of 300 seconds. The engine processes that wait for this cleanup SHALL then exit and release their tasks. Until the cleanup, a client SHALL be able to read the session's exit status. The container-tests section of `docs/toolchains.md` SHALL state the delay and the engine tasks each exec holds until then.

#### Scenario: Exit status reaches the client
- **WHEN** a session runs `podman exec` against its engine for a command in a nested container that exits with status 3
- **THEN** the `podman exec` command exits with status 3

#### Scenario: Exec processes leave the engine
- **WHEN** a session runs 40 `podman exec` commands in a nested container, and each of them ends
- **THEN** within 30 seconds of the last one, the engine holds no more `conmon` processes than before the first one

#### Scenario: Delay configured in the engine image
- **WHEN** the engine image's `containers.conf` is read
- **THEN** its `[engine]` table sets `exit_command_delay = 15`

#### Scenario: Exec cleanup documented
- **WHEN** an operator reads the container-tests section of `docs/toolchains.md`
- **THEN** it states that the engine cleans up a finished exec session after 15 seconds, and that each exec holds two engine tasks until then

### Requirement: Nested containers have no default task limit
A nested container started without an explicit task limit, such as `--pids-limit`, SHALL get no task limit of its own: only the engine's task budget bounds it, with the engine and the other nested containers. The engine's `containers.conf` SHALL set no `pids_limit`. The container-tests section of `docs/toolchains.md` SHALL state this, that one nested container can use the whole engine budget, and that `--pids-limit` limits one container where the engine has the `pids` controller.

#### Scenario: Nested container without a limit
- **WHEN** a nested container on an eligible engine with the `pids` controller is started without `--pids-limit`
- **THEN** its cgroup's `pids.max` reads `max`

#### Scenario: No nested default in the engine image
- **WHEN** the engine image's `containers.conf` is read
- **THEN** it sets no `pids_limit` in any table

#### Scenario: Nested task limits documented
- **WHEN** an operator reads the container-tests section of `docs/toolchains.md`
- **THEN** it states that nested containers have no default task limit, and that the engine's task budget bounds them together, so that one of them can use all of it
- **AND** it states that `--pids-limit` limits one nested container where the engine has the `pids` controller
