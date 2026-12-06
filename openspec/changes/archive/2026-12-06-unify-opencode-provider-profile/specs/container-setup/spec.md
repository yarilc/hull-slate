# container-setup Spec Delta

## MODIFIED Requirements

### Requirement: Basic setup questions and defaults
Basic setup SHALL select provider networking with the single `opencode` profile (without prompting to choose among multiple providers) and require a verified launch service. It SHALL enable the existing OpenCode permission bypass for basic setup, prompt for memory, CPU, and process budgets, and use the CA trust choice captured by the desktop entry when available.

#### Scenario: Basic setup with no saved settings
- **WHEN** a first-time user runs basic setup and accepts the basic budget defaults on an eligible engine
- **THEN** the managed installation selects the `opencode` profile, shared state, and the 6 GiB, 4 CPU, and 1024 task defaults without asking a provider-selection question
- **AND** it directs the user to authenticate providers via `hull-slate auth login` (or `HULL_SLATE_ENV_VARS` / `HULL_SLATE_PROVIDER`)

#### Scenario: Basic setup after an advanced run
- **WHEN** basic setup reruns with a saved non-provider mode
- **THEN** setup selects provider networking with the `opencode` profile and applies compatible saved choices for settings omitted by the basic workflow

#### Scenario: No verified launch service
- **WHEN** basic setup cannot verify a same-host rootless service
- **THEN** it stops with guidance to resolve the service or choose unrestricted mode through advanced setup, before image preparation
