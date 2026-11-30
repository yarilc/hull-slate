# Spec Delta

## MODIFIED Requirements

### Requirement: Operator-managed mirror library

The host SHALL provide `--container-mirror add <catalog-name|file>`, `list`, `remove <name>` and `verify [<name>]` through each wrapper. The private shared library SHALL store only validated, versioned profiles on protected native storage. The protected release SHALL supply the reviewed public catalog. Profiles SHALL identify named upstreams by ecosystem and approved HTTPS base URL. Host verification SHALL work on Python 3.9+ and report probe failures, including timeouts, cleanly.

#### Scenario: Catalog profile

- **WHEN** the operator adds a name available in the protected catalog
- **THEN** the profile becomes installed and `list` displays its name, revision and default status
- **AND** `list` identifies other available catalog entries

#### Scenario: Operator profile file

- **WHEN** the operator adds a well-formed profile file outside the writable mounts of the workspace and state, including a widened worktree scope
- **THEN** the command publishes a complete validated profile atomically
- **AND** relative file and Windows drive paths follow the host command's existing context rules

#### Scenario: Windows drive operator profile file

- **WHEN** the operator invokes `--container-mirror add` through the Windows entry with an explicit Windows drive path or a relative path resolving onto a mounted Windows drive outside the writable workspace, widened worktree, state, and entry mounts
- **THEN** the command accepts the regular non-symlink file without requiring POSIX mode bits on the Windows drive mount and publishes the validated profile atomically into the protected native library
- **AND** it still rejects symlink aliases, files overlapping writable mounts, unsafe native Linux paths, and any mirror library path outside protected native storage

#### Scenario: Repository declares a separate package origin

- **WHEN** an operator profile declares an additional HTTPS artifact prefix for a repository
- **THEN** the profile records the prefix and its own address policy
- **AND** the mirror authorizes package reads only on that prefix's supported artifact routes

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

#### Scenario: Reviewed public language catalog profiles

- **WHEN** the operator lists or installs `maven-central`, `pypi`, `npm`, or `crates-io` from the release catalog
- **THEN** each profile installs with `default: false` and reviewed public HTTPS origins (including split `artifact_bases` for `pypi` and `crates-io`, and a small `probe_path` for `npm`)
- **AND** no catalog profile declares LAN `addresses` or wildcard Go `module_prefixes`

#### Scenario: Go upstream declares a separate checksum database origin

- **WHEN** a Go operator profile declares `sumdb` with an HTTPS `base_url` (and optional LAN `addresses`)
- **THEN** validation normalizes the HTTPS prefix under the same credential-free and address-scope rules and rejects `sumdb` on non-Go ecosystems
- **AND** `--container-mirror verify` probes the Go module index and requires a valid UTF-8 checksum tree head from the checksum origin's `latest` endpoint

### Requirement: Launch-time mirror profile selection

In mirror-enabled modes, the launcher SHALL validate and snapshot installed defaults and installed profiles named by `.sandbox-mirrors.json` or eligible default toolchains before startup. The workspace file SHALL have bounded size and exactly one `profiles` array of names. Missing workspace selections SHALL produce a warning. Missing names suggested only by default toolchain `registries` SHALL be omitted silently.

#### Scenario: Project selection by name

- **WHEN** the workspace requests a profile that is installed but not a default
- **THEN** the profile is active for that launch and startup reports its name and revision

#### Scenario: Unknown or malformed selection

- **WHEN** `.sandbox-mirrors.json` names an uninstalled profile
- **THEN** the launcher warns and omits that name
- **AND** a malformed or oversized selection, duplicate JSON keys or a selection file outside the workspace fails mirror-enabled startup with a concise diagnostic

#### Scenario: Snapshot isolation

- **WHEN** the workspace selection, the toolchain library or the installed profiles change after launch
- **THEN** the active profiles and upstream identities for the running mirror remain the ones resolved at launch

#### Scenario: Uninstalled toolchain registry suggestion

- **WHEN** an eligible default toolchain declares a profile name in `registries` that is not installed in the operator's mirror library and is not requested by `.sandbox-mirrors.json`
- **THEN** the launcher omits that name without printing a missing-profile warning and continues starting the session

### Requirement: Go proxy requests limited to approved modules

Go client settings SHALL set an approved mirror route as the sole `GOPROXY` and preserve checksum verification. Go upstreams SHALL require approved `module_prefixes` enforced on path-segment boundaries for module and checksum lookups. With a separate `sumdb` origin, the mirror SHALL answer `/sumdb/sum.golang.org/supported` locally with HTTP `200` and proxy approved `sumdb` paths there. Strict-ancestor `@v/list` and `@latest` probes SHALL return local HTTP `404`.

#### Scenario: Approved module with checksum verification

- **WHEN** Go resolves an approved module using the generated settings
- **THEN** the version, module objects and required checksum data are available on approved routes and client verification remains enabled

#### Scenario: Separate checksum database origin for public Go proxy

- **WHEN** a Go upstream configures `base_url` as `https://proxy.golang.org/` and `sumdb.base_url` as `https://sum.golang.org/`
- **THEN** `/sumdb/sum.golang.org/supported` returns HTTP `200` locally without contacting `proxy.golang.org`
- **AND** `/sumdb/sum.golang.org/latest`, `/sumdb/sum.golang.org/lookup/<approved-module>@<version>`, and `/sumdb/sum.golang.org/tile/...` forward over verified HTTPS to `https://sum.golang.org/` while unapproved module lookups remain rejected with HTTP `403`

#### Scenario: Parent-prefix discovery probe under a narrow module prefix

- **WHEN** Go sends a `@v/list` or `@latest` probe for a strict path-segment ancestor of an approved `module_prefixes` entry (for example `golang.org/x/@v/list` or `golang.org/@v/list` when `golang.org/x/text` is approved)
- **THEN** the mirror returns HTTP `404` locally without contacting any upstream so Go continues resolving the approved child module
- **AND** `.info`, `.mod`, `.zip`, and `sumdb/lookup` requests for that ancestor path remain rejected with HTTP `403`

#### Scenario: Unapproved module lookup

- **WHEN** a module or a checksum lookup falls outside the approved module prefixes (and is not a strict-ancestor discovery probe)
- **THEN** the mirror rejects the lookup before an upstream request and the client configuration provides no direct fallback
