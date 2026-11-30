# Spec Delta

## MODIFIED Requirements

### Requirement: OpenCode restricted settings from the agent part
Offline, mirror and provider sessions SHALL receive `OPENCODE_DISABLE_AUTOUPDATE=1`, `OPENCODE_DISABLE_DEFAULT_PLUGINS=1`, `OPENCODE_DISABLE_LSP_DOWNLOAD=1`, `OPENCODE_DISABLE_MODELS_FETCH=1` and `OPENCODE_DISABLE_SHARE=1` after toolchain and forwarded variables.

#### Scenario: Restricted settings win
- **WHEN** a toolchain sets `OPENCODE_DISABLE_AUTOUPDATE=0` or `OPENCODE_CONTAINER_ENV_VARS` lists `OPENCODE_DISABLE_SHARE` in an offline, mirror or provider session
- **THEN** the session has `OPENCODE_DISABLE_AUTOUPDATE=1` and `OPENCODE_DISABLE_SHARE=1`
- **AND** the forwarding list skips `OPENCODE_DISABLE_SHARE` with a notice

### Requirement: OpenCode native variables from the agent part
Every session SHALL receive, by name and only when set on the host, `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_CONFIG_CONTENT`, `OPENCODE_PERMISSION`, `OPENCODE_SERVER_USERNAME` and `OPENCODE_SERVER_PASSWORD`. Unrestricted sessions SHALL also receive `OPENCODE_DISABLE_AUTOUPDATE`, `OPENCODE_DISABLE_DEFAULT_PLUGINS`, `OPENCODE_DISABLE_LSP_DOWNLOAD` and `OPENCODE_DISABLE_MODELS_FETCH` by name. No value SHALL appear in engine arguments.

#### Scenario: Native variables by name
- **WHEN** an unrestricted session starts with `OPENCODE_CONFIG_CONTENT` and `OPENCODE_DISABLE_LSP_DOWNLOAD` set on the host
- **THEN** both reach the session by name and their values are absent from engine arguments
- **AND** in offline, mirror or provider mode `OPENCODE_DISABLE_LSP_DOWNLOAD` has the protected value `1`

### Requirement: OpenCode launcher tests cover only OpenCode's part
OpenCode's launcher behavior (including leftover delegation refusal, session container engine wiring, dependency mirror wiring, and budgets) SHALL be tested by the shared `tests/test_launcher.py` and `tests/fake_podman.py`, copied unchanged from `sandbox-ref-37`. `tests/test_wrapper.py` SHALL test only OpenCode's hooks, agent data, credential rules per policy profile, shipped policy inventories, and OpenCode-specific option handling.

#### Scenario: Wrapper runtime tests
- **WHEN** `bash tests/run-runtime.sh --wrapper` runs
- **THEN** it runs both `tests/test_launcher.py` and `tests/test_wrapper.py` against this checkout
