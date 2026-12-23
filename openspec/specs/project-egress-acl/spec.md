# project-egress-acl Specification

## Purpose

Give restricted sessions least-privilege access that the operator grants per
project, without opening general network access: read-only access to exact web
locations, and tunnel grants that open CONNECT tunnels to one named host on port
443 with full, disclosed access to that host.

## Requirements

### Requirement: ACL activation by network mode
ACLs SHALL be active only in mirror-enabled modes. The launcher SHALL snapshot the project's ACLs at launch; changes during a session SHALL NOT affect it. An `offline` launch in a project with ACLs SHALL print one notice with the inactive ACL count and the mode that enables them, and SHALL open no external channel.

#### Scenario: Offline launch with ACLs
- **WHEN** the operator launches offline in a project with two ACLs
- **THEN** a notice states that 2 project ACLs are inactive and names `mirror` mode, and the session has no loopback gateway

#### Scenario: Offline launch with a tunnel grant
- **WHEN** the operator launches offline in a project with one read ACL and one tunnel grant
- **THEN** the notice states that 2 project ACLs are inactive, and the session has no loopback gateway and no CONNECT frontend

#### Scenario: Change during a session
- **WHEN** the operator adds an ACL while a mirror session of that project runs
- **THEN** the running session keeps its launch snapshot and the next launch uses the new ACL

#### Scenario: Tunnel grant added during a session
- **WHEN** the operator adds a tunnel grant for `github.com` while a mirror session of that project runs
- **THEN** a CONNECT to `github.com:443` in the running session is still denied, and the next launch admits it

### Requirement: ACL management command
The host SHALL provide `--hull-acl add <rule>`, `add --tunnel <host>`, `list` and `remove <id>` as the first argument, acting on the project of the current directory. `add` SHALL show what an ACL grants before storing it: the routes of a read ACL, or a tunnel grant's destination with a full-access warning. `list` SHALL print each ACL with its ID, kind and grant. It SHALL also report stored ACL files whose project path no longer exists. The command SHALL need no engine.

#### Scenario: Add a rule
- **WHEN** the operator runs `--hull-acl add https://docs.example.org/v2/` in a project
- **THEN** the rule is validated, its routes are printed and it is stored for that project

#### Scenario: Add a tunnel grant
- **WHEN** the operator runs `--hull-acl add --tunnel github.com` in a project
- **THEN** the grant is validated, `github.com:443` is printed with the warning that methods, paths and bodies are not inspected and credentials are not removed, and it is stored for that project

#### Scenario: List shows the kind of each ACL
- **WHEN** a project holds the GitHub preset ACL and a tunnel grant for `github.com`
- **THEN** `list` prints the preset as a read ACL with its 3 routes and the grant as a tunnel to `github.com:443`, each with its ID

#### Scenario: List orphaned ACLs
- **WHEN** a stored ACL file names a project path that no longer exists
- **THEN** `list` reports it as orphaned without deleting it

#### Scenario: Command is not the first argument
- **WHEN** `--hull-acl` appears after another argument
- **THEN** the launcher fails with the message that it must be the first argument

### Requirement: ACL rule validation
An ACL rule SHALL name an `https` origin with an exact DNS hostname, optional port and a normalized path prefix ending at a segment boundary. Wildcards, IP literals, userinfo, query strings, fragments, `.`/`..` segments, unsafe encoding and non-HTTPS schemes SHALL be rejected. A project SHALL hold at most 64 read ACLs, counted separately from its tunnel grants.

#### Scenario: Rejected rule shapes
- **WHEN** the operator adds `*.github.com`, `http://example.org/`, `https://10.0.0.1/` or `https://user@example.org/a?b`
- **THEN** the command fails naming the violated rule and stores nothing

#### Scenario: Prefix is matched on segment boundaries
- **WHEN** an ACL grants `https://raw.githubusercontent.com/yarilc/hull-slate/`
- **THEN** a request under `/yarilc/hull-slate-evil/` is denied

#### Scenario: Read ACL limit is independent of tunnel grants
- **WHEN** a project holds 64 read ACLs
- **THEN** adding a 65th read ACL fails naming the 64-read-ACL limit and stores nothing
- **AND** adding a tunnel grant for that project still succeeds while the project holds fewer than 64 tunnel grants

### Requirement: ACL startup announcement
Mirror-enabled launches SHALL print the active project ACLs after the active mirror profiles, giving each read ACL with its route count and each tunnel grant with its destination marked as full access, or state that the project has no ACLs.

