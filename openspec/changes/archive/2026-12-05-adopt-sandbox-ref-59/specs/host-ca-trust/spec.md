# Spec Delta

## ADDED Requirements

### Requirement: Qualification stages the CA bundle on SELinux
With host CA trust enabled on an SELinux engine, restricted qualification SHALL hash the selected bundle from a private, read-only staged copy in the confined identity probe. It SHALL preserve the source bytes and label, remove the stage after success or failure, and fail qualification if staging or the probe fails.

#### Scenario: Imported or custom CA bundle on SELinux
- **WHEN** restricted setup or a managed launch qualifies with host CA trust enabled on an SELinux engine
- **THEN** the probe mounts a private `0400` copy of the selected bundle from its labeled stage as read-only
- **AND** the qualification identity contains the digest of the bytes read by the probe

#### Scenario: Failed CA staging
- **WHEN** qualification cannot create, label or write the probe's CA stage
- **THEN** it refuses to publish a successful report and removes any stage it created

#### Scenario: Host CA trust disabled
- **WHEN** restricted qualification runs with host CA trust disabled
- **THEN** the probe runs without a host CA mount or CA stage

## MODIFIED Requirements

### Requirement: Read-only bundle mount
When host CA trust is enabled, the wrapper SHALL expose only a private, read-only `0400` staged copy of the selected bundle file to the container at `/opencode-home/ca/bundle.pem`, and SHALL pass a private `0400` staged copy for `build-ca` image build secrets (in both the wrapper and setup builds). It SHALL NOT mount the host certificate directory or make the host trust store writable from the container, and SHALL NOT relabel or modify the operator's host CA bundle file. Staged copies SHALL be removed when the session or build ends. With an isolated state home, the wrapper SHALL create the private `ca` mount parent itself.

#### Scenario: Bundle mounted read-only
- **WHEN** host CA trust is enabled
- **THEN** the container sees the selected bundle at `/opencode-home/ca/bundle.pem` read-only, and the image's own certificate directory remains in place

#### Scenario: Bundle is staged without relabeling the host file
- **WHEN** host CA trust is enabled with a custom bundle file on an SELinux engine
- **THEN** the session stages a private `0400` copy of the bundle's bytes inside the labeled session directory and mounts that copy read-only at the fixed path (and into the session container engine when active)
- **AND** the original host bundle file is never relabeled or modified, and the staged copy is removed when the session ends

#### Scenario: Build secret uses a staged private copy
- **WHEN** host CA trust is enabled during `--container-build`, an on-demand runtime build, or setup's guard-toolchain build
- **THEN** the build stages a private `0400` copy of the selected bundle in a temporary stage directory (labeled `container_file_t` at `s0` on SELinux engines), passes that copy as `--secret id=build-ca,src=<staged>`, and removes the stage directory after the build ends or fails
- **AND** the original host bundle file is never relabeled or modified
