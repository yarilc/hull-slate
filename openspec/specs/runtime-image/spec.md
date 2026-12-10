# runtime-image Specification

## Purpose

Provide one generic, reproducible OpenCode runtime image with the common toolset, pinned inputs, an explicit update procedure and a default-deny build context.

## Requirements

### Requirement: Generic image with the common toolset
The image SHALL be built on `docker.io/library/node:22-bookworm-slim` referenced by digest and SHALL provide OpenCode and the common toolset shared with the other wrappers. It SHALL NOT contain a user name, UID, GID or home derived from the caller, and its entrypoint SHALL run OpenCode directly.

#### Scenario: Common toolset
- **WHEN** the recipe is inspected
- **THEN** it installs `bash`, `bubblewrap`, `bzip2`, `ca-certificates`, `coreutils`, `curl`, `diffutils`, `file`, `findutils`, `gawk`, `git`, `grep`, `jq`, `less`, `nano`, `patch`, `podman`, `procps`, `python3`, `ripgrep`, `sed`, `tar`, `unzip`, `util-linux`, `xz-utils` and `zip`

#### Scenario: Tool inventory
- **WHEN** image verification runs in a session as the mapped non-root user with the operator toolchain library disabled
- **THEN** each listed tool and `opencode` are available, `openspec` is absent, and the image metadata defines no user-specific build argument

#### Scenario: Interactive interface on glibc
- **WHEN** OpenTUI starts in a PTY on the generic image with the executable `/tmp`
- **THEN** the interface renders and quits cleanly

### Requirement: Runtime image inputs are pinned
The image recipe SHALL install OpenCode from recorded per-architecture official release archives verified against recorded SHA-256 checksums, and reference the base image by digest. It SHALL NOT install OpenSpec or any other npm package: OpenSpec comes from the operator toolchain library. Sessions SHALL NOT change the installed versions.

#### Scenario: Build uses recorded versions
- **WHEN** the image is built for `amd64` or `arm64` with `--hull-build`
- **THEN** OpenCode comes from that architecture's recorded release tarball, passes strict SHA-256 verification, installs as `/usr/local/bin/opencode`, and the base layer comes from the recorded digest
- **AND** `opencode --version` reports `opencode v<OPENCODE_VERSION>` and `command -v openspec` fails inside the image

#### Scenario: Checksum mismatch
- **WHEN** the downloaded OpenCode archive does not match its recorded SHA-256
- **THEN** the build fails without installing the binary

#### Scenario: Unsupported architecture
- **WHEN** an image build runs on an architecture without a recorded OpenCode URL and SHA-256
- **THEN** the build fails with an explicit diagnostic without installing a binary

#### Scenario: Unpinned input is rejected by tests
- **WHEN** the recipe omits the base digest, omits an architecture URL or 64-hex SHA-256, weakens checksum or TLS verification, installs OpenSpec or any other npm package, adds an npm-only CA export, references a third-party OpenCode image, or invokes an unpinned install script
- **THEN** the credential-free unit suite fails

#### Scenario: Host CA trust applies to the OpenCode download
- **WHEN** `--hull-build` builds the runtime image with host CA trust enabled via the optional `build-ca` secret
- **THEN** the OpenCode tarball fetch verifies TLS against the image CA bundle appended with that secret in a temporary file removed in the same build step

### Requirement: Version updates follow explicit maintenance
Documentation SHALL describe the update procedure:
- record the new OpenCode version and per-architecture URLs/SHA-256 checksums or base digest; OpenSpec is not an image input, it comes from the operator toolchain library;
- re-read provider metadata, active `OPENCODE_DISABLE_*` switches, and v2 `permissions` merge behavior;
- rebuild with `--hull-build`;
- rerun credential-free and real-engine checks, including OpenTUI;
- record tested versions and date in the validation record.

#### Scenario: Maintainer updates OpenCode
- **WHEN** a maintainer follows the documented procedure to move to a new OpenCode release
- **THEN** the procedure requires recorded URLs/checksums and versions, an explicit rebuild, provider/switch/permission rechecks, a rerun of the checks, and a dated validation entry

### Requirement: Default-deny build context
The effective Podman build context MUST allow only the root `Containerfile`, the root `.containerignore`, `network/relay.py`, `network/mux.py` and `network/revisions.py`. The image SHALL copy those three network files to `/opt/hull-egress/` and SHALL NOT contain the guard, which is mounted from the protected installation at launch. Unknown files, nested lookalikes, repository metadata, local state, and credentials MUST be excluded.

#### Scenario: Probe context contents
- **WHEN** a disposable build context includes unknown root files, nested recipe names, and synthetic credentials
- **THEN** a build that copies the whole context sees only the five allowed files, and attempts to consume any unlisted input fail

### Requirement: Pinned CLI matches the tested policy version
The pinned OpenCode version SHALL equal the CLI version recorded in the protected network policy's tested metadata. A version change SHALL update both in the same change and record the tested version in the validation record.

#### Scenario: Versions diverge
- **WHEN** the pinned OpenCode version differs from the policy's tested CLI field
- **THEN** the credential-free unit suite fails and names both versions

