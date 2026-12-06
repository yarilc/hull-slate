# container-isolation Spec Delta

## MODIFIED Requirements

### Requirement: Exposure controls are documented
Wrapper help and the README SHALL list `HULL_SLATE_PROVIDER` with its accepted values, `HULL_SLATE_ENV_VARS`, `HULL_SLATE_AGENTS_DIR`, and `HULL_SLATE_SYSTEM_CONFIG`. The README SHALL give the provider-to-variable table, state that `~/.claude` is never mounted, and state that from the Windows entry OpenCode's native variables and `HULL_SLATE_PROVIDER` variables require `HULL_SLATE_ENV_VARS`. Help SHALL remain free of engine queries and state creation.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output names the four variables and the accepted provider values
- **AND** no engine query or state creation occurs

#### Scenario: Operator reads about variables from Windows
- **WHEN** the operator reads the README's Windows section or session notes
- **THEN** it states that `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_SERVER_PASSWORD`, the active `OPENCODE_DISABLE_*` controls, and the provider variables need `HULL_SLATE_ENV_VARS` there, and that path values must be distribution paths
