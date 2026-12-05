# Spec Delta

## MODIFIED Requirements

### Requirement: Runtime image inputs are pinned
The image recipe SHALL install exact `opencode-ai` and `@fission-ai/openspec` versions recorded in the repository and SHALL reference the base image by registry digest. No floating tag, `latest` specifier or version range SHALL select an image input. The recipe SHALL use the npm registry, which verifies each package's recorded integrity. Sessions SHALL NOT change the installed OpenCode or OpenSpec version.

#### Scenario: Build uses recorded versions
- **WHEN** the image is built with `--hull-build`
- **THEN** `opencode --version` and `openspec --version` report exactly the recorded versions and the base layer comes from the recorded digest

#### Scenario: Unpinned input is rejected by tests
- **WHEN** the recipe uses a base image without digest, an OpenCode or OpenSpec package without exact version or with `@latest`, or a third-party OpenCode image
- **THEN** the credential-free unit suite fails

### Requirement: Version updates follow explicit maintenance
Documentation SHALL describe the update procedure:
- record the new OpenCode version, OpenSpec version or base digest in the recipe;
- re-read the OpenCode provider metadata and the permission merge behavior for the new version;
- rebuild explicitly with `--hull-build`;
- rerun the credential-free and real-engine checks, including OpenTUI;
- record the tested versions with the date in the validation record.

#### Scenario: Maintainer updates OpenCode
- **WHEN** a maintainer follows the documented procedure to move to a new OpenCode release
- **THEN** the procedure requires the recorded version, an explicit rebuild, the provider and permission rechecks, a rerun of the checks and a dated validation entry

### Requirement: Default-deny build context
The effective Podman build context MUST allow only the root `Containerfile`, the root `.containerignore`, `network/relay.py`, `network/mux.py` and `network/revisions.py`. The image SHALL copy those three network files to `/opt/hull-egress/` and SHALL NOT contain the guard, which is mounted from the protected installation at launch. Unknown files, nested lookalikes, repository metadata, local state, and credentials MUST be excluded.

#### Scenario: Probe context contents
- **WHEN** a disposable build context includes unknown root files, nested recipe names, and synthetic credentials
- **THEN** a build that copies the whole context sees only the five allowed files, and attempts to consume any unlisted input fail

### Requirement: Proxy image acquisition requires maintenance and a digest
Mirror and provider modes SHALL use the immutable egress proxy image named by `HULL_SLATE_EGRESS_IMAGE`. An absent proxy image SHALL be pulled only with exact `HULL_SLATE_MAINTENANCE=1` and only when the reference is pinned by digest. Otherwise startup SHALL fail with maintenance guidance before agent execution.

#### Scenario: Proxy image absent without authorization
- **WHEN** the proxy image is absent and maintenance is not authorized or the reference has no digest
- **THEN** startup fails without pulling and names the required operator action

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

### Requirement: Separate runtime and session engine images
OpenCode's runtime image (`localhost/hull-slate:latest`, built from `Containerfile`) and its session container engine image (`localhost/hull-slate-engine:latest`, built from `launcher/engine/Containerfile` by guided setup) SHALL remain separate images with distinct inputs and lifecycles. Runtime builds (`--hull-build`) SHALL remain independent of the session engine image.

#### Scenario: Derived engine image name
- **WHEN** guided setup prepares the session container engine for OpenCode's profile (`images.agent = localhost/hull-slate`)
- **THEN** setup builds and records `localhost/hull-slate-engine:latest` without modifying `localhost/hull-slate:latest`
