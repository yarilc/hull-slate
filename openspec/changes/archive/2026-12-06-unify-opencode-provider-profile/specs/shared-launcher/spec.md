# shared-launcher Spec Delta

## MODIFIED Requirements

### Requirement: OpenCode agent launcher part
`agent/launcher.sh` SHALL hold OpenCode's profile data for the core, consistent with `agent/profile.json` and `agent/policies/default.json`, declaring the single `opencode` policy profile and executable temporary storage. OpenCode's hooks SHALL be `agent_validate`, `agent_mounts`, `agent_environment`, `agent_command_args`, `agent_approval_bypass`, and `agent_help`. Every other hook SHALL use the core default.

#### Scenario: Profile and launcher part disagree
- **WHEN** `agent/launcher.sh` and `agent/profile.json` or the default policy declare different values for the same property
- **THEN** the shared alignment test fails naming the property

#### Scenario: Credential entries
- **WHEN** the alignment test reads `AGENT_CREDENTIALS`
- **THEN** it lists `opencode=` (no single fixed credential variable, so no provider API key is reserved by another profile)

#### Scenario: Help documents the agent variables
- **WHEN** `--hull-help` runs without Podman
- **THEN** after the common variables it lists `HULL_SLATE_YOLO`, `HULL_SLATE_PROVIDER` with its accepted values, `HULL_SLATE_AGENTS_DIR`, `HULL_SLATE_SYSTEM_CONFIG`, authentication via `hull-slate auth login` or `HULL_SLATE_ENV_VARS`, a pointer to `docs/providers.md`, and the OpenCode v2 native and restricted environment variables
