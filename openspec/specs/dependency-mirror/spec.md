# dependency-mirror Specification

## Purpose

Give restricted sessions read-only access to approved dependency repositories
while retaining operator control of destinations and client package verification.

## Requirements

### Requirement: Operator-managed mirror library
The host SHALL provide `--hull-mirror` `add <profile.json>`, `list`, `remove <name>` and `verify [<name>]` through each wrapper, storing validated, versioned operator profiles on protected native storage on Linux, or under `<host_root>/shared/mirrors` when a macOS (`virtiofs` POSIX `0700`) or Windows (host-NTFS-ACL-verified `drvfs`) host sandbox data root is active. `add` SHALL treat its argument strictly as a profile file path. Go upstreams MAY declare an HTTPS `sumdb` origin; verification SHALL work on Python 3.9+ and check `sumdb` origins.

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
In mirror-enabled modes, the launcher SHALL resolve installed default profiles and installed profiles named by `.hull-mirrors.json` or eligible default toolchains. The workspace file SHALL have bounded size and one `profiles` array. Uninstalled names in `.hull-mirrors.json` SHALL warn and be omitted, while uninstalled names declared only by toolchain `registries` SHALL be omitted silently. The launcher SHALL validate and snapshot effective profiles before launch.

#### Scenario: Project selection by name
- **WHEN** the workspace requests a profile that is installed but not a default
- **THEN** the profile is active for that launch and startup reports its name and revision

#### Scenario: Unknown or malformed selection
- **WHEN** `.hull-mirrors.json` names an uninstalled profile
- **THEN** the launcher warns and omits that name
- **AND** a malformed or oversized selection, duplicate JSON keys or a selection file outside the workspace fails mirror-enabled startup with a concise diagnostic

#### Scenario: Uninstalled toolchain registry suggestion
- **WHEN** an eligible default toolchain declares a profile name in `registries` that is not installed in the operator's mirror library and is not requested by `.hull-mirrors.json`
- **THEN** the launcher omits that name without printing a missing-profile warning and continues starting the session

#### Scenario: Snapshot isolation
- **WHEN** the workspace selection, the toolchain library or the installed profiles change after launch
- **THEN** the active profiles and upstream identities for the running mirror remain the ones resolved at launch

### Requirement: Read-only requests on approved routes
The trusted mirror SHALL accept only bodyless `GET` and `HEAD` requests on protocol routes under an active upstream's approved base or artifact prefixes, or under an active project ACL `web` route. It SHALL generate upstream authority and framing from validated inputs, forward only approved read-related headers and omit all client credentials. It SHALL bound request and response processing and redact rejected input from diagnostics.

#### Scenario: Approved dependency download
- **WHEN** a client requests a permitted object with a bodyless `GET` or `HEAD`
- **THEN** the mirror uses the approved route and returns the corresponding download or head response
- **AND** the upstream receives no caller-supplied authorization, cookie or proxy credential headers

#### Scenario: Method, framing or route rejected
- **WHEN** the client sends a write method, CONNECT, a request body, ambiguous framing, an absolute target, unsafe path encoding or a path outside an active repository's protocol
- **THEN** the mirror rejects it and the upstream receives no request

#### Scenario: Unapproved redirect or embedded link
- **WHEN** upstream metadata or a redirect names another URL
- **THEN** the mirror only permits subsequent requests for explicitly approved origins and protocol paths
- **AND** it refuses redirects that leave the applicable protected policy

#### Scenario: Project ACL route
- **WHEN** a client requests a path under an active project ACL `web` route with a bodyless `GET` or `HEAD` and no query string
- **THEN** the mirror applies the same header, credential and upstream verification rules as for dependency routes

### Requirement: Verified mirror upstream connections
The mirror SHALL use verified HTTPS with the system trust store or protected CA bundle selected by setup. It SHALL resolve names on the trusted side and connect to a validated peer address without a second unchecked lookup. A LAN upstream SHALL require an operator-declared address scope and credential-free access for its exact approved host, port and prefix.

