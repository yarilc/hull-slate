# network-egress Spec Delta

## MODIFIED Requirements

### Requirement: OpenCode local services and tools under the outer boundary
OpenTUI, the local OpenCode server, LSP servers, formatters, plugins, and local MCP servers SHALL run under the guard in offline, mirror, and provider modes, limited to own-loopback TCP, pipes, and connected socket pairs. A component needing a named Unix socket, host service, or unapproved endpoint SHALL fail with documented guidance. OpenCode permissions and YOLO SHALL NOT broaden or weaken the guard.

#### Scenario: Interactive session in a restricted mode
- **WHEN** OpenTUI starts in a PTY in offline, mirror, or provider mode, connects to its local server, and quits
- **THEN** the interface renders and exits cleanly, with the server reached over loopback without the relay

#### Scenario: Component needs an unavailable transport
- **WHEN** an LSP server, plugin, or local MCP server requires a named Unix socket, a host service, or an unapproved remote host
- **THEN** that component fails while the session and its outer restrictions stay unchanged
- **AND** the README and the validation record name the component and the failure

#### Scenario: Permission bypass enabled
- **WHEN** `HULL_SLATE_YOLO` or `OPENCODE_CONFIG_CONTENT` allows every tool
- **THEN** the outer guard, network, and proxy restrictions remain unchanged

### Requirement: Optional traffic remains opt-in
Offline, mirror, and provider sessions SHALL disable supported optional background traffic (`OPENCODE_DISABLE_AUTOUPDATE=1` for updates and `OPENCODE_DISABLE_MODELS_FETCH=1` for remote model catalog fetches) by setting protected values last so writable config, forwarded variables, and toolchains cannot override them. Missing upstream controls SHALL NOT broaden the allowlist. Shell and YOLO modes SHALL keep the same outer restrictions.

#### Scenario: Optional feature attempts outbound access
- **WHEN** a disabled feature or writable setting attempts an update, plugin, LSP, catalog, telemetry, or MCP request to an unapproved host
- **THEN** the proxy denies it without adding vendor or CDN wildcards

#### Scenario: Protected values cannot be overridden
- **WHEN** the operator lists an optional-traffic variable in `HULL_SLATE_ENV_VARS` or the host sets it to another value
- **THEN** the session receives the protected value, and the forwarding list skips the name with a notice

#### Scenario: Toolchain cannot reenable optional traffic
- **WHEN** a default toolchain in the shared library sets `OPENCODE_DISABLE_AUTOUPDATE=0` or `OPENCODE_DISABLE_MODELS_FETCH=0` in a restricted mode
- **THEN** the session receives the protected value `1`

#### Scenario: Provider-hosted tools
- **WHEN** OpenCode uses a provider-hosted tool such as remote web search
- **THEN** documentation states that this network activity happens at the provider, outside the local boundary
