# Spec Delta

## ADDED Requirements

### Requirement: Architecture-bound guard identity
Restricted startup SHALL verify the native static guard binary and its filter identity against the verified Linux engine architecture. Qualification and proxy readiness SHALL use the matching guard identity.

#### Scenario: Matching guard
- **WHEN** a native aarch64 guest presents a native aarch64 guard with the expected digest and filter identity
- **THEN** the guard is eligible for the selected mode's local qualification with the matching runtime and proxy inputs

#### Scenario: Mismatched binary or qualification
- **WHEN** the guard binary, ready proxy or saved qualification report does not match the active architecture and guard identity
- **THEN** restricted launch fails or requires a fresh protected preparation and gate before any session-controlled code executes
- **AND** no unrestricted or emulated launch is selected

### Requirement: Egress sessions and qualification with enforcing SELinux
Mirror and provider sessions and their qualification SHALL run with SELinux confinement active on eligible rootless engines with SELinux enforcing. The proxy and the agent SHALL use only session files the launch labeled. The gate SHALL label only the scratch directory it creates, and its fixtures SHALL run staged copies of release files. The release, real workspace and persistent state SHALL keep their labels.

#### Scenario: Mirror qualification with enforcing SELinux
- **WHEN** an eligible rootless engine has SELinux enforcing and mirror qualification runs from a release in a home that confined containers cannot read
- **THEN** the gate's shared, isolated and TLS phases run their proxies, fixtures and guarded probes with confinement active
- **AND** each proxy reads its configuration, writes its readiness, socket and logs, and the guarded probe reaches it through the transport

#### Scenario: Provider qualification and sessions
- **WHEN** a profile with authentication methods runs provider qualification or a provider session on such an engine
- **THEN** the proxy, the TLS fixture and the agent use the same labeled session and gate files as in mirror mode

#### Scenario: Gate scratch on an engine without SELinux
- **WHEN** the gate runs on an engine with SELinux disabled
- **THEN** it labels nothing and applies the same checks and report criteria

### Requirement: Offline qualification with enforcing SELinux
Offline qualification SHALL run its full credential-free gate on eligible rootless engines with SELinux enforcing. The gate SHALL confine any relabeling to disposable gate-owned or launch-owned inputs and preserve the permissions and labels of the managed release, real workspace and persistent state. Positive-control endpoints SHALL run confined, at a label the confined control client can reach.

#### Scenario: Offline qualification with enforcing SELinux
- **WHEN** an eligible rootless engine has SELinux in enforcing mode and offline qualification starts with a prepared runtime and native guard
- **THEN** the peer, positive controls and production guarded probes run with SELinux confinement active
- **AND** the gate verifies all existing required controls in both shared and isolated qualification state layouts and publishes a report only after the required evidence and cleanup succeed

#### Scenario: Unix positive controls with enforcing SELinux
- **WHEN** offline qualification runs the Unix positive controls on an engine with SELinux in enforcing mode
- **THEN** the stream, seqpacket and datagram controls exchange bytes with a disposable confined fixture endpoint that shares only the gate-owned synthetic project
- **AND** the guarded probe checks the same socket paths, including the path aliases and the late socket
- **AND** no fixture or control runs with SELinux labeling disabled

#### Scenario: Qualification with SELinux disabled
- **WHEN** the gate runs on an eligible engine with SELinux disabled
- **THEN** the gate applies the same checks and report criteria

#### Scenario: Peer exits before readiness
- **WHEN** the controlled peer or Unix fixture exits or fails to report readiness within the gate deadline
- **THEN** qualification reports the failed fixture stage and, when available, a bounded and sanitized diagnostic from that fixture
- **AND** the gate cleans up only its own resources and issues no successful report

### Requirement: Proxy exit before readiness is reported
Session start SHALL detect an egress proxy container that exits before readiness and stop without waiting for the readiness deadline. The report SHALL give the proxy's exit status and a bounded tail of its output, with control characters removed. A proxy still running at the deadline SHALL keep the deadline report. Each engine query during the wait SHALL be bounded, and the proxy SHALL be removed by the owned cleanup as today.