#### Scenario: Banner lists ACLs
- **WHEN** a mirror session starts in a project with the GitHub preset ACL
- **THEN** startup prints `github.com/yarilc/hull-slate` with its 3 routes under the project ACL heading

#### Scenario: Banner marks tunnel grants
- **WHEN** a mirror session starts in a project with a tunnel grant for `github.com`
- **THEN** startup prints `github.com:443` under the project ACL heading, marked as a full-access tunnel

### Requirement: GitHub repository preset
A rule of the form `github.com/<owner>/<repo>` SHALL expand to read routes for that repository's raw files (`raw.githubusercontent.com/<owner>/<repo>/`) and archives (`github.com/<owner>/<repo>/archive/`, `codeload.github.com/<owner>/<repo>/`). No other GitHub path, host or API SHALL be granted by the preset.

#### Scenario: Preset expansion
- **WHEN** the operator adds `github.com/yarilc/hull-slate`
- **THEN** exactly the three repository-scoped routes are stored and listed

#### Scenario: Archive redirect stays inside the preset
- **WHEN** a request for `github.com/yarilc/hull-slate/archive/refs/heads/main.tar.gz` redirects to `codeload.github.com/yarilc/hull-slate/...`
- **THEN** the redirect is followed and the archive is returned

### Requirement: Host-managed project ACL storage
Project ACLs SHALL be stored on the host in the shared hull data root (`acl/` next to `mirrors/`), one private file per project, outside every session-writable mount. The project key SHALL be the canonical absolute project path; a Git worktree SHALL resolve to its main repository. Storage SHALL use the same ownership, mode and symlink checks as the mirror library.

#### Scenario: ACL file is unreachable from the session
- **WHEN** a session runs in a project with ACLs
- **THEN** the ACL store is not mounted writable in the session and the session cannot change the ACLs for later launches

#### Scenario: Worktrees share the main repository's ACLs
- **WHEN** the operator launches with `--hull-git-worktree` from a worktree of a repository with ACLs
- **THEN** the session uses the ACLs of the main repository

#### Scenario: Unsafe store is refused
- **WHEN** the ACL store or a project file has the wrong owner, group/other access, or is a symlink
- **THEN** the command or launch fails with an actionable message and does not repair permissions recursively

### Requirement: In-session fetch helper
Mirror-enabled sessions SHALL provide `hull-fetch <https-url> [curl options]` on `PATH`, which rewrites an HTTPS URL to its local ACL route and performs the read. A URL outside every active read ACL SHALL fail with a message naming `--hull-acl add` on the host, or, when its host has an active tunnel grant, with guidance to use the URL directly.

#### Scenario: Helper reads an approved URL
- **WHEN** the session runs `hull-fetch https://raw.githubusercontent.com/yarilc/hull-slate/main/README.md`
- **THEN** the file is printed through the gateway route

#### Scenario: Helper refuses an unapproved URL
- **WHEN** the session runs `hull-fetch https://example.com/`
- **THEN** it exits non-zero with guidance to add an ACL on the host and makes no request

#### Scenario: Helper and a tunnel-granted host
- **WHEN** the session runs `hull-fetch https://github.com/yarilc/hull-slate` with a tunnel grant for `github.com` and no read ACL covering the URL
- **THEN** it exits non-zero without a request and states that the host is reachable directly through the tunnel grant

### Requirement: Read-only enforcement of ACL routes
The trusted mirror SHALL serve active ACL routes at the loopback endpoint under `/acl/<host>/<path>`. It SHALL accept only bodyless `GET`/`HEAD` within an active route, with no query string. It SHALL use the existing verified HTTPS, trusted resolution, address validation, header filtering and credential stripping. Redirects SHALL be followed only to another active ACL route.

#### Scenario: Approved read
- **WHEN** the session requests `http://127.0.0.1:18081/acl/raw.githubusercontent.com/yarilc/hull-slate/main/README.md`
- **THEN** the mirror fetches it over verified HTTPS and returns it without forwarding client credentials

#### Scenario: Write method or unapproved path
- **WHEN** the session sends `POST` to an ACL route, or `GET` for a path outside every active route
- **THEN** the mirror rejects it and the upstream receives no request

#### Scenario: Direct HTTPS stays denied
- **WHEN** a session process opens an HTTPS connection to an ACL host without the gateway
- **THEN** the connection is denied as for any other unapproved destination

