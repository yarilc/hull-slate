# host-ca-trust Specification

## Purpose

Controls whether a wrapper exposes a host CA certificate bundle to tools running inside the container, and which bundle is used.

## Requirements

### Requirement: Host CA trust is disabled by default
The wrapper SHALL NOT mount any host certificate bundle and SHALL NOT set CA bundle environment variables unless host CA trust is enabled.

#### Scenario: Variable not set
- **WHEN** the wrapper starts with `HULL_SLATE_TRUST_HOST_CA` unset
- **THEN** the container has no host certificate mount and no `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` or `NODE_EXTRA_CA_CERTS` variables set by the wrapper

#### Scenario: Variable disabled explicitly
- **WHEN** the wrapper starts with `HULL_SLATE_TRUST_HOST_CA` set to `0`, `false` or `no`
- **THEN** the behavior is the same as when the variable is unset

### Requirement: Host CA trust is enabled by an explicit flag
The wrapper SHALL enable host CA trust when `HULL_SLATE_TRUST_HOST_CA` is set to `1`, `true` or `yes`, case-insensitively. Any other non-empty value SHALL cause the wrapper to fail before starting the container, with an error message that names the variable and the accepted values.

#### Scenario: Variable enabled
- **WHEN** the wrapper starts with `HULL_SLATE_TRUST_HOST_CA` set to `1`
- **THEN** host CA trust is enabled

#### Scenario: Invalid value
- **WHEN** the wrapper starts with `HULL_SLATE_TRUST_HOST_CA` set to `maybe`
- **THEN** the wrapper exits with a non-zero status and prints an error naming `HULL_SLATE_TRUST_HOST_CA` and the accepted values, and no container is started

### Requirement: Bundle selection
When host CA trust is enabled, the wrapper SHALL use the file named by `HULL_SLATE_CA_BUNDLE` if that variable is set. If it is not set, the wrapper SHALL use the first existing file among `/etc/ssl/certs/ca-certificates.crt` and `/etc/pki/tls/certs/ca-bundle.crt`.

#### Scenario: Explicit bundle path
- **WHEN** host CA trust is enabled and `HULL_SLATE_CA_BUNDLE` names an existing file
- **THEN** that file is the bundle exposed to the container

#### Scenario: Default bundle path
- **WHEN** host CA trust is enabled, `HULL_SLATE_CA_BUNDLE` is unset, and `/etc/ssl/certs/ca-certificates.crt` exists
- **THEN** that file is the bundle exposed to the container

#### Scenario: No bundle found
- **WHEN** host CA trust is enabled, `HULL_SLATE_CA_BUNDLE` is unset, and neither default path exists
- **THEN** the wrapper exits with a non-zero status and prints an error asking the user to set `HULL_SLATE_CA_BUNDLE`

#### Scenario: Explicit bundle path missing
- **WHEN** host CA trust is enabled and `HULL_SLATE_CA_BUNDLE` names a file that does not exist
- **THEN** the wrapper exits with a non-zero status and prints an error naming the variable and the path, and no container is started

### Requirement: Read-only bundle mount
When host CA trust is enabled, the wrapper SHALL expose only a private, read-only `0400` staged copy of the selected bundle file to the container at the fixed path, and SHALL pass a private `0400` staged copy for `build-ca` image build secrets (in both the wrapper and setup builds). It SHALL NOT mount the host certificate directory, SHALL NOT make the host trust store writable from the container, and SHALL NOT relabel or modify the operator's host CA bundle file. Staged copies SHALL be removed when the session or build ends.

#### Scenario: Bundle mounted read-only
- **WHEN** host CA trust is enabled
- **THEN** the container sees the selected bundle at the fixed path with read-only access, and the image's own certificate directory remains in place

#### Scenario: Bundle is staged without relabeling the host file
- **WHEN** host CA trust is enabled with a custom bundle file on an SELinux engine
- **THEN** the session stages a private `0400` copy of the bundle's bytes inside the labeled session directory and mounts that copy read-only at the fixed path (and into the session container engine when active)
- **AND** the original host bundle file is never relabeled or modified, and the staged copy is removed when the session ends

#### Scenario: Build secret uses a staged private copy
- **WHEN** host CA trust is enabled during `--hull-build`, an on-demand runtime build, or setup's guard-toolchain build
- **THEN** the build stages a private `0400` copy of the selected bundle in a temporary stage directory (labeled `container_file_t` at `s0` on SELinux engines), passes that copy as `--secret id=build-ca,src=<staged>`, and removes the stage directory after the build ends or fails
- **AND** the original host bundle file is never relabeled or modified

### Requirement: Tools use the mounted bundle
When host CA trust is enabled, the wrapper SHALL set `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` and `NODE_EXTRA_CA_CERTS` to the fixed path of the mounted bundle.

#### Scenario: Environment variables set
- **WHEN** host CA trust is enabled
- **THEN** all four variables are present in the container environment and each points at the mounted bundle path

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