#### Scenario: Proxy exits during startup
- **WHEN** the proxy exits with status 1 after failing to read its configuration
- **THEN** session start fails within a second of the exit with `egress proxy exited before readiness (status 1)` and the last lines of the proxy's output
- **AND** no agent container is created

#### Scenario: Proxy still running at the deadline
- **WHEN** the proxy keeps running without publishing readiness
- **THEN** session start fails at the deadline with the readiness deadline report

#### Scenario: Hostile proxy output
- **WHEN** the proxy's output holds control characters, terminal escapes or very long lines
- **THEN** the report removes the control characters, keeps at most a fixed number of lines and characters, and cannot inject log records

## MODIFIED Requirements

### Requirement: Capability-based restricted platform prerequisites
Restricted preparation SHALL require native Linux x86_64 or aarch64, including a matching Apple Silicon Podman Machine guest, a rootless Podman server >= 4.9 with Netavark over a verified same-host Unix service, host Python 3, usable Landlock ABI >= 3 and standard OCI seccomp. Exact kernel or server pins and upper version bounds SHALL NOT decide admission. Effective enforcement, protected assets and local qualification SHALL remain mandatory.

#### Scenario: Different kernel and Podman versions
- **WHEN** an installation meets the prerequisites with another kernel or a stable Podman server at or above 4.9
- **THEN** preparation does not reject it for differing from the recorded target, and guard installation and qualification decide readiness

#### Scenario: Missing or unverifiable prerequisite
- **WHEN** architecture, rootless status, service identity, version, backend, ABI or seccomp is unsupported, missing or malformed
- **THEN** preparation fails before agent execution, names the failed prerequisite, and uses no local-engine, rootful, other-backend or unrestricted fallback

#### Scenario: Apple Silicon architecture and prerequisites
- **WHEN** the installed launcher and verified guest engine report native Linux aarch64 and the other prerequisites are met
- **THEN** restricted preparation can proceed to local qualification for the selected mode
- **AND** host-side platform claims or emulated x86_64 binaries cannot satisfy the native architecture check

### Requirement: Full platform support requires transport evidence
Installing both enforcement layers SHALL be necessary but insufficient for restricted startup. A protected installation gate SHALL verify IP, Unix IPC and enabled alternate host-facing transports under the actual kernel, bootstrap, engine, backend and security policy. An uncontained or unassessable path SHALL keep startup unavailable. Socket creation or a missing listener SHALL NOT prove containment.

#### Scenario: Alternate host transport or incomplete evidence
- **WHEN** a platform exposes a non-IP transport such as AF_VSOCK or lacks controlled evidence for a required boundary
- **THEN** local qualification fails until denial is established with syscall tests and positive controls

#### Scenario: New combination qualifies locally
- **WHEN** an eligible native Linux, WSL2 or Apple Silicon Podman Machine installation passes every local check but has no release acceptance entry for its combination
- **THEN** restricted startup proceeds with a visible locally-qualified, not-release-measured notice
- **AND** no distribution matrix, authenticated-provider verification or SELinux/AppArmor compatibility is claimed

#### Scenario: Podman Machine host-facing transports
- **WHEN** a restricted installation in the guest is qualified
- **THEN** the gate verifies the guest-visible host-facing paths, including Podman Machine networking and any reachable alternate socket transports
- **AND** required denials have enforcing syscall evidence or controlled positive controls as applicable to the path

### Requirement: Credential-free local enforcement qualification
`--container-qualify` and an eligible protected managed restricted launch needing fresh evidence SHALL run a bounded credential-free gate through the production launch and guard path and write a protected report. The qualified code identity SHALL include `launcher/core.sh` and `agent/launcher.sh`. Required denial checks SHALL have positive controls or show enforcing syscall rejection; missing fixtures, skipped checks, unrelated connectivity failure, or unavailable transport evidence SHALL fail qualification.