#### Scenario: Approved LAN repository
- **WHEN** a LAN upstream resolves within its approved address scope and presents a certificate valid for its configured hostname and trusted CA
- **THEN** the approved read succeeds with the same route checks as for a public upstream

#### Scenario: Address or TLS verification fails
- **WHEN** a public upstream resolves to a denied address, a LAN upstream returns answers outside its scope, or the upstream certificate fails verification
- **THEN** the mirror refuses the connection or request, with no fallback to an unverified transport

### Requirement: Bounded mirror cache
The mirror SHALL persist complete HTTP 200 artifact responses in a bounded cross-session disk cache (default 2 GiB, 128 MiB max object, 4096 entries, 7-day TTL) safe for concurrent proxies, keyed by schema, profile, policy revision, CA digest, URL, and Accept. It SHALL clamp TTL by valid Cache-Control max-age/s-maxage, permit only Vary Accept-Encoding/Accept, exclude Maven -SNAPSHOT, web ACL, Range, and mutable indexes, support read-only reuse, and isolate qualification probes.

#### Scenario: Repeated artifact request
- **WHEN** the same permitted immutable artifact is requested again in the same session or a subsequent session under matching profile policy, upstream URL, `Accept` header, and CA bundle digest
- **THEN** a valid unexpired cache entry serves the same complete response headers and bytes without contacting the upstream and without bypassing request authorization

#### Scenario: Failed transfer or policy change
- **WHEN** a response is incomplete or cancelled, its cache entry has expired, the profile policy revision differs, or the active CA bundle digest differs
- **THEN** the entry is not returned as a successful download
- **AND** removing, expiring, or exceeding a cache entry does not bypass repository authorization

#### Scenario: Cache-Control max-age clamping and rejection
- **WHEN** an upstream artifact response sends `Cache-Control: public, max-age=3600` (or `s-maxage=600, max-age=3600`)
- **THEN** the mirror caches the complete artifact with its effective TTL clamped to `min(default_ttl, min(valid max-age/s-maxage values))`
- **AND** responses carrying `no-store`, `private`, `no-cache`, `must-revalidate`, `max-age=0`, `s-maxage=0`, or malformed non-integer `max-age`/`s-maxage` values are streamed without being cached

#### Scenario: Safe Vary handling with combined duplicate headers
- **WHEN** an upstream artifact response sends `Vary: Accept-Encoding` or `Vary: Accept, Accept-Encoding`
- **THEN** the mirror treats the response as cacheable because upstream requests always send `Accept-Encoding: identity` and `Accept` is part of the cache key
- **AND** responses carrying `Vary: *`, any other `Vary` header name (such as `Origin`, `Cookie`, or `Authorization`), or duplicate `Vary` headers where any value names an unsafe header are not cached

#### Scenario: Maven SNAPSHOT excluded while immutable Go module files cache
- **WHEN** a session requests a Maven `-SNAPSHOT` artifact (including timestamped files under a `-SNAPSHOT` version directory), a `/acl/...` web route, a `Range` or conditional request, or a mutable repository index (`repodata/*`, `maven-metadata.xml`, PyPI simple, npm packuments, Cargo `config.json`, Go `@v/list`, `@latest`, or `sumdb/*`)
- **THEN** the mirror never caches the response and always reaches the upstream
- **AND** immutable Go module files (`@v/<version>.info`, `@v/<version>.mod`, and `@v/<version>.zip`) are eligible for caching

#### Scenario: Concurrent proxy sessions share cache safely within capacity
- **WHEN** multiple egress proxy containers run concurrently against the same persistent mirror cache directory, including while older entries are evicted or a previous writer terminated mid-transfer
- **THEN** published entries appear atomically only after complete byte verification, active readers finish streaming safely across concurrent evictions, abandoned partial files are reclaimed without disrupting live writers, and disk usage and entry count remain bounded within the configured limits

