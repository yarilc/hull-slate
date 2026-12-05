# Spec Delta

## MODIFIED Requirements

### Requirement: Operator-managed mirror library
The host SHALL provide `--hull-mirror` `add <profile.json>`, `list`, `remove <name>` and `verify [<name>]`, storing validated versioned profiles on protected native Linux storage, or under `<host_root>/shared/mirrors` when a macOS (`virtiofs` POSIX `0700`) or Windows (host-NTFS-ACL-verified `drvfs`) host sandbox root is active. `add` SHALL treat its argument strictly as a file path. Go upstreams MAY declare an HTTPS `sumdb` origin, verified on Python 3.9+.

#### Scenario: Catalog profile
- **WHEN** the operator passes a bare non-existent name such as `rocky9` to `--hull-mirror add`
- **THEN** the command treats it as a file path, fails before any fetch or library creation, and leaves the library unchanged

#### Scenario: Reviewed public language catalog profiles
- **WHEN** the operator installs a reviewed public language profile file (`maven-central.json`, `pypi.json`, `npm.json`, or `crates-io.json`) from a standalone toolchain repository outside writable mounts
- **THEN** each profile installs with `default: false` and reviewed public HTTPS origins (including split `artifact_bases` for `pypi` and `crates-io`, and a small `probe_path` for `npm`)
- **AND** `list` displays only installed profiles without listing bundled catalog entries

#### Scenario: List shows installed profiles only
- **WHEN** the operator runs `--hull-mirror list` on an empty or missing library
- **THEN** the output shows the mirror library path and states that no mirror profiles are installed, without creating a missing library or listing bundled catalog entries

#### Scenario: Operator profile file
- **WHEN** the operator adds a well-formed profile file outside the writable mounts of the workspace and state, including a widened worktree scope
- **THEN** the command publishes a complete validated profile atomically
- **AND** relative file and Windows drive paths follow the host command's existing context rules

#### Scenario: Windows drive operator profile file
- **WHEN** the operator invokes `--hull-mirror add` through the Windows entry with an explicit Windows drive path or a relative path resolving onto a mounted Windows drive outside the writable workspace, widened worktree, state, and entry mounts
- **THEN** the command accepts the regular non-symlink file without requiring POSIX mode bits on the Windows drive mount and publishes the validated profile atomically into `<host_root>/shared/mirrors` (or protected native storage when no host sandbox root is active)
- **AND** it still rejects symlink aliases, files overlapping writable mounts, unsafe native Linux paths, and any mirror library path outside protected native storage or the host-verified Windows sandbox root

#### Scenario: Host-backed mirror library survives Podman Machine recreation
- **WHEN** the operator installs mirror profiles through the macOS or Windows entry, recreates the dedicated `hull` Podman Machine, and runs `--hull-mirror list` or starts a mirror-enabled session after setup
- **THEN** the profiles stored under `${HOME}/.config/hull/shared/mirrors/` remain available across wrappers without reinstalling them
- **AND** concurrent mirror operations on host shares serialize safely without corrupting profile files

#### Scenario: Repository declares a separate package origin
- **WHEN** an operator profile declares an additional HTTPS artifact prefix for a repository
- **THEN** the profile records the prefix and its own address policy
- **AND** the mirror authorizes package reads only on that prefix's supported artifact routes

#### Scenario: Go upstream declares a separate checksum database origin
- **WHEN** a Go operator profile declares `sumdb` with an HTTPS `base_url` (and optional LAN `addresses`)
- **THEN** validation normalizes the HTTPS prefix under the same credential-free and address-scope rules and rejects `sumdb` on non-Go ecosystems
- **AND** `--hull-mirror verify` probes both the primary Go module index and `sumdb` `latest` tree head

#### Scenario: Invalid or writable profile source
- **WHEN** a profile is malformed, mentions an unsupported ecosystem, contains credentials, or resolves into a writable mount
- **THEN** the command reports the cause without any fetch or partial library update

#### Scenario: Removal and verification
- **WHEN** the operator verifies an installed profile
- **THEN** the command probes the index of each upstream using the mirror's outbound policy, reports each result and signals failure if any probe fails
- **AND** removing the profile excludes it from subsequent launches

#### Scenario: Verification on host Python 3.9 and on timeout
- **WHEN** the operator runs `--hull-mirror verify [<name>]` on a supported native Linux host running Python 3.9 (such as Rocky Linux 9)
- **THEN** the probe connects and reads repository metadata without failing on Python 3.11-only `asyncio` APIs
- **AND** if an upstream probe times out, the command prints `<profile> <upstream> failed upstream unavailable` and returns exit status `1` instead of raising an uncaught `asyncio.TimeoutError`

### Requirement: Launch-time mirror profile selection
In mirror-enabled modes, the launcher SHALL validate and snapshot installed defaults and installed profiles named by `.hull-mirrors.json` or eligible default toolchains before startup. The workspace file SHALL have bounded size and exactly one `profiles` array of names. Missing workspace selections SHALL produce a warning. Missing names suggested only by default toolchain `registries` SHALL be omitted silently.

#### Scenario: Project selection by name
- **WHEN** the workspace requests a profile that is installed but not a default
- **THEN** the profile is active for that launch and startup reports its name and revision

#### Scenario: Unknown or malformed selection
- **WHEN** `.hull-mirrors.json` names an uninstalled profile
- **THEN** the launcher warns and omits that name
- **AND** a malformed or oversized selection, duplicate JSON keys or a selection file outside the workspace fails mirror-enabled startup with a concise diagnostic

#### Scenario: Snapshot isolation
- **WHEN** the workspace selection, the toolchain library or the installed profiles change after launch
- **THEN** the active profiles and upstream identities for the running mirror remain the ones resolved at launch

#### Scenario: Uninstalled toolchain registry suggestion
- **WHEN** an eligible default toolchain declares a profile name in `registries` that is not installed in the operator's mirror library and is not requested by `.hull-mirrors.json`
- **THEN** the launcher omits that name without printing a missing-profile warning and continues starting the session
