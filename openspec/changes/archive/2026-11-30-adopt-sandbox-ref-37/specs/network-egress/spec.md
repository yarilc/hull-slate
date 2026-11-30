# Spec Delta

## ADDED Requirements

### Requirement: Mirror request visibility disclosure
Shared help, setup guidance and the network contract SHALL disclose that approved upstreams can observe allowed request paths and timing. They SHALL describe HTTP on the confined loopback endpoint and verified HTTPS from the trusted mirror to each upstream. Documentation SHALL identify offline mode as the option with no external channel.

#### Scenario: Operator reads the mirror network contract
- **WHEN** the operator inspects help or the network contract for a mode using the mirror
- **THEN** the text explains the residual channel through approved requests and preserves the separate description of provider end-to-end TLS

## MODIFIED Requirements

### Requirement: Operator-selected runtime modes
The wrapper SHALL accept `OPENCODE_CONTAINER_NETWORK=offline|mirror|provider|unrestricted` from explicit configuration or the validated managed launcher. Unset or empty selects `provider`, stopping with setup guidance when provider settings are missing; `mirror` requires explicit selection or a validated saved choice. Other values fail before image operations. Only explicit `unrestricted` removes the destination boundary; writable files SHALL NOT broaden it.

#### Scenario: Missing and invalid selection
- **WHEN** an ordinary invocation leaves the mode unset or empty without provider settings
- **THEN** it exits nonzero with setup-required guidance naming `--container-setup` and `OPENCODE_CONTAINER_NETWORK`, before any engine call or state creation
- **AND** an unknown nonempty mode fails with an invalid-mode diagnostic without image operations or agent startup

#### Scenario: Provider by default
- **WHEN** the mode is unset and the provider settings select a protected installation, policy and proxy image
- **THEN** the session runs in provider mode with all provider requirements

#### Scenario: Policy cannot escalate itself
- **WHEN** workspace settings, `opencode.json`, `OPENCODE_CONFIG*` variables, plugins, application state or commands request a broader policy or remove proxy variables
- **THEN** the running session keeps its operator-selected outer boundary

#### Scenario: Explicit offline operation
- **WHEN** an operator selects offline mode
- **THEN** all restricted platform, protected-installation, guard and qualification requirements apply
- **AND** the session cannot reach external services, including every model provider

#### Scenario: Explicit provider or unrestricted operation
- **WHEN** an operator selects provider or unrestricted mode
- **THEN** the mode keeps its policy, authority, prerequisite and separate maintenance requirements
- **AND** failed restricted preparation never falls back to unrestricted networking

#### Scenario: Unrestricted keeps current behavior
- **WHEN** an operator selects `unrestricted`
- **THEN** the session has direct networking with the common launcher hardening, refuses exact `OPENCODE_CONTAINER_PODMAN=1`, starts a private session engine only when the library holds images, and needs no host Python, guard or qualification report

#### Scenario: Qualification is not an ordinary session
- **WHEN** `--container-qualify` runs with no effective mode
- **THEN** it qualifies the default mode, `provider`, with its protected fixtures, as the launcher and every Python helper resolve it
- **AND** neither the operation nor its internal probe admits an arbitrary application command or bypasses enforcement

#### Scenario: Explicit mirror operation
- **WHEN** an operator explicitly selects `mirror`, or the validated managed launcher supplies saved `mirror` mode
- **THEN** restricted guard, protected-installation, mirror service and qualification requirements apply without provider policy or authentication
- **AND** failed restricted preparation never falls back to unrestricted networking

#### Scenario: Toolchains or workspace request mirror profiles in offline mode
- **WHEN** the effective mode is offline and a workspace or toolchain names mirror profiles
- **THEN** the session starts without the mirror, relay egress descriptor or external access

### Requirement: Restricted sessions have no direct external path
Offline sessions SHALL have only their own loopback services. Mirror-enabled sessions SHALL reach approved read-only upstreams through the trusted mirror; provider sessions SHALL additionally reach approved CONNECT destinations through the trusted proxy frontend. Restricted sessions SHALL have no direct Internet route or secondary unrestricted attachment and SHALL deny host, LAN, metadata, other sessions and proxy administration. Unsupported enforcement stops startup.

#### Scenario: Direct connection attempts
- **WHEN** a restricted session tries direct IPv4/IPv6 sockets, host aliases, the host gateway, private destinations or a second session
- **THEN** those connections fail independently of client proxy settings

