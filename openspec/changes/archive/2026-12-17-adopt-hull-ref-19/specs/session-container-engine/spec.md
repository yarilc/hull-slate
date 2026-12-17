# Spec Delta

## ADDED Requirements

### Requirement: Engine storage on kernel overlay
The engine SHALL mount the root file systems of nested containers and image builds with the kernel's overlay file system, with no mount program, both on its session storage and over the library's image store. It SHALL get no FUSE device. Any host that meets Hull's kernel requirement (Landlock ABI 3, which arrived in Linux 6.2) SHALL be able to run it, so no host check is added.

#### Scenario: Engine storage inspected
- **WHEN** a session engine reports its storage configuration
- **THEN** it uses the overlay driver with no mount program and native diffs, and keeps the library's store as an additional read-only image store

#### Scenario: Systemd target on the engine
- **WHEN** a session runs a library systemd image, such as `al2023-systemd`, on its engine
- **THEN** the container boots, with its root file system on kernel overlay and no FUSE process

#### Scenario: Engine without a FUSE device
- **WHEN** a process in the engine container looks for `/dev/fuse`
- **THEN** the device does not exist

## MODIFIED Requirements

### Requirement: Engine for sessions with library images
A session SHALL get a private container engine when the toolchain library is mounted and its image store holds at least one image. This SHALL apply in every network mode, to OpenCode and `--hull-shell` sessions alike. Otherwise, or when an earlier Hull wrote the store for fuse-overlayfs, the launcher SHALL create no engine, and `CONTAINER_HOST` and `DOCKER_HOST` SHALL be absent from the session.

#### Scenario: Library with an image
- **GIVEN** the operator added a toolchain with an image
- **WHEN** an offline session starts
- **THEN** the session has a running engine and `CONTAINER_HOST` names it

#### Scenario: Library without images
- **WHEN** a session starts and the library holds only file toolchains, or no toolchains
- **THEN** no engine container exists for it, and `CONTAINER_HOST` and `DOCKER_HOST` are absent

#### Scenario: Library mount disabled
- **WHEN** a session starts with `HULL_SLATE_TOOLCHAINS=0`
- **THEN** no engine container exists for it, even if the library holds images

#### Scenario: First image added during a session
- **GIVEN** a session started without an engine because the library held no image
- **WHEN** the operator adds the first image toolchain
- **THEN** that session still has no engine, and the next session started has one

#### Scenario: Store written for fuse-overlayfs
- **GIVEN** the library's image store holds images and was written by an earlier Hull's store helper
- **WHEN** a session starts
- **THEN** no engine container exists for it, `CONTAINER_HOST` and `DOCKER_HOST` are absent, the launcher warns with the rebuild guidance, and the application starts with the library's file toolchains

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

### Requirement: Engine documentation
The README SHALL describe:
- when a session has an engine, its endpoint and how images reach it;
- its storage lifecycle and driver, budgets and hardening exceptions;
- that a session with an engine sees the host's `/sys` read-only;
- systemd containers and explicit nested limits: the engines where they work, the delegation exception, and what a test cannot exercise on an engine without controllers.

#### Scenario: Operator reads the documentation
- **WHEN** an operator reads the README section on container tests
- **THEN** it shows how to add an image toolchain and run it from a session, and lists the engine's limits and exceptions

#### Scenario: Systemd containers documented
- **WHEN** an operator reads the README section on container tests
- **THEN** it shows how to run a systemd image from a session, names the platforms where it works, and states that resource-control unit settings have no effect on an engine without controllers

#### Scenario: Storage driver and keep-id cost documented
- **WHEN** an operator reads the container-tests section of `docs/toolchains.md`
- **THEN** it states that nested containers run on kernel overlay without FUSE, and that `--userns=keep-id` adds about 1.5 s to each nested container start on the measured host, while the default user namespace does not
