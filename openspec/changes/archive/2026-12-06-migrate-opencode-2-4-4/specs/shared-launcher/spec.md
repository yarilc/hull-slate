# shared-launcher Spec Delta

## ADDED Requirements

### Requirement: OpenCode standalone server mode from the agent part
`agent_command_args` SHALL prepend `--standalone` for server-backed OpenCode launches so containers never spawn detached daemons or write shared `service.json` files. It SHALL omit `--standalone` when `--standalone` or `--server` is already supplied, or on subcommands that reject or disallow it.

#### Scenario: Server-backed launch receives standalone
- **WHEN** an OpenCode session launches the default TUI or a server-backed subcommand (such as `run`, `models`, `auth`, `session`, `debug agents`, `debug config`, `mcp list`, or `plugin list`) without `--standalone` or `--server`
- **THEN** the launcher prepends `--standalone` before the forwarded caller arguments in every network mode

#### Scenario: Explicit server or standalone flag preserved
- **WHEN** the caller passes `--standalone`, `--server <url>`, or `--server=<url>`
- **THEN** the launcher does not inject a second `--standalone`

#### Scenario: Local-only subcommand omits standalone
- **WHEN** the caller invokes `service`, `upgrade`, `update`, `uninstall`, `acp`, `pair`, `serve`, `machine`, bare `debug`/`mcp`/`plugin`, `debug paths`, `debug heap-dump`, `mcp add`, `plugin add`, or `plugin remove`
- **THEN** the launcher omits `--standalone` so OpenCode does not reject it

## MODIFIED Requirements

### Requirement: OpenCode agent launcher part
`agent/launcher.sh` SHALL hold OpenCode's profile data for the core, consistent with `agent/profile.json` and `agent/policies/default.json`, including a credential entry for each policy profile and executable temporary storage. OpenCode's hooks SHALL be `agent_validate`, `agent_mounts`, `agent_environment`, `agent_command_args`, `agent_approval_bypass`, and `agent_help`. Every other hook SHALL use the core default.

#### Scenario: Profile and launcher part disagree
- **WHEN** `agent/launcher.sh` and `agent/profile.json` or the default policy declare different values for the same property
- **THEN** the shared alignment test fails naming the property

#### Scenario: Credential entries
- **WHEN** the alignment test reads `AGENT_CREDENTIALS`
- **THEN** it lists `anthropic-api=ANTHROPIC_API_KEY`, `openai-api=OPENAI_API_KEY`, `openrouter-api=OPENROUTER_API_KEY`, and `opencode-zen=OPENCODE_API_KEY`

#### Scenario: Help documents the agent variables
- **WHEN** `--hull-help` runs without Podman
- **THEN** after the common variables it lists `HULL_SLATE_YOLO`, `HULL_SLATE_PROVIDER` with its accepted values, `HULL_SLATE_AGENTS_DIR`, `HULL_SLATE_SYSTEM_CONFIG`, each profile's credential with its forwarding rule, and the OpenCode v2 native and restricted environment variables

### Requirement: OpenCode restricted settings from the agent part
Offline, mirror, and provider sessions SHALL receive `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1` after toolchain and forwarded variables. Removed OpenCode v1 switches (`OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, and `OPENCODE_DISABLE_SHARE`) SHALL NOT be set by the launcher.

#### Scenario: Restricted settings win
- **WHEN** a toolchain sets `OPENCODE_DISABLE_AUTOUPDATE=0` or `HULL_SLATE_ENV_VARS` lists `OPENCODE_DISABLE_MODELS_FETCH` in an offline, mirror, or provider session
- **THEN** the session has `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_MODELS_FETCH=1`
- **AND** the forwarding list skips `OPENCODE_DISABLE_MODELS_FETCH` with a notice

### Requirement: OpenCode native variables from the agent part
Every session SHALL forward, by name when set, `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, and `OPENCODE_SERVER_PASSWORD`. Unrestricted sessions SHALL also forward `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_MODELS_FETCH`, and `OPENCODE_DISABLE_FREE_MODELS`. Removed v1 names (`OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME`) SHALL be omitted. No value SHALL appear in engine arguments.

#### Scenario: Native variables by name
- **WHEN** an unrestricted session starts with `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_DISABLE_MODELS_FETCH`, and `OPENCODE_DISABLE_FREE_MODELS` set on the host
- **THEN** each reaches the session by name and its value is absent from engine arguments
- **AND** in offline, mirror, or provider mode `OPENCODE_DISABLE_MODELS_FETCH` has the protected value `1`