### Requirement: Restricted sessions use an immutable runtime image identity
Offline, mirror and provider launches SHALL resolve the selected runtime image to its immutable image ID before preparation and SHALL create the agent container from that ID. An unresolvable or malformed identity SHALL stop startup. Unrestricted launches MAY keep using the image name.

#### Scenario: Image tag moves during a launch
- **WHEN** the selected tag is rebuilt after a restricted launch has resolved its identity
- **THEN** the session and its qualification check use the resolved ID, not the moved tag

#### Scenario: Identity cannot be resolved
- **WHEN** image inspection fails or returns a malformed ID in a restricted mode
- **THEN** startup fails before agent execution

### Requirement: Proxy image acquisition requires maintenance and a digest
Mirror and provider modes SHALL use the immutable egress proxy image named by `HULL_SLATE_EGRESS_IMAGE`. An absent proxy image SHALL be pulled only with exact `HULL_SLATE_MAINTENANCE=1` and only when the reference is pinned by digest. Otherwise startup SHALL fail with maintenance guidance before agent execution.

#### Scenario: Proxy image absent without authorization
- **WHEN** the proxy image is absent and maintenance is not authorized or the reference has no digest
- **THEN** startup fails without pulling and names the required operator action

### Requirement: Image package sources use verified HTTPS
The runtime image recipe SHALL fetch Debian packages only from `https://` sources, with TLS peer verification enabled for every fetch. The build SHALL NOT require outbound port 80 and SHALL NOT fall back to plain HTTP. The built image SHALL keep HTTPS Debian sources.

#### Scenario: Host blocks outbound port 80
- **WHEN** the runtime image is built under maintenance authorization with outbound TCP 80 blocked and HTTPS access to the Debian repositories, the base image registry and the recorded OpenCode GitHub Release archive, including HTTPS redirects
- **THEN** the build completes and a container started directly from that image reports the recorded OpenCode version, with `command -v openspec` failing

#### Scenario: Built image keeps HTTPS sources
- **WHEN** a user inspects the Debian source configuration inside a container started from the runtime image
- **THEN** every Debian source URI uses `https://`

#### Scenario: Insecure transport is rejected by tests
- **WHEN** the recipe uses a plain-HTTP Debian source or disables apt TLS peer or host verification
- **THEN** the credential-free unit suite fails and names the violation

### Requirement: Package-source trust bootstrap uses pinned inputs and opt-in host CA
Before Debian `ca-certificates` is installed, the recipe SHALL verify HTTPS package fetches with roots from the digest-pinned base image, plus the operator's selected CA bundle only when host CA trust is enabled. It SHALL add no image, digest or download input. It SHALL remove the bootstrap bundle in the same build step, and the built image SHALL contain Debian `ca-certificates`.

#### Scenario: No bootstrap residue
- **WHEN** a user lists the bootstrap bundle path inside a container started from the runtime image
- **THEN** the file does not exist
- **AND** the Debian `ca-certificates` package is installed

#### Scenario: Host CA trust disabled
- **WHEN** setup or `--hull-build` builds the runtime image with host CA trust disabled
- **THEN** the build receives no host CA bundle and verifies only against the base image's roots

#### Scenario: TLS-intercepting network with host CA trust
- **WHEN** setup or `--hull-build` builds the runtime image with host CA trust enabled and a CA bundle that includes the network's interception CA
- **THEN** the build receives that bundle only as a build secret, the HTTPS package fetches verify against it, and the build completes

#### Scenario: Host CA bundle is not persisted
- **WHEN** a user searches a container started from an image built with host CA trust enabled
- **THEN** neither the bootstrap bundle nor the build secret is present in the image

### Requirement: Image working directory exists in the image
The runtime image SHALL contain its configured working directory `/workspace` in an image layer, owned by root with mode 755, so that a container started without `--workdir` never makes the engine create or chown it at start.

#### Scenario: Container started without an explicit workdir
- **WHEN** a qualification gate container starts from the runtime image without `--workdir`
- **THEN** the engine uses the existing `/workspace` and performs no workdir creation or ownership change

#### Scenario: Host with a large domain UID
- **WHEN** the caller's UID, for example 31600276, cannot be used for an engine-side chown under `--userns=keep-id`
- **THEN** qualification containers still start, because no workdir chown is needed

#### Scenario: Recipe regression is rejected by tests
- **WHEN** the recipe declares `WORKDIR /workspace` without creating `/workspace` in a build step
- **THEN** the credential-free unit suite fails

### Requirement: Separate runtime and session engine images
OpenCode's runtime image (`localhost/hull-slate:latest`, built from `Containerfile`) and its session container engine image (`localhost/hull-slate-engine:latest`, built from `launcher/engine/Containerfile` by guided setup) SHALL remain separate images with distinct inputs and lifecycles. Runtime builds (`--hull-build`) SHALL remain independent of the session engine image.

#### Scenario: Derived engine image name
- **WHEN** guided setup prepares the session container engine for OpenCode's profile (`images.agent = localhost/hull-slate`)
- **THEN** setup builds and records `localhost/hull-slate-engine:latest` without modifying `localhost/hull-slate:latest`
