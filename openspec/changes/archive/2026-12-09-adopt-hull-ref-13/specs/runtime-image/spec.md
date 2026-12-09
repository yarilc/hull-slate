# Spec Delta

## MODIFIED Requirements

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
