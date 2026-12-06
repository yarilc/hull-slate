# container-isolation Spec Delta

## MODIFIED Requirements

### Requirement: Provider credentials follow the selected provider
`HULL_SLATE_PROVIDER` SHALL optionally select one provider whose API-key variables a `provider` or `unrestricted` session forwards by name; accepted values SHALL include the supported fixed-host providers, `amazon-bedrock`, `azure`, and `none` (the default when unset). Unselected provider variables, `GH_TOKEN`, and `GITHUB_TOKEN` SHALL NOT be forwarded unless listed in `HULL_SLATE_ENV_VARS`. Offline and mirror modes SHALL forward no provider variable.

#### Scenario: Profile variable sets
- **WHEN** a supported `HULL_SLATE_PROVIDER` value is selected in `provider` or `unrestricted` mode
- **THEN** the nonempty variables of that provider's documented set (as listed in `docs/providers.md`) are forwarded by name, with `OPENAI_BASE_URL` forwarded only in `unrestricted` mode and `none` forwarding no variable

#### Scenario: Selected provider
- **WHEN** `HULL_SLATE_PROVIDER=anthropic` is set in `provider` or `unrestricted` mode and `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and `GH_TOKEN` are set on the host
- **THEN** only `ANTHROPIC_API_KEY` among them reaches the session, by name

#### Scenario: Profile with several variables
- **WHEN** `HULL_SLATE_PROVIDER=amazon-bedrock` is set in `unrestricted` mode and some of its variables are set on the host
- **THEN** each nonempty variable of that profile reaches the session by name and unset ones are omitted

#### Scenario: No provider selected
- **WHEN** `HULL_SLATE_PROVIDER` is unset or `none`
- **THEN** no provider variable, `GH_TOKEN`, or `GITHUB_TOKEN` reaches the session, and no notice is printed
- **AND** credentials stored by `opencode auth login` in the mounted OpenCode data directory remain usable

#### Scenario: Unsupported provider value
- **WHEN** `HULL_SLATE_PROVIDER` is empty, differs in case, or names an unsupported provider
- **THEN** the wrapper exits with status 1 naming the variable and listing the accepted values, before any engine query or state creation

#### Scenario: Restricted modes select the credential from the network profile
- **WHEN** `offline` or `mirror` mode runs with `HULL_SLATE_PROVIDER=openai` and `OPENAI_API_KEY` set on the host, or `provider` mode runs with `HULL_SLATE_PROVIDER=openai` and both `OPENAI_API_KEY` and `OPENAI_BASE_URL` set on the host
- **THEN** `offline` and `mirror` modes forward no provider variable, and `provider` mode forwards `OPENAI_API_KEY` by name while omitting `OPENAI_BASE_URL`

### Requirement: Exposure controls are documented
Wrapper help, the README, and `docs/providers.md` SHALL document `HULL_SLATE_PROVIDER`, `HULL_SLATE_ENV_VARS`, `HULL_SLATE_AGENTS_DIR`, `HULL_SLATE_SYSTEM_CONFIG`, and the 32 supported providers with their enabled hosts. The documentation SHALL state that `~/.claude` is never mounted, and that from the Windows entry OpenCode's native variables and provider variables require `HULL_SLATE_ENV_VARS`. Help SHALL remain free of engine queries and state creation.

#### Scenario: Operator reads wrapper help
- **WHEN** the operator runs `--hull-help`
- **THEN** the output names the four variables, the accepted `HULL_SLATE_PROVIDER` values, and `docs/providers.md`
- **AND** no engine query or state creation occurs

#### Scenario: Operator reads the provider catalog
- **WHEN** the operator opens `docs/providers.md`
- **THEN** it lists every provider included in the `opencode` profile with its enabled HTTPS:443 host and credential variable, and documents why excluded providers (dynamic-host cloud, browser-callback OAuth, local servers) are outside the base profile

#### Scenario: Operator reads about variables from Windows
- **WHEN** the operator reads the README's Windows section or session notes
- **THEN** it states that `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_CLI_CONFIG_CONTENT`, `OPENCODE_SERVER_PASSWORD`, the active `OPENCODE_DISABLE_*` controls, and provider variables need `HULL_SLATE_ENV_VARS` there, and that path values must be distribution paths