#### Scenario: Host or shared namespace defaults
- **WHEN** engine defaults would share host PID/IPC namespaces or those of another container
- **THEN** the restricted launch selects private namespaces and exposes no host process or IPC handles
- **AND** the proxy remains outside the agent's PID/IPC domains

#### Scenario: Backend cannot enforce isolation
- **WHEN** the rootless backend, its version or resource setup cannot establish the boundary
- **THEN** startup fails with a diagnostic and cleans up owned resources without starting the agent

#### Scenario: Mirror session with no provider
- **WHEN** a qualified mirror session starts with an approved upstream profile
- **THEN** approved dependency reads are reachable through the mirror
- **AND** provider CONNECT, direct external connections and proxy administration are unavailable

### Requirement: OpenCode local services and tools under the outer boundary
OpenTUI, the local OpenCode server, LSP servers, formatters, plugins and local MCP servers SHALL run under the guard in offline, mirror and provider modes. Their communication SHALL be limited to own-loopback TCP, pipes and connected socket pairs. A component needing a named Unix socket, host service or unapproved endpoint SHALL fail with documented guidance. OpenCode permissions and YOLO SHALL NOT broaden or weaken the guard.

#### Scenario: Interactive session in a restricted mode
- **WHEN** OpenTUI starts in a PTY in offline, mirror or provider mode, connects to its local server and quits
- **THEN** the interface renders and exits cleanly, with the server reached over loopback without the relay

#### Scenario: Component needs an unavailable transport
- **WHEN** an LSP server, plugin or local MCP server requires a named Unix socket, a host service or an unapproved remote host
- **THEN** that component fails while the session and its outer restrictions stay unchanged
- **AND** the README and the validation record name the component and the failure

#### Scenario: Permission bypass enabled
- **WHEN** `OPENCODE_CONTAINER_YOLO` or `OPENCODE_PERMISSION` allows every tool
- **THEN** the outer guard, network and proxy restrictions remain unchanged

### Requirement: External Unix endpoints are denied
Restricted processes SHALL be unable to connect or explicitly send to unapproved external Unix endpoints through mounts or aliases, including sockets created after startup. Mirror and provider modes SHALL each keep only one bootstrap-verified preconnected proxy data channel as an external Unix exception; offline SHALL keep none. A socket's presence in a permitted mount SHALL NOT authorize its use.

#### Scenario: Host socket in a shared tree
- **WHEN** a host service exposes a stream, datagram or seqpacket Unix socket in the workspace, worktree parent, OpenCode state directories or isolated home, before or after startup
- **THEN** agent connection and explicit-recipient sends to it fail
- **AND** renaming, symlinking, hard-linking or alternate pathnames do not authorize it

#### Scenario: Proxy exception is a preconnected channel
- **WHEN** mirror or provider preparation connects to the verified session frontend before confinement
- **THEN** only that connected policy-filtered channel survives into the confined relay
- **AND** new connections, socket replacement and channel death cannot broaden access or trigger unfiltered reconnection

#### Scenario: External abstract socket
- **WHEN** an agent attempts to create a Unix socket for an external abstract endpoint
- **THEN** creation is denied independently of pathname permissions or writable settings

### Requirement: Trusted bootstrap and descriptor hygiene
Restricted startup SHALL use a protected native bootstrap that confines the session before untrusted loaders, interpreters, environment hooks or settings execute. It SHALL close unrelated inherited descriptors and leave no unconfined agent-side supervisor. Only validated standard I/O and the mirror or provider relay's verified preconnected egress data channel SHALL survive preparation.

#### Scenario: Early execution or descriptor injection
- **WHEN** image, workspace or state settings attempt pre-policy execution, an unexpected descriptor is inherited, or the bootstrap identity or rule installation is invalid
- **THEN** startup rejects the condition or closes the descriptor before any agent-controlled code executes
- **AND** connected host sockets cannot bypass the policy through inherited handles, descriptor transfer or asynchronous I/O

#### Scenario: Relay channel for mirror or provider mode
- **WHEN** a restricted startup in mirror or provider mode establishes an egress relay
- **THEN** only ordinary validated standard I/O and the confined relay's verified preconnected egress data channel survive preparation

### Requirement: Bounded multiplexed proxy data transport
Provider mode SHALL carry concurrent, independently authorized CONNECT and mirror streams over its sole preconnected channel using a protected versioned protocol; mirror mode SHALL carry only mirror streams and refuse CONNECT. Stream, frame, queue and flow-control resources SHALL be bounded, and invalid state or channel death SHALL fail closed. Idle channels SHALL NOT expire while partial frames and operations keep finite deadlines; stream failures preserve unrelated streams.

