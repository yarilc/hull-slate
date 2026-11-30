# Spec Delta

## MODIFIED Requirements

### Requirement: Explicit network mode admission
Direct invocations of `opencode-container.sh` without a network mode SHALL apply OpenCode's provider default only when provider settings are present; otherwise they SHALL exit with status 1 and setup guidance before any engine call, state creation, or image operation. Explicit `mirror` launches without private egress runtime and immutable proxy image settings SHALL likewise stop with setup guidance. Only `--container-help`, `--container-setup`, `--container-toolchain` and `--container-mirror` SHALL bypass this gate.

#### Scenario: Existing invocation without a mode
- **WHEN** a user runs `opencode-container.sh` with no `OPENCODE_CONTAINER_NETWORK` and no provider settings, interactively or with redirected input
- **THEN** it exits with status 1 and the setup-required message before any engine call, without application output, state or runtime resources
- **AND** the message names `bash <wrapper> --container-setup` and states that an operator can set `OPENCODE_CONTAINER_NETWORK` explicitly

#### Scenario: Empty mode with provider settings
- **WHEN** `OPENCODE_CONTAINER_NETWORK` is empty and the provider settings select a protected installation
- **THEN** the launch runs in provider mode

#### Scenario: Help without a mode
- **WHEN** `--container-help` runs with no mode
- **THEN** help succeeds without engine calls or state side effects

#### Scenario: Options and other settings do not imply setup
- **WHEN** an unconfigured launch uses shell, build, worktree or YOLO, `OPENCODE_CONTAINER_MAINTENANCE=1`, or state, image, endpoint or policy settings
- **THEN** it receives the same setup-required refusal
- **AND** files in the current directory never admit the launch

#### Scenario: Mirror command without a mode
- **WHEN** `--container-mirror list` runs with no `OPENCODE_CONTAINER_NETWORK` and no provider settings
- **THEN** the host mirror library command runs without engine queries or session startup

### Requirement: Restricted launches require current local qualification
Before ordinary offline, mirror or provider execution, the wrapper SHALL validate a protected successful qualification report matching the current host, engine and enforcement inputs. The check SHALL use the mode the launcher resolved, including the provider default. Missing or mismatched evidence SHALL stop startup with requalification guidance. A report SHALL NOT replace per-launch engine, protected-path, guard, policy or readiness checks. Unrestricted launches and help SHALL NOT require it.

#### Scenario: Changed environment or artifacts
- **WHEN** boot, engine version, backend or endpoint, effective security policy, guard or code, launcher core or agent part, runtime or proxy image identity, hardening, gate revision or selected mode, profile or policy differs from the report
- **THEN** ordinary restricted startup fails before application execution and requests `--container-qualify`
- **AND** changing environment variables never suppresses that failure

#### Scenario: Default mode is qualified as provider
- **WHEN** `OPENCODE_CONTAINER_NETWORK` is unset and the provider settings are present
- **THEN** the launcher and every Python helper check the provider report

#### Scenario: Matching evidence
- **WHEN** a trusted complete report matches the effective restricted workflow and all per-launch checks pass
- **THEN** OpenCode starts with its existing argument, stdin, terminal and exit-status semantics
- **AND** a locally qualified combination without release acceptance is visibly identified as not release-measured

#### Scenario: Explicit qualification operation
- **WHEN** the operator runs `--container-qualify` without a current report
- **THEN** only the protected gate fixtures run through normal confinement and resource preparation
- **AND** no supplied application command or writable fixture can execute through the report-check exception

#### Scenario: Explicit mirror mode requires qualification
- **WHEN** an operator launches with `OPENCODE_CONTAINER_NETWORK=mirror` without a matching mirror qualification report
- **THEN** startup fails before application execution and requests `--container-qualify`

### Requirement: First-user setup guidance
README, wrapper help and setup guidance SHALL name `--container-setup` as the first step for new users. They SHALL explain the managed launcher and the explicit operator alternative. They SHALL state that provider is the default mode, and that offline and mirror sessions cannot reach any model provider.

#### Scenario: User follows first-run guidance
- **WHEN** a new user reads the help or the README
- **THEN** they find how to run setup and then use its managed launcher
- **AND** they learn that offline and mirror modes cannot reach any model provider and that no unrestricted fallback is automatic

#### Scenario: Operator chooses a mode explicitly
- **WHEN** an operator reads the guidance
- **THEN** it explains that `OPENCODE_CONTAINER_NETWORK` selects offline, mirror, provider or unrestricted, that builds need `OPENCODE_CONTAINER_MAINTENANCE=1`, and that selecting a mode does not prove restricted readiness