#### Scenario: Read-only state mode reuses warm cache without writing
- **WHEN** `<P>_READONLY_STATE=1` is set on a mirror- or provider-mode launch
- **THEN** an existing valid trusted mirror cache is mounted read-only (`/cache:ro`) so warm hits are served without updating timestamps, writing new entries, or running eviction
- **AND** if the persistent mirror cache directory does not exist, the launcher does not create it and the proxy uses its disposable per-session `/logs/cache` directory

#### Scenario: Qualification probes stay isolated from persistent cache
- **WHEN** a mirror or provider qualification probe runs (`--probe`)
- **THEN** the probe proxy never mounts or accesses the operator's persistent mirror cache directory and uses only its disposable per-session `/logs/cache` directory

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

### Requirement: Maven dependency mirror settings
The Maven client settings SHALL mirror configured repositories to an active approved Maven route. The mirror SHALL support repository metadata, plugins, artifacts and their integrity files in the Maven repository layout.

#### Scenario: Maven resolves a build
- **WHEN** Maven uses the generated settings and a fixture build needs an approved plugin and dependency
- **THEN** both resolve through the mirror with checksums intact and no request to a project-defined external repository

### Requirement: PyPI simple repository and distribution files
The launcher SHALL provide an active PyPI route as `PIP_INDEX_URL`. The mirror SHALL support simple repository HTML and JSON responses and rewrite approved distribution links to local routes while retaining integrity and package compatibility metadata.

#### Scenario: pip installs a distribution
- **WHEN** pip resolves a package through the mirror's simple index
- **THEN** it can download the selected approved distribution from a mirror URL and verify its original hash
- **AND** a distribution URL outside the approved artifact origins remains inaccessible

### Requirement: npm registry metadata and tarballs
The launcher SHALL provide an active npm mirror as `npm_config_registry` and suppress automatic audit requests in that client configuration. The mirror SHALL serve approved package metadata and tarballs through local URLs and preserve integrity values.

#### Scenario: npm resolves a scoped package
- **WHEN** npm installs from an approved registry and its metadata refers to an approved tarball
- **THEN** the tarball URL resolves through the mirror and the client verifies its integrity
- **AND** publish and registry audit POST requests are rejected by the mirror

### Requirement: Cargo sparse registry replacement
The launcher SHALL provide Cargo source replacement settings for an active approved sparse registry. The mirror SHALL serve index entries and configure their download endpoint to use local routes while preserving crate checksums.

#### Scenario: Cargo resolves and downloads crates
- **WHEN** Cargo uses the generated configuration to resolve approved dependencies
- **THEN** index entries and crate downloads flow through the mirror and the original checksum remains verifiable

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

### Requirement: Bounded metadata rewrite concurrency and strict route/header parsing
`mirror.py` SHALL bound concurrent metadata index rewrites via a global semaphore (`MAX_CONCURRENT_REWRITES = 8`), combine duplicate `Cache-Control` and `Vary` response headers instead of dropping subsequent values, reject `.` and `..` module segments in `go_route()`, and require `/-/` in the path when classifying `.tgz` npm artifacts in `cache_key()`.

#### Scenario: Duplicate Cache-Control headers are preserved
- **WHEN** an upstream response sends two `Cache-Control` headers where the second carries `no-store`
- **THEN** `header_lines()` combines both values and `cacheable()` treats the response as non-cacheable

#### Scenario: Duplicate Vary headers are preserved
- **WHEN** an upstream response sends `Vary: Accept-Encoding` followed by a second `Vary: Cookie` (or `Vary: *`) header
- **THEN** `header_lines()` combines both values and `cacheable()` treats the response as non-cacheable

#### Scenario: Go sumdb lookup with dot-dot module segment is rejected
- **WHEN** a request targets `sumdb/sum.golang.org/lookup/..@v1.0.0`
- **THEN** `go_route()` rejects the request