#### Scenario: Repeated and concurrent tunnels
- **WHEN** clients open concurrent tunnels or more sequential tunnels than the concurrency limit
- **THEN** each connection independently passes authority, DNS and address checks
- **AND** TLS, streaming, supported WebSockets and backpressure operate within bounded resources

#### Scenario: Malformed transport and channel death
- **WHEN** clients send invalid versions, lengths, stream IDs, state transitions or credits, or the channel dies
- **THEN** affected operations fail closed with sanitized diagnostics and no unfiltered reconnection

#### Scenario: Resume after an idle prompt
- **WHEN** a healthy provider session receives no transport frames for longer than 300 seconds
- **THEN** a subsequent approved TLS request succeeds through the original channel without restarting the session

#### Scenario: A partial frame stalls
- **WHEN** a peer starts a frame but does not complete it within the finite frame deadline
- **THEN** the channel closes and pending operations terminate, and partial progress does not extend the deadline

#### Scenario: One stream fails while another carries traffic
- **WHEN** a tunnel is cancelled, fails an operation or exceeds its close-acknowledgement deadline on a healthy transport
- **THEN** its operations terminate within finite bounds
- **AND** other tunnels continue and a new authorized tunnel succeeds on the same channel

#### Scenario: Concurrent CONNECT and dependency requests
- **WHEN** a provider session uses both stream types through the same channel
- **THEN** each request passes the policy for its stream type
- **AND** mirror concurrency cannot consume the reserved provider capacity and failed mirror streams release resources without disrupting healthy CONNECT streams

#### Scenario: Stale transport revision
- **WHEN** installed egress components disagree on the supported transport revision or startup identity
- **THEN** restricted egress startup fails before the application executes

### Requirement: Exact destination enforcement outside the agent
For provider CONNECT, a trusted proxy outside agent control SHALL allow only normalized exact policy hostnames and approved ports, normally 443. It SHALL reject unapproved IP literals, wildcard or suffix matches, ambiguous authorities, unsafe ports and unsupported methods. TLS SHALL stay end-to-end without decryption or disabled certificate verification.

#### Scenario: Authority validation
- **WHEN** a client requests an approved exact hostname on its approved port
- **THEN** the proxy evaluates it for connection
- **AND** deceptive suffixes, userinfo, malformed authorities, unapproved ports, literals and wildcards are rejected

#### Scenario: Redirect or tunnel target changes
- **WHEN** an approved HTTPS response redirects the client to an unapproved hostname
- **THEN** a new connection to that hostname is denied
- **AND** documentation makes no claim to inspect encrypted paths, payloads, HTTP Host or authority, domain fronting with matching SNI, or provider-side forwarding

#### Scenario: Verified upstream for mirror requests
- **WHEN** a restricted session makes a dependency mirror request
- **THEN** the trusted mirror enforces the verified HTTPS upstream requirements of the dependency mirror capability

### Requirement: Trusted DNS and connection-time address validation
Only trusted infrastructure SHALL resolve approved upstream names. Each connection SHALL use an address validated against denied IPv4/IPv6 special, private, loopback, link-local and metadata ranges without a second unchecked resolution. An approved mirror LAN exception SHALL apply only to its exact upstream scope. Restricted agents SHALL have no external DNS, UDP/QUIC or alternate direct transport.

#### Scenario: Rebinding and mixed address records
- **WHEN** an approved name resolves to a forbidden IPv4/IPv6 address, including mapped IPv4 or a mixed public/private answer
- **THEN** the proxy refuses the connection without connecting to the forbidden address

#### Scenario: Arbitrary DNS and alternate transports
- **WHEN** a tool sends DNS queries, UDP, QUIC or traffic to a resolver or unapproved destination
- **THEN** the traffic cannot leave the restricted session, and local name handling forwards no agent-selected names upstream

### Requirement: Optional traffic remains opt-in
Offline, mirror and provider sessions SHALL disable automatic updates, default plugin downloads, LSP binary downloads, remote model catalog fetches and session sharing where supported. The wrapper SHALL set protected values last so writable configuration, forwarded variables and toolchains cannot override them. Missing controls SHALL NOT broaden the allowlist. Shell and YOLO modes SHALL keep the same outer restrictions.

#### Scenario: Optional feature attempts outbound access
- **WHEN** a disabled feature or writable setting attempts an update, plugin, LSP, catalog, share, telemetry or MCP request to an unapproved host
- **THEN** the proxy denies it without adding vendor or CDN wildcards