#### Scenario: Mandatory IP and IPC controls
- **WHEN** offline, mirror or provider mode is qualified
- **THEN** the gate verifies direct IPv4/IPv6 denial, no external DNS/UDP path, denial of existing and late external Unix endpoints, host-bind socket publication, alternate socket families and pair retargeting
- **AND** loopback and connected-pair exchange, descendant enforcement and caller-owned file persistence succeed

#### Scenario: Provider boundary qualification
- **WHEN** provider mode is qualified
- **THEN** controlled TLS endpoints exercise matching CONNECT/SNI with certificate verification, zero-byte rejection of mismatched SNI, denied authority and fail-closed channel or proxy loss
- **AND** fixture policies and certificates never modify production inventories or CA defaults

#### Scenario: Probe or smoke check is insufficient
- **WHEN** only an ABI query, socket creation, version query or a smoke check succeeds
- **THEN** no successful report is issued and restricted startup stays blocked

#### Scenario: Documented requalification triggers
- **WHEN** the host reboots, or the active SELinux/AppArmor policy cannot be identified
- **THEN** a protected managed launch qualifies on the new boot before application execution, and a direct manual launch requires `--container-qualify` for that boot
- **AND** an unidentifiable policy prevents evidence reuse and forces full qualification before restricted application execution
- **AND** the shipped release acceptance inventory is empty and the gate cannot add entries, so no installation reports release-measured

#### Scenario: Host kernel without IPv6
- **WHEN** the engine host has no IPv6 support, observed as a missing `/proc/sys/net/ipv6` and `EAFNOSUPPORT` on `AF_INET6` socket creation
- **THEN** the gate uses an IPv4-only positive-control network and peer
- **AND** the IPv6 denial is evidenced by `EAFNOSUPPORT` on `AF_INET6` socket creation in both the unconfined control and the guarded probe
- **AND** every other required check runs unchanged

#### Scenario: Inconsistent IPv6 evidence
- **WHEN** the detected IPv6 state is neither clearly present nor clearly absent, or the fixture network, peer addresses, control or guarded probe contradict it
- **THEN** qualification fails without a report and without falling back to the other path

#### Scenario: IPv6 state is bound to the report
- **WHEN** a report was issued for one IPv6 state and the host later runs with the other state
- **THEN** the report is stale and restricted startup requires new qualification evidence

#### Scenario: Mirror boundary qualification
- **WHEN** mirror or provider mode is qualified
- **THEN** a protected fixture independently demonstrates an approved read through the production guard, relay and trusted service, and denial of writes, disallowed routes and client credentials at the upstream
- **AND** fixture policy and trust inputs remain isolated from production inputs, mirror and offline modes deny provider CONNECT, and loss of the trusted peer fails closed
- **AND** reports bind the installed mirror implementation, protocol and fixture revisions

### Requirement: Mandatory inherited IPC enforcement
Restricted sessions SHALL admit native Linux and Linux guest installations on matching x86_64 or aarch64 engines with usable Landlock ABI >= 3, using filesystem confinement plus an additional in-process seccomp filter installed before agent code. Restrictions SHALL survive descendants. The standard OCI seccomp profile and any active SELinux/AppArmor policy SHALL stay active; their enabled status alone SHALL NOT reject preparation, and compatibility with them SHALL NOT be guaranteed.

#### Scenario: Unsupported or blocked kernel features
- **WHEN** the ABI is below 3, the Landlock rules or the additional filter cannot install, or the syscall architecture is unsupported
- **THEN** startup fails before OpenCode, Bash, the relay or application initialization
- **AND** no privilege addition, weakened OCI profile, kernel change or unrestricted retry occurs

#### Scenario: Native approvals cannot remove confinement
- **WHEN** a session forks, execs, creates threads, or runs OpenCode tools
- **THEN** all agent-controlled descendants keep both enforcement layers and cannot acquire unfiltered external peers

#### Scenario: Active security modules
- **WHEN** native Linux reports SELinux or AppArmor enabled
- **THEN** preparation evaluates actual enforcement and local qualification without rejecting the enabled status alone
- **AND** a policy denial stops preparation without disabling modules, relabeling or adding privileges
