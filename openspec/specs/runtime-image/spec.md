# runtime-image Specification

## Purpose

The runtime image provides the command-line tools needed by sessions and commands run inside the container.

## Requirements

### Requirement: Runtime image inputs are pinned
The image recipe SHALL install no OpenSpec CLI and SHALL reference the base image by registry digest, using the same pinned base as the other wrappers, so that default toolchains verified on that base stay shared across the family. Any agent CLI or npm package it installs SHALL come from pinned inputs. No floating tag, `latest` specifier or version range SHALL select an image input.

#### Scenario: Build uses recorded versions
- **WHEN** the image is built under explicit maintenance authorization
- **THEN** the base layer comes from the recorded digest
- **AND** `openspec` is not on the image's `PATH` and every npm package or agent CLI it installs comes from pinned inputs

#### Scenario: Unpinned input is rejected by tests
- **WHEN** the recipe references the base image without a digest, or installs an unpinned npm package
- **THEN** the credential-free unit suite fails

### Requirement: Pinned CLI matches the tested policy version
When the runtime image pins an agent CLI, its recorded version SHALL equal the CLI version recorded in the protected network policy's tested metadata. A version change SHALL update both in the same change and record the tested version in the validation record.

#### Scenario: Pinned CLI and policy agree
- **WHEN** the runtime image pins an agent CLI version and the protected policy's `tested.cli` records that version
- **THEN** the credential-free consistency check passes

#### Scenario: Pinned CLI and policy disagree
- **WHEN** the image recipe's pinned CLI version differs from the protected policy's `tested.cli`
- **THEN** the credential-free consistency check fails naming both values

### Requirement: Restricted sessions use an immutable runtime image identity
Offline, mirror and provider launches SHALL resolve the selected runtime image to its immutable image ID before preparation and SHALL create the agent container from that ID. An unresolvable or malformed identity SHALL stop startup. Unrestricted launches MAY keep using the image name.

#### Scenario: Image tag moves during a launch
- **WHEN** the selected tag is rebuilt after a restricted launch has resolved its identity
- **THEN** the session and its qualification check use the resolved ID, not the moved tag

#### Scenario: Identity cannot be resolved
- **WHEN** image inspection fails or returns a malformed ID in a restricted mode
- **THEN** startup fails before agent execution

### Requirement: Proxy image acquisition requires maintenance and a digest
Mirror and provider modes SHALL use the immutable egress proxy image named by `HULL_SLATE_EGRESS_IMAGE`. An absent proxy image SHALL be pulled only with exact `HULL_SLATE_MAINTENANCE=1` and only when the image reference is pinned by digest. Otherwise startup SHALL fail with maintenance guidance before the application executes.

#### Scenario: Proxy image absent without authorization
- **WHEN** the proxy image is absent and maintenance is not authorized or the reference has no digest
- **THEN** startup fails without pulling and names the required operator action

### Requirement: Image package sources use verified HTTPS
The runtime image recipe SHALL fetch Debian packages only from `https://` sources, with TLS peer verification enabled for every fetch. The build SHALL NOT require outbound port 80 and SHALL NOT fall back to plain HTTP. The built image SHALL keep HTTPS Debian sources.

#### Scenario: Host blocks outbound port 80
- **WHEN** the runtime image is built under maintenance authorization on a host where outbound TCP 80 is blocked and HTTPS to the Debian and container registries is reachable
- **THEN** the build completes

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

### Requirement: Separate runtime and session engine images
The runtime image and the session container engine image SHALL remain separate images with distinct inputs and lifecycles. The engine image name SHALL derive from the profile's `images.agent` with the `-engine` suffix, and setup SHALL prepare it without modifying the runtime image. Runtime builds SHALL remain independent of the session engine image. A missing engine image SHALL stop an engine-required launch with setup guidance or the engine opt-out.

#### Scenario: Derived engine image name
- **WHEN** guided setup prepares the session container engine for a profile
- **THEN** setup builds and records the profile's engine image without modifying its agent image

#### Scenario: Required engine image is missing
- **WHEN** a session starts without the engine opt-out and the engine image is missing
- **THEN** the launch stops with guidance to rerun setup or set the engine opt-out, before the application starts

### Requirement: A terminal editor is available in the runtime image
The runtime image SHALL provide the `nano` terminal editor through the `nano` command.

#### Scenario: Invoke nano
- **WHEN** a user runs `nano --version` in a container started from the runtime image
- **THEN** nano reports its version and exits successfully

### Requirement: Bubblewrap is available in the runtime image
The runtime image SHALL provide Bubblewrap through the `bwrap` command.

#### Scenario: Invoke Bubblewrap
- **WHEN** a user runs `bwrap --version` in a container started from the runtime image
- **THEN** Bubblewrap reports its version and exits successfully

### Requirement: Pinned input updates follow explicit maintenance
Documentation SHALL describe the update procedure:
- change the recorded versions or base digest;
- rebuild with exact `HULL_SLATE_MAINTENANCE=1`;
- rerun setup or qualification;
- record the outcome in the validation record.

Runtime sessions SHALL NOT update the pinned inputs.

#### Scenario: Maintainer updates a pinned input
- **WHEN** a maintainer follows the documented procedure to move to a new base digest
- **THEN** the procedure requires maintenance authorization for the build, a dated validation entry and requalification of restricted installations

### Requirement: Python 3 is available in the runtime image
The runtime image SHALL provide the Python 3 interpreter through the `python3` command.

#### Scenario: Invoke Python 3
- **WHEN** a user runs `python3 --version` in a container started from the runtime image
- **THEN** the Python 3 interpreter reports its version and exits successfully

### Requirement: The image working directory exists in a layer
Every `WORKDIR` in the runtime image recipe SHALL name a directory that an earlier build step creates, so that the engine never creates or changes the ownership of the working directory when a container starts.

#### Scenario: Session on a host with a domain UID
- **WHEN** a container starts from the runtime image as a caller whose UID cannot be used for an engine-side chown under `--userns=keep-id`
- **THEN** it does not fail on the image working directory

#### Scenario: Missing directory is rejected by tests
- **WHEN** the recipe declares a `WORKDIR` that no earlier build step creates
- **THEN** the credential-free unit suite fails naming the directory

### Requirement: The runtime image home and working directory
The runtime image SHALL set `HOME=/hull-home`, created in a layer, and use `/workspace` as its working directory. The image home SHALL hold no credentials.

#### Scenario: Image home
- **WHEN** a container is started from the runtime image
- **THEN** `HOME` is `/hull-home`, the working directory is `/workspace`, and `/hull-home` holds no credentials

### Requirement: The runtime image provides the common toolset
The runtime image SHALL install the Debian packages `bash`, `bzip2`, `ca-certificates`, `coreutils`, `curl`, `diffutils`, `file`, `findutils`, `gawk`, `git`, `grep`, `jq`, `less`, `patch`, `podman`, `procps`, `ripgrep`, `sed`, `tar`, `unzip`, `util-linux`, `xz-utils` and `zip`. Python 3, Bubblewrap and `nano` have requirements of their own.

#### Scenario: Common toolset
- **WHEN** the image recipe is inspected
- **THEN** it installs every listed package