### Requirement: Tunnel grant enforcement
In mirror-enabled sessions the trusted proxy SHALL admit a CONNECT to `<host>:443` when the session's launch snapshot holds a tunnel grant for that host. Such tunnels SHALL meet the `network-egress` requirements for provider tunnels: exact destination match, initial and retried TLS ClientHello server-name binding, rejection of ECH and non-TLS clients, trusted resolution and connection-time address validation. No local address exception SHALL apply.

#### Scenario: Granted host through the proxy
- **WHEN** a mirror session of a project with a tunnel grant for `github.com` runs a client that uses the session's proxy variables for `https://github.com/`
- **THEN** the tunnel to `github.com:443` opens and TLS stays end to end with certificate verification by the client

#### Scenario: Host without a grant
- **WHEN** the same session opens a CONNECT to `api.github.com:443`
- **THEN** the proxy denies it before any client bytes reach an upstream, and the traffic log records the denial with `policy-denied`

#### Scenario: Mismatched server name inside a granted tunnel
- **WHEN** a client opens a CONNECT to `github.com:443` and sends a TLS ClientHello whose server name is another host
- **THEN** the tunnel is rejected with zero client bytes forwarded upstream

#### Scenario: Granted host resolves to a private address
- **WHEN** the granted host resolves only to private, loopback, link-local or metadata addresses
- **THEN** the proxy refuses the tunnel without connecting to any of them

#### Scenario: Provider session with tunnel grants
- **WHEN** a provider session starts in a project with a tunnel grant for `github.com`
- **THEN** the CONNECT allowlist holds the selected provider profile's destinations and `github.com:443`
- **AND** the provider profile and its policy file are unchanged

#### Scenario: Direct connection to a granted host
- **WHEN** a session process opens a socket to an address of a granted host without the proxy
- **THEN** the connection fails as for any other direct external connection

### Requirement: Tunnel grant risk disclosure
`--hull-acl` help, the startup banner and the network contract SHALL state that a tunnel grant gives the session a two-way channel to everything the host serves, that methods, paths and bodies inside the tunnel are not inspected, that client credentials are not removed, and that the host and the services it carries can receive session data.

#### Scenario: Operator reads the ACL help
- **WHEN** the operator runs `--hull-acl help`
- **THEN** the help describes `add --tunnel <host>` and the disclosure, separately from the read-only ACL rules

#### Scenario: Operator reads the network contract
- **WHEN** the operator reads the network contract section on project ACLs
- **THEN** it distinguishes gateway reads from tunnel grants and states that tunnel grants are a destination boundary only

### Requirement: Tunnel grant validation
A tunnel grant SHALL name one exact DNS hostname, normalized to lower case without a trailing dot, and SHALL grant CONNECT to that host on port 443 only. Schemes, paths, ports, wildcards, IP literals, userinfo and invalid hostnames SHALL be rejected. A project SHALL hold at most 64 tunnel grants, counted separately from its read ACLs, and a grant the project already holds SHALL be refused.

#### Scenario: Rejected tunnel shapes
- **WHEN** the operator runs `--hull-acl add --tunnel` with `https://github.com`, `github.com:8443`, `*.github.com`, `140.82.112.3`, `github.com/owner` or `user@github.com`
- **THEN** the command fails naming the violated rule and stores nothing

#### Scenario: Hostname is normalized
- **WHEN** the operator adds the tunnel grant `GitHub.com.`
- **THEN** the stored grant names `github.com` on port 443

#### Scenario: Duplicate tunnel grant
- **WHEN** the operator adds a tunnel grant for `github.com` to a project that already holds one
- **THEN** the command fails stating that the grant is already stored, and the project's ACLs are unchanged

#### Scenario: Read ACL and tunnel grant for the same host
- **WHEN** a project holds the read ACL `https://github.com/` and the operator adds a tunnel grant for `github.com`
- **THEN** both are stored with different IDs and each can be removed alone

#### Scenario: Tunnel grant limit is independent of read ACLs
- **WHEN** a project holds 64 tunnel grants
- **THEN** adding a 65th tunnel grant fails naming the 64-tunnel-grant limit and stores nothing
- **AND** adding a read ACL for that project still succeeds while the project holds fewer than 64 read ACLs

#### Scenario: Launch snapshot accepts full limits of both kinds
- **WHEN** a project holds 64 read ACLs (including entries written by a sibling wrapper at an earlier reference) and up to 64 tunnel grants
- **THEN** mirror and provider launches accept the launch snapshot and activate all stored read ACLs and tunnel grants
