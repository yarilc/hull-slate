# Spec Delta

## MODIFIED Requirements

### Requirement: Explicit environment allowlist without credential arguments
The wrapper MUST forward only nonempty inherited values of `TERM`, `COLORTERM`, `LANG`, `LC_ALL`, in unrestricted mode the proxy variables (`ALL_PROXY` included), OpenCode native variables, the mode's allowed credential and `OPENCODE_CONTAINER_ENV_VARS`, by name and out of engine arguments. Sessions SHALL set `USER`, `EDITOR=nano`, `VISUAL=nano` explicitly and never override disabled delegation. Restricted modes (`offline`, `mirror`, `provider`) SHALL forward no inherited proxy or CA variable.

#### Scenario: Credential forwarding
- **WHEN** a key of the selected provider, `OPENCODE_SERVER_PASSWORD`, a key of another provider and an unlisted variable are set
- **THEN** the selected key and the password reach the session through `--env VARIABLE` and are absent from wrapper-generated Podman arguments
- **AND** the other provider's key and the unlisted value are not forwarded
- **AND** documentation states that container processes and engine inspection can still observe forwarded credentials

#### Scenario: Host proxy settings in a restricted mode
- **WHEN** the host sets `HTTPS_PROXY`, `no_proxy` and `NODE_EXTRA_CA_CERTS`, and the mode is offline, mirror or provider
- **THEN** none of these host values reaches the session, and provider sessions see only the relay values and `NO_PROXY=localhost,127.0.0.1,::1`
- **AND** in unrestricted mode `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY` and their lowercase forms are forwarded by name

#### Scenario: Fixed identity and editor
- **WHEN** the host sets `EDITOR=vim` and `VISUAL=code`
- **THEN** the session has `USER` with the caller's name, `EDITOR=nano` and `VISUAL=nano`

### Requirement: Operator-listed extra variables
`OPENCODE_CONTAINER_ENV_VARS` SHALL accept whitespace-separated valid variable names (`[A-Za-z_][A-Za-z0-9_]*`), forwarding each nonempty value by name and failing with status 1 on invalid tokens before engine queries or state creation. Launcher-set names SHALL be skipped with one stderr notice each. Restricted modes (`offline`, `mirror`, `provider`) SHALL also reserve proxy, CA and protected optional-traffic names, and `provider` mode every other policy profile's credential.

#### Scenario: Extra names forwarded
- **WHEN** `OPENCODE_CONTAINER_ENV_VARS="GH_TOKEN DATABASE_URL"` is set and both variables are nonempty
- **THEN** both reach the session by name and their values are absent from engine arguments

#### Scenario: Invalid name
- **WHEN** the list contains `BAD-NAME` or `X=1`
- **THEN** the wrapper exits with status 1 naming the token before any engine query

#### Scenario: Reserved name
- **WHEN** the list contains `HOME`, `USER`, `TERM`, `EDITOR`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME`, `CONTAINER_HOST` or `CONTAINER_CONNECTION`
- **THEN** the wrapper warns that the name is skipped and the corresponding session setting is unchanged
- **AND** with delegation disabled the session still has `CONTAINER_HOST` unset

#### Scenario: Restricted mode reserves network variables
- **WHEN** offline, mirror or provider mode runs with `OPENCODE_CONTAINER_ENV_VARS="HTTPS_PROXY SSL_CERT_FILE OPENCODE_DISABLE_AUTOUPDATE"`
- **THEN** the wrapper warns that each name is skipped, and the session keeps the helper, CA and protected values

#### Scenario: Native variables from the Windows entry
- **WHEN** a session starts from `opencode-container.ps1` with `$env:OPENCODE_CONFIG_CONTENT` set in PowerShell
- **THEN** the session has no `OPENCODE_CONFIG_CONTENT` while `OPENCODE_CONTAINER_ENV_VARS` does not list it
- **AND** with `$env:OPENCODE_CONTAINER_ENV_VARS = 'OPENCODE_CONFIG_CONTENT'` the session receives it by name, as on Linux
