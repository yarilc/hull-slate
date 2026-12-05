# Spec Delta

## MODIFIED Requirements

### Requirement: Operator-managed mirror library
The host SHALL provide `--container-mirror` `add <profile.json>`, `list`, `remove <name>` and `verify [<name>]`, storing validated versioned profiles on protected native Linux storage, or under `<host_root>/shared/mirrors` when a macOS (`virtiofs` POSIX `0700`) or Windows (host-NTFS-ACL-verified `drvfs`) host sandbox root is active. `add` SHALL treat its argument strictly as a file path. Go upstreams MAY declare an HTTPS `sumdb` origin, verified on Python 3.9+.

#### Scenario: Catalog profile
- **WHEN** the operator passes a bare non-existent name such as `rocky9` to `--container-mirror add`
- **THEN** the command treats it as a file path, fails before any fetch or library creation, and leaves the library unchanged

#### Scenario: Reviewed public language catalog profiles
- **WHEN** the operator installs a reviewed public language profile file (`maven-central.json`, `pypi.json`, `npm.json`, or `crates-io.json`) from a standalone toolchain repository outside writable mounts
- **THEN** each profile installs with `default: false` and reviewed public HTTPS origins (including split `artifact_bases` for `pypi` and `crates-io`, and a small `probe_path` for `npm`)
- **AND** `list` displays only installed profiles without listing bundled catalog entries

#### Scenario: List shows installed profiles only
- **WHEN** the operator runs `--container-mirror list` on an empty or missing library
- **THEN** the output shows the mirror library path and states that no mirror profiles are installed, without creating a missing library or listing bundled catalog entries

#### Scenario: Operator profile file
- **WHEN** the operator adds a well-formed profile file outside the writable mounts of the workspace and state, including a widened worktree scope
- **THEN** the command publishes a complete validated profile atomically
- **AND** relative file and Windows drive paths follow the host command's existing context rules

#### Scenario: Windows drive operator profile file
- **WHEN** the operator invokes `--container-mirror add` through the Windows entry with an explicit Windows drive path or a relative path resolving onto a mounted Windows drive outside the writable workspace, widened worktree, state, and entry mounts
- **THEN** the command accepts the regular non-symlink file without requiring POSIX mode bits on the Windows drive mount and publishes the validated profile atomically into `<host_root>/shared/mirrors` (or protected native storage when no host sandbox root is active)
- **AND** it still rejects symlink aliases, files overlapping writable mounts, unsafe native Linux paths, and any mirror library path outside protected native storage or the host-verified Windows sandbox root

#### Scenario: Host-backed mirror library survives Podman Machine recreation
- **WHEN** the operator installs mirror profiles through the macOS or Windows entry, recreates the dedicated `sandboxes` Podman Machine, and runs `--container-mirror list` or starts a mirror-enabled session after setup
- **THEN** the profiles stored under `${HOME}/.config/sandboxes/shared/mirrors/` remain available across wrappers without reinstalling them
- **AND** concurrent mirror operations on host shares serialize safely without corrupting profile files

#### Scenario: Repository declares a separate package origin
- **WHEN** an operator profile declares an additional HTTPS artifact prefix for a repository
- **THEN** the profile records the prefix and its own address policy
- **AND** the mirror authorizes package reads only on that prefix's supported artifact routes

#### Scenario: Go upstream declares a separate checksum database origin
- **WHEN** a Go operator profile declares `sumdb` with an HTTPS `base_url` (and optional LAN `addresses`)
- **THEN** validation normalizes the HTTPS prefix under the same credential-free and address-scope rules and rejects `sumdb` on non-Go ecosystems
- **AND** `--container-mirror verify` probes both the primary Go module index and `sumdb` `latest` tree head

#### Scenario: Invalid or writable profile source
- **WHEN** a profile is malformed, mentions an unsupported ecosystem, contains credentials, or resolves into a writable mount
- **THEN** the command reports the cause without any fetch or partial library update

#### Scenario: Removal and verification
- **WHEN** the operator verifies an installed profile
- **THEN** the command probes the index of each upstream using the mirror's outbound policy, reports each result and signals failure if any probe fails
- **AND** removing the profile excludes it from subsequent launches

#### Scenario: Verification on host Python 3.9 and on timeout
- **WHEN** the operator runs `--container-mirror verify [<name>]` on a supported native Linux host running Python 3.9 (such as Rocky Linux 9)
- **THEN** the probe connects and reads repository metadata without failing on Python 3.11-only `asyncio` APIs
- **AND** if an upstream probe times out, the command prints `<profile> <upstream> failed upstream unavailable` and returns exit status `1` instead of raising an uncaught `asyncio.TimeoutError`

### Requirement: RPM repositories with retained signature checks
The mirror SHALL serve RPM repository metadata and packages at local DNF `baseurl` routes for configured operator profiles, including Rocky Linux 9 and release-specific split-CDN Amazon Linux 2023 layouts. DNF configuration SHALL retain package signature checks and support metadata signature verification where provided by the repository.

#### Scenario: RPM download from public or LAN profile
- **WHEN** a target selects a compatible configured public or LAN base URL and refreshes DNF metadata
- **THEN** DNF retrieves `repomd.xml`, approved relative metadata, available detached signatures and RPMs through the mirror
- **AND** installing a package still requires the applicable client signature checks

#### Scenario: Release-specific Amazon Linux repository
- **WHEN** an Amazon Linux 2023 target selects its release and architecture
- **THEN** its local base URL resolves to the reviewed upstream for that combination or identifies a missing profile
- **AND** the mirror does not follow a client-supplied mirror list or metalink or silently change the release

#### Scenario: RPM metadata refers to a separate artifact prefix
- **WHEN** a configured release publishes relative RPM links that resolve under its separately approved artifact prefix
- **THEN** DNF can follow those links through the local mirror with the metadata and signature bytes intact
- **AND** the mirror admits only the configured artifact route and applies its connection policy independently