#### Scenario: Protected values cannot be overridden
- **WHEN** the operator lists an optional-traffic variable in `OPENCODE_CONTAINER_ENV_VARS` or the host sets it to another value
- **THEN** the session receives the protected value, and the forwarding list skips the name with a notice

#### Scenario: Toolchain cannot reenable optional traffic
- **WHEN** a default toolchain in the shared library sets `OPENCODE_DISABLE_AUTOUPDATE=0` or another disable control, in a restricted mode
- **THEN** the session receives the protected value `1`

#### Scenario: Provider-hosted tools
- **WHEN** OpenCode uses a provider-hosted tool such as remote web search
- **THEN** documentation states that this network activity happens at the provider, outside the local boundary

### Requirement: Session-owned egress resource lifecycle
Proxy resources, setup channels, transport endpoints, configuration and local clients SHALL have unique recoverable session ownership under `io.opencode-container.*` labels. Setup failure SHALL stop launch and remove only owned resources. Cleanup SHALL share the launcher's bounded shutdown budget and preserve the primary exit status. Proxy failure SHALL leave outbound attempts closed without changing mode.

#### Scenario: Concurrent sessions and setup interruption
- **WHEN** sessions with different policies start concurrently or setup is interrupted after resource creation
- **THEN** identities remain distinct and cleanup removes only the interrupted session's resources

#### Scenario: Bootstrap fails after proxy setup
- **WHEN** confinement or descriptor validation fails after the session proxy exists
- **THEN** no agent code runs, the failure status is preserved, and only owned resources are removed within the shutdown budget

#### Scenario: Proxy failure
- **WHEN** the proxy becomes unavailable during a mirror or provider session
- **THEN** later outbound attempts fail and the agent receives no alternate network attachment

### Requirement: Redacted actionable diagnostics
Startup SHALL report the mode, selected provider profile and policy revision when applicable, and active mirror profile names and revisions in mirror-enabled modes. Protected logs SHALL distinguish proxy unavailability, DNS failure, destination rejection and provider authentication failure when observable. Denial records SHALL contain only the bounded sanitized destination and port, session identity and reason, never credentials, token URLs, headers, bodies or prompts.

#### Scenario: Malicious diagnostic input
- **WHEN** a rejected request includes userinfo, control characters, authorization data or a token-bearing URL
- **THEN** logs omit secrets and raw request content and report a bounded reason without log injection

### Requirement: Credential-free local enforcement qualification
`--container-qualify` SHALL run a bounded credential-free gate through the production launch and guard path and SHALL write a protected report. The qualified code identity SHALL include the shared launcher core and the agent launcher part. Required denial checks SHALL have positive controls or show enforcing syscall rejection. Missing fixtures, unrelated connectivity failure, skipped checks and unavailable transport evidence SHALL fail qualification.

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
- **THEN** a reboot requires `--container-qualify` again, and an unidentifiable policy forces full qualification on every launch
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
- **THEN** the report is stale and restricted startup requires requalification

#### Scenario: Mirror boundary qualification
- **WHEN** mirror or provider mode is qualified
- **THEN** a protected fixture independently demonstrates an approved read through the production guard, relay and trusted service, and denial of writes, disallowed routes and client credentials at the upstream
- **AND** fixture policy and trust inputs remain isolated from production inputs, mirror and offline modes deny provider CONNECT, and loss of the trusted peer fails closed
- **AND** reports bind the installed mirror implementation, protocol and fixture revisions

### Requirement: Shared restricted session interface
Restricted preparation, proxy lifecycle, restricted container arguments and proxy cleanup SHALL come from the shared profile-driven helper through fixed operations with explicit inputs and outputs. The wrapper SHALL NOT re-implement them. Helper cleanup SHALL use only the remaining shutdown budget and SHALL NOT change the primary exit status.

#### Scenario: Wrapper integration
- **WHEN** the wrapper starts an offline, mirror or provider session
- **THEN** preflight, the guard probe, proxy creation, readiness, hardening verification, guard and relay arguments and proxy cleanup come from the helper
- **AND** the wrapper adds only OpenCode command, environment, state and credential options

#### Scenario: Interrupted proxy start
- **WHEN** a signal arrives while the helper creates or verifies the proxy
- **THEN** the wrapper terminates that operation and removes only this session's proxy within the remaining budget, creates no agent container and returns the signal status

#### Scenario: Arguments with special characters
- **WHEN** the OpenCode command or its arguments contain spaces, quotes or newlines
- **THEN** the helper returns them unchanged as separate arguments
