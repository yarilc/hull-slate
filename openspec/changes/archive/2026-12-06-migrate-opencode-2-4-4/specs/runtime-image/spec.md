# runtime-image Spec Delta

## MODIFIED Requirements

### Requirement: Runtime image inputs are pinned
The image recipe SHALL install OpenCode from recorded per-architecture official Linux release archive URLs (`amd64` and `arm64`), verified against recorded SHA-256 checksums before installation, using the image's CA roots plus the optional `build-ca` secret. It SHALL install an exact `@fission-ai/openspec` version from npm and reference the base image by registry digest, with no floating tags, `latest` specifiers, or version ranges. Sessions SHALL NOT change the installed versions.

#### Scenario: Build uses recorded versions
- **WHEN** the image is built for `amd64` or `arm64` with `--hull-build`
- **THEN** OpenCode comes from that architecture's recorded release tarball, passes strict SHA-256 verification, and installs as `/usr/local/bin/opencode`
- **AND** `opencode --version` reports `opencode v<OPENCODE_VERSION>`, `openspec --version` reports `<OPENSPEC_VERSION>`, and the base layer comes from the recorded digest

#### Scenario: Checksum mismatch
- **WHEN** the downloaded OpenCode archive does not match its recorded SHA-256
- **THEN** the build fails without installing the binary

#### Scenario: Unsupported architecture
- **WHEN** an image build runs on an architecture without a recorded OpenCode URL and SHA-256
- **THEN** the build fails with an explicit diagnostic without installing a binary

#### Scenario: Unpinned input is rejected by tests
- **WHEN** the recipe omits the base digest, omits an architecture URL or 64-hex SHA-256, weakens checksum or TLS verification, installs OpenSpec without an exact version or with `@latest`, references a third-party OpenCode image, or invokes an unpinned install script
- **THEN** the credential-free unit suite fails

#### Scenario: Host CA trust applies to the OpenCode download
- **WHEN** `--hull-build` builds the runtime image with host CA trust enabled via the optional `build-ca` secret
- **THEN** the OpenCode tarball fetch verifies TLS against the image CA bundle appended with that secret in a temporary file removed in the same build step

### Requirement: Version updates follow explicit maintenance
Documentation SHALL describe the update procedure:
- record the new OpenCode version and per-architecture URLs/SHA-256 checksums, OpenSpec version, or base digest;
- re-read provider metadata, active `OPENCODE_DISABLE_*` switches, and v2 `permissions` merge behavior;
- rebuild with `--hull-build`;
- rerun credential-free and real-engine checks, including OpenTUI;
- record tested versions and date in the validation record.

#### Scenario: Maintainer updates OpenCode
- **WHEN** a maintainer follows the documented procedure to move to a new OpenCode release
- **THEN** the procedure requires recorded URLs/checksums and versions, an explicit rebuild, provider/switch/permission rechecks, a rerun of the checks, and a dated validation entry
